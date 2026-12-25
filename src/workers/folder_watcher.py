"""
Continuous directory watcher and background delta synchronizer for Essentials Photo Gallery.
Uses Win32 subtree watching / QFileSystemWatcher for low-overhead change detection,
debounces bursts during multi-file operations, and runs delta scans on changed folders
to reflect additions, modifications, and deletions in catalog.db and thumbnails.db.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from PySide6.QtCore import (
    QFileSystemWatcher,
    QObject,
    QRunnable,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)

from src.utils.runtime_helpers import CancellationFlag
from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.utils.media_metadata import _timestamp_from_filename
from src.utils.paths import is_cloud_only_stat
from src.workers.scanner_thumb_worker import (
    ALL_MEDIA_EXT_SET,
    IGNORED_DIR_NAMES,
    VIDEO_EXT_SET,
    extract_media_metadata,
    _assign_tags_and_people_for_media,
)
from src.workers.xmp_sync_worker import is_recently_written
from src.workers.win32_dir_watcher import Win32SubtreeWatcher, compute_minimal_watch_roots


class DeltaSyncSignals(QObject):
    """Signals emitted by DeltaSyncWorker upon completing a folder delta check."""

    delta_completed = Signal(str, int, int, int, int)  # folder_path, added, modified, deleted, folders_changed
    error = Signal(str, str)                            # folder_path, error_message
    finished = Signal(str)                              # folder_path (always emitted in finally)


class StartupReconciliationSignals(QObject):
    """Signals emitted by StartupReconciliationWorker upon checking offline changes."""

    reconciliation_completed = Signal(int, int, int, int)  # added, modified, deleted, folders_changed
    progress_delta = Signal(str, int, int, int, int)       # folder_path, added, modified, deleted, folders_changed
    missing_roots_detected = Signal(list)                  # list[{"id": int, "path": str, "name": str}]
    error = Signal(str)
    finished = Signal()


def _enrich_and_upsert_media(
    engine: DualDatabaseEngine,
    repo: CatalogRepository,
    folder_id: int,
    to_update_enrich: list[tuple[int, Path, bool, int]],
    cancel_flag: CancellationFlag,
) -> int:
    """Extracts EXIF/XMP, tags, and people for media items and writes them to catalog.db."""
    if not to_update_enrich or cancel_flag.is_set:
        return 0

    enrichment_rows: list[dict[str, Any]] = []
    tag_and_people_queue: list[tuple[str, list[str], list[dict[str, Any]]]] = []

    for item_mid, fpath, is_v, mtime_val in to_update_enrich:
        if cancel_flag.is_set:
            break
        try:
            st = fpath.stat(follow_symlinks=False)
            size_int = int(st.st_size)
        except OSError:
            continue
        if is_cloud_only_stat(st):
            continue
        try:
            meta = extract_media_metadata(fpath, is_v)
            ext = fpath.suffix.lower().lstrip(".")
            enrichment_rows.append(
                {
                    "folder_id": folder_id,
                    "filename": fpath.name,
                    "ext": ext,
                    "size": size_int,
                    "mtime": mtime_val,
                    "date_taken": meta.get("date_taken"),
                    "rating": meta.get("rating") or 0,
                    "width": meta.get("width"),
                    "height": meta.get("height"),
                    "orientation": meta.get("orientation") or 1,
                    "lat": meta.get("lat"),
                    "lon": meta.get("lon"),
                    "caption": meta.get("caption") or "",
                    "camera_make": meta.get("camera_make") or "",
                    "camera_model": meta.get("camera_model") or "",
                    "lens_model": meta.get("lens_model"),
                    "author": meta.get("author") or "",
                    "exposure_time": meta.get("exposure_time") or "",
                    "f_number": meta.get("f_number"),
                    "focal_length": meta.get("focal_length"),
                    "focal_length_35mm": meta.get("focal_length_35mm"),
                    "iso": meta.get("iso"),
                    "is_video": 1 if is_v else 0,
                    "duration_ms": meta.get("duration_ms"),
                    "video_codec": meta.get("video_codec"),
                    "video_fps": meta.get("video_fps"),
                    "metadata_dirty": 0,
                }
            )
            if meta.get("hierarchical_tags") or meta.get("people"):
                tag_and_people_queue.append(
                    (fpath.name, meta.get("hierarchical_tags") or [], meta.get("people") or [])
                )
        except Exception:
            if item_mid > 0:
                repo.mark_face_scan_failed([item_mid])

    if enrichment_rows and not cancel_flag.is_set:
        # Preserve pending user edits (metadata_dirty = 1) made on stub rows before enrichment
        pre_dirty_ids: set[int] = set()
        try:
            d_rows = repo.engine.catalog_conn().execute(
                "SELECT id FROM media WHERE folder_id = ? AND metadata_dirty = 1;",
                (int(folder_id),),
            ).fetchall()
            pre_dirty_ids = {int(r["id"]) for r in d_rows}
        except Exception:
            pre_dirty_ids = set()
        upserted_ids = repo.bulk_upsert_media(enrichment_rows)
        # Detect Android Motion Photos (JPEG + MP4 tail) & Apple Live Photos (.HEIC/.JPG + .MOV)
        try:
            from src.imaging.live_photo import detect_motion_photo_offset, find_paired_live_video

            f_row = repo.engine.catalog_conn().execute(
                "SELECT path FROM folders WHERE id = ?;", (int(folder_id),)
            ).fetchone()
            base_dir = Path(str(f_row["path"])) if f_row is not None else None
            if base_dir is not None:
                live_updates: list[tuple[int, int, str, int]] = []
                mov_pairs: list[tuple[int, int]] = []
                for row_dict, mid in zip(enrichment_rows, upserted_ids):
                    if cancel_flag.is_set:
                        break
                    if int(row_dict.get("is_video", 0)):
                        continue
                    ext_l = str(row_dict.get("ext", "")).lower()
                    if ext_l not in ("jpg", "jpeg", "heic", "heif"):
                        continue
                    fpath = base_dir / str(row_dict["filename"])
                    paired_mov = find_paired_live_video(fpath)
                    if paired_mov is not None:
                        live_updates.append((1, 0, str(paired_mov), int(mid)))
                        mov_mid = repo.get_media_id_by_file_path(paired_mov)
                        if mov_mid is not None:
                            mov_pairs.append((int(mov_mid), int(mid)))
                        continue
                    motion_off = detect_motion_photo_offset(fpath)
                    if motion_off is not None:
                        live_updates.append((1, int(motion_off), "", int(mid)))
                if live_updates and not cancel_flag.is_set:
                    repo.update_live_photo_metadata(live_updates)
                if mov_pairs and not cancel_flag.is_set:
                    repo.mark_live_companion_videos(mov_pairs)
        except Exception:
            pass
        if tag_and_people_queue and not cancel_flag.is_set:
            name_to_id = {r["filename"]: mid for r, mid in zip(enrichment_rows, upserted_ids)}
            cleaned_ids: list[int] = []
            # Run outside write_lock so Pillow face-crop decoding never blocks the main UI thread
            for fname, h_tags, people_list in tag_and_people_queue:
                if cancel_flag.is_set:
                    break
                mid = name_to_id.get(fname)
                if mid is None:
                    continue
                _assign_tags_and_people_for_media(
                    repo, mid, h_tags, people_list, cancel_flag=cancel_flag
                )
                if cancel_flag.is_set:
                    break
                if int(mid) not in pre_dirty_ids:
                    cleaned_ids.append(mid)
            if cleaned_ids and not cancel_flag.is_set:
                repo.mark_media_clean(cleaned_ids)
        return len(enrichment_rows)
    return 0


def _sync_new_subfolder_tree(
    engine: DualDatabaseEngine,
    repo: CatalogRepository,
    thumb_repo: ThumbnailRepository,
    root_dir: str,
    parent_fid: int | None,
    cancel_flag: CancellationFlag,
    *,
    fast_only: bool = False,
    excluded_paths: set[str] | None = None,
    discovered_ncs: set[str] | None = None,
) -> tuple[int, int]:
    """
    Recursively scans and ingests a newly discovered directory tree into catalog.db.
    Stamps `folders.mtime` to `disk_mtime` only after scanning the folder's entries
    (and files) without cancellation, so an interrupted import always resumes cleanly.
    When `fast_only=True`, defers deep EXIF/XMP enrichment to StartupReconciliationWorker Step 4.
    Returns (added_media_count, added_folders_count).
    """
    total_added_media = 0
    total_added_folders = 0
    excl = excluded_paths or set()
    queue: list[tuple[Path, int | None]] = [(Path(root_dir), parent_fid)]

    while queue and not cancel_flag.is_set:
        curr_dir, p_fid = queue.pop(0)
        if not curr_dir.exists() or not curr_dir.is_dir():
            continue
        try:
            st = curr_dir.stat()
        except OSError:
            continue

        if cancel_flag.is_set:
            break
        curr_dir_str = os.path.normpath(str(curr_dir))
        if excl:
            c_norm = curr_dir_str.replace("\\", "/").rstrip("/").lower()
            if c_norm in excl:
                continue
        # Insert with mtime=0 sentinel first; stamp real disk mtime only after completion
        fid = repo.upsert_folder(
            path=curr_dir_str,
            name=curr_dir.name or curr_dir_str,
            parent_id=p_fid,
            mtime=0,
        )
        if discovered_ncs is not None:
            discovered_ncs.add(os.path.normcase(curr_dir_str))
        total_added_folders += 1

        to_insert: list[dict[str, Any]] = []
        to_enrich: list[tuple[int, Path, bool, int]] = []
        scan_ok = False

        try:
            with os.scandir(curr_dir_str) as it:
                for entry in it:
                    if cancel_flag.is_set:
                        break
                    entry_name_lower = entry.name.lower()
                    if entry.is_dir(follow_symlinks=False):
                        if entry_name_lower not in IGNORED_DIR_NAMES:
                            if excl:
                                e_norm = str(Path(entry.path)).replace("\\", "/").rstrip("/").lower()
                                if e_norm in excl:
                                    continue
                            queue.append((Path(entry.path), fid))
                    elif entry.is_file(follow_symlinks=False):
                        ext = Path(entry.name).suffix.lower().lstrip(".")
                        if ext not in ALL_MEDIA_EXT_SET:
                            continue
                        try:
                            f_st = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        mtime_int = int(f_st.st_mtime)
                        size_int = int(f_st.st_size)
                        is_vid = 1 if ext in VIDEO_EXT_SET else 0
                        to_insert.append(
                            {
                                "folder_id": fid,
                                "filename": entry.name,
                                "ext": ext,
                                "size": size_int,
                                "mtime": mtime_int,
                                "date_taken": _timestamp_from_filename(Path(entry.name).stem),
                                "is_video": is_vid,
                            }
                        )
                        to_enrich.append((0, Path(entry.path), bool(is_vid), mtime_int))
            scan_ok = not cancel_flag.is_set
        except OSError:
            scan_ok = False

        if to_insert and not cancel_flag.is_set:
            repo.bulk_upsert_media(to_insert)
            if not fast_only and not cancel_flag.is_set:
                _enrich_and_upsert_media(engine, repo, fid, to_enrich, cancel_flag)
            total_added_media += len(to_insert)

        if scan_ok and not cancel_flag.is_set:
            try:
                with engine.write_lock:
                    conn = engine.catalog_conn()
                    conn.execute(
                        "UPDATE folders SET mtime = ? WHERE id = ?;",
                        (int(st.st_mtime), fid),
                    )
                    conn.commit()
            except Exception:
                pass

    return total_added_media, total_added_folders


class DeltaSyncWorker(QRunnable):
    """
    Lightweight background worker that synchronizes a single directory against catalog.db:
    1. Scans directory entries via os.scandir (O(F) single syscall pass).
    2. Compares disk files against catalog.db rows for the folder.
    3. Bulk-inserts new media and extracts EXIF/XMP.
    4. Deletes removed media records and invalidates their thumbnails.
    5. Updates modified media records whose mtime or size changed.
    6. Discovers newly created subdirectories and registers them in folders table.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        folder_path: str,
        cancel_flag: CancellationFlag | None = None,
        close_connections: bool = True,
    ) -> None:
        super().__init__()
        self.engine = engine
        self.folder_path = os.path.normpath(folder_path)
        self.cancel_flag = cancel_flag or CancellationFlag()
        self._close_connections = bool(close_connections)
        self.last_result: tuple[int, int, int, int] = (0, 0, 0, 0)
        self.signals = DeltaSyncSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set:
                return

            p = Path(self.folder_path)
            if not p.exists() or not p.is_dir():
                return

            repo = CatalogRepository(self.engine)
            thumb_repo = ThumbnailRepository(self.engine)

            # 1. Resolve folder_id in catalog.db
            conn = self.engine.catalog_conn()
            frow = conn.execute(
                "SELECT id, parent_id FROM folders WHERE path = ?;", (self.folder_path,)
            ).fetchone()
            if frow is None:
                # If folder not yet registered, upsert it
                try:
                    dir_st = p.stat()
                    folder_id = repo.upsert_folder(
                        path=self.folder_path,
                        name=p.name or self.folder_path,
                        parent_id=None,
                        mtime=int(dir_st.st_mtime),
                    )
                except OSError:
                    return
            else:
                folder_id = int(frow["id"])

            if self.cancel_flag.is_set:
                return

            # 2. Load existing media in this folder: filename_lower -> (id, mtime, size, width)
            existing_rows = conn.execute(
                "SELECT id, filename, mtime, size, width FROM media WHERE folder_id = ?;",
                (folder_id,),
            ).fetchall()
            existing_map: dict[str, tuple[int, int, int, Any]] = {
                str(r["filename"]).lower(): (int(r["id"]), int(r["mtime"] or 0), int(r["size"] or 0), r["width"])
                for r in existing_rows
            }

            # 3. Scan disk entries
            disk_entries: dict[str, os.DirEntry] = {}
            new_subdirs: list[str] = []

            try:
                with os.scandir(self.folder_path) as it:
                    for entry in it:
                        if self.cancel_flag.is_set:
                            return
                        name_lower = entry.name.lower()
                        if entry.is_dir(follow_symlinks=False):
                            if name_lower not in IGNORED_DIR_NAMES:
                                new_subdirs.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            ext = Path(entry.name).suffix.lower().lstrip(".")
                            if ext in ALL_MEDIA_EXT_SET:
                                disk_entries[name_lower] = entry
            except OSError:
                return

            # Load existing child subfolders from catalog.db
            subfolder_rows = conn.execute(
                "SELECT id, path FROM folders WHERE parent_id = ?;", (folder_id,)
            ).fetchall()
            existing_subfolders: dict[str, int] = {
                os.path.normcase(os.path.normpath(r["path"])): int(r["id"])
                for r in subfolder_rows
            }

            added_count = 0
            modified_count = 0
            deleted_count = 0
            folders_changed = 0

            # Detect Deleted Subfolders (in catalog.db but missing from disk)
            disk_subdirs_set = {os.path.normcase(os.path.normpath(d)) for d in new_subdirs}
            for sub_path_nc, sub_fid in existing_subfolders.items():
                if sub_path_nc not in disk_subdirs_set:
                    del_media_ids = repo.remove_folder_tree(sub_fid)
                    thumb_repo.invalidate(del_media_ids)
                    deleted_count += len(del_media_ids)
                    folders_changed += 1

            # 5. Detect Renamed, Added and Modified Files
            missing_files: dict[str, tuple[int, int, int]] = {
                fname_l: (val[0], val[1], val[2])
                for fname_l, val in existing_map.items()
                if fname_l not in disk_entries
            }

            # Map missing entries by signature (size, mtime) for rename detection
            missing_by_sig: dict[tuple[int, int], list[tuple[str, int]]] = {}
            for fname_l, (mid, mtime, size) in list(missing_files.items()):
                if size > 0:
                    missing_by_sig.setdefault((size, mtime), []).append((fname_l, mid))

            to_insert: list[dict[str, Any]] = []
            to_update_enrich: list[tuple[int, Path, bool, int]] = []

            for fname_l, entry in disk_entries.items():
                if self.cancel_flag.is_set:
                    return
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue

                mtime_int = int(st.st_mtime)
                size_int = int(st.st_size)
                ext = Path(entry.name).suffix.lower().lstrip(".")
                is_vid = 1 if ext in VIDEO_EXT_SET else 0

                if fname_l not in existing_map:
                    # Check for intra-folder rename: matches a missing file by (size, mtime)
                    sig = (size_int, mtime_int)
                    if sig in missing_by_sig and missing_by_sig[sig]:
                        old_fname_l, matched_mid = missing_by_sig[sig].pop(0)
                        del missing_files[old_fname_l]
                        with self.engine.write_lock:
                            conn.execute(
                                "UPDATE media SET filename = ?, ext = ?, mtime = ?, size = ?, is_missing = 0 WHERE id = ?;",
                                (entry.name, ext, mtime_int, size_int, matched_mid),
                            )
                            conn.commit()
                        modified_count += 1
                        continue

                    # New file added externally
                    to_insert.append(
                        {
                            "folder_id": folder_id,
                            "filename": entry.name,
                            "ext": ext,
                            "size": size_int,
                            "mtime": mtime_int,
                            "date_taken": _timestamp_from_filename(Path(entry.name).stem),
                            "is_video": is_vid,
                        }
                    )
                    to_update_enrich.append((0, Path(entry.path), bool(is_vid), mtime_int))
                    added_count += 1
                else:
                    mid, prev_mtime, prev_size, prev_width = existing_map[fname_l]
                    mtime_changed = abs(mtime_int - prev_mtime) > 2
                    if mtime_changed or prev_size != size_int or prev_width is None:
                        if is_cloud_only_stat(st):
                            continue
                        # Prevent self-triggered watcher loop
                        if prev_width is not None and is_recently_written(entry.path, size=size_int, mtime=mtime_int, window_secs=20.0):
                            continue
                        to_update_enrich.append((mid, Path(entry.path), bool(is_vid), mtime_int))
                        if mtime_changed or prev_size != size_int:
                            thumb_repo.invalidate([mid])
                        modified_count += 1

            # Delete remaining missing files that were not matched as renames
            deleted_ids = [mid for fname_l, (mid, _, _) in missing_files.items()]
            if deleted_ids:
                deleted_count = repo.delete_media(deleted_ids)

            if self.cancel_flag.is_set:
                return

            # Bulk insert new rows into catalog.db
            if to_insert:
                repo.bulk_upsert_media(to_insert)

            # Deep EXIF/XMP enrichment pass for new/modified files
            if to_update_enrich:
                _enrich_and_upsert_media(self.engine, repo, folder_id, to_update_enrich, self.cancel_flag)

            # 6. Check subdirectories: recursively ingest brand-new ones.
            # Do NOT overwrite existing child folders' mtimes here without scanning them,
            # so StartupReconciliationWorker and overflow checks keep seeing child mtime deltas.
            for sdir in new_subdirs:
                if self.cancel_flag.is_set:
                    break
                s_path = os.path.normpath(sdir)
                s_path_nc = os.path.normcase(s_path)
                if s_path_nc not in existing_subfolders:
                    sub_added, sub_folders = _sync_new_subfolder_tree(
                        self.engine, repo, thumb_repo, s_path, folder_id, self.cancel_flag
                    )
                    added_count += sub_added
                    folders_changed += sub_folders

            # Update this folder's mtime in catalog.db to match disk
            try:
                curr_dir_stat = p.stat()
                with self.engine.write_lock:
                    conn.execute(
                        "UPDATE folders SET mtime = ? WHERE id = ?;",
                        (int(curr_dir_stat.st_mtime), folder_id),
                    )
                    conn.commit()
            except Exception:
                pass

            self.last_result = (added_count, modified_count, deleted_count, folders_changed)
            if not self.cancel_flag.is_set:
                self.signals.delta_completed.emit(
                    self.folder_path, added_count, modified_count, deleted_count, folders_changed
                )

        except Exception as exc:
            if not self.cancel_flag.is_set:
                self.signals.error.emit(self.folder_path, str(exc))
        finally:
            if self._close_connections and threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(self.folder_path)
            except RuntimeError:
                pass


class StartupReconciliationWorker(QRunnable):
    """
    Lightweight, non-blocking background worker that executes on application launch.
    Compares disk timestamps against catalog.db to detect any offline changes (additions,
    modifications, renames, deletions) made in Windows Explorer while the app was closed.
    At 400,000+ images, finishes in <50ms if nothing changed, or runs surgical delta syncs
    only on the specific directories that were modified.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        cancel_flag: CancellationFlag | None = None,
    ) -> None:
        super().__init__()
        self.engine = engine
        self.cancel_flag = cancel_flag or CancellationFlag()
        self.signals = StartupReconciliationSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set:
                return

            repo = CatalogRepository(self.engine)
            thumb_repo = ThumbnailRepository(self.engine)

            total_added = 0
            total_modified = 0
            total_deleted = 0
            folders_changed = 0

            conn = self.engine.catalog_conn()
            folder_rows = conn.execute(
                """
                SELECT id, path, name, parent_id, mtime, COALESCE(volume_offline, 0) AS volume_offline
                FROM folders
                WHERE COALESCE(monitor_mode, 'always') = 'always'
                ORDER BY path ASC;
                """
            ).fetchall()
            db_folders = {
                os.path.normcase(os.path.normpath(r["path"])): dict(r) for r in folder_rows
            }

            # 1. Identify missing root folders (do NOT auto-delete them — prompt user to locate or remove)
            missing_roots: list[dict[str, object]] = []
            missing_root_prefixes: tuple[str, ...] = ()
            for path_nc, f_data in list(db_folders.items()):
                if f_data["parent_id"] is None:
                    f_path = f_data["path"]
                    if not os.path.exists(f_path) or not os.path.isdir(f_path):
                        missing_roots.append(
                            {
                                "id": int(f_data["id"]),
                                "path": f_path,
                                "name": str(f_data["name"]),
                            }
                        )
            if missing_roots:
                missing_root_prefixes = tuple(
                    os.path.normcase(os.path.normpath(str(m["path"])).rstrip("/\\") + os.sep)
                    for m in missing_roots
                )
                missing_root_ncs = {
                    os.path.normcase(os.path.normpath(str(m["path"])))
                    for m in missing_roots
                }
                offline_folder_ids: list[int] = []
                for path_nc in list(db_folders.keys()):
                    if path_nc in missing_root_ncs or path_nc.startswith(missing_root_prefixes):
                        offline_folder_ids.append(int(db_folders[path_nc]["id"]))
                        del db_folders[path_nc]
                if offline_folder_ids:
                    with self.engine.write_lock:
                        for i in range(0, len(offline_folder_ids), 500):
                            chunk = offline_folder_ids[i : i + 500]
                            placeholders = ",".join("?" for _ in chunk)
                            conn.execute(
                                f"UPDATE folders SET volume_offline = 1 WHERE id IN ({placeholders}) AND COALESCE(volume_offline, 0) = 0;",
                                chunk,
                            )
                        conn.commit()

            # 1b. Prune missing child subfolders whose root folder is still online
            for path_nc, f_data in list(db_folders.items()):
                if self.cancel_flag.is_set:
                    return
                f_path = f_data["path"]
                if not os.path.exists(f_path) or not os.path.isdir(f_path):
                    removed_mids = repo.remove_folder_tree(int(f_data["id"]))
                    thumb_repo.invalidate(removed_mids)
                    total_deleted += len(removed_mids)
                    folders_changed += 1
                    del db_folders[path_nc]

            # 1c. Clear volume_offline = 0 for previously offline roots & descendants that reconnected
            reconnected_folder_ids = [
                int(f_data["id"])
                for f_data in db_folders.values()
                if int(f_data.get("volume_offline") or 0) == 1
            ]
            if reconnected_folder_ids:
                with self.engine.write_lock:
                    for i in range(0, len(reconnected_folder_ids), 500):
                        chunk = reconnected_folder_ids[i : i + 500]
                        placeholders = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"UPDATE folders SET volume_offline = 0 WHERE id IN ({placeholders}) AND COALESCE(volume_offline, 0) = 1;",
                            chunk,
                        )
                    conn.commit()
                folders_changed += len(reconnected_folder_ids)

            excluded_paths = repo.get_excluded_folder_paths()
            # 2. Check ALL monitored folders (not just roots) for untracked child subdirectories on disk.
            # Uses fast_only=True so all recovered subfolders & photos appear in seconds,
            # while Step 4 enriches EXIF/XMP metadata in the background.
            known_folder_ncs = set(db_folders.keys())
            step2_added = 0
            step2_folders = 0
            for f_data in list(db_folders.values()):
                if self.cancel_flag.is_set:
                    return
                parent_id_val = f_data.get("id")
                parent_path = f_data["path"]
                if parent_id_val is None or not os.path.isdir(parent_path):
                    continue
                try:
                    with os.scandir(parent_path) as it:
                        for entry in it:
                            if self.cancel_flag.is_set:
                                break
                            if entry.is_dir(follow_symlinks=False):
                                if entry.name.lower() in IGNORED_DIR_NAMES:
                                    continue
                                e_norm = str(Path(entry.path)).replace("\\", "/").rstrip("/").lower()
                                if e_norm in excluded_paths:
                                    continue
                                e_path = os.path.normpath(entry.path)
                                e_path_nc = os.path.normcase(e_path)
                                if e_path_nc not in known_folder_ncs:
                                    sub_a, sub_f = _sync_new_subfolder_tree(
                                        self.engine,
                                        repo,
                                        thumb_repo,
                                        e_path,
                                        int(parent_id_val),
                                        self.cancel_flag,
                                        fast_only=True,
                                        excluded_paths=excluded_paths,
                                        discovered_ncs=known_folder_ncs,
                                    )
                                    step2_added += sub_a
                                    step2_folders += sub_f
                                    total_added += sub_a
                                    folders_changed += sub_f
                except OSError:
                    pass
            if (step2_added > 0 or step2_folders > 0) and not self.cancel_flag.is_set:
                self.signals.progress_delta.emit("", step2_added, 0, 0, step2_folders)

            # 3. Check all folders whose disk mtime != DB mtime
            for path_nc, f_data in list(db_folders.items()):
                if self.cancel_flag.is_set:
                    return
                f_path = f_data["path"]
                if not os.path.exists(f_path) or not os.path.isdir(f_path):
                    continue
                try:
                    disk_st = os.stat(f_path)
                    disk_mtime = int(disk_st.st_mtime)
                    db_mtime = int(f_data.get("mtime") or 0)
                    if abs(disk_mtime - db_mtime) > 2:
                        # Folder mtime changed: run DeltaSyncWorker inline without closing shared thread conn
                        worker = DeltaSyncWorker(
                            self.engine,
                            f_path,
                            cancel_flag=self.cancel_flag,
                            close_connections=False,
                        )
                        worker.run()
                        a, m, d, fc = worker.last_result
                        total_added += a
                        total_modified += m
                        total_deleted += d
                        folders_changed += fc
                except OSError:
                    pass

            # 4a. Instant zero-I/O filename-date backfill for un-enriched rows so photos
            # like '2026-01-01 11.40.54.jpg' group under their true capture month immediately
            # instead of falling back to disk mtime while deep EXIF enrichment runs.
            if not self.cancel_flag.is_set:
                null_dt_rows = conn.execute(
                    "SELECT id, filename FROM media WHERE width IS NULL AND date_taken IS NULL;"
                ).fetchall()
                fn_updates: list[tuple[int, int]] = []
                for nr in null_dt_rows:
                    if self.cancel_flag.is_set:
                        break
                    ts = _timestamp_from_filename(Path(str(nr["filename"])).stem)
                    if ts is not None:
                        fn_updates.append((ts, int(nr["id"])))
                if fn_updates and not self.cancel_flag.is_set:
                    with self.engine.write_lock:
                        conn.executemany(
                            "UPDATE media SET date_taken = ? WHERE id = ? AND date_taken IS NULL;",
                            fn_updates,
                        )
                        conn.commit()
                    total_modified += len(fn_updates)
                    self.signals.progress_delta.emit("", 0, len(fn_updates), 0, 0)

            # 4b. Deep EXIF/XMP enrichment for un-enriched folders, newest capture dates first,
            # with throttled progress_delta updates so dates & metadata appear live.
            unenriched_folders = conn.execute(
                """
                SELECT f.path
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.width IS NULL
                GROUP BY f.id, f.path
                ORDER BY MAX(COALESCE(m.date_taken, 0)) DESC, f.path DESC;
                """
            ).fetchall()
            step4_mod_batch = 0
            step4_last_emit = time.monotonic()
            for f_row in unenriched_folders:
                if self.cancel_flag.is_set:
                    return
                u_path = f_row["path"]
                if os.path.exists(u_path) and os.path.isdir(u_path):
                    worker = DeltaSyncWorker(
                        self.engine,
                        u_path,
                        cancel_flag=self.cancel_flag,
                        close_connections=False,
                    )
                    worker.run()
                    a, m, d, fc = worker.last_result
                    total_added += a
                    total_modified += m
                    total_deleted += d
                    folders_changed += fc
                    step4_mod_batch += m
                    now_mono = time.monotonic()
                    if step4_mod_batch > 0 and (now_mono - step4_last_emit) >= 3.0 and not self.cancel_flag.is_set:
                        self.signals.progress_delta.emit(u_path, 0, step4_mod_batch, 0, 0)
                        step4_mod_batch = 0
                        step4_last_emit = now_mono
            if step4_mod_batch > 0 and not self.cancel_flag.is_set:
                self.signals.progress_delta.emit("", 0, step4_mod_batch, 0, 0)

            if not self.cancel_flag.is_set:
                if total_added > 0 or total_modified > 0 or total_deleted > 0 or folders_changed > 0:
                    logger.info(
                        "Startup reconciliation summary: +%d added, ~%d modified, -%d deleted, %d folder(s) changed",
                        total_added,
                        total_modified,
                        total_deleted,
                        folders_changed,
                    )
                if missing_roots:
                    self.signals.missing_roots_detected.emit(missing_roots)
                self.signals.reconciliation_completed.emit(
                    total_added, total_modified, total_deleted, folders_changed
                )
        except Exception as exc:
            if not self.cancel_flag.is_set:
                self.signals.error.emit(str(exc))
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


class _SubtreeOverflowReconcileWorker(QRunnable):
    """
    Targeted subtree delta reconciliation dispatched when ReadDirectoryChangesW
    reports a buffer overflow (ERROR_NOTIFY_ENUM_DIR or 0-byte transfer) during
    large external Explorer moves/deletions.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        root_path: str,
        cancel_flag: CancellationFlag | None = None,
    ) -> None:
        super().__init__()
        self.engine = engine
        self.root_path = os.path.normpath(root_path)
        self.cancel_flag = cancel_flag or CancellationFlag()
        self.signals = DeltaSyncSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set:
                return
            if not os.path.isdir(self.root_path):
                # Root itself is offline/unavailable: never delete catalog rows.
                return

            repo = CatalogRepository(self.engine)
            thumb_repo = ThumbnailRepository(self.engine)
            conn = self.engine.catalog_conn()

            root_nc = os.path.normcase(self.root_path)
            root_prefix = root_nc if root_nc.endswith(os.sep) else (root_nc + os.sep)
            rows = conn.execute(
                """
                SELECT id, path, parent_id, mtime
                FROM folders
                WHERE COALESCE(monitor_mode, 'always') = 'always'
                ORDER BY path ASC;
                """
            ).fetchall()

            matching: list[tuple[int, str, int | None, int]] = []
            for r in rows:
                p_norm = os.path.normpath(str(r["path"]))
                p_nc = os.path.normcase(p_norm)
                if p_nc == root_nc or p_nc.startswith(root_prefix):
                    matching.append((int(r["id"]), p_norm, r["parent_id"], int(r["mtime"] or 0)))

            excluded_paths = repo.get_excluded_folder_paths()
            known_ncs = {os.path.normcase(p) for _, p, _, _ in matching}
            total_added = 0
            total_modified = 0
            total_deleted = 0
            total_folders_changed = 0
            removed_prefixes: list[str] = []

            for fid, f_path, parent_id, f_mtime in matching:
                if self.cancel_flag.is_set:
                    return
                f_nc = os.path.normcase(f_path)
                if any(f_nc.startswith(rp) for rp in removed_prefixes):
                    continue
                if not os.path.isdir(f_path):
                    if parent_id is not None:
                        removed_mids = repo.remove_folder_tree(fid)
                        thumb_repo.invalidate(removed_mids)
                        total_deleted += len(removed_mids)
                        total_folders_changed += 1
                        removed_prefixes.append(f_nc if f_nc.endswith(os.sep) else (f_nc + os.sep))
                    continue
                try:
                    with os.scandir(f_path) as it:
                        for entry in it:
                            if self.cancel_flag.is_set:
                                break
                            if entry.is_dir(follow_symlinks=False) and entry.name.lower() not in IGNORED_DIR_NAMES:
                                e_norm = str(Path(entry.path)).replace("\\", "/").rstrip("/").lower()
                                if e_norm in excluded_paths:
                                    continue
                                e_path = os.path.normpath(entry.path)
                                e_nc = os.path.normcase(e_path)
                                if e_nc not in known_ncs:
                                    sub_a, sub_f = _sync_new_subfolder_tree(
                                        self.engine,
                                        repo,
                                        thumb_repo,
                                        e_path,
                                        fid,
                                        self.cancel_flag,
                                        excluded_paths=excluded_paths,
                                        discovered_ncs=known_ncs,
                                    )
                                    total_added += sub_a
                                    total_folders_changed += sub_f
                except OSError:
                    pass
                try:
                    disk_mtime = int(os.stat(f_path).st_mtime)
                except OSError:
                    continue
                if abs(disk_mtime - f_mtime) > 2:
                    worker = DeltaSyncWorker(
                        self.engine,
                        f_path,
                        cancel_flag=self.cancel_flag,
                        close_connections=False,
                    )
                    worker.run()
                    a, m, d, fc = worker.last_result
                    total_added += a
                    total_modified += m
                    total_deleted += d
                    total_folders_changed += fc

            if not self.cancel_flag.is_set:
                self.signals.delta_completed.emit(
                    self.root_path, total_added, total_modified, total_deleted, total_folders_changed
                )
        except Exception as exc:
            if not self.cancel_flag.is_set:
                self.signals.error.emit(self.root_path, str(exc))
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(self.root_path)
            except RuntimeError:
                pass


class FolderWatcherDaemon(QObject):
    """
    High-performance real-time directory watcher daemon using QFileSystemWatcher.
    Debounces file system notifications to avoid thrashing during multi-file operations.
    Executes fast delta syncs on changed directories without blocking the UI thread.
    """

    delta_completed = Signal(str, int, int, int, int)  # folder_path, added, modified, deleted, folders_changed
    reconciliation_completed = Signal(int, int, int, int)  # added, modified, deleted, folders_changed
    missing_roots_detected = Signal(list)                  # list[{"id": int, "path": str, "name": str}]
    _win32_dir_changed_sig = Signal(str)
    _win32_overflow_sig = Signal(str)

    def __init__(
        self,
        engine: DualDatabaseEngine,
        debounce_interval_ms: int = 750,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.debounce_interval_ms = debounce_interval_ms
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self._on_directory_changed)
        self._monitored_paths: set[str] = set()
        self._win32_dir_changed_sig.connect(self._on_directory_changed)
        self._win32_overflow_sig.connect(self._on_win32_overflow)
        self._win32_watcher: Win32SubtreeWatcher | None = (
            Win32SubtreeWatcher(self._emit_win32_dir_changed, on_overflow=self._emit_win32_overflow)
            if Win32SubtreeWatcher.is_supported()
            else None
        )

        self._pending_changed_paths: set[str] = set()
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._flush_pending_changes)

        self._pending_overflow_roots: set[str] = set()
        self._overflow_timer = QTimer(self)
        self._overflow_timer.setSingleShot(True)
        self._overflow_timer.timeout.connect(self._flush_overflow_roots)

        self._cancel_flag = CancellationFlag()
        self._active_workers: list[DeltaSyncWorker] = []
        self._active_worker_map: dict[str, DeltaSyncWorker] = {}
        self._active_overflow_workers: dict[str, _SubtreeOverflowReconcileWorker] = {}
        self._inflight_overflow_roots: set[str] = set()
        self._reconcile_worker: StartupReconciliationWorker | None = None
        self._sync_pool = QThreadPool(self)
        self._sync_pool.setMaxThreadCount(1)
        self._reconcile_pool = QThreadPool(self)
        self._reconcile_pool.setMaxThreadCount(1)
        self._inflight_paths: set[str] = set()
        self._requeue_paths: dict[str, str] = {}  # normcase_path -> original normpath

    def start_startup_reconciliation(self) -> None:
        """Launches non-blocking background startup reconciliation for offline filesystem changes."""
        worker = StartupReconciliationWorker(self.engine, cancel_flag=self._cancel_flag)
        worker.setAutoDelete(False)
        worker.signals.setParent(self)
        self._reconcile_worker = worker
        worker.signals.missing_roots_detected.connect(self.missing_roots_detected.emit)
        worker.signals.progress_delta.connect(self._on_worker_delta_completed)
        worker.signals.reconciliation_completed.connect(self._on_reconciliation_completed)
        worker.signals.finished.connect(self._on_reconciliation_finished)
        self._reconcile_pool.start(worker)

    @Slot()
    def _on_reconciliation_finished(self) -> None:
        w = getattr(self, "_reconcile_worker", None)
        self._reconcile_worker = None
        if w is not None:
            try:
                w.signals.deleteLater()
            except RuntimeError:
                pass

    @Slot(int, int, int, int)
    def _on_reconciliation_completed(
        self, added: int, modified: int, deleted: int, folders_changed: int
    ) -> None:
        self.update_watched_paths()
        self.reconciliation_completed.emit(added, modified, deleted, folders_changed)

    def _emit_win32_dir_changed(self, path: str) -> None:
        try:
            self._win32_dir_changed_sig.emit(path)
        except RuntimeError:
            pass

    def _emit_win32_overflow(self, root_path: str) -> None:
        try:
            self._win32_overflow_sig.emit(root_path)
        except RuntimeError:
            pass

    def request_folder_sync(self, folder_path: str) -> None:
        """Schedules a debounced DeltaSyncWorker pass for an existing folder on disk."""
        if not folder_path or self._cancel_flag.is_set:
            return
        norm_p = os.path.normpath(folder_path)
        if os.path.isdir(norm_p):
            self._on_directory_changed(norm_p)

    def prioritize_unenriched_folder(
        self, folder_id: int, include_subfolders: bool = True, max_folders: int = 8
    ) -> int:
        """Immediately queues EXIF enrichment on _sync_pool for a viewed folder with width IS NULL rows."""
        if self._cancel_flag.is_set:
            return 0
        try:
            conn = self.engine.catalog_conn()
            if include_subfolders:
                rows = conn.execute(
                    """
                    WITH RECURSIVE sub(id, path) AS (
                        SELECT id, path FROM folders WHERE id = ?
                        UNION ALL
                        SELECT f.id, f.path FROM folders f JOIN sub s ON f.parent_id = s.id
                    )
                    SELECT s.path
                    FROM sub s
                    WHERE EXISTS (SELECT 1 FROM media m WHERE m.folder_id = s.id AND m.width IS NULL)
                    ORDER BY s.path DESC
                    LIMIT ?;
                    """,
                    (int(folder_id), int(max_folders)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT f.path
                    FROM folders f
                    WHERE f.id = ?
                      AND EXISTS (SELECT 1 FROM media m WHERE m.folder_id = f.id AND m.width IS NULL)
                    LIMIT 1;
                    """,
                    (int(folder_id),),
                ).fetchall()
        except Exception:
            return 0
        queued = 0
        for r in rows:
            p = str(r["path"] or "")
            if p and os.path.isdir(p):
                self.request_folder_sync(p)
                queued += 1
        return queued

    @Slot(str)
    def _on_win32_overflow(self, root_path: str) -> None:
        if not root_path or self._cancel_flag.is_set:
            return
        self._pending_overflow_roots.add(os.path.normpath(root_path))
        self._overflow_timer.start(1000)

    @Slot()
    def _flush_overflow_roots(self) -> None:
        if not self._pending_overflow_roots or self._cancel_flag.is_set:
            return
        roots = list(self._pending_overflow_roots)
        self._pending_overflow_roots.clear()
        for root_p in roots:
            if not os.path.isdir(root_p):
                continue
            key = os.path.normcase(os.path.normpath(root_p))
            if key in self._inflight_overflow_roots:
                continue
            self._inflight_overflow_roots.add(key)
            worker = _SubtreeOverflowReconcileWorker(
                self.engine,
                root_p,
                cancel_flag=self._cancel_flag,
            )
            worker.setAutoDelete(False)
            worker.signals.setParent(self)
            self._active_overflow_workers[key] = worker
            worker.signals.delta_completed.connect(self._on_worker_delta_completed)
            worker.signals.finished.connect(self._on_overflow_worker_finished)
            self._sync_pool.start(worker)

    @Slot(str)
    def _on_overflow_worker_finished(self, root_path: str) -> None:
        key = os.path.normcase(os.path.normpath(root_path))
        self._inflight_overflow_roots.discard(key)
        w = self._active_overflow_workers.pop(key, None)
        if w is not None:
            try:
                w.signals.deleteLater()
            except RuntimeError:
                pass

    def watched_os_roots(self) -> list[str]:
        """Return directories that actually hold OS kernel watch handles."""
        if self._win32_watcher is not None:
            roots = set(self._win32_watcher.watched_roots())
            roots.update(os.path.normpath(p) for p in self.watcher.directories())
            return sorted(roots)
        return sorted(os.path.normpath(p) for p in self.watcher.directories())

    def update_watched_paths(self) -> list[str]:
        """Synchronizes watcher directories with currently registered library folders in catalog.db."""
        repo = CatalogRepository(self.engine)
        monitored_paths = repo.get_monitored_folder_paths()
        monitored_norm: set[str] = {os.path.normpath(p) for p in monitored_paths if p}

        if self._win32_watcher is not None:
            existing_roots = compute_minimal_watch_roots(sorted(monitored_norm))
            fallback_roots = set(self._win32_watcher.sync_roots(existing_roots))
            self._monitored_paths = set(monitored_norm)
            cur_qt = set(self.watcher.directories())
            to_rem = [p for p in cur_qt if p not in fallback_roots]
            if to_rem:
                self.watcher.removePaths(to_rem)
            to_add_fb = [p for p in fallback_roots if p not in cur_qt and os.path.isdir(p)]
            if to_add_fb:
                self.watcher.addPaths(to_add_fb)
            return sorted(self._monitored_paths)

        current_watched = set(self.watcher.directories())

        to_remove = [p for p in current_watched if p not in monitored_norm]
        if to_remove:
            self.watcher.removePaths(to_remove)

        # Only hit disk os.path.isdir() for newly added folders (avoids main-thread stat storm)
        to_add = [
            p
            for p in monitored_norm
            if p not in current_watched and os.path.isdir(p)
        ]
        if to_add:
            self.watcher.addPaths(to_add)

        self._monitored_paths = set(self.watcher.directories())
        return self.watcher.directories()

    def add_watched_path(self, folder_path: str) -> bool:
        """Adds a single folder path to the active directory watcher."""
        norm_p = os.path.normpath(folder_path)
        if os.path.exists(norm_p) and os.path.isdir(norm_p):
            if self._win32_watcher is not None:
                if norm_p in self._monitored_paths:
                    return False
                self._monitored_paths.add(norm_p)
                self._win32_watcher.sync_roots(sorted(self._monitored_paths))
                return True
            if norm_p not in self.watcher.directories():
                self.watcher.addPath(norm_p)
                self._monitored_paths.add(norm_p)
                return True
        return False

    def remove_watched_path(self, folder_path: str) -> bool:
        """Removes a single folder path from the active directory watcher."""
        norm_p = os.path.normpath(folder_path)
        if self._win32_watcher is not None:
            had = norm_p in self._monitored_paths
            self._monitored_paths.discard(norm_p)
            self._win32_watcher.sync_roots(sorted(self._monitored_paths))
            if norm_p in self.watcher.directories():
                self.watcher.removePath(norm_p)
                had = True
            return had
        if norm_p in self.watcher.directories():
            self.watcher.removePath(norm_p)
            self._monitored_paths.discard(norm_p)
            return True
        return False

    def release_watched_subtree(self, folder_path: str) -> list[str]:
        """Removes folder_path and all watched descendant directories so Windows releases directory handles."""
        norm_root = os.path.normpath(folder_path)
        norm_root_ci = os.path.normcase(norm_root)
        prefix_ci = norm_root_ci.rstrip("\\/") + os.sep
        removed: list[str] = []
        if self._win32_watcher is not None:
            removed.extend(self._win32_watcher.remove_subtree(norm_root))
            self._monitored_paths = {
                p
                for p in self._monitored_paths
                if not (
                    os.path.normcase(os.path.normpath(p)) == norm_root_ci
                    or os.path.normcase(os.path.normpath(p)).startswith(prefix_ci)
                )
            }
        to_remove = [
            d
            for d in self.watcher.directories()
            if os.path.normcase(os.path.normpath(d)) == norm_root_ci
            or os.path.normcase(os.path.normpath(d)).startswith(prefix_ci)
        ]
        if to_remove:
            self.watcher.removePaths(to_remove)
            removed.extend(to_remove)
        return removed

    def _on_directory_changed(self, path: str) -> None:
        """Invoked by QFileSystemWatcher whenever kernel detects a file change."""
        norm_p = os.path.normpath(path)
        self._pending_changed_paths.add(norm_p)
        self._debounce_timer.start(self.debounce_interval_ms)

    @Slot()
    def _flush_pending_changes(self) -> None:
        """Dispatches serialized, deduplicated delta sync workers for changed paths."""
        if not self._pending_changed_paths:
            return

        paths_to_sync = list(self._pending_changed_paths)
        self._pending_changed_paths.clear()

        for folder_path in paths_to_sync:
            if not os.path.exists(folder_path):
                continue
            key = os.path.normcase(os.path.normpath(folder_path))
            if key in self._inflight_paths:
                self._requeue_paths[key] = folder_path
                continue
            self._inflight_paths.add(key)
            worker = DeltaSyncWorker(
                self.engine,
                folder_path,
                cancel_flag=self._cancel_flag,
            )
            worker.setAutoDelete(False)
            worker.signals.setParent(self)
            self._active_workers.append(worker)
            self._active_worker_map[key] = worker
            worker.signals.delta_completed.connect(self._on_worker_delta_completed)
            worker.signals.finished.connect(self._on_worker_finished)
            self._sync_pool.start(worker)

    @Slot(str)
    def _on_worker_finished(self, folder_path: str) -> None:
        key = os.path.normcase(os.path.normpath(folder_path))
        self._inflight_paths.discard(key)
        w = self._active_worker_map.pop(key, None)
        if w is not None:
            try:
                self._active_workers.remove(w)
            except ValueError:
                pass
            try:
                w.signals.deleteLater()
            except RuntimeError:
                pass
        requeued = self._requeue_paths.pop(key, None)
        if requeued and not self._cancel_flag.is_set:
            self._pending_changed_paths.add(requeued)
            self._debounce_timer.start(self.debounce_interval_ms)

    @Slot(str, int, int, int, int)
    def _on_worker_delta_completed(
        self, folder_path: str, added: int, modified: int, deleted: int, folders_changed: int = 0
    ) -> None:
        # Only re-sync QFileSystemWatcher paths when folders were actually added/removed
        if folders_changed > 0:
            self.update_watched_paths()
        self.delta_completed.emit(folder_path, added, modified, deleted, folders_changed)

    def stop(self) -> None:
        """Halts pending timers and cancels active background sync tasks."""
        self._cancel_flag.set()
        self._debounce_timer.stop()
        self._overflow_timer.stop()
        self._pending_overflow_roots.clear()
        self._sync_pool.clear()
        self._reconcile_pool.clear()
        self._requeue_paths.clear()
        self._monitored_paths.clear()
        if self._win32_watcher is not None:
            self._win32_watcher.stop()
        dirs = self.watcher.directories()
        if dirs:
            self.watcher.removePaths(dirs)
        self._sync_pool.waitForDone(2500)
        self._reconcile_pool.waitForDone(2500)
