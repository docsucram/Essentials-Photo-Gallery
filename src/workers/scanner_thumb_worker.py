"""
Two-stage folder scanner and QImageReader WebP thumbnail worker.
- Stage 1 (Fast Pass): os.scandir directory walk + mtime diffing.
- Stage 2 (Enrichment Pass): Batched EXIF/XMP metadata, hierarchical tag, and static-image face extraction.
- ThumbnailDecodeWorker: HiDPI 384px WebP thumbnails (up to 2048px wide for panoramas) + OpenCV video frame filmstrips -> thumbnails.db.
"""

from __future__ import annotations

import calendar
import datetime
import math
import os
import re
import struct
import threading
import time
import warnings
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

warnings.filterwarnings("ignore", message=r".*AVIF support not installed.*", category=UserWarning)
warnings.filterwarnings("ignore", message=r".*Corrupt EXIF data.*", category=UserWarning)
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QLoggingCategory,
    QObject,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    Signal,
    Slot,
)

QLoggingCategory.setFilterRules(
    "qt.gui.imageio.jpeg.warning=false\n"
    "qt.gui.imageio.warning=false\n"
    "qt.imageformats.tiff=false\n"
    "qt.imageformats.*.warning=false\n"
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QImageIOHandler,
    QImageReader,
    QPainter,
    QTransform,
)

from src.utils.runtime_helpers import (
    CancellationFlag,
    LruCache,
    _to_degrees_from_exif_gps,
    is_frame_too_dark,
)
from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.utils.paths import is_cloud_only_file, is_cloud_only_stat
from src.utils.xmp_parser import (
    _XMP_NS,
    _ms_percent_to_stars,
    _parse_iso_or_exif_datetime,
    parse_xmp_packet_bytes,
    transform_box_raw_to_display,
)
from src.utils.xmp_parser import read_xmp_from_file
import xml.etree.ElementTree as ET

from src.imaging.image_loader import (
    AVIF_EXT_SET,
    HEIF_EXT_SET,
    JXL_EXT_SET,
    JXR_EXT_SET,
    NEXTGEN_EXT_SET,
    NEXTGEN_DOT_EXT_SET,
    RAW_EXT_SET,
    register_nextgen_codecs,
)

register_nextgen_codecs()

IMAGE_EXT_SET = (
    {"png", "jpg", "jpeg", "jfif", "gif", "bmp", "ico", "tiff", "tif", "webp"}
    | set(RAW_EXT_SET)
    | set(NEXTGEN_EXT_SET)
    | set(JXR_EXT_SET)
)
VIDEO_EXT_SET = {
    "mp4", "avi", "mkv", "mov", "wmv", "flv", "m4v", "webm", "3gp", "3g2",
    "ts", "mts", "m2ts", "mpg", "mpeg", "asf", "mod",
}
ALL_MEDIA_EXT_SET = IMAGE_EXT_SET | VIDEO_EXT_SET
IGNORED_DIR_NAMES = {
    ".originalfiles",
    "originalfiles",
    ".original_files",
    "original_files",
    ".picasaoriginals",
    "picasaoriginals",
    ".git",
    "__pycache__",
    "$recycle.bin",
    "system volume information",
}

THUMB_MAX_DIM = 384
THUMB_PANORAMA_MIN_SHORT = 240
THUMB_PANORAMA_MAX_LONG = 2048
THUMB_WEBP_QUALITY = 85


def compute_thumb_target_size(orig_w: int, orig_h: int) -> QSize:
    """Compute HiDPI & panorama-aware thumbnail dimensions without upscaling."""
    if orig_w <= 0 or orig_h <= 0:
        return QSize(THUMB_MAX_DIM, THUMB_MAX_DIM)
    long_side = max(orig_w, orig_h)
    short_side = min(orig_w, orig_h)
    if long_side <= THUMB_MAX_DIM:
        return QSize(orig_w, orig_h)
    aspect = long_side / float(max(1, short_side))
    if aspect > 1.8:
        scale = max(
            THUMB_MAX_DIM / float(long_side),
            min(
                THUMB_PANORAMA_MIN_SHORT / float(short_side),
                THUMB_PANORAMA_MAX_LONG / float(long_side),
            ),
        )
        scale = min(1.0, scale)
    else:
        scale = THUMB_MAX_DIM / float(long_side)
    return QSize(max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale))))


def _scale_qimage_to_thumb_target(qimg: QImage) -> QImage:
    """Scale *qimg* down to `compute_thumb_target_size(w, h)` without upscaling."""
    if qimg.isNull():
        return qimg
    target = compute_thumb_target_size(qimg.width(), qimg.height())
    if qimg.width() > target.width() or qimg.height() > target.height():
        return qimg.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return qimg


def create_filmstrip_for_qimage(
    frame_qimage: QImage, target_size: int = THUMB_MAX_DIM
) -> QImage:
    """
    Thread-safe QImage filmstrip compositor (safe to run on background QRunnable threads,
    unlike QPixmap which requires the main GUI thread). Supports both landscape and portrait videos.
    """
    is_portrait = frame_qimage.height() > frame_qimage.width()
    if is_portrait:
        filmstrip_w = 300
        filmstrip_h = 400
        strip_width = 24
        hole_size = 14
        hole_padding = 9
    else:
        filmstrip_w = 400
        filmstrip_h = 300
        strip_width = 30
        hole_size = 18
        hole_padding = 10

    canvas = QImage(filmstrip_w, filmstrip_h, QImage.Format_ARGB32)
    canvas.fill(QColor("black"))

    available_width = filmstrip_w - (2 * strip_width)
    available_height = filmstrip_h
    scaled_frame = frame_qimage.scaled(
        available_width, available_height, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)

    frame_x = (filmstrip_w - scaled_frame.width()) / 2
    frame_y = (filmstrip_h - scaled_frame.height()) / 2
    painter.drawImage(int(frame_x), int(frame_y), scaled_frame)

    painter.setBrush(QColor(200, 200, 200))
    painter.setPen(Qt.NoPen)
    hole_rects = [
        QRectF(hole_x_left, current_y, hole_size, hole_size)
        for current_y in range(hole_padding, filmstrip_h - hole_size, hole_size + hole_padding)
        for hole_x_left in (
            (strip_width - hole_size) / 2,
            filmstrip_w - strip_width + (strip_width - hole_size) / 2,
        )
    ]
    painter.drawRects(hole_rects)
    painter.end()

    return canvas.scaled(
        target_size, target_size, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


from src.utils.media_metadata import (
    _MAC_EPOCH_OFFSET,
    _MAX_VALID_CAMERA_EPOCH,
    _MIN_VALID_CAMERA_EPOCH,
    _extract_mp4_creation_time,
    _extract_mp4_orientation,
    _find_embedded_xmp_packet,
    _format_exposure_str,
    _format_rational,
    _parse_video_xmp_packet,
    _timestamp_from_filename,
    extract_media_metadata,
)


def _resolve_person_name_from_tag(repo: Any, parts: list[str]) -> str | None:
    """
    Extracts a person name from a WLPG PeopleTag hierarchy (e.g. ['PeopleTags', 'Family', 'Robinson', 'Nansumay']).
    Resolves against existing people in the catalog if possible.
    """
    if len(parts) < 2:
        return None
    leaf = parts[-1].strip()
    if not leaf:
        return None

    categories = {"family", "friends", "colleagues", "contacts", "people", "group", "peopletags", "face"}
    if len(parts) >= 4 and parts[1].lower() in categories:
        first_last = f"{parts[-1].strip()} {parts[-2].strip()}"
    elif len(parts) >= 3 and parts[1].lower() not in categories:
        first_last = f"{parts[-1].strip()} {parts[-2].strip()}"
    else:
        first_last = leaf

    # Check match against known people in DB (lightweight name-only query)
    try:
        if hasattr(repo, "get_person_names"):
            person_names = [str(n or "").strip() for n in repo.get_person_names()]
        else:
            person_names = [str(p.get("name") or "").strip() for p in repo.get_all_people()]
        # 1. Exact match on first_last (e.g. 'Nansumay Robinson')
        for p_name in person_names:
            if p_name and p_name.lower() == first_last.lower():
                return p_name
        # 2. Match on leaf (e.g. 'Nansumay' matches 'Nansumay Robinson')
        for p_name in person_names:
            if p_name and (
                p_name.lower() == leaf.lower()
                or p_name.lower().startswith(leaf.lower() + " ")
                or p_name.lower().split()[0] == leaf.lower()
            ):
                return p_name
    except Exception:
        pass

    return first_last


def _assign_tags_and_people_for_media(
    repo: Any,
    mid: int,
    h_tags: Sequence[str],
    people_list: Sequence[dict[str, Any]],
    cancel_flag: Any | None = None,
) -> None:
    """
    Safely assigns hierarchical tags and people extracted from file metadata.
    Filters out PeopleTags/Face hierarchies and maps them to person tags.
    Deduplicates leaf tags against full hierarchical paths.
    """
    if cancel_flag is not None and cancel_flag.is_set:
        return

    assigned_people_names: set[str] = set()
    for p_entry in people_list:
        if cancel_flag is not None and cancel_flag.is_set:
            return
        p_name = str(p_entry.get("name") or "").strip()
        if p_name:
            repo.assign_person(
                mid,
                p_name,
                rect=p_entry.get("rect", (0, 0, 0, 0)),
                mark_dirty=False,
                extract_crop=False,
            )
            assigned_people_names.add(p_name.lower())

    # Collect hierarchical and flat tags
    valid_tag_paths: list[str] = []
    for tag_path in h_tags:
        if cancel_flag is not None and cancel_flag.is_set:
            return
        norm_path = str(tag_path).replace("|", "/").strip().strip("/")
        if not norm_path:
            continue
        if norm_path.lower().startswith("face/"):
            parts = [p.strip() for p in norm_path.split("/") if p.strip()]
            person_name = _resolve_person_name_from_tag(repo, parts)
            if cancel_flag is not None and cancel_flag.is_set:
                return
            if person_name and person_name.lower() not in assigned_people_names:
                repo.assign_person(
                    mid,
                    person_name,
                    rect=(0.0, 0.0, 0.0, 0.0),
                    mark_dirty=False,
                    extract_crop=False,
                )
                assigned_people_names.add(person_name.lower())
            continue
        valid_tag_paths.append(norm_path)

    # Deduplicate: if a flat tag is identical to the leaf of an already assigned hierarchical tag, skip it
    hier_leaves = {
        p.split("/")[-1].strip().lower()
        for p in valid_tag_paths
        if "/" in p
    }
    for norm_path in valid_tag_paths:
        if cancel_flag is not None and cancel_flag.is_set:
            return
        if "/" not in norm_path and norm_path.lower() in hier_leaves:
            continue
        # If flat tag, see if an existing tag in catalog already has this name in its hierarchy
        if "/" not in norm_path and hasattr(repo, "find_tag_by_leaf_name"):
            existing_match = repo.find_tag_by_leaf_name(norm_path)
            if cancel_flag is not None and cancel_flag.is_set:
                return
            if existing_match is not None and existing_match.get("parent_id") is not None:
                repo.assign_tag([mid], int(existing_match["id"]), mark_dirty=False)
                continue
        tid = repo.create_tag(norm_path)
        if cancel_flag is not None and cancel_flag.is_set:
            return
        repo.assign_tag([mid], tid, mark_dirty=False)



class FolderSyncWorkerSignals(QObject):
    """Qt Signals emitted by FolderSyncWorker."""

    progress = Signal(int, str)          # processed_count, current_folder_name
    stage1_completed = Signal(int)       # total_discovered_files
    finished = Signal(int, bool)         # upserted_or_updated_count, was_completed
    error = Signal(str)


class FolderSyncWorker(QRunnable):
    """
    Two-stage progressive folder synchronization worker:
    - Stage 1 (Fast Pass): os.scandir walk diffing mtime against catalog.db and inserting new files immediately.
    - Stage 2 (Enrichment Pass): Batched EXIF/XMP extraction for new/modified files (5,000 rows/tx).
    """

    BATCH_SIZE = 5000

    def __init__(
        self,
        engine: DualDatabaseEngine,
        root_path: Path | str,
        include_subfolders: bool = True,
        cancel_flag: CancellationFlag | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.root_path = Path(root_path).resolve()
        self.include_subfolders = include_subfolders
        self.cancel_flag = cancel_flag or CancellationFlag()
        self.signals = FolderSyncWorkerSignals()
        self.discovered_picasa_dirs: list[Path] = []

    @Slot()
    def run(self) -> None:
        repo = CatalogRepository(self.engine)
        needs_enrichment: list[tuple[int, Path, bool, int]] = []  # (folder_id, file_path, is_video, mtime)
        total_seen = 0
        last_emit = time.perf_counter()

        try:
            from src.utils.paths import is_volume_offline

            if is_volume_offline(self.root_path):
                norm_root = os.path.normcase(str(self.root_path))
                for f in repo.get_folders():
                    fpath_norm = os.path.normcase(str(f["path"]))
                    if fpath_norm == norm_root or fpath_norm.startswith(norm_root + os.sep):
                        repo.set_folder_volume_offline(int(f["id"]), True)
                self.signals.finished.emit(0, False)
                return

            if not self.root_path.exists() or not self.root_path.is_dir():
                self.signals.finished.emit(0, False)
                return

            # Preload existing folder map: path -> id
            existing_folders = {
                os.path.normcase(f["path"]): f["id"] for f in repo.get_folders()
            }

            # Walk directories using fast iterative os.scandir stack
            excluded_paths = repo.get_excluded_folder_paths()
            dir_stack: list[tuple[Path, int | None]] = [(self.root_path, None)]

            while dir_stack and not self.cancel_flag.is_set:
                curr_dir, parent_fid = dir_stack.pop(0)
                curr_norm = str(curr_dir).replace("\\", "/").rstrip("/").lower()
                if curr_norm in excluded_paths:
                    continue
                try:
                    dir_stat = curr_dir.stat()
                except OSError:
                    continue

                norm_dir_str = str(curr_dir)
                folder_id = repo.upsert_folder(
                    path=norm_dir_str,
                    name=curr_dir.name or norm_dir_str,
                    parent_id=parent_fid,
                    mtime=int(dir_stat.st_mtime),
                )
                repo.set_folder_volume_offline(folder_id, False)
                existing_folders[os.path.normcase(norm_dir_str)] = folder_id

                # Load existing (filename_lower -> (id, mtime, width)) for this folder
                conn = self.engine.catalog_conn()
                existing_media = {
                    str(r["filename"]).lower(): (int(r["id"]), int(r["mtime"]), r["width"])
                    for r in conn.execute(
                        "SELECT id, filename, mtime, width FROM media WHERE folder_id = ?;",
                        (folder_id,),
                    ).fetchall()
                }

                fast_batch: list[dict[str, Any]] = []
                subdirs: list[tuple[Path, int | None]] = []
                _dir_has_picasa = False

                try:
                    with os.scandir(curr_dir) as it:
                        for entry in it:
                            if self.cancel_flag.is_set:
                                break
                            if entry.is_dir(follow_symlinks=False):
                                if (
                                    self.include_subfolders
                                    and entry.name.lower() not in IGNORED_DIR_NAMES
                                ):
                                    subdirs.append((Path(entry.path), folder_id))
                            elif entry.is_file(follow_symlinks=False):
                                if not _dir_has_picasa and entry.name.lower() in (".picasa.ini", "picasa.ini"):
                                    _dir_has_picasa = True
                                    self.discovered_picasa_dirs.append(curr_dir)
                                ext = Path(entry.name).suffix.lower().lstrip(".")
                                if ext not in ALL_MEDIA_EXT_SET:
                                    continue
                                try:
                                    st = entry.stat(follow_symlinks=False)
                                except OSError:
                                    continue

                                mtime_int = int(st.st_mtime)
                                size_int = int(st.st_size)
                                is_vid = 1 if ext in VIDEO_EXT_SET else 0
                                total_seen += 1

                                prev = existing_media.get(entry.name.lower())
                                if prev is not None and prev[1] == mtime_int and prev[2] is not None:
                                    # Unchanged and already enriched — skip!
                                    continue

                                if prev is None:
                                    fast_batch.append(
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
                                # Never read online-only cloud placeholders (e.g. OneDrive Files On-Demand)
                                # during Stage 2 metadata extraction, which would force OS cloud hydration.
                                if not is_cloud_only_stat(st):
                                    needs_enrichment.append(
                                        (folder_id, Path(entry.path), bool(is_vid), mtime_int)
                                    )

                                now = time.perf_counter()
                                if now - last_emit > 0.25:
                                    self.signals.progress.emit(total_seen, curr_dir.name)
                                    last_emit = now
                except OSError:
                    continue

                if fast_batch:
                    for i in range(0, len(fast_batch), self.BATCH_SIZE):
                        if self.cancel_flag.is_set:
                            break
                        repo.bulk_upsert_media(fast_batch[i : i + self.BATCH_SIZE])
                        time.sleep(0.003)

                if subdirs:
                    subdirs.sort(key=lambda x: x[0].name.lower())
                    dir_stack = subdirs + dir_stack

            self.signals.stage1_completed.emit(total_seen)

            # Stage 2: Deep EXIF / XMP Enrichment Pass in batches of BATCH_SIZE
            enriched_count = 0
            total_enrich = len(needs_enrichment)
            last_s2_emit = time.perf_counter()
            enrichment_rows: list[dict[str, Any]] = []
            tag_and_people_queue: list[tuple[int, str, list[str], list[dict[str, Any]]]] = []

            for s2_idx, (folder_id, fpath, is_vid, mtime_int) in enumerate(needs_enrichment, start=1):
                if self.cancel_flag.is_set:
                    break
                if s2_idx % 25 == 0:
                    time.sleep(0.001)
                now_s2 = time.perf_counter()
                if now_s2 - last_s2_emit > 0.35:
                    self.signals.progress.emit(s2_idx, f"Metadata {s2_idx:,}/{total_enrich:,}")
                    last_s2_emit = now_s2
                try:
                    st2 = fpath.stat(follow_symlinks=False)
                    if is_cloud_only_stat(st2):
                        continue
                    size_int = int(st2.st_size)
                except OSError:
                    continue

                try:
                    meta = extract_media_metadata(fpath, is_vid)
                except Exception as exc:
                    from src.utils.scan_logger import log_scan_error
                    log_scan_error("FolderSyncWorker", fpath, exc)
                    meta = {
                        "date_taken": None,
                        "rating": 0,
                        "width": None,
                        "height": None,
                        "orientation": 1,
                        "lat": None,
                        "lon": None,
                        "caption": "",
                        "camera_make": None,
                        "camera_model": None,
                        "lens_model": None,
                        "author": None,
                        "exposure_time": None,
                        "f_number": None,
                        "focal_length": None,
                        "focal_length_35mm": None,
                        "iso": None,
                        "duration_ms": 0,
                        "video_codec": None,
                        "video_fps": None,
                        "hierarchical_tags": [],
                        "people": [],
                    }
                    try:
                        with self.engine.write_lock:
                            conn = self.engine.catalog_conn()
                            conn.execute(
                                "UPDATE media SET face_scan_version = -1 WHERE folder_id = ? AND filename = ?;",
                                (folder_id, fpath.name),
                            )
                            conn.commit()
                    except Exception:
                        pass
                ext = fpath.suffix.lower().lstrip(".")
                enrichment_rows.append(
                    {
                        "folder_id": folder_id,
                        "filename": fpath.name,
                        "ext": ext,
                        "size": size_int,
                        "mtime": mtime_int,
                        "date_taken": meta["date_taken"],
                        "rating": meta["rating"],
                        "width": meta["width"],
                        "height": meta["height"],
                        "orientation": meta["orientation"],
                        "lat": meta["lat"],
                        "lon": meta["lon"],
                        "caption": meta["caption"],
                        "camera_make": meta["camera_make"],
                        "camera_model": meta["camera_model"],
                        "lens_model": meta.get("lens_model"),
                        "author": meta["author"],
                        "exposure_time": meta["exposure_time"],
                        "f_number": meta["f_number"],
                        "focal_length": meta["focal_length"],
                        "focal_length_35mm": meta.get("focal_length_35mm"),
                        "iso": meta["iso"],
                        "is_video": 1 if is_vid else 0,
                        "is_hdr": int(meta.get("is_hdr") or 0),
                        "duration_ms": meta["duration_ms"],
                        "video_codec": meta["video_codec"],
                        "video_fps": meta["video_fps"],
                        "metadata_dirty": 0,
                    }
                )
                if meta["hierarchical_tags"] or meta["people"]:
                    tag_and_people_queue.append(
                        (folder_id, fpath.name, meta["hierarchical_tags"], meta["people"])
                    )

                if len(enrichment_rows) >= self.BATCH_SIZE:
                    self._flush_enrichment_batch(repo, enrichment_rows, tag_and_people_queue)
                    enriched_count += len(enrichment_rows)
                    enrichment_rows.clear()
                    tag_and_people_queue.clear()
                    time.sleep(0.003)

            if enrichment_rows and not self.cancel_flag.is_set:
                self._flush_enrichment_batch(repo, enrichment_rows, tag_and_people_queue)
                enriched_count += len(enrichment_rows)

            was_completed = not self.cancel_flag.is_set
            if was_completed and enriched_count > 1000:
                try:
                    self.engine.analyze_catalog()
                except Exception:
                    pass
            self.signals.finished.emit(enriched_count, was_completed)

        except Exception as exc:
            if not self.cancel_flag.is_set:
                try:
                    self.signals.error.emit(str(exc))
                except RuntimeError:
                    pass
            try:
                self.signals.finished.emit(0, False)
            except RuntimeError:
                pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.engine.close_thread_connections()

    def _flush_enrichment_batch(
        self,
        repo: CatalogRepository,
        rows: list[dict[str, Any]],
        tag_people_items: list[tuple[int, str, list[str], list[dict[str, Any]]]],
    ) -> None:
        upserted_ids = repo.bulk_upsert_media(rows)

        # Detect Android Motion Photos (JPEG EOI + MP4 tail) & Apple Live Photos (.HEIC/.JPG + .MOV)
        try:
            from src.imaging.live_photo import detect_motion_photo_offset, find_paired_live_video

            folder_paths = {int(f["id"]): Path(str(f["path"])) for f in repo.get_folders()}
            live_updates: list[tuple[int, int, str, int]] = []
            mov_pairs: list[tuple[int, int]] = []
            conn = self.engine.catalog_conn()
            for r, mid in zip(rows, upserted_ids):
                if r.get("is_video"):
                    continue
                fdir = folder_paths.get(int(r["folder_id"]))
                if fdir is None:
                    continue
                fpath = fdir / str(r["filename"])
                paired_mov = find_paired_live_video(fpath)
                if paired_mov is not None:
                    live_updates.append((1, 0, str(paired_mov), int(mid)))
                    mov_row = conn.execute(
                        "SELECT id FROM media WHERE folder_id = ? AND LOWER(filename) = ?;",
                        (int(r["folder_id"]), paired_mov.name.lower()),
                    ).fetchone()
                    if mov_row:
                        mov_pairs.append((int(mid), int(mov_row[0])))
                    continue
                motion_off = detect_motion_photo_offset(fpath)
                if motion_off is not None:
                    live_updates.append((1, int(motion_off), "", int(mid)))
            if live_updates:
                repo.update_live_photo_metadata(live_updates)
            if mov_pairs:
                repo.mark_live_companion_videos(mov_pairs)
        except Exception:
            pass

        if not tag_people_items:
            return

        # Map (folder_id, filename) -> media_id
        key_to_id = {
            (r["folder_id"], r["filename"]): mid
            for r, mid in zip(rows, upserted_ids)
        }
        cleaned_ids: list[int] = []

        # Run outside write_lock so Pillow face-crop decoding never blocks the main UI thread
        for folder_id, fname, h_tags, people_list in tag_people_items:
            if self.cancel_flag.is_set:
                break
            mid = key_to_id.get((folder_id, fname))
            if mid is None:
                continue
            _assign_tags_and_people_for_media(repo, mid, h_tags, people_list)
            cleaned_ids.append(mid)

        # Tags/people read during initial scan came from the file itself, so mark metadata_dirty = 0
        if cleaned_ids:
            repo.mark_media_clean(cleaned_ids)


class ThumbnailDecodeWorkerSignals(QObject):
    """Qt Signals emitted by ThumbnailDecodeWorker."""

    thumbnail_ready = Signal(int, QImage)   # media_id, decoded QImage
    error = Signal(int, str)                # media_id, error_message
    file_missing = Signal(int, str)         # media_id, parent_folder_path
    finished = Signal(int)                  # media_id (always emitted on run exit)


class ThumbnailDecodeWorker(QRunnable):
    """
    Background worker that loads or generates a WebP thumbnail (384px max, up to 2048px for panoramas) in thumbnails.db.
    Strictly uses QImage (never QPixmap) on worker threads.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        media_id: int,
        file_path: str | Path,
        mtime: int,
        is_video: bool = False,
        orientation: int = 1,
        cancel_flag: CancellationFlag | None = None,
        metadata_dirty: int = 0,
        write_coalescer: Any | None = None,
        skip_cache_lookup: bool = False,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.media_id = int(media_id)
        self.file_path = Path(file_path)
        self.mtime = int(mtime)
        self.is_video = bool(is_video)
        self.orientation = int(orientation or 1)
        self.cancel_flag = cancel_flag or CancellationFlag()
        self.metadata_dirty = int(metadata_dirty or 0)
        self.write_coalescer = write_coalescer
        self.skip_cache_lookup = bool(skip_cache_lookup)
        self.signals = ThumbnailDecodeWorkerSignals()

    @Slot()
    def run(self) -> None:
        from src.utils.scan_logger import clear_active_decode, record_active_decode
        decoded_from_disk = False
        try:
            if self.cancel_flag.is_set:
                return
            thumb_repo = ThumbnailRepository(self.engine)
            # 1. Check thumbnails.db for an up-to-date WebP blob (unless caller already batch-checked)
            if not self.skip_cache_lookup:
                cached_blob = thumb_repo.get_webp_blob(self.media_id, expected_mtime=self.mtime)
                if cached_blob is not None:
                    qimg = QImage.fromData(cached_blob, "WEBP")
                    if not qimg.isNull():
                        if not self.cancel_flag.is_set:
                            self.signals.thumbnail_ready.emit(self.media_id, qimg)
                        return

            if self.cancel_flag.is_set:
                return

            if not self.file_path.exists():
                parent_dir = self.file_path.parent
                if not self.cancel_flag.is_set:
                    if parent_dir.is_dir():
                        self.signals.file_missing.emit(
                            self.media_id, os.path.normpath(str(parent_dir))
                        )
                    else:
                        self.signals.error.emit(
                            self.media_id,
                            f"File unavailable (offline path): {self.file_path}",
                        )
                return

            # Never open online-only cloud placeholders (e.g. OneDrive Files On-Demand)
            # during background thumbnail decoding, which would force unwanted cloud downloads.
            if is_cloud_only_file(self.file_path):
                if not self.cancel_flag.is_set:
                    self.signals.error.emit(
                        self.media_id, f"Skipped cloud-only file {self.file_path}"
                    )
                return

            # 2. Decode from disk (guarded with crash-recovery trace for native C/C++ codecs)
            record_active_decode("ThumbnailDecodeWorker", self.file_path)
            decoded_from_disk = True
            qimg = (
                self._decode_video_thumbnail()
                if self.is_video
                else self._decode_image_thumbnail()
            )
            clear_active_decode()
            decoded_from_disk = False
            if qimg is None or qimg.isNull():
                from src.utils.scan_logger import log_scan_error
                log_scan_error("ThumbnailDecodeWorker", self.file_path, "Null image decoded (corrupted file)")
                try:
                    with self.engine.write_lock:
                        conn = self.engine.catalog_conn()
                        conn.execute("UPDATE media SET face_scan_version = -1 WHERE id = ?;", (self.media_id,))
                        conn.commit()
                except Exception:
                    pass
                if not self.cancel_flag.is_set:
                    self.signals.error.emit(
                        self.media_id, f"Failed to decode thumbnail for {self.file_path}"
                    )
                return

            if self.cancel_flag.is_set:
                return

            # 3. Emit thumbnail_ready IMMEDIATELY so the UI displays the decoded image
            # without waiting for WebP compression or SQLite write lock/commit!
            self.signals.thumbnail_ready.emit(self.media_id, qimg)

            # 4. Compress to WebP BLOB (~8-12 KB) and store in thumbnails.db (batched when coalescer is bound)
            byte_array = QByteArray()
            buffer = QBuffer(byte_array)
            buffer.open(QIODevice.WriteOnly)
            qimg.save(buffer, "WEBP", THUMB_WEBP_QUALITY)
            buffer.close()
            webp_bytes = bytes(byte_array.data())

            if webp_bytes:
                if self.write_coalescer is not None:
                    self.write_coalescer.enqueue(
                        self.media_id,
                        webp_bytes,
                        self.mtime,
                        width=qimg.width(),
                        height=qimg.height(),
                    )
                else:
                    thumb_repo.put_webp_blob(
                        self.media_id,
                        webp_bytes,
                        self.mtime,
                        width=qimg.width(),
                        height=qimg.height(),
                    )

            # 5. Populate persistent visual signatures from the in-memory thumbnail (zero extra I/O)
            if not self.is_video and not self.cancel_flag.is_set:
                try:
                    from src.core.duplicate_finder import (
                        compute_color_mask_from_qimage,
                        compute_signatures_from_qimage,
                    )
                    from src.core.screenshot_detector import compute_doc_screen_score

                    sig = compute_signatures_from_qimage(qimg)
                    if sig is not None:
                        phash64, dhash64, sharpness, lab_haar = sig
                        color_mask = compute_color_mask_from_qimage(qimg)
                        doc_score = -1.0
                        try:
                            rgb_q = (
                                qimg
                                if qimg.format() == QImage.Format.Format_RGB888
                                else qimg.convertToFormat(QImage.Format.Format_RGB888)
                            )
                            qw, qh, qbpl = rgb_q.width(), rgb_q.height(), rgb_q.bytesPerLine()
                            raw_q = bytes(rgb_q.constBits())
                            if len(raw_q) >= qh * qbpl and qw >= 16 and qh >= 16:
                                import numpy as np

                                arr_rgb = np.frombuffer(raw_q, dtype=np.uint8)[: qh * qbpl].reshape((qh, qbpl))[:, : qw * 3].reshape((qh, qw, 3))
                                doc_score = compute_doc_screen_score(arr_rgb)
                        except Exception:
                            doc_score = -1.0
                        if self.write_coalescer is not None and hasattr(self.write_coalescer, "enqueue_signature"):
                            self.write_coalescer.enqueue_signature(
                                self.media_id,
                                self.mtime,
                                phash64,
                                dhash64,
                                sharpness,
                                lab_haar,
                                color_mask,
                                doc_score,
                            )
                        else:
                            thumb_repo.upsert_signatures_batch(
                                [(self.media_id, self.mtime, phash64, dhash64, sharpness, lab_haar, color_mask, doc_score)]
                            )
                except Exception:
                    pass

        except Exception as exc:
            from src.utils.scan_logger import log_scan_error
            log_scan_error("ThumbnailDecodeWorker", self.file_path, exc)
            try:
                with self.engine.write_lock:
                    conn = self.engine.catalog_conn()
                    conn.execute("UPDATE media SET face_scan_version = -1 WHERE id = ?;", (self.media_id,))
                    conn.commit()
            except Exception:
                pass
            if not self.cancel_flag.is_set:
                try:
                    self.signals.error.emit(self.media_id, str(exc))
                except RuntimeError:
                    pass
        finally:
            if decoded_from_disk:
                clear_active_decode()
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit(self.media_id)
            except RuntimeError:
                pass

    def _decode_nextgen_thumbnail(self) -> QImage | None:
        """Decodes next-generation formats (HEIC, HEIF, HIF, AVIF, JXL) via Pillow + LittleCMS2."""
        try:
            from src.imaging.image_loader import (
                convert_icc_to_srgb,
                is_pil_true_animation,
                normalize_pil_bit_depth,
            )

            with Image.open(self.file_path) as pil_img:
                disk_orient = 1
                if not is_pil_true_animation(pil_img):
                    try:
                        disk_exif = pil_img.getexif()
                        disk_orient = int(disk_exif.get(0x0112) or 1)
                    except Exception:
                        disk_orient = 1
                    pil_img = ImageOps.exif_transpose(pil_img)
                else:
                    try:
                        pil_img.seek(0)
                    except Exception:
                        pass
                    pil_img = pil_img.copy()

                pil_img = normalize_pil_bit_depth(pil_img)
                pil_img = convert_icc_to_srgb(pil_img)
                has_alpha = (pil_img.mode in ("RGBA", "LA", "PA")) or (
                    pil_img.mode == "P" and "transparency" in pil_img.info
                )
                pil_img = pil_img.convert("RGBA" if has_alpha else "RGB")
                target_sz = compute_thumb_target_size(pil_img.width, pil_img.height)
                if pil_img.width > target_sz.width() or pil_img.height > target_sz.height():
                    pil_img.thumbnail((target_sz.width(), target_sz.height()), Image.Resampling.BILINEAR)

                target_orient = int(self.orientation or 1)
                orient_to_angle = {1: 0, 6: 90, 3: 180, 8: 270}
                if target_orient != disk_orient and (self.metadata_dirty == 1 or target_orient in (3, 6, 8)):
                    delta_angle = (
                        orient_to_angle.get(target_orient, 0)
                        - orient_to_angle.get(disk_orient, 0)
                    ) % 360
                    if delta_angle != 0:
                        rot_method = {
                            90: Image.Transpose.ROTATE_270,
                            180: Image.Transpose.ROTATE_180,
                            270: Image.Transpose.ROTATE_90,
                        }[delta_angle]
                        pil_img = pil_img.transpose(rot_method)

                # Proactively reconcile catalog orientation if it was un-enriched default 1
                if disk_orient != 1 and target_orient == 1 and self.metadata_dirty == 0:
                    try:
                        with self.engine.write_lock:
                            conn = self.engine.catalog_conn()
                            conn.execute(
                                "UPDATE media SET orientation = ? WHERE id = ? AND metadata_dirty = 0;",
                                (disk_orient, self.media_id),
                            )
                            conn.commit()
                    except Exception:
                        pass

                raw_bytes = pil_img.tobytes("raw", pil_img.mode)
                stride = (4 if pil_img.mode == "RGBA" else 3) * pil_img.width
                fmt = (
                    QImage.Format_RGBA8888
                    if pil_img.mode == "RGBA"
                    else QImage.Format_RGB888
                )
                return QImage(
                    raw_bytes, pil_img.width, pil_img.height, stride, fmt
                ).copy()
        except Exception as e:
            from src.utils.scan_logger import log_scan_error
            log_scan_error("ThumbnailDecodeWorker:NextGen", self.file_path, e)
            return None

    def _decode_image_thumbnail(self) -> QImage | None:
        """Uses rawpy for RAW camera formats, Pillow for next-gen (HEIC/AVIF/JXL), and QImageReader/Pillow for standard formats."""
        ext = self.file_path.suffix.lstrip(".").lower()
        if ext in JXR_EXT_SET:
            try:
                from src.imaging.image_loader import extract_wic_thumbnail
                from src.imaging.wic_decoder import get_jxr_dimensions

                dims = get_jxr_dimensions(self.file_path)
                if dims is not None:
                    tsz = compute_thumb_target_size(dims[0], dims[1])
                    jxr_max_dim = max(tsz.width(), tsz.height())
                else:
                    jxr_max_dim = THUMB_MAX_DIM
                wic_img = extract_wic_thumbnail(self.file_path, jxr_max_dim)
                if wic_img is not None and not wic_img.isNull():
                    return _scale_qimage_to_thumb_target(wic_img)
            except Exception:
                pass
            return None
        if ext in NEXTGEN_EXT_SET:
            return self._decode_nextgen_thumbnail()
        if ext in RAW_EXT_SET:
            # Tier-0 ultra-fast path: bounded TIFF IFD embedded JPEG seek without invoking LibRaw
            try:
                from src.imaging.raw_fast_thumb import extract_tiff_embedded_jpeg

                fast_res = extract_tiff_embedded_jpeg(self.file_path, target_size=THUMB_MAX_DIM)
                if fast_res is not None:
                    jpg_bytes, tiff_orient = fast_res
                    ba = QByteArray(jpg_bytes)
                    buf = QBuffer(ba)
                    buf.open(QIODevice.ReadOnly)
                    t_reader = QImageReader(buf)
                    t_reader.setDecideFormatFromContent(True)
                    t_reader.setAutoTransform(True)
                    orig_sz = t_reader.size()
                    if orig_sz.isValid():
                        tsz = compute_thumb_target_size(orig_sz.width(), orig_sz.height())
                        if orig_sz.width() > tsz.width() or orig_sz.height() > tsz.height():
                            t_reader.setScaledSize(tsz)
                    qimg_fast = t_reader.read()
                    jpg_trans = t_reader.transformation()
                    buf.close()
                    if qimg_fast is not None and not qimg_fast.isNull():
                        if jpg_trans == QImageIOHandler.Transformation.TransformationNone and tiff_orient in (3, 6, 8):
                            angle_map = {6: 90, 3: 180, 8: 270}
                            qimg_fast = qimg_fast.transformed(
                                QTransform().rotate(angle_map[tiff_orient]), Qt.SmoothTransformation
                            )
                        return _scale_qimage_to_thumb_target(qimg_fast)
            except Exception:
                pass

            try:
                import rawpy
                with rawpy.imread(str(self.file_path)) as raw:
                    qimg = None
                    try:
                        thumb = raw.extract_thumb()
                        if thumb.format == rawpy.ThumbFormat.JPEG:
                            ba = QByteArray(thumb.data)
                            buf = QBuffer(ba)
                            buf.open(QIODevice.ReadOnly)
                            t_reader = QImageReader(buf)
                            t_reader.setDecideFormatFromContent(True)
                            t_reader.setAutoTransform(True)
                            qimg = t_reader.read()
                            buf.close()
                        elif thumb.format == rawpy.ThumbFormat.BITMAP:
                            h, w, ch = thumb.data.shape
                            qimg = QImage(thumb.data.data, w, h, ch * w, QImage.Format_RGB888).copy()
                    except Exception:
                        qimg = None

                    if qimg is None or qimg.isNull():
                        try:
                            rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                        except Exception:
                            rgb = raw.postprocess(half_size=True, use_auto_wb=True)
                        h, w, ch = rgb.shape
                        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()

                    if qimg is not None and not qimg.isNull():
                        return _scale_qimage_to_thumb_target(qimg)
            except Exception:
                pass

            # Fallback to Windows Imaging Component for camera RAWs (e.g. Nikon Z9 High Efficiency)
            try:
                from src.imaging.image_loader import extract_wic_thumbnail

                wic_img = extract_wic_thumbnail(self.file_path, THUMB_MAX_DIM)
                if wic_img is not None and not wic_img.isNull():
                    return wic_img
            except Exception:
                pass

        # For 16-bit/float TIFFs or CMYK files where QImageReader can clip or miss profiles,
        # check after QImageReader read and apply QColorSpace -> sRGB conversion cleanly.
        reader = QImageReader(str(self.file_path))
        reader.setDecideFormatFromContent(True)
        reader.setAutoTransform(True)
        orig_size = reader.size()
        target_size: QSize | None = None
        if orig_size.isValid():
            target_size = compute_thumb_target_size(orig_size.width(), orig_size.height())
            if orig_size.width() > target_size.width() or orig_size.height() > target_size.height():
                # Decode at 2x target (capped at original) for fast libjpeg DCT + crisp SmoothTransformation
                decode_w = min(orig_size.width(), target_size.width() * 2)
                decode_h = min(orig_size.height(), target_size.height() * 2)
                reader.setScaledSize(QSize(decode_w, decode_h))

        qimg = reader.read()
        disk_trans = reader.transformation()
        del reader
        if not qimg.isNull():
            # Account for autoTransform swapping width/height on 90/270 rotations
            qimg = _scale_qimage_to_thumb_target(qimg)
            # Convert wide-gamut embedded ICC profiles (Display P3, Adobe RGB, ProPhoto) to sRGB
            try:
                if qimg.colorSpace().isValid():
                    from PySide6.QtGui import QColorSpace

                    srgb_cs = QColorSpace(QColorSpace.NamedColorSpace.SRgb)
                    if qimg.colorSpace() != srgb_cs:
                        qimg.convertToColorSpace(srgb_cs)
            except Exception:
                pass
            # Normalize 16-bit/float Qt formats cleanly to 8-bit RGB/RGBA for WebP caching
            if qimg.format() not in (
                QImage.Format_RGB32,
                QImage.Format_ARGB32,
                QImage.Format_ARGB32_Premultiplied,
                QImage.Format_RGB888,
                QImage.Format_RGBA8888,
            ):
                qimg = qimg.convertToFormat(
                    QImage.Format_RGBA8888 if qimg.hasAlphaChannel() else QImage.Format_RGB888
                )
            # Reconcile disk EXIF transformation with self.orientation from catalog.db
            # Note: QImageReader with setAutoTransform(True) already applies disk EXIF orientation!
            disk_orient = 1
            if disk_trans == QImageIOHandler.Transformation.TransformationRotate90:
                disk_orient = 6
            elif disk_trans == QImageIOHandler.Transformation.TransformationRotate180:
                disk_orient = 3
            elif disk_trans == QImageIOHandler.Transformation.TransformationRotate270:
                disk_orient = 8

            orient_to_angle = {1: 0, 6: 90, 3: 180, 8: 270}
            target_orient = int(self.orientation or 1)

            # Reconcile disk EXIF transformation with catalog orientation:
            # 1. If catalog orientation is default 1 (un-enriched) and metadata_dirty is 0,
            #    the auto-transformed image is already oriented properly by EXIF. Never rotate backwards!
            # 2. Only apply delta_angle if:
            #    - target_orient is an explicit non-default orientation (3, 6, 8) differing from disk, OR
            #    - metadata_dirty is 1 (user explicitly modified orientation in app).
            if target_orient != disk_orient:
                if self.metadata_dirty == 1 or target_orient in (3, 6, 8):
                    delta_angle = (
                        orient_to_angle.get(target_orient, 0)
                        - orient_to_angle.get(disk_orient, 0)
                    ) % 360
                    if delta_angle != 0:
                        rot_transform = QTransform().rotate(delta_angle)
                        qimg = qimg.transformed(rot_transform, Qt.SmoothTransformation)

            # Proactively reconcile catalog orientation if it was un-enriched default 1
            if disk_orient != 1 and target_orient == 1 and self.metadata_dirty == 0:
                try:
                    with self.engine.write_lock:
                        conn = self.engine.catalog_conn()
                        conn.execute(
                            "UPDATE media SET orientation = ? WHERE id = ? AND metadata_dirty = 0;",
                            (disk_orient, self.media_id),
                        )
                        conn.commit()
                except Exception:
                    pass

            return _scale_qimage_to_thumb_target(qimg)

        # Fallback via Pillow for CMYK, 16-bit/float TIFF, or uncommon formats
        try:
            from src.imaging.image_loader import (
                convert_icc_to_srgb,
                is_pil_true_animation,
                normalize_pil_bit_depth,
            )

            with Image.open(self.file_path) as pil_img:
                if is_pil_true_animation(pil_img):
                    try:
                        pil_img.seek(0)
                    except Exception:
                        pass
                    pil_img = pil_img.copy()
                else:
                    pil_img = ImageOps.exif_transpose(pil_img)
                pil_img = normalize_pil_bit_depth(pil_img)
                pil_img = convert_icc_to_srgb(pil_img)
                has_alpha = (pil_img.mode in ("RGBA", "LA", "PA")) or (
                    pil_img.mode == "P" and "transparency" in pil_img.info
                )
                pil_img = pil_img.convert("RGBA" if has_alpha else "RGB")
                target_sz = compute_thumb_target_size(pil_img.width, pil_img.height)
                if pil_img.width > target_sz.width() or pil_img.height > target_sz.height():
                    pil_img.thumbnail((target_sz.width(), target_sz.height()), Image.Resampling.BILINEAR)
                raw_bytes = pil_img.tobytes("raw", pil_img.mode)
                stride = (4 if pil_img.mode == "RGBA" else 3) * pil_img.width
                fmt = (
                    QImage.Format_RGBA8888
                    if pil_img.mode == "RGBA"
                    else QImage.Format_RGB888
                )
                return QImage(
                    raw_bytes, pil_img.width, pil_img.height, stride, fmt
                ).copy()
        except Exception:
            pass

        # Fallback for RAW files named with .tiff/.tif or unhandled formats via rawpy and WIC
        try:
            import rawpy

            with rawpy.imread(str(self.file_path)) as raw:
                try:
                    rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                except Exception:
                    rgb = raw.postprocess(half_size=True, use_auto_wb=True)
                h, w, ch = rgb.shape
                qimg = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
                return _scale_qimage_to_thumb_target(qimg)
        except Exception:
            pass

        if Path(self.file_path).suffix.lower() not in {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".gif"}:
            try:
                from src.imaging.image_loader import extract_wic_thumbnail

                return extract_wic_thumbnail(self.file_path, THUMB_MAX_DIM)
            except Exception:
                return None
        return None

    def _decode_video_thumbnail(self) -> QImage | None:
        """Samples a non-dark frame at 15% -> 50% -> 1000ms, respects orientation, and composites a perforated filmstrip."""
        import cv2
        try:
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
        except Exception:
            pass

        cap = cv2.VideoCapture(str(self.file_path))
        if not cap.isOpened():
            return None
        try:
            cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = float(cap.get(cv2.CAP_PROP_FPS))
            duration_ms = (total_frames / fps) * 1000.0 if fps > 0 else 0.0

            good_frame = None
            for ratio in (0.15, 0.50):
                if self.cancel_flag.is_set:
                    return None
                seek_ms = int(duration_ms * ratio) if duration_ms > 1000 else 0
                cap.set(cv2.CAP_PROP_POS_MSEC, seek_ms)
                ret, frame = cap.read()
                if ret and not is_frame_too_dark(frame):
                    good_frame = frame
                    break

            if good_frame is None and not self.cancel_flag.is_set:
                cap.set(cv2.CAP_PROP_POS_MSEC, 1000 if duration_ms > 1000 else 0)
                ret, frame = cap.read()
                if ret and frame is not None:
                    good_frame = frame

            if good_frame is None:
                return None

            # Reconcile frame rotation with orientation metadata if OpenCV did not auto-rotate
            target_orient = int(self.orientation or 1)
            if target_orient == 1 or good_frame.shape[1] > good_frame.shape[0]:
                detected_orient = _extract_mp4_orientation(self.file_path)
                if detected_orient != 1:
                    target_orient = detected_orient

            if target_orient in (5, 6, 7, 8) and good_frame.shape[1] > good_frame.shape[0]:
                if target_orient in (5, 6):
                    good_frame = cv2.rotate(good_frame, cv2.ROTATE_90_CLOCKWISE)
                elif target_orient in (7, 8):
                    good_frame = cv2.rotate(good_frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
            elif target_orient == 3:
                good_frame = cv2.rotate(good_frame, cv2.ROTATE_180)

            rgb = cv2.cvtColor(good_frame, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            bytes_per_line = ch * w
            frame_qimg = QImage(
                rgb.data, w, h, bytes_per_line, QImage.Format_RGB888
            ).copy()
            return create_filmstrip_for_qimage(frame_qimg, target_size=THUMB_MAX_DIM)
        finally:
            cap.release()


def decode_local_still_thumbnail_and_cache(
    engine: DualDatabaseEngine,
    thumb_repo: ThumbnailRepository,
    media_id: int,
    file_path: str | Path,
    mtime: int,
    *,
    orientation: int = 1,
    persist_signature: bool = True,
    upsert_signature: bool = True,
) -> tuple[bytes, tuple[int, int, int, int, float, bytes, int, float] | None] | None:
    """
    Decode a local non-cloud-only still image using the shared 384px thumbnail path,
    persist its WebP thumbnail in `thumbnails.db`, and optionally compute/persist its
    visual signature tuple. Strictly returns `None` for cloud-only, missing, or
    non-regular files without opening them.
    """
    import stat

    from src.utils.scan_logger import clear_active_decode, record_active_decode

    p = Path(file_path)
    try:
        st = os.stat(p, follow_symlinks=False)
    except OSError:
        return None
    if is_cloud_only_stat(st):
        return None
    if not stat.S_ISREG(st.st_mode):
        return None

    decoded_from_disk = False
    try:
        helper = ThumbnailDecodeWorker(
            engine,
            int(media_id),
            p,
            int(mtime or 0),
            is_video=False,
            orientation=int(orientation or 1),
            skip_cache_lookup=True,
        )
        record_active_decode("IdleLocalCatchUp", p)
        decoded_from_disk = True
        qimg = helper._decode_image_thumbnail()
    except Exception:
        return None
    finally:
        if decoded_from_disk:
            clear_active_decode()

    if qimg is None or qimg.isNull():
        return None

    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.WriteOnly)
    qimg.save(buffer, "WEBP", THUMB_WEBP_QUALITY)
    buffer.close()
    webp_bytes = bytes(byte_array.data())
    if not webp_bytes:
        return None

    thumb_repo.put_webp_blob(
        int(media_id),
        webp_bytes,
        int(mtime or 0),
        width=qimg.width(),
        height=qimg.height(),
    )

    sig_tuple: tuple[int, int, int, int, float, bytes, int, float] | None = None
    if persist_signature:
        try:
            from src.core.duplicate_finder import (
                compute_color_mask_from_qimage,
                compute_signatures_from_qimage,
            )
            from src.core.screenshot_detector import compute_doc_screen_score

            sig = compute_signatures_from_qimage(qimg)
            if sig is not None:
                phash64, dhash64, sharpness, lab_haar = sig
                color_mask = compute_color_mask_from_qimage(qimg)
                doc_score = -1.0
                try:
                    rgb_q = (
                        qimg
                        if qimg.format() == QImage.Format.Format_RGB888
                        else qimg.convertToFormat(QImage.Format.Format_RGB888)
                    )
                    qw, qh, qbpl = rgb_q.width(), rgb_q.height(), rgb_q.bytesPerLine()
                    raw_q = bytes(rgb_q.constBits())
                    if len(raw_q) >= qh * qbpl and qw >= 16 and qh >= 16:
                        import numpy as np

                        arr_rgb = (
                            np.frombuffer(raw_q, dtype=np.uint8)[: qh * qbpl]
                            .reshape((qh, qbpl))[:, : qw * 3]
                            .reshape((qh, qw, 3))
                        )
                        doc_score = compute_doc_screen_score(arr_rgb)
                except Exception:
                    doc_score = -1.0
                sig_tuple = (
                    int(media_id),
                    int(mtime or 0),
                    phash64,
                    dhash64,
                    sharpness,
                    lab_haar,
                    color_mask,
                    doc_score,
                )
                if upsert_signature:
                    thumb_repo.upsert_signatures_batch([sig_tuple])
        except Exception:
            sig_tuple = None

    return (webp_bytes, sig_tuple)
