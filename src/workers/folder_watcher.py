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


MASS_MISSING_MIN_COUNT = 50
MASS_MISSING_MIN_RATIO = 0.80
_MOVE_MTIME_TOLERANCE_SECS = 2


def _is_temp_filename(name: str) -> bool:
    """Returns True for transient/temp files that must never participate in move pairing."""
    nl = name.lower()
    return nl.startswith(".__epg_") or nl.endswith(".tmp")


def _apply_paired_move_updates(
    engine: DualDatabaseEngine,
    matches: list[tuple[dict[str, Any], int, str, str, int, str, str]],
) -> int:
    """
    Applies deterministic 1-to-1 move/rename updates in place under engine.write_lock.
    Each tuple: (src_row, dst_folder_id, dst_folder_path, dst_filename, dst_mtime, dst_ext, src_folder_path).
    Preserves media.id, added_at, metadata_dirty, tags, faces, albums, recipe_json, and thumbnails.
    """
    if not matches:
        return 0
    conn = engine.catalog_conn()
    db_dir = Path(engine.catalog_path).parent if getattr(engine, "catalog_path", None) else None
    applied = 0
    backup_updates: list[tuple[str, int]] = []
    from src.core.originals_vault import sync_backup_after_move_or_rename

    with engine.write_lock:
        for src_row, dst_fid, dst_fpath, dst_fname, dst_mtime, dst_ext, src_fpath in matches:
            mid = int(src_row["id"])
            # Guard against UNIQUE(folder_id, filename) collision
            conflict = conn.execute(
                "SELECT id FROM media WHERE folder_id = ? AND filename = ? AND id != ? LIMIT 1;",
                (dst_fid, dst_fname, mid),
            ).fetchone()
            if conflict is not None:
                continue
            conn.execute(
                "UPDATE media SET folder_id = ?, filename = ?, ext = ?, mtime = ?, is_missing = 0 WHERE id = ?;",
                (dst_fid, dst_fname, dst_ext, dst_mtime, mid),
            )
            applied += 1
            old_backup = src_row.get("original_backup_path")
            if old_backup:
                try:
                    new_backup = sync_backup_after_move_or_rename(
                        str(old_backup),
                        Path(src_fpath) / str(src_row["filename"]),
                        Path(dst_fpath) / dst_fname,
                        db_dir=db_dir,
                    )
                    if new_backup and str(new_backup) != str(old_backup):
                        backup_updates.append((str(new_backup), mid))
                except Exception as exc:
                    logger.debug("Backup sync after external move failed for media_id=%d: %s", mid, exc)
        for new_b, mid in backup_updates:
            conn.execute(
                "UPDATE media SET original_backup_path = ? WHERE id = ?;",
                (new_b, mid),
            )
        if applied > 0:
            conn.commit()
    return applied


def _reconcile_cross_folder_moves(
    engine: DualDatabaseEngine,
    repo: CatalogRepository,
    folders: Sequence[tuple[int, str]],
    cancel_flag: CancellationFlag,
) -> int:
    """
    Deterministic 1-to-1 batch move & rename pairing across changed folders before
    per-folder DeltaSyncWorker deletes/inserts.
    - Pass A (Exact Cross-Folder Move): unique (filename.lower(), size) with |Δmtime| <= 2.
    - Pass B (Same-Folder Rename): unique (size, ext) with size > 0 and |Δmtime| <= 2.
    Never reads cloud-only file contents; skips temp files (.__epg_* / *.tmp).
    """
    if not folders or cancel_flag.is_set:
        return 0
    conn = engine.catalog_conn()
    folder_path_by_id: dict[int, str] = {}
    disappeared: list[dict[str, Any]] = []
    appeared: list[dict[str, Any]] = []

    for fid, f_path in folders:
        if cancel_flag.is_set:
            return 0
        if not os.path.isdir(f_path):
            continue
        folder_path_by_id[fid] = f_path
        rows = conn.execute(
            """
            SELECT id, folder_id, filename, ext, mtime, size, original_backup_path
            FROM media
            WHERE folder_id = ?;
            """,
            (fid,),
        ).fetchall()
        db_by_lower: dict[str, dict[str, Any]] = {
            str(r["filename"]).lower(): dict(r) for r in rows
        }
        disk_lower: set[str] = set()
        try:
            with os.scandir(f_path) as it:
                for entry in it:
                    if cancel_flag.is_set:
                        return 0
                    if _is_temp_filename(entry.name):
                        continue
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    ext = Path(entry.name).suffix.lower().lstrip(".")
                    if ext not in ALL_MEDIA_EXT_SET:
                        continue
                    name_l = entry.name.lower()
                    disk_lower.add(name_l)
                    if name_l not in db_by_lower:
                        try:
                            st = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_cloud_only_stat(st):
                            continue
                        appeared.append(
                            {
                                "folder_id": fid,
                                "folder_path": f_path,
                                "filename": entry.name,
                                "filename_lower": name_l,
                                "ext": ext,
                                "size": int(st.st_size),
                                "mtime": int(st.st_mtime),
                            }
                        )
        except OSError:
            continue

        for name_l, rdict in db_by_lower.items():
            if name_l not in disk_lower and not _is_temp_filename(str(rdict["filename"])):
                disappeared.append(rdict)

    if not disappeared or not appeared:
        return 0

    matched_src_ids: set[int] = set()
    matched_dst_idxs: set[int] = set()
    updates: list[tuple[dict[str, Any], int, str, str, int, str, str]] = []

    # Pass A: Exact Cross-Folder Move — unique (filename.lower(), size) + |Δmtime| <= 2
    src_by_a: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for r in disappeared:
        key = (str(r["filename"]).lower(), int(r.get("size") or 0))
        src_by_a.setdefault(key, []).append(r)
    dst_by_a: dict[tuple[str, int], list[tuple[int, dict[str, Any]]]] = {}
    for idx, d in enumerate(appeared):
        key = (str(d["filename_lower"]), int(d["size"]))
        dst_by_a.setdefault(key, []).append((idx, d))

    for key, src_list in src_by_a.items():
        if len(src_list) != 1:
            continue
        dst_list = dst_by_a.get(key)
        if not dst_list or len(dst_list) != 1:
            continue
        src_row = src_list[0]
        dst_idx, dst = dst_list[0]
        if int(src_row["folder_id"]) == int(dst["folder_id"]):
            continue
        if abs(int(dst["mtime"]) - int(src_row.get("mtime") or 0)) > _MOVE_MTIME_TOLERANCE_SECS:
            continue
        mid = int(src_row["id"])
        matched_src_ids.add(mid)
        matched_dst_idxs.add(dst_idx)
        src_fpath = folder_path_by_id.get(int(src_row["folder_id"]), "")
        updates.append(
            (src_row, int(dst["folder_id"]), str(dst["folder_path"]), str(dst["filename"]), int(dst["mtime"]), str(dst["ext"]), src_fpath)
        )

    # Pass B: Same-Folder External Rename — unique (folder_id, size, ext) with size > 0 + |Δmtime| <= 2
    src_by_b: dict[tuple[int, int, str], list[dict[str, Any]]] = {}
    for r in disappeared:
        mid = int(r["id"])
        if mid in matched_src_ids:
            continue
        sz = int(r.get("size") or 0)
        if sz <= 0:
            continue
        ext = str(r.get("ext") or Path(str(r["filename"])).suffix).lower().lstrip(".")
        src_by_b.setdefault((int(r["folder_id"]), sz, ext), []).append(r)

    dst_by_b: dict[tuple[int, int, str], list[tuple[int, dict[str, Any]]]] = {}
    for idx, d in enumerate(appeared):
        if idx in matched_dst_idxs:
            continue
        sz = int(d["size"])
        if sz <= 0:
            continue
        dst_by_b.setdefault((int(d["folder_id"]), sz, str(d["ext"])), []).append((idx, d))

    for key, src_list in src_by_b.items():
        if len(src_list) != 1:
            continue
        dst_list = dst_by_b.get(key)
        if not dst_list or len(dst_list) != 1:
            continue
        src_row = src_list[0]
        dst_idx, dst = dst_list[0]
        if abs(int(dst["mtime"]) - int(src_row.get("mtime") or 0)) > _MOVE_MTIME_TOLERANCE_SECS:
            continue
        mid = int(src_row["id"])
        matched_src_ids.add(mid)
        matched_dst_idxs.add(dst_idx)
        src_fpath = folder_path_by_id.get(int(src_row["folder_id"]), "")
        updates.append(
            (src_row, int(dst["folder_id"]), str(dst["folder_path"]), str(dst["filename"]), int(dst["mtime"]), str(dst["ext"]), src_fpath)
        )

    return _apply_paired_move_updates(engine, updates)


class DeltaSyncSignals(QObject):
    """Signals emitted by DeltaSyncWorker upon completing a folder delta check."""

    delta_completed = Signal(str, int, int, int, int)  # folder_path, added, modified, deleted, folders_changed
    mass_missing_detected = Signal(list)                # list[{"folder_id", "folder_name", "folder_path", "missing_count"}]
    error = Signal(str, str)                            # folder_path, error_message
    finished = Signal(str)                              # folder_path (always emitted in finally)


class StartupReconciliationSignals(QObject):
    """Signals emitted by StartupReconciliationWorker upon checking offline changes."""

    reconciliation_completed = Signal(int, int, int, int)  # added, modified, deleted, folders_changed
    progress_delta = Signal(str, int, int, int, int)       # folder_path, added, modified, deleted, folders_changed
    missing_roots_detected = Signal(list)                  # list[{"id": int, "path": str, "name": str}]
    volumes_reconnected = Signal(list)                     # list[{"id", "old_path", "new_path", ...}]
    mass_missing_detected = Signal(list)                   # list[{"folder_id", "folder_name", "folder_path", "missing_count"}]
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
                    "is_hdr": int(meta.get("is_hdr") or 0),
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
        self.setAutoDelete(False)
        self.engine = engine
        self.folder_path = os.path.normpath(folder_path)
        self.cancel_flag = cancel_flag or CancellationFlag()
        self._close_connections = bool(close_connections)
        self.last_result: tuple[int, int, int, int] = (0, 0, 0, 0)
        self.mass_missing_events: list[dict[str, Any]] = []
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

            # 2. Load existing media in this folder
            existing_rows = conn.execute(
                """
                SELECT id, filename, ext, mtime, size, width,
                       COALESCE(is_missing, 0) AS is_missing,
                       original_backup_path
                FROM media
                WHERE folder_id = ?;
                """,
                (folder_id,),
            ).fetchall()
            existing_map: dict[str, tuple[int, int, int, Any, int, str, Any]] = {
                str(r["filename"]).lower(): (
                    int(r["id"]),
                    int(r["mtime"] or 0),
                    int(r["size"] or 0),
                    r["width"],
                    int(r["is_missing"] or 0),
                    str(r["ext"] or Path(str(r["filename"])).suffix).lower().lstrip("."),
                    r["original_backup_path"],
                )
                for r in existing_rows
            }
            previously_active_count = sum(1 for v in existing_map.values() if v[4] == 0)

            # 3. Scan disk entries
            disk_entries: dict[str, os.DirEntry] = {}
            new_subdirs: list[str] = []

            try:
                with os.scandir(self.folder_path) as it:
                    for entry in it:
                        if self.cancel_flag.is_set:
                            return
                        if _is_temp_filename(entry.name):
                            continue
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

            # 5. Detect Renamed, Added, Restored, and Modified Files
            missing_files: dict[str, tuple[int, int, int, int, str, Any]] = {
                fname_l: (val[0], val[1], val[2], val[4], val[5], val[6])
                for fname_l, val in existing_map.items()
                if fname_l not in disk_entries
            }

            # Strict Pass B (Same-Folder External Rename): unique (size, ext) on BOTH sides, size > 0, |Δmtime| <= 2
            new_disk_meta: list[tuple[str, os.DirEntry, int, int, str, int, bool]] = []
            reappeared_ids: list[int] = []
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
                    new_disk_meta.append((fname_l, entry, mtime_int, size_int, ext, is_vid, is_cloud_only_stat(st)))
                else:
                    mid, prev_mtime, prev_size, prev_width, prev_is_missing, _prev_ext, _prev_bak = existing_map[fname_l]
                    if prev_is_missing:
                        reappeared_ids.append(mid)
                    mtime_changed = abs(mtime_int - prev_mtime) > _MOVE_MTIME_TOLERANCE_SECS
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

            # Restore previously missing rows that reappeared at the same path
            if reappeared_ids:
                with self.engine.write_lock:
                    for i in range(0, len(reappeared_ids), 500):
                        chunk = reappeared_ids[i : i + 500]
                        ph = ",".join("?" for _ in chunk)
                        conn.execute(f"UPDATE media SET is_missing = 0 WHERE id IN ({ph});", chunk)
                    conn.commit()
                modified_count += len(reappeared_ids)

            # Build unique signature maps for Pass B rename pairing
            missing_by_sig: dict[tuple[int, str], list[tuple[str, int, int, Any]]] = {}
            for fname_l, (mid, mtime, size, _is_miss, m_ext, m_bak) in missing_files.items():
                if size > 0:
                    missing_by_sig.setdefault((size, m_ext), []).append((fname_l, mid, mtime, m_bak))

            new_by_sig: dict[tuple[int, str], list[int]] = {}
            for idx, (_fl, entry, _mt, sz, ext, _iv, is_cloud) in enumerate(new_disk_meta):
                if sz > 0 and not is_cloud:
                    new_by_sig.setdefault((sz, ext), []).append(idx)

            paired_new_idxs: set[int] = set()
            rename_updates: list[tuple[dict[str, Any], int, str, str, int, str, str]] = []
            for sig, m_list in missing_by_sig.items():
                if len(m_list) != 1:
                    continue
                n_list = new_by_sig.get(sig)
                if not n_list or len(n_list) != 1:
                    continue
                old_fl, matched_mid, old_mtime, old_bak = m_list[0]
                n_idx = n_list[0]
                _new_fl, entry, mtime_int, _size_int, ext, _is_vid, _is_cloud = new_disk_meta[n_idx]
                if abs(mtime_int - old_mtime) > _MOVE_MTIME_TOLERANCE_SECS:
                    continue
                paired_new_idxs.add(n_idx)
                del missing_files[old_fl]
                rename_updates.append(
                    (
                        {
                            "id": matched_mid,
                            "folder_id": folder_id,
                            "filename": old_fl,
                            "original_backup_path": old_bak,
                        },
                        folder_id,
                        self.folder_path,
                        entry.name,
                        mtime_int,
                        ext,
                        self.folder_path,
                    )
                )
            if rename_updates:
                modified_count += _apply_paired_move_updates(self.engine, rename_updates)

            to_insert: list[dict[str, Any]] = []
            for idx, (_fl, entry, mtime_int, size_int, ext, is_vid, _is_cloud) in enumerate(new_disk_meta):
                if idx in paired_new_idxs:
                    continue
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

            # Mass-disappearance safety brake: if >= 50 AND >= 80% of active rows vanished
            # while the folder still exists on disk, mark is_missing = 1 instead of deleting.
            newly_missing_active_ids = [
                mid for _fl, (mid, _mt, _sz, is_miss, _ext, _bak) in missing_files.items() if is_miss == 0
            ]
            if (
                newly_missing_active_ids
                and previously_active_count > 0
                and len(newly_missing_active_ids) >= MASS_MISSING_MIN_COUNT
                and (len(newly_missing_active_ids) / previously_active_count) >= MASS_MISSING_MIN_RATIO
            ):
                with self.engine.write_lock:
                    for i in range(0, len(newly_missing_active_ids), 500):
                        chunk = newly_missing_active_ids[i : i + 500]
                        ph = ",".join("?" for _ in chunk)
                        conn.execute(f"UPDATE media SET is_missing = 1 WHERE id IN ({ph});", chunk)
                    conn.commit()
                evt = {
                    "folder_id": folder_id,
                    "folder_name": p.name or self.folder_path,
                    "folder_path": self.folder_path,
                    "missing_count": len(newly_missing_active_ids),
                }
                self.mass_missing_events.append(evt)
                self.signals.mass_missing_detected.emit([evt])
                logger.warning(
                    "Mass-disappearance safety brake tripped in %s: marked %d/%d items offline instead of deleting",
                    self.folder_path,
                    len(newly_missing_active_ids),
                    previously_active_count,
                )
            elif newly_missing_active_ids:
                deleted_count = repo.delete_media(newly_missing_active_ids)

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
                try:
                    self.signals.error.emit(self.folder_path, str(exc))
                except RuntimeError:
                    pass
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
        self.setAutoDelete(False)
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
            reconnected_events: list[dict[str, object]] = []
            try:
                auto_relinked = repo.auto_relink_offline_roots_by_volume()
                if auto_relinked:
                    reconnected_events.extend(auto_relinked)
                    folders_changed += sum(int(ev.get("updated_folders", 1) or 1) for ev in auto_relinked)
            except Exception as exc:
                logger.debug("Auto-relink by volume identity skipped: %s", exc)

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
                for f_data in db_folders.values():
                    if f_data.get("parent_id") is None and int(f_data.get("volume_offline") or 0) == 1:
                        reconnected_events.append(
                            {
                                "id": int(f_data["id"]),
                                "old_path": str(f_data["path"]),
                                "new_path": str(f_data["path"]),
                                "old_drive": os.path.splitdrive(str(f_data["path"]))[0].upper(),
                                "new_drive": os.path.splitdrive(str(f_data["path"]))[0].upper(),
                                "volume_label": str(f_data.get("name") or ""),
                                "updated_folders": 1,
                            }
                        )

            # 1d. Stamp volume identity once per unique drive letter for online roots
            online_roots = [f_data for f_data in db_folders.values() if f_data.get("parent_id") is None]
            if online_roots:
                try:
                    from src.db.folder_tree_ops import stamp_folder_volume_identity
                    from src.utils.volume_identity import get_volume_info_for_path, split_drive_and_relpath

                    vol_cache: dict[str, Any] = {}
                    stamped_any = False
                    with self.engine.write_lock:
                        for f_data in online_roots:
                            fpath = str(f_data["path"])
                            parts = split_drive_and_relpath(fpath)
                            if parts is None:
                                continue
                            drv = parts[0]
                            if drv not in vol_cache:
                                vol_cache[drv] = get_volume_info_for_path(fpath)
                            vinfo = vol_cache[drv]
                            if vinfo is not None and stamp_folder_volume_identity(conn, int(f_data["id"]), fpath, volume_info=vinfo):
                                stamped_any = True
                        if stamped_any:
                            conn.commit()
                except Exception as exc:
                    logger.debug("Volume identity stamp skipped: %s", exc)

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

            # 3. Collect all folders whose disk mtime != DB mtime, run cross-folder move pairing first,
            # then run per-folder DeltaSyncWorker inline without closing the shared thread connection.
            changed_folders: list[tuple[int, str]] = []
            mass_missing_events: list[dict[str, Any]] = []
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
                        changed_folders.append((int(f_data["id"]), f_path))
                except OSError:
                    pass

            if changed_folders and not self.cancel_flag.is_set:
                paired = _reconcile_cross_folder_moves(
                    self.engine, repo, changed_folders, self.cancel_flag
                )
                if paired > 0:
                    total_modified += paired

            for _fid, f_path in changed_folders:
                if self.cancel_flag.is_set:
                    return
                try:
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
                    if worker.mass_missing_events:
                        mass_missing_events.extend(worker.mass_missing_events)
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
                if reconnected_events:
                    self.signals.volumes_reconnected.emit(reconnected_events)
                if missing_roots:
                    self.signals.missing_roots_detected.emit(missing_roots)
                if mass_missing_events:
                    self.signals.mass_missing_detected.emit(mass_missing_events)
                self.signals.reconciliation_completed.emit(
                    total_added, total_modified, total_deleted, folders_changed
                )
        except Exception as exc:
            if not self.cancel_flag.is_set:
                try:
                    self.signals.error.emit(str(exc))
                except RuntimeError:
                    pass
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
        self.setAutoDelete(False)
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
            changed_folders: list[tuple[int, str]] = []
            mass_missing_events: list[dict[str, Any]] = []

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
                    changed_folders.append((fid, f_path))

            if changed_folders and not self.cancel_flag.is_set:
                paired = _reconcile_cross_folder_moves(
                    self.engine, repo, changed_folders, self.cancel_flag
                )
                if paired > 0:
                    total_modified += paired

            for _fid, f_path in changed_folders:
                if self.cancel_flag.is_set:
                    return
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
                if worker.mass_missing_events:
                    mass_missing_events.extend(worker.mass_missing_events)

            if not self.cancel_flag.is_set:
                if mass_missing_events:
                    self.signals.mass_missing_detected.emit(mass_missing_events)
                self.signals.delta_completed.emit(
                    self.root_path, total_added, total_modified, total_deleted, total_folders_changed
                )
        except Exception as exc:
            if not self.cancel_flag.is_set:
                try:
                    self.signals.error.emit(self.root_path, str(exc))
                except RuntimeError:
                    pass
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
    volumes_reconnected = Signal(list)                     # list[{"id", "old_path", "new_path", ...}]
    mass_missing_detected = Signal(list)                   # list[{"folder_id", "folder_name", "folder_path", "missing_count"}]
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
        worker.signals.volumes_reconnected.connect(self.volumes_reconnected.emit)
        worker.signals.mass_missing_detected.connect(self.mass_missing_detected.emit)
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
            worker.signals.mass_missing_detected.connect(self.mass_missing_detected.emit)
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
            worker.signals.mass_missing_detected.connect(self.mass_missing_detected.emit)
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
