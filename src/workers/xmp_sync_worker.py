"""
Background XMP & EXIF Metadata Synchronization Daemon (src/workers/xmp_sync_worker.py).
Drains `metadata_dirty = 1` rows from catalog.db and writes WLPG-compliant XMP
(lr:hierarchicalSubject, MicrosoftPhoto:LastKeywordXMP, dc:subject, xmp:Rating,
dc:description, exif:DateTimeOriginal, tiff:Orientation, and static-image MP:RegionInfo)
losslessly without re-encoding image pixel data.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSettings, QThreadPool, QTimer, Signal

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository
from src.utils.paths import is_cloud_only_file, is_cloud_only_stat
from src.utils.xmp_parser import (
    PNG_SIGNATURE,
    PNG_XMP_KEYWORD,
    _parse_iso_or_exif_datetime,
    extract_png_xmp_packet,
    extract_webp_xmp_packet,
    find_existing_xmp_sidecar,
    parse_xmp_packet_bytes,
    read_xmp_from_file,
    resolve_xmp_sidecar_write_path,
    transform_box_raw_to_display,
)
from src.utils.xmp_writer import (
    EXIF_HEADER,
    MPF_HEADER,
    NS,
    XMP_HEADER,
    _MANAGED_XMP_TAGS,
    _extract_jpeg_xmp_packet,
    _extract_xmp_xml_slice,
    _format_xmp_gps_coordinate,
    _inject_xmp_and_exif_into_jpeg_lossless,
    _inject_xmp_into_png_lossless,
    _inject_xmp_into_webp_lossless,
    _patch_exif_datetime_in_tiff_header,
    _patch_exif_orientation_in_tiff_header,
    _patch_mpf_app2_payload,
    _rating_to_microsoft_percent,
    _safe_atomic_replace,
    _webp_canvas_from_bitstream,
    build_wlpg_xmp_packet,
    merge_wlpg_xmp_packet,
)

logger = logging.getLogger(__name__)

from src.imaging.image_loader import RAW_DOT_EXT_SET as _LOADER_RAW_EXT_SET

JPEG_EXT_SET: frozenset[str] = frozenset({".jpg", ".jpeg", ".jfif"})
PNG_EXT_SET: frozenset[str] = frozenset({".png"})
WEBP_EXT_SET: frozenset[str] = frozenset({".webp"})
# Formats that receive lossless in-file XMP embedding (zero sidecars)
EMBEDDED_EXT_SET: frozenset[str] = JPEG_EXT_SET | PNG_EXT_SET | WEBP_EXT_SET
RAW_EXT_SET: frozenset[str] = frozenset(
    _LOADER_RAW_EXT_SET
    | {
        ".dng", ".raf", ".cr2", ".cr3", ".crw", ".nef", ".arw", ".orf", ".ori",
        ".rw2", ".rwl", ".pef", ".srw", ".3fr", ".iiq", ".kdc", ".mrw", ".nrw",
        ".sr2", ".srf", ".x3f", ".gpr",
    }
)
CATALOG_ONLY_EXT_SET: frozenset[str] = frozenset(
    {
        ".bmp", ".gif", ".heic", ".heif", ".avif", ".jxl", ".jxr", ".wdp", ".hdp",
        ".tif", ".tiff", ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".wmv",
        ".flv", ".webm", ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg",
        ".asf", ".mod",
    }
)
METADATA_WRITE_RAW_SIDECARS_KEY = "metadata/write_raw_sidecars"


def get_write_raw_sidecars_enabled() -> bool:
    """Returns whether opt-in .xmp sidecar creation for Camera RAW files is enabled (default False)."""
    try:
        return bool(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
                METADATA_WRITE_RAW_SIDECARS_KEY, False, type=bool
            )
        )
    except Exception:
        return False


def is_writable_media_ext(
    ext_or_filename: str,
    *,
    allow_raw_sidecars: bool = False,
    exiftool_available: bool | None = None,
) -> bool:
    """Returns True if the extension is eligible for disk metadata write-back under WLPG policy."""
    raw = str(ext_or_filename or "").strip().lower()
    if not raw:
        return False
    if "." in raw:
        suffix = "." + raw.rsplit(".", 1)[-1]
    else:
        suffix = "." + raw
    if suffix in EMBEDDED_EXT_SET:
        return True
    from src.core.exiftool_service import EXIFTOOL_WRITABLE_EXTS, ExifToolService

    et_avail = ExifToolService.is_available() if exiftool_available is None else bool(exiftool_available)
    if et_avail and suffix in EXIFTOOL_WRITABLE_EXTS:
        return True
    if suffix in RAW_EXT_SET:
        return bool(allow_raw_sidecars)
    return False


def _is_video_file_locked(file_path: Path, active_viewer_video_path: Path | str | None = None) -> bool:
    """Return True if a video file is currently open in the viewer or locked on disk."""
    if active_viewer_video_path:
        try:
            if os.path.normcase(os.path.normpath(str(file_path))) == os.path.normcase(
                os.path.normpath(str(active_viewer_video_path))
            ):
                return True
        except Exception:
            pass
    try:
        with open(file_path, "r+b"):
            return False
    except (PermissionError, OSError):
        return True


def has_writable_user_metadata(media_detail: dict[str, Any]) -> bool:
    """Returns True only if at least one user-authored metadata field is non-empty.

    Prevents creating brand-new empty boilerplate .xmp sidecars containing only default
    Rating=0 / Orientation=1 and empty RDF containers.
    """
    if int(media_detail.get("rating") or 0) > 0:
        return True
    if bool(media_detail.get("is_rejected")) or int(media_detail.get("rating") or 0) == -1:
        return True
    if str(media_detail.get("caption") or "").strip():
        return True
    if str(media_detail.get("author") or "").strip():
        return True
    if str(media_detail.get("location_name") or "").strip():
        return True
    if media_detail.get("lat") is not None and media_detail.get("lon") is not None:
        return True
    raw_tags = media_detail.get("tags")
    if isinstance(raw_tags, list) and len(raw_tags) > 0:
        return True
    hier_tags = media_detail.get("hierarchical_tags")
    if isinstance(hier_tags, list) and len(hier_tags) > 0:
        return True
    if not bool(media_detail.get("is_video")):
        for p in media_detail.get("people") or ():
            if not p.get("is_unconfirmed") and str(p.get("name") or "").strip():
                return True
    return False


_RECENTLY_WRITTEN: dict[str, tuple[int, int, float]] = {}  # normpath -> (size, mtime, write_timestamp)
_RECENTLY_WRITTEN_LOCK = threading.Lock()
_CONFLICT_SKIPPED: dict[int, tuple[int, int]] = {}  # media_id -> (disk_mtime_int, disk_size)
_CONFLICT_SKIPPED_LOCK = threading.Lock()
_TRANSIENT_FAILURE_COUNTS: dict[int, int] = {}  # media_id -> consecutive transient failure count
_TRANSIENT_FAILURE_LOCK = threading.Lock()
_MAX_TRANSIENT_RETRIES = 3
_EXTERNAL_MTIME_TOLERANCE_SECS = 2.0


def get_conflict_skipped_entries() -> dict[int, tuple[int, int]]:
    """Returns a snapshot of media IDs skipped this session due to external file modification."""
    with _CONFLICT_SKIPPED_LOCK:
        return dict(_CONFLICT_SKIPPED)


def clear_conflict_skipped_entries() -> None:
    """Clears the in-session external-modification conflict cache."""
    with _CONFLICT_SKIPPED_LOCK:
        _CONFLICT_SKIPPED.clear()
    with _TRANSIENT_FAILURE_LOCK:
        _TRANSIENT_FAILURE_COUNTS.clear()


def record_recently_written(file_path: Path | str, size: int, mtime: int) -> None:
    """Records that a file was written by the metadata sync daemon to prevent watcher loops."""
    norm = os.path.normcase(os.path.normpath(str(file_path)))
    now = time.time()
    with _RECENTLY_WRITTEN_LOCK:
        _RECENTLY_WRITTEN[norm] = (size, mtime, now)
        for k, (_, _, ts) in list(_RECENTLY_WRITTEN.items()):
            if now - ts > 30.0:
                _RECENTLY_WRITTEN.pop(k, None)


def is_recently_written(
    file_path: Path | str,
    size: int | None = None,
    mtime: int | None = None,
    window_secs: float = 5.0,
) -> bool:
    """Checks whether a file was written by the sync daemon within the last window_secs."""
    norm = os.path.normcase(os.path.normpath(str(file_path)))
    with _RECENTLY_WRITTEN_LOCK:
        entry = _RECENTLY_WRITTEN.get(norm)
        if entry is None:
            return False
        rec_size, rec_mtime, ts = entry
        if time.time() - ts > window_secs:
            return False
        if size is not None and rec_size != size:
            return False
        if mtime is not None and rec_mtime != mtime:
            return False
        return True


def _resolve_sidecar_write_path(file_path: Path) -> Path:
    """
    Returns the target `.xmp` sidecar path for opt-in Camera RAW metadata writes.
    Delegates to `resolve_xmp_sidecar_write_path()` so existing `<stem>.xmp` or
    `<filename>.xmp` sidecars are updated in place and new sidecars default to `<stem>.xmp`.
    """
    return resolve_xmp_sidecar_write_path(file_path)


def _sync_single_media_item(
    media_detail: dict[str, Any],
    engine: DualDatabaseEngine | None = None,
    *,
    write_raw_sidecars: bool | None = None,
    active_video_path: Path | str | None = None,
) -> int | None:
    """
    Synchronizes metadata for a single media item losslessly under WLPG-clean format policy:
    - JPEG (.jpg/.jpeg): in-file APP1 XMP/EXIF embedding ONLY (never creates .jpg.xmp sidecars).
    - PNG (iTXt) / WebP (RIFF "XMP "): lossless in-file embedding ONLY (never sidecars).
    - Tier-2 (HEIC/AVIF/JXL/TIFF/DNG/MP4/MOV/M4V): in-file via ExifTool ONLY when ExifTool is available.
    - BMP/GIF/AVI/MKV/WMV (and Tier-2 when ExifTool unavailable): catalog-only (NEVER creates .xmp sidecars).
    - Camera RAW: writes .xmp sidecar ONLY when `write_raw_sidecars=True` AND either a sidecar
      already exists on disk or `has_writable_user_metadata()` is True.
    Preserves original filesystem mtime via os.utime and updates catalog.db.
    Returns preserved mtime (int epoch seconds) on success, or None if skipped/missing.
    """
    from src.core.exiftool_service import EXIFTOOL_WRITABLE_EXTS, ExifToolService, get_exiftool_service

    # Never write back un-enriched Stage-1 photo stubs or offline/missing rows.
    if int(media_detail.get("is_video") or 0) == 0 and media_detail.get("width") is None:
        return None
    if int(media_detail.get("is_missing") or 0) == 1 or int(media_detail.get("volume_offline") or 0) == 1:
        return None
    folder_path = media_detail.get("folder_path")
    filename = media_detail.get("filename")
    if not folder_path or not filename:
        return None

    file_path = Path(folder_path) / filename
    suffix = file_path.suffix.lower()
    is_vid = bool(media_detail.get("is_video"))
    et_avail = ExifToolService.is_available()
    is_tier2_exiftool = et_avail and (suffix in EXIFTOOL_WRITABLE_EXTS)

    # Catalog-only formats & videos (when not Tier-2 ExifTool-writable) never get sidecars or in-file writes
    if not is_tier2_exiftool and (is_vid or (suffix not in EMBEDDED_EXT_SET and suffix not in RAW_EXT_SET)):
        if engine is not None and "id" in media_detail:
            CatalogRepository(engine).mark_media_clean([int(media_detail["id"])])
        return None

    allow_raw = get_write_raw_sidecars_enabled() if write_raw_sidecars is None else bool(write_raw_sidecars)
    if not is_tier2_exiftool and suffix in RAW_EXT_SET and not allow_raw:
        return None

    if not file_path.exists() or not file_path.is_file():
        return None

    try:
        stat_res = file_path.stat(follow_symlinks=False)
        if is_cloud_only_stat(stat_res):
            return None
        orig_atime = stat_res.st_atime
        orig_mtime = stat_res.st_mtime
        cur_size = int(stat_res.st_size)
    except OSError:
        return None

    # External-modification conflict detection: do not overwrite files edited outside EPG
    cat_mtime = float(media_detail.get("mtime") or 0)
    cat_size = int(media_detail.get("size") or 0)
    if cat_mtime > 0 and cat_size > 0:
        size_changed = cur_size != cat_size
        mtime_changed = abs(orig_mtime - cat_mtime) > _EXTERNAL_MTIME_TOLERANCE_SECS
        if size_changed or mtime_changed:
            mid_val = int(media_detail.get("id") or 0)
            sig = (int(orig_mtime), cur_size)
            with _CONFLICT_SKIPPED_LOCK:
                already_logged = mid_val > 0 and _CONFLICT_SKIPPED.get(mid_val) == sig
                if mid_val > 0:
                    _CONFLICT_SKIPPED[mid_val] = sig
            if not already_logged:
                logger.warning(
                    "Skipping metadata write-back for %s (modified externally: disk mtime=%d/size=%d vs catalog mtime=%d/size=%d)",
                    file_path,
                    int(orig_mtime),
                    cur_size,
                    int(cat_mtime),
                    cat_size,
                )
            return None

    orientation = int(media_detail.get("orientation") or 1)
    if media_detail.get("width") is None and orientation == 1 and suffix in JPEG_EXT_SET:
        try:
            from PIL import Image

            with Image.open(file_path) as _im:
                _disk_ori = int(_im.getexif().get(0x0112) or 1)
            if _disk_ori in (2, 3, 4, 5, 6, 7, 8):
                orientation = _disk_ori
                media_detail = dict(media_detail)
                media_detail["orientation"] = orientation
        except Exception:
            pass

    ok = False
    if is_tier2_exiftool:
        if is_vid or suffix in {".mp4", ".mov", ".m4v"}:
            if _is_video_file_locked(file_path, active_video_path):
                logger.debug("Skipping locked video metadata write-back (retry later): %s", file_path)
                return None
        ok = get_exiftool_service().write_metadata(
            file_path,
            media_detail,
            preserve_mtime=True,
            is_video=is_vid,
        )
        if not ok:
            logger.warning("ExifTool in-file write failed for %s (skipping without sidecar fallback)", file_path)
            return None
    elif suffix in RAW_EXT_SET:
        # Camera RAW (opt-in only): write to .xmp sidecar, NEVER modify RAW container directly
        sidecar = _resolve_sidecar_write_path(file_path)
        sidecar_exists = sidecar.is_file()
        if not sidecar_exists and not has_writable_user_metadata(media_detail):
            # Hard empty-sidecar guard: never create a brand-new boilerplate .xmp file
            return None
        existing_xmp: bytes | None = None
        if sidecar_exists and not is_cloud_only_file(sidecar):
            try:
                existing_xmp = sidecar.read_bytes()
            except OSError:
                existing_xmp = None
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        sidecar_tmp = sidecar.with_suffix(sidecar.suffix + ".tmp_xmp")
        sidecar_tmp.write_bytes(xmp_packet)
        ok = _safe_atomic_replace(sidecar_tmp, sidecar)
        record_recently_written(sidecar, len(xmp_packet), int(time.time()))
    elif suffix in PNG_EXT_SET or suffix in WEBP_EXT_SET:
        # PNG iTXt / WebP "XMP " chunk: lossless in-file ONLY; never fall back to sidecars
        is_png = suffix in PNG_EXT_SET
        try:
            with open(file_path, "rb") as _fh:
                head12 = _fh.read(12)
        except OSError:
            return None
        valid = head12[:8] == PNG_SIGNATURE if is_png else (head12[:4] == b"RIFF" and head12[8:12] == b"WEBP")
        if not valid:
            logger.warning("Skipping metadata write-back for corrupt or misnamed %s: %s", suffix, file_path)
            return None
        existing_xmp = extract_png_xmp_packet(file_path) if is_png else extract_webp_xmp_packet(file_path)
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        try:
            ok = (
                _inject_xmp_into_png_lossless(file_path, xmp_packet)
                if is_png
                else _inject_xmp_into_webp_lossless(file_path, xmp_packet)
            )
        except Exception:
            logger.warning("Lossless %s XMP embedding failed: %s", suffix, file_path, exc_info=True)
            ok = False
        if not ok:
            logger.warning("Skipping %s metadata write-back (invalid structure): %s", suffix, file_path)
            return None
    else:
        # JPEG: embed losslessly in-file ONLY; never fall back to creating .jpg.xmp sidecars
        try:
            with open(file_path, "rb") as _fh:
                magic = _fh.read(2)
        except OSError:
            return None
        if magic != b"\xff\xd8":
            logger.warning(
                "Skipping JPEG metadata write-back for corrupt or misnamed file (missing SOI): %s",
                file_path,
            )
            return None
        existing_xmp = _extract_jpeg_xmp_packet(file_path)
        xmp_packet = merge_wlpg_xmp_packet(existing_xmp, media_detail)
        if len(XMP_HEADER + xmp_packet) + 2 > 65535:
            logger.warning(
                "Skipping JPEG metadata write-back (XMP packet exceeds 64 KiB APP1 limit): %s",
                file_path,
            )
            return None
        ok = _inject_xmp_and_exif_into_jpeg_lossless(
            file_path,
            xmp_packet,
            orientation,
            date_taken=media_detail.get("date_taken"),
        )

    if ok:
        try:
            os.utime(file_path, (orig_atime, orig_mtime))
        except OSError:
            pass
        try:
            cur_st = os.stat(file_path)
            new_size = int(cur_st.st_size)
            orig_mtime_int = int(cur_st.st_mtime)
        except OSError:
            orig_mtime_int = int(orig_mtime)
            new_size = int(media_detail.get("size") or 0)

        record_recently_written(file_path, new_size, orig_mtime_int)

        if engine is not None and "id" in media_detail:
            repo = CatalogRepository(engine)
            repo.mark_media_clean([int(media_detail["id"])], {int(media_detail["id"]): orig_mtime_int})
            with engine.write_lock:
                conn = engine.catalog_conn()
                conn.execute(
                    "UPDATE media SET size = ?, mtime = ? WHERE id = ?;",
                    (new_size, orig_mtime_int, int(media_detail["id"])),
                )
                conn.commit()
        return orig_mtime_int
    return None


def write_metadata_lossless(
    media_detail: dict[str, Any],
    *,
    write_raw_sidecars: bool | None = None,
) -> int | None:
    """
    Writes XMP and EXIF metadata for `media_detail` back to disk losslessly.
    Preserves original filesystem mtime via os.utime.
    Returns the file mtime (int epoch seconds) on success, or None if skipped/missing.
    """
    return _sync_single_media_item(media_detail, write_raw_sidecars=write_raw_sidecars)


def write_date_taken_directly(
    engine: DualDatabaseEngine,
    media_ids: Sequence[int],
    *,
    write_metadata: bool = True,
    update_file_mtime: bool = False,
) -> tuple[int, int]:
    """
    Targeted direct date write for selected media IDs without unpausing MetadataSyncDaemon.
    When write_metadata=False and update_file_mtime=True, skips EXIF/XMP writes and only
    updates filesystem mtime and catalog.db media.mtime.
    Returns (written_count, catalog_only_count).
    """
    written_count = 0
    catalog_only_count = 0
    repo = CatalogRepository(engine)
    for raw_id in media_ids:
        mid = int(raw_id)
        try:
            detail = repo.get_media_detail(mid)
        except KeyError:
            continue
        item = dict(detail)
        if write_metadata:
            if int(item.get("is_video") or 0) == 0 and item.get("width") is None:
                item["width"] = 0
            res_mtime = _sync_single_media_item(item, engine=engine)
            if res_mtime is not None:
                written_count += 1
            else:
                catalog_only_count += 1
        else:
            catalog_only_count += 1

        if update_file_mtime and item.get("date_taken") is not None:
            folder_path = item.get("folder_path")
            filename = item.get("filename")
            if folder_path and filename:
                file_path = Path(folder_path) / str(filename)
                if file_path.is_file() and not is_cloud_only_file(file_path):
                    new_ts = int(item["date_taken"])
                    if new_ts < 0:
                        logger.debug(
                            "Skipping os.utime for pre-1970 date_taken (%s) on %s",
                            new_ts,
                            file_path,
                        )
                    else:
                        try:
                            os.utime(file_path, (new_ts, new_ts))
                            st = os.stat(file_path)
                            new_mtime_int = int(st.st_mtime)
                            new_size = int(st.st_size)
                            record_recently_written(file_path, new_size, new_mtime_int)
                            with engine.write_lock:
                                conn = engine.catalog_conn()
                                conn.execute(
                                    "UPDATE media SET mtime = ?, size = ? WHERE id = ?;",
                                    (new_mtime_int, new_size, mid),
                                )
                                conn.commit()
                        except (OSError, ValueError, OverflowError):
                            logger.warning("Failed to update file mtime for %s", file_path, exc_info=True)
    return written_count, catalog_only_count


class _AsyncFlushSignals(QObject):
    batch_synced = Signal(list)
    sync_error = Signal(int, str)
    finished = Signal(bool)


class _AsyncFlushWorker(QRunnable):
    """
    Background worker that runs a single metadata flush batch on a worker thread.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        batch_limit: int,
        signals: _AsyncFlushSignals,
        stop_requested: threading.Event | None = None,
        write_raw_sidecars: bool = False,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.batch_limit = batch_limit
        self.signals = signals
        self.stop_requested = stop_requested
        self.write_raw_sidecars = bool(write_raw_sidecars)
        self.skipped_conflicts: int = 0

    def run(self) -> None:
        has_more = False
        try:
            repo = CatalogRepository(self.engine)
            dirty_items = repo.fetch_dirty_media_batch(
                limit=self.batch_limit, write_raw_sidecars=self.write_raw_sidecars
            )
            if not dirty_items:
                return

            has_more = len(dirty_items) >= self.batch_limit
            synced_ids: list[int] = []
            updated_mtimes: dict[int, int] = {}
            updated_sizes: dict[int, int] = {}

            from src.imaging.recipe_persistence import compute_file_sig, file_sig_matches

            for item in dirty_items:
                if self.stop_requested and self.stop_requested.is_set():
                    has_more = False
                    break
                mid = int(item["id"])
                if int(item.get("is_video") or 0) == 0 and item.get("width") is None:
                    continue
                if int(item.get("is_missing") or 0) == 1 or int(item.get("volume_offline") or 0) == 1:
                    continue
                with _TRANSIENT_FAILURE_LOCK:
                    if _TRANSIENT_FAILURE_COUNTS.get(mid, 0) >= _MAX_TRANSIENT_RETRIES:
                        continue
                fp = item.get("folder_path")
                fn = item.get("filename")
                fpath = (Path(fp) / fn) if (fp and fn) else None
                if fpath is not None:
                    try:
                        _st = fpath.stat(follow_symlinks=False)
                        _sig = (int(_st.st_mtime), int(_st.st_size))
                        with _CONFLICT_SKIPPED_LOCK:
                            if _CONFLICT_SKIPPED.get(mid) == _sig:
                                self.skipped_conflicts += 1
                                continue
                    except OSError:
                        pass
                pre_recipe: str | None = None
                pre_sig_matched = False
                if fpath is not None:
                    try:
                        pre_recipe, pre_sig = repo.get_media_recipe(mid)
                        if pre_recipe and file_sig_matches(fpath, pre_sig):
                            pre_sig_matched = True
                    except Exception:
                        pass
                try:
                    new_mtime = write_metadata_lossless(
                        item, write_raw_sidecars=self.write_raw_sidecars
                    )
                    if new_mtime is not None:
                        with _TRANSIENT_FAILURE_LOCK:
                            _TRANSIENT_FAILURE_COUNTS.pop(mid, None)
                        synced_ids.append(mid)
                        updated_mtimes[mid] = new_mtime
                        if fpath is not None:
                            try:
                                updated_sizes[mid] = int(
                                    fpath.stat(follow_symlinks=False).st_size
                                )
                                if pre_sig_matched and pre_recipe is not None:
                                    new_sig = compute_file_sig(fpath)
                                    if new_sig is not None:
                                        repo.set_media_recipe(mid, pre_recipe, new_sig)
                            except OSError:
                                pass
                except Exception as exc:
                    with _TRANSIENT_FAILURE_LOCK:
                        fail_count = _TRANSIENT_FAILURE_COUNTS.get(mid, 0) + 1
                        _TRANSIENT_FAILURE_COUNTS[mid] = fail_count
                    logger.warning(
                        "Transient XMP write failure for media_id=%s (attempt %d/%d): %s",
                        mid,
                        fail_count,
                        _MAX_TRANSIENT_RETRIES,
                        exc,
                    )
                    self.signals.sync_error.emit(mid, str(exc))

            if synced_ids:
                repo.mark_media_clean(synced_ids, updated_mtimes, updated_sizes)
                self.signals.batch_synced.emit(synced_ids)
            elif dirty_items:
                has_more = False
        except Exception as exc:
            has_more = False
            try:
                self.signals.sync_error.emit(0, str(exc))
            except RuntimeError:
                pass
        finally:
            self.engine.close_thread_connections()
            try:
                self.signals.finished.emit(has_more)
            except RuntimeError:
                pass


class MetadataSyncDaemon(QObject):
    """
    Background worker daemon that polls catalog.db for metadata_dirty = 1 rows
    and writes XMP/EXIF back to disk without blocking the UI thread.
    """

    batch_synced = Signal(list)       # list[int] of synced media_ids
    sync_error = Signal(int, str)     # media_id, error_message

    def __init__(
        self,
        engine: DualDatabaseEngine,
        poll_interval_ms: int = 1500,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.repo = CatalogRepository(engine)
        self.poll_interval_ms = poll_interval_ms
        self._running = False
        self._paused = False
        self._write_raw_sidecars = get_write_raw_sidecars_enabled()
        self.stop_requested = threading.Event()
        self._lock = threading.Lock()
        self._is_flushing = False
        self._active_flush_worker: _AsyncFlushWorker | None = None
        self._timer: QTimer | None = None
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(1)

    def is_paused(self) -> bool:
        """Returns whether background file write-back is currently paused (Safe Mode)."""
        return self._paused

    def set_paused(self, paused: bool) -> None:
        """Pauses or resumes background file write-back."""
        self._paused = bool(paused)

    def write_raw_sidecars_enabled(self) -> bool:
        """Returns whether opt-in .xmp sidecar writes for Camera RAW files are enabled."""
        return self._write_raw_sidecars

    def set_write_raw_sidecars(self, enabled: bool) -> None:
        """Enables or disables opt-in .xmp sidecar writes for Camera RAW files."""
        self._write_raw_sidecars = bool(enabled)

    def notify_dirty(self) -> None:
        """Wakes the daemon to sync dirty metadata rows immediately if running and not paused."""
        if not self._running or self._paused or self._is_flushing or self.stop_requested.is_set():
            return
        QTimer.singleShot(0, self._on_timer_tick)

    def start(self) -> None:
        self._running = True
        self.stop_requested.clear()
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setInterval(self.poll_interval_ms)
            self._timer.timeout.connect(self._on_timer_tick)
        self._timer.start()

    def stop(self, timeout_ms: int = 800) -> None:
        self._running = False
        self.stop_requested.set()
        if self._timer is not None and self._timer.isActive():
            self._timer.stop()
        self._thread_pool.clear()
        self._thread_pool.waitForDone(max(0, int(timeout_ms)))

    def _on_timer_tick(self) -> None:
        if not self._running or self._is_flushing or self._paused or self.stop_requested.is_set():
            return
        self._is_flushing = True
        signals = _AsyncFlushSignals(self)
        signals.batch_synced.connect(self.batch_synced.emit)
        signals.sync_error.connect(self.sync_error.emit)
        signals.finished.connect(self._on_flush_finished)
        worker = _AsyncFlushWorker(
            self.engine,
            batch_limit=25,
            signals=signals,
            stop_requested=self.stop_requested,
            write_raw_sidecars=self._write_raw_sidecars,
        )
        worker.setAutoDelete(False)
        self._active_flush_worker = worker
        self._thread_pool.start(worker)

    def _on_flush_finished(self, has_more: bool = False) -> None:
        self._is_flushing = False
        w = getattr(self, "_active_flush_worker", None)
        self._active_flush_worker = None
        if w is not None:
            try:
                w.signals.deleteLater()
            except RuntimeError:
                pass
        if has_more and self._running and not self._paused and not self.stop_requested.is_set():
            QTimer.singleShot(50, self._on_timer_tick)

    def flush_now(self, batch_limit: int = 100, force: bool = False) -> int:
        """
        Synchronously drains dirty metadata items (up to batch_limit per pass until clean).
        If paused and not force, returns 0 immediately without modifying files.
        Returns total number of media items synced to disk.
        """
        if self._paused and not force:
            return 0
        total_synced = 0
        with self._lock:
            while True:
                dirty_items = self.repo.fetch_dirty_media_batch(
                    limit=batch_limit, write_raw_sidecars=self._write_raw_sidecars
                )
                if not dirty_items:
                    break

                synced_ids: list[int] = []
                updated_mtimes: dict[int, int] = {}

                for item in dirty_items:
                    mid = int(item["id"])
                    try:
                        new_mtime = write_metadata_lossless(
                            item, write_raw_sidecars=self._write_raw_sidecars
                        )
                        if new_mtime is not None:
                            synced_ids.append(mid)
                            updated_mtimes[mid] = new_mtime
                    except Exception as exc:
                        self.sync_error.emit(mid, str(exc))
                        # Still mark clean or skip to avoid infinite tight loop on read-only file
                        synced_ids.append(mid)

                if synced_ids:
                    self.repo.mark_media_clean(synced_ids, updated_mtimes)
                    total_synced += len(synced_ids)
                    self.batch_synced.emit(synced_ids)

                if len(dirty_items) < batch_limit:
                    break
        return total_synced

