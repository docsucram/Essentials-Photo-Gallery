"""
Export dialog, 1-click preset submenu helper, and background resize/export worker
for Essentials Photo Gallery.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QImage, QIntValidator
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.core.export_presets import (
    BUILTIN_EXPORT_PRESETS,
    ExportPreset,
    delete_user_export_preset,
    get_all_export_presets,
    load_user_export_presets,
    migrate_legacy_qsettings_presets,
    save_user_export_preset,
)
from src.core.filename_template import NamingRuleSet, render_filename_stem
from src.ui.filename_template_widget import build_metadata_token_menu, insert_token_at_cursor
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import (
    build_combobox_qss,
    get_theme_tokens,
    is_dark_theme,
    resolve_chevron_svg_url,
    scrollbar_qss,
)
from src.utils.export_metadata import (
    EXPORT_META_ALL_WITH_CATALOG,
    EXPORT_META_FILE_ONLY,
    EXPORT_META_NO_GPS_WITH_CATALOG,
    EXPORT_META_STRIP_ALL,
    VALID_EXPORT_METADATA_MODES,
    build_sanitized_export_exif,
    embed_export_xmp,
    normalize_export_metadata_mode,
)

_LAST_METADATA_MODE_KEY = "export/last_metadata_mode"
_LAST_INCLUDE_PEOPLE_KEY = "export/last_include_people"

_LEGACY_SETTINGS_KEY = "resize/custom_presets"
_MIGRATED_FLAG_KEY = "resize/presets_migrated_v1"
CLIPBOARD_MAX_DIM_KEY = "export/clipboard_max_dim"
_CUSTOM_SENTINEL = "__custom__"
_QUICK_EDGE_PILLS = (1024, 1920, 3840)
_ZIP_STORED_EXTS = frozenset({".jpg", ".jpeg", ".webp"})


def get_clipboard_max_dim() -> int:
    """Read the default longest-edge cap for Copy Resized to Clipboard (clamped 256..4096)."""
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    try:
        raw = int(settings.value(CLIPBOARD_MAX_DIM_KEY, 1920))
    except (TypeError, ValueError):
        raw = 1920
    return max(256, min(4096, raw))


def copy_resized_image_to_clipboard(
    file_path: Path | str,
    *,
    max_dim: int | None = None,
    in_memory_image: Image.Image | None = None,
) -> tuple[int, int] | None:
    """Resize an image (EXIF-transposed, metadata-stripped, never upscaled) onto the clipboard.

    Returns ``(out_w, out_h)`` on success, or ``None`` if the file is missing, unreadable,
    or a OneDrive cloud-only placeholder (without hydrating it).
    """
    from src.utils.paths import is_cloud_only_stat

    cap = get_clipboard_max_dim() if max_dim is None else max(256, min(4096, int(max_dim)))
    if in_memory_image is not None:
        img = in_memory_image.copy()
    else:
        src = Path(file_path)
        if not src.exists():
            return None
        try:
            if is_cloud_only_stat(src.stat()):
                return None
        except OSError:
            return None
        try:
            with Image.open(src) as opened:
                img = ImageOps.exif_transpose(opened).copy()
        except Exception:
            return None

    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    target_mode = "RGBA" if has_alpha else "RGB"
    if img.mode != target_mode:
        img = img.convert(target_mode)

    src_w, src_h = img.size
    out_w, out_h, _ = compute_resize_target(
        src_w, src_h, mode="long_edge", max_dim=cap, no_upscale=True
    )
    if (out_w, out_h) != (src_w, src_h):
        img = img.resize((out_w, out_h), Image.Resampling.LANCZOS)

    data = img.tobytes("raw", target_mode)
    qfmt = QImage.Format.Format_RGBA8888 if target_mode == "RGBA" else QImage.Format.Format_RGB888
    bpl = out_w * (4 if target_mode == "RGBA" else 3)
    qimg = QImage(data, out_w, out_h, bpl, qfmt).copy()
    if qimg.isNull():
        return None
    cb = QApplication.clipboard()
    if cb is None:
        return None
    cb.setImage(qimg)
    return (out_w, out_h)


def copy_selection_resized_to_clipboard(
    mw: Any,
    media_ids: Sequence[int] | None = None,
    *,
    in_memory_image: Image.Image | None = None,
) -> tuple[int, int] | None:
    """Validate selection on *mw*, copy resized photo to clipboard, and show status feedback."""
    from src.utils.paths import is_cloud_only_stat

    def _notify(msg: str, ms: int = 4000) -> None:
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(msg, ms)

    target_ids = list(media_ids) if media_ids is not None else []
    if not target_ids and hasattr(mw, "_is_active_lazy_view") and mw._is_active_lazy_view("_media_viewer"):
        cur_mid = getattr(mw.media_viewer, "current_media_id", None)
        if cur_mid is not None:
            target_ids = [int(cur_mid)]
        if in_memory_image is None and getattr(mw.media_viewer, "is_dirty", False):
            in_memory_image = getattr(mw.media_viewer, "current_pil_image", None)
    if not target_ids:
        target_ids = list(mw.grid_view.selected_media_ids() or getattr(mw, "_selected_ids", ()))
    if len(target_ids) != 1:
        _notify("Select a single photo to copy resized to clipboard.")
        return None
    detail = mw.catalog_repo.get_media_detail(int(target_ids[0])) if getattr(mw, "catalog_repo", None) else None
    if not detail:
        _notify("Photo details unavailable.")
        return None
    if bool(detail.get("is_video")):
        _notify("Copy resized to clipboard is only available for photos, not videos.")
        return None
    fpath = Path(detail["folder_path"]) / str(detail["filename"])
    if not fpath.exists():
        _notify("Photo is offline or missing on disk.")
        return None
    if in_memory_image is None:
        try:
            if is_cloud_only_stat(fpath.stat()):
                _notify("Photo is cloud-only (OneDrive placeholder) — download it first.")
                return None
        except OSError:
            _notify("Photo is offline or inaccessible.")
            return None
    dims = copy_resized_image_to_clipboard(fpath, in_memory_image=in_memory_image)
    if dims is None:
        _notify("Could not copy resized photo to clipboard.")
        return None
    _notify(f"✓ Copied resized photo to clipboard ({dims[0]} × {dims[1]})")
    return dims


def _default_zip_name() -> str:
    return f"Export_{datetime.date.today().isoformat()}.zip"


def _sanitize_zip_filename(raw_name: str) -> str:
    name = (raw_name or "").strip()
    if not name:
        name = _default_zip_name()
    name = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" .")
    if not name:
        name = _default_zip_name()
    if not name.lower().endswith(".zip"):
        name = f"{name}.zip"
    return name


def _resolve_unique_zip_path(out_dir: Path, zip_name: str) -> Path:
    clean = _sanitize_zip_filename(zip_name)
    base_stem = clean[:-4] if clean.lower().endswith(".zip") else clean
    target = out_dir / f"{base_stem}.zip"
    if not target.exists():
        return target
    idx = 2
    while (out_dir / f"{base_stem}_{idx}.zip").exists():
        idx += 1
    return out_dir / f"{base_stem}_{idx}.zip"


def _package_files_into_zip(files: Sequence[Path], out_dir: Path, zip_name: str) -> Path:
    """Atomically write *files* into a unique ``.zip`` archive inside *out_dir*."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = _resolve_unique_zip_path(out_dir, zip_name)
    tmp_path = out_dir / f".__epg_zip_{os.getpid()}_{uuid.uuid4().hex[:8]}.zip.tmp"
    try:
        with zipfile.ZipFile(tmp_path, mode="w") as zf:
            for fpath in files:
                if not fpath.is_file():
                    continue
                comp = (
                    zipfile.ZIP_STORED
                    if fpath.suffix.lower() in _ZIP_STORED_EXTS
                    else zipfile.ZIP_DEFLATED
                )
                zf.write(fpath, arcname=fpath.name, compress_type=comp)
        os.replace(tmp_path, target)
        return target
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _export_batch_with_optional_zip(
    file_paths: Sequence[Path],
    out_dir: Path,
    *,
    zip_output: bool = False,
    zip_name: str = "",
    progress_cb: Callable[[int, int], None] | None = None,
    resize_enabled: bool = True,
    mode: str = "long_edge",
    max_dim: int = 1024,
    target_w: int = 1024,
    target_h: int = 768,
    percent: int = 50,
    lock_aspect: bool = True,
    center_crop: bool = False,
    no_upscale: bool = True,
    out_format: str = "same",
    quality: int = 88,
    strip_metadata: bool | None = None,
    metadata_mode: str | None = None,
    include_people_metadata: bool = False,
    naming_pattern: str = "auto",
    in_memory_image: Image.Image | None = None,
    metadata_map: dict[str, dict[str, Any]] | None = None,
    naming_case: str = "keep",
    naming_spaces: str = "keep",
    naming_find: str = "",
    naming_replace: str = "",
    naming_seq_start: int = 1,
    naming_seq_digits: int = 3,
) -> list[Path]:
    """Run batch export into *out_dir*, optionally staging and packing into a ``.zip`` archive."""
    out_dir.mkdir(parents=True, exist_ok=True)
    staging_dir: Path | None = None
    work_dir = out_dir
    if zip_output:
        staging_dir = Path(tempfile.mkdtemp(prefix=".__epg_zip_", dir=str(out_dir)))
        work_dir = staging_dir

    meta_map = metadata_map or {}
    generated: list[Path] = []
    total = len(file_paths)
    try:
        for i, src in enumerate(file_paths):
            try:
                mem_img = in_memory_image if (i == 0 and total == 1) else None
                out_path = _process_single_resize(
                    src,
                    work_dir,
                    resize_enabled=resize_enabled,
                    mode=mode,
                    max_dim=max_dim,
                    target_w=target_w,
                    target_h=target_h,
                    percent=percent,
                    lock_aspect=lock_aspect,
                    center_crop=center_crop,
                    no_upscale=no_upscale,
                    out_format=out_format,
                    quality=quality,
                    strip_metadata=strip_metadata,
                    metadata_mode=metadata_mode,
                    include_people_metadata=include_people_metadata,
                    naming_pattern=naming_pattern,
                    in_memory_image=mem_img,
                    seq_index=i,
                    file_meta=meta_map.get(str(src).lower()),
                    naming_case=naming_case,
                    naming_spaces=naming_spaces,
                    naming_find=naming_find,
                    naming_replace=naming_replace,
                    naming_seq_start=naming_seq_start,
                    naming_seq_digits=naming_seq_digits,
                )
                if out_path is not None:
                    generated.append(out_path)
            except Exception:
                pass
            if progress_cb is not None:
                progress_cb(i + 1, total)

        if zip_output:
            if not generated:
                return []
            return [_package_files_into_zip(generated, out_dir, zip_name)]
        return generated
    finally:
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)


def _resolve_dialog_is_dark(parent: QWidget | None = None, is_dark: bool | None = None) -> bool:
    if is_dark is not None:
        return bool(is_dark)
    for cand in (parent, parent.window() if parent is not None else None):
        if cand is not None:
            if hasattr(cand, "_is_dark"):
                return bool(cand._is_dark)
            if getattr(cand, "current_theme", None) is not None:
                return is_dark_theme(cand.current_theme)
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    return is_dark_theme(str(settings.value("theme", "wlpg_aero") or ""))


def _apply_dialog_dark_titlebar(dlg: QWidget, is_dark: bool) -> None:
    """Apply Windows DWM dark titlebar immediately and on the next event-loop tick."""
    try:
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(dlg, bool(is_dark))
        QTimer.singleShot(0, lambda d=dlg, dark=bool(is_dark): apply_windows_dark_titlebar(d, dark))
    except Exception:
        pass


def compute_resize_target(
    src_w: int,
    src_h: int,
    mode: str = "long_edge",
    max_dim: int = 1024,
    target_w: int = 1024,
    target_h: int = 768,
    percent: int = 50,
    lock_aspect: bool = True,
    center_crop: bool = False,
    no_upscale: bool = True,
) -> tuple[int, int, bool]:
    """Compute (out_w, out_h, use_center_crop) for the given source dimensions and resize settings."""
    src_w = max(1, int(src_w))
    src_h = max(1, int(src_h))

    if mode == "percent":
        pct = max(1, min(100, int(percent))) if no_upscale else max(1, int(percent))
        scale = pct / 100.0
        return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False

    if mode == "exact":
        tw = max(1, int(target_w))
        th = max(1, int(target_h))
        if no_upscale and src_w <= tw and src_h <= th:
            return src_w, src_h, False
        if not lock_aspect and center_crop:
            return tw, th, True
        if lock_aspect:
            scale = min(tw / float(src_w), th / float(src_h))
            if no_upscale and scale >= 1.0:
                return src_w, src_h, False
            return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False
        if no_upscale:
            return min(src_w, tw), min(src_h, th), False
        return tw, th, False

    # Default: "long_edge"
    md = max(1, int(max_dim))
    cur_max = max(src_w, src_h)
    if no_upscale and cur_max <= md:
        return src_w, src_h, False
    scale = md / float(cur_max)
    return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale))), False


def _estimate_resized_file_bytes(out_w: int, out_h: int, fmt_ext: str, quality: int) -> int:
    """Estimate output file size in bytes for live UI preview."""
    px = max(1, int(out_w) * int(out_h))
    ext = fmt_ext.lower()
    if ext == ".png":
        return int(px * 1.8)
    q_norm = max(0.1, min(1.0, float(quality) / 100.0))
    jpeg_bpp = 0.12 + 1.85 * (q_norm**2.2)
    if ext == ".webp":
        return int(px * jpeg_bpp * 0.72)
    return int(px * jpeg_bpp)


def _format_bytes_human(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"~{num_bytes} B"
    kb = num_bytes / 1024.0
    if kb < 1024.0:
        return f"~{int(round(kb))} KB"
    return f"~{kb / 1024.0:.1f} MB"


def _resolve_output_format_and_ext(src_ext: str, out_format: str) -> tuple[str, str]:
    fmt_key = (out_format or "same").lower()
    if fmt_key == "jpeg":
        return "JPEG", ".jpg"
    if fmt_key == "webp":
        return "WEBP", ".webp"
    if fmt_key == "png":
        return "PNG", ".png"

    ext = (src_ext or ".jpg").lower()
    if ext in (".jpg", ".jpeg"):
        return "JPEG", src_ext or ".jpg"
    if ext == ".webp":
        return "WEBP", ".webp"
    if ext == ".png":
        return "PNG", ".png"
    return "JPEG", ".jpg"


def _fetch_catalog_metadata_map(
    parent: QWidget | None,
    file_paths: Sequence[Path],
) -> dict[str, dict[str, Any]]:
    """Batched folder-grouped catalog metadata lookup for exported files keyed by normalized path."""
    repo = getattr(parent, "catalog_repo", None)
    if repo is None or not file_paths:
        return {}
    meta_map: dict[str, dict[str, Any]] = {}
    try:
        conn = repo.engine.catalog_conn()
        # Group requested files by lowercase parent directory.
        by_folder: dict[str, list[Path]] = {}
        for p in file_paths:
            by_folder.setdefault(str(p.parent).lower(), []).append(p)

        folder_keys = list(by_folder.keys())
        folder_id_by_path: dict[str, int] = {}
        for i in range(0, len(folder_keys), 500):
            chunk = folder_keys[i : i + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT id, path FROM folders WHERE LOWER(path) IN ({placeholders});",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                folder_id_by_path[str(r["path"]).lower()] = int(r["id"])

        for fkey, paths_in_folder in by_folder.items():
            fid = folder_id_by_path.get(fkey)
            if fid is None:
                continue
            name_to_paths: dict[str, list[Path]] = {}
            for p in paths_in_folder:
                name_to_paths.setdefault(p.name.lower(), []).append(p)
            fnames = [p.name for p in paths_in_folder]
            for i in range(0, len(fnames), 500):
                chunk = fnames[i : i + 500]
                chunk_lower = [fn.lower() for fn in chunk]
                placeholders = ",".join("?" for _ in chunk_lower)
                rows = conn.execute(
                    f"""
                    SELECT m.*, f.path AS folder_path, f.name AS folder_name
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.folder_id = ? AND LOWER(m.filename) IN ({placeholders});
                    """,
                    (fid, *chunk_lower),
                ).fetchall()
                for r in rows:
                    row_dict = dict(r)
                    row_dict.setdefault("tags", [])
                    row_dict.setdefault("people", [])
                    fn_key = str(row_dict.get("filename") or "").lower()
                    for orig_p in name_to_paths.get(fn_key, ()):
                        meta_map[str(orig_p).lower()] = row_dict

        # Batch-fetch descriptive tags & confirmed people in 2 chunked IN (...) queries
        by_media_id: dict[int, list[dict[str, Any]]] = {}
        for row_dict in meta_map.values():
            mid_val = row_dict.get("id")
            if mid_val is not None:
                by_media_id.setdefault(int(mid_val), []).append(row_dict)

        media_ids = list(by_media_id.keys())
        for i in range(0, len(media_ids), 500):
            chunk = media_ids[i : i + 500]
            placeholders = ",".join("?" for _ in chunk)
            tag_rows = conn.execute(
                f"""
                SELECT mt.media_id, t.name, t.full_path
                FROM media_tags mt
                JOIN tags t ON t.id = mt.tag_id
                WHERE mt.media_id IN ({placeholders})
                ORDER BY t.full_path ASC;
                """,
                tuple(chunk),
            ).fetchall()
            for tr in tag_rows:
                tag_entry = {
                    "name": str(tr["name"] or ""),
                    "full_path": str(tr["full_path"] or tr["name"] or ""),
                }
                for rd in by_media_id.get(int(tr["media_id"]), ()):
                    rd["tags"].append(tag_entry)

            ppl_rows = conn.execute(
                f"""
                SELECT mp.media_id, mp.person_id, p.name, mp.rect_x, mp.rect_y, mp.rect_w, mp.rect_h
                FROM media_people mp
                JOIN people p ON p.id = mp.person_id
                WHERE mp.media_id IN ({placeholders}) AND COALESCE(mp.state, 1) = 1;
                """,
                tuple(chunk),
            ).fetchall()
            for pr in ppl_rows:
                ppl_entry = {
                    "person_id": int(pr["person_id"]),
                    "name": str(pr["name"] or ""),
                    "rect_x": float(pr["rect_x"] or 0.0),
                    "rect_y": float(pr["rect_y"] or 0.0),
                    "rect_w": float(pr["rect_w"] or 0.0),
                    "rect_h": float(pr["rect_h"] or 0.0),
                    "is_unconfirmed": False,
                }
                for rd in by_media_id.get(int(pr["media_id"]), ()):
                    rd["people"].append(ppl_entry)
    except Exception:
        return meta_map
    return meta_map


def _resolve_export_filename_stem(
    src: Path,
    *,
    naming_pattern: str = "auto",
    resize_enabled: bool = False,
    mode: str = "long_edge",
    out_w: int = 0,
    out_h: int = 0,
    ext: str = ".jpg",
    seq_index: int = 0,
    file_meta: dict[str, Any] | None = None,
    naming_case: str = "keep",
    naming_spaces: str = "keep",
    naming_find: str = "",
    naming_replace: str = "",
    naming_seq_start: int = 1,
    naming_seq_digits: int = 3,
) -> str:
    """Resolve the output filename stem for Export via the shared naming engine."""
    stem = src.stem
    pat = (naming_pattern or "auto").strip()
    size_tag = (
        f"{max(out_w, out_h)}px"
        if (resize_enabled and mode == "long_edge")
        else (f"{out_w}x{out_h}" if resize_enabled else "orig")
    )
    if pat in ("", "auto"):
        if resize_enabled:
            effective_pat = f"{{stem}}_{size_tag}"
        else:
            src_ext = (src.suffix or "").lower()
            effective_pat = "{stem}" if src_ext != ext.lower() else "{stem}_export"
    elif "{" not in pat or "}" not in pat:
        effective_pat = f"{{stem}}{pat}" if (pat.startswith("_") or pat.startswith("-")) else pat
    else:
        effective_pat = pat

    meta: dict[str, Any] = dict(file_meta) if file_meta else {}
    meta.setdefault("filename", src.name)
    meta.setdefault("folder_path", str(src.parent))
    meta.setdefault("folder_name", src.parent.name)
    if not meta.get("date_taken") and not meta.get("mtime"):
        try:
            if src.exists():
                meta["mtime"] = int(src.stat().st_mtime)
        except OSError:
            pass

    rules = NamingRuleSet(
        template=effective_pat,
        seq_start=max(0, int(naming_seq_start)),
        seq_digits=max(1, min(8, int(naming_seq_digits))),
        find_text=str(naming_find or ""),
        replace_text=str(naming_replace or ""),
        space_mode=str(naming_spaces or "keep"),
        case_mode=str(naming_case or "keep"),
    )
    resolved = render_filename_stem(
        meta,
        rules,
        seq_index=seq_index,
        size_tag=size_tag,
        out_w=out_w,
        out_h=out_h,
        sanitize_forbidden=True,
    )
    return resolved.strip() or f"{stem}_export"


def _process_single_resize(
    src: Path,
    out_dir: Path,
    *,
    resize_enabled: bool = True,
    mode: str = "long_edge",
    max_dim: int = 1024,
    target_w: int = 1024,
    target_h: int = 768,
    percent: int = 50,
    lock_aspect: bool = True,
    center_crop: bool = False,
    no_upscale: bool = True,
    out_format: str = "same",
    quality: int = 88,
    strip_metadata: bool | None = None,
    metadata_mode: str | None = None,
    include_people_metadata: bool = False,
    naming_pattern: str = "auto",
    in_memory_image: Image.Image | None = None,
    seq_index: int = 0,
    file_meta: dict[str, Any] | None = None,
    naming_case: str = "keep",
    naming_spaces: str = "keep",
    naming_find: str = "",
    naming_replace: str = "",
    naming_seq_start: int = 1,
    naming_seq_digits: int = 3,
) -> Path | None:
    """Resize/export one image (or in-memory rendered image) and write a non-destructive copy."""
    from src.imaging.image_loader import (
        RAW_DOT_EXT_SET,
        build_save_pil_image,
        decode_pil_to_srgb_and_alpha,
        decode_raw_to_srgb,
    )
    from src.utils.paths import is_cloud_only_stat

    eff_meta_mode = normalize_export_metadata_mode(
        metadata_mode, strip_metadata=strip_metadata
    )
    is_strip = eff_meta_mode == EXPORT_META_STRIP_ALL
    src_sfx = (src.suffix or "").lower()
    is_raw_src = src_sfx in RAW_DOT_EXT_SET

    source_exif: Any | None = None
    if in_memory_image is not None:
        img = in_memory_image.copy()
        if not is_strip and not is_raw_src and src.exists():
            try:
                if not is_cloud_only_stat(src.stat()):
                    with Image.open(src) as disk_img:
                        source_exif = disk_img.getexif() or None
            except Exception:
                source_exif = None
    else:
        if not src.exists():
            return None
        try:
            if is_cloud_only_stat(src.stat()):
                return None
        except OSError:
            return None
        if is_raw_src:
            rgb_raw = decode_raw_to_srgb(src)
            if rgb_raw is None:
                return None
            img = Image.fromarray(rgb_raw)
        else:
            with Image.open(src) as opened:
                if not is_strip:
                    try:
                        source_exif = opened.getexif() or None
                    except Exception:
                        source_exif = None
                rgb_arr, alpha_arr = decode_pil_to_srgb_and_alpha(opened)
                target_preview_ext = _resolve_output_format_and_ext(src_sfx or ".jpg", out_format)[1]
                img = build_save_pil_image(rgb_arr, alpha_arr, target_preview_ext)

    src_w, src_h = img.size
    if resize_enabled:
        out_w, out_h, use_crop = compute_resize_target(
            src_w,
            src_h,
            mode=mode,
            max_dim=max_dim,
            target_w=target_w,
            target_h=target_h,
            percent=percent,
            lock_aspect=lock_aspect,
            center_crop=center_crop,
            no_upscale=no_upscale,
        )
        if use_crop:
            res_img = ImageOps.fit(img, (out_w, out_h), method=Image.Resampling.LANCZOS)
        elif (out_w, out_h) != (src_w, src_h):
            res_img = img.resize((out_w, out_h), Image.Resampling.LANCZOS)
        else:
            res_img = img
    else:
        out_w, out_h = src_w, src_h
        res_img = img

    pil_fmt, ext = _resolve_output_format_and_ext(src.suffix or ".jpg", out_format)
    if pil_fmt == "JPEG" and res_img.mode not in ("RGB", "L"):
        res_img = res_img.convert("RGB")

    base_target_stem = _resolve_export_filename_stem(
        src,
        naming_pattern=naming_pattern,
        resize_enabled=resize_enabled,
        mode=mode,
        out_w=out_w,
        out_h=out_h,
        ext=ext,
        seq_index=seq_index,
        file_meta=file_meta,
        naming_case=naming_case,
        naming_spaces=naming_spaces,
        naming_find=naming_find,
        naming_replace=naming_replace,
        naming_seq_start=naming_seq_start,
        naming_seq_digits=naming_seq_digits,
    )

    target = out_dir / f"{base_target_stem}{ext}"
    if target.exists() or (src.exists() and target.resolve() == src.resolve()):
        c = 2
        while (out_dir / f"{base_target_stem}_{c}{ext}").exists():
            c += 1
        target = out_dir / f"{base_target_stem}_{c}{ext}"

    save_kwargs: dict[str, Any] = {"format": pil_fmt}
    if pil_fmt in ("JPEG", "WEBP"):
        save_kwargs["quality"] = max(1, min(100, int(quality)))
    if is_strip:
        for meta_key in ("exif", "XML:com.adobe.xmp", "xmp", "photoshop", "iptc"):
            res_img.info.pop(meta_key, None)
    else:
        exif_bytes = build_sanitized_export_exif(
            src,
            (out_w, out_h),
            eff_meta_mode,
            catalog_detail=file_meta,
            source_exif=source_exif,
        )
        if exif_bytes and pil_fmt in ("JPEG", "WEBP"):
            save_kwargs["exif"] = exif_bytes

    res_img.save(target, **save_kwargs)

    if not is_strip and pil_fmt in ("JPEG", "PNG", "WEBP"):
        embed_export_xmp(
            target,
            source_path=src if src.exists() else None,
            out_size=(out_w, out_h),
            metadata_mode=eff_meta_mode,
            catalog_detail=file_meta,
            include_people=bool(include_people_metadata),
        )
    return target


class _ResizeWorker(QThread):
    progress = Signal(int, int)  # current, total
    finished_batch = Signal(list)  # list[Path]

    def __init__(
        self,
        file_paths: list[Path],
        max_dim: int = 1024,
        out_dir: Path = Path("."),
        parent: QObject | None = None,
        *,
        resize_enabled: bool = True,
        mode: str = "long_edge",
        target_w: int = 1024,
        target_h: int = 768,
        percent: int = 50,
        lock_aspect: bool = True,
        center_crop: bool = False,
        no_upscale: bool = True,
        out_format: str = "same",
        quality: int = 88,
        strip_metadata: bool | None = None,
        metadata_mode: str | None = None,
        include_people_metadata: bool = False,
        naming_pattern: str = "auto",
        in_memory_image: Image.Image | None = None,
        metadata_map: dict[str, dict[str, Any]] | None = None,
        naming_case: str = "keep",
        naming_spaces: str = "keep",
        naming_find: str = "",
        naming_replace: str = "",
        naming_seq_start: int = 1,
        naming_seq_digits: int = 3,
        zip_output: bool = False,
        zip_name: str = "",
    ) -> None:
        super().__init__(parent)
        self.file_paths = file_paths
        self.max_dim = max_dim
        self.out_dir = out_dir
        self.resize_enabled = bool(resize_enabled)
        self.mode = mode
        self.target_w = target_w
        self.target_h = target_h
        self.percent = percent
        self.lock_aspect = lock_aspect
        self.center_crop = center_crop
        self.no_upscale = no_upscale
        self.out_format = out_format
        self.quality = quality
        self.metadata_mode = normalize_export_metadata_mode(
            metadata_mode, strip_metadata=strip_metadata
        )
        self.strip_metadata = self.metadata_mode == EXPORT_META_STRIP_ALL
        self.include_people_metadata = bool(include_people_metadata)
        self.naming_pattern = naming_pattern
        self.in_memory_image = in_memory_image
        self.metadata_map = metadata_map or {}
        self.naming_case = naming_case
        self.naming_spaces = naming_spaces
        self.naming_find = naming_find
        self.naming_replace = naming_replace
        self.naming_seq_start = naming_seq_start
        self.naming_seq_digits = naming_seq_digits
        self.zip_output = bool(zip_output)
        self.zip_name = str(zip_name or "")

    def run(self) -> None:
        try:
            generated = _export_batch_with_optional_zip(
                self.file_paths,
                self.out_dir,
                zip_output=self.zip_output,
                zip_name=self.zip_name,
                progress_cb=lambda cur, tot: self.progress.emit(cur, tot),
                resize_enabled=self.resize_enabled,
                mode=self.mode,
                max_dim=self.max_dim,
                target_w=self.target_w,
                target_h=self.target_h,
                percent=self.percent,
                lock_aspect=self.lock_aspect,
                center_crop=self.center_crop,
                no_upscale=self.no_upscale,
                out_format=self.out_format,
                quality=self.quality,
                strip_metadata=self.strip_metadata,
                metadata_mode=self.metadata_mode,
                include_people_metadata=self.include_people_metadata,
                naming_pattern=self.naming_pattern,
                in_memory_image=self.in_memory_image,
                metadata_map=self.metadata_map,
                naming_case=self.naming_case,
                naming_spaces=self.naming_spaces,
                naming_find=self.naming_find,
                naming_replace=self.naming_replace,
                naming_seq_start=self.naming_seq_start,
                naming_seq_digits=self.naming_seq_digits,
            )
        except Exception:
            generated = []
        self.finished_batch.emit(generated)


def _maybe_migrate_legacy_presets(presets_path: Path | str | None = None) -> None:
    """One-time migration from QSettings ``resize/custom_presets`` into ``export_presets.json``."""
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    if settings.value(_MIGRATED_FLAG_KEY, False, type=bool):
        return
    raw = settings.value(_LEGACY_SETTINGS_KEY, "")
    if raw:
        migrate_legacy_qsettings_presets(raw, presets_path=presets_path)
    settings.setValue(_MIGRATED_FLAG_KEY, True)


def _build_export_dialog_qss(tok: Any) -> str:
    inp_bg = tok.bg_card if tok.is_dark else "#FFFFFF"
    btn_bg = tok.bg_elevated if tok.is_dark else "#FFFFFF"
    radio_border = tok.border_strong or tok.border_subtle
    chevron_url = resolve_chevron_svg_url(tok.is_dark)
    return (
        f"""
        QDialog#ResizePhotoDialog {{
            background-color: {tok.bg_surface};
            color: {tok.text_primary};
        }}
        QDialog#ResizePhotoDialog QGroupBox {{
            border: 1px solid {tok.border_subtle};
            border-radius: 6px;
            margin-top: 9px;
            padding-top: 10px;
            color: {tok.text_primary};
            background: transparent;
            font-weight: 600;
        }}
        QDialog#ResizePhotoDialog QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 10px;
            padding: 0 5px;
            color: {tok.text_primary};
        }}
        QDialog#ResizePhotoDialog QLabel,
        QDialog#ResizePhotoDialog QCheckBox,
        QDialog#ResizePhotoDialog QRadioButton {{
            color: {tok.text_primary};
            background: transparent;
        }}
        QDialog#ResizePhotoDialog QRadioButton::indicator {{
            width: 14px;
            height: 14px;
            border-radius: 8px;
            border: 1.5px solid {radio_border};
            background-color: {inp_bg};
        }}
        QDialog#ResizePhotoDialog QRadioButton::indicator:hover {{
            border-color: {tok.accent};
        }}
        QDialog#ResizePhotoDialog QRadioButton::indicator:checked {{
            border: 1.5px solid {tok.accent};
            background-color: qradialgradient(
                cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5,
                stop: 0 {tok.accent},
                stop: 0.50 {tok.accent},
                stop: 0.56 {inp_bg},
                stop: 1 {inp_bg}
            );
        }}
        QDialog#ResizePhotoDialog QRadioButton::indicator:disabled {{
            border-color: {tok.border_subtle};
            background-color: {tok.bg_card};
        }}
        QDialog#ResizePhotoDialog QLineEdit {{
            background-color: {inp_bg};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: 4px;
            padding: 3px 6px;
        }}
        QDialog#ResizePhotoDialog QLineEdit:focus {{
            border-color: {tok.accent};
        }}
        QDialog#ResizePhotoDialog QLineEdit:disabled,
        QDialog#ResizePhotoDialog QLabel:disabled,
        QDialog#ResizePhotoDialog QCheckBox:disabled,
        QDialog#ResizePhotoDialog QRadioButton:disabled {{
            color: {tok.text_secondary};
        }}
        QDialog#ResizePhotoDialog QPushButton {{
            background-color: {btn_bg};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: 4px;
            padding: 4px 12px;
        }}
        QDialog#ResizePhotoDialog QPushButton:hover {{
            background-color: {tok.bg_hover};
            border-color: {tok.accent};
        }}
        QDialog#ResizePhotoDialog QPushButton:disabled {{
            background-color: {tok.bg_card};
            color: {tok.text_secondary};
            border: 1px solid {tok.border_subtle};
        }}
        QDialog#ResizePhotoDialog QPushButton[pill="true"] {{
            padding: 2px 8px;
            border-radius: 10px;
            font-size: 8.5pt;
        }}
        QDialog#ResizePhotoDialog QPushButton[pill="true"][active="true"] {{
            background-color: {tok.accent};
            color: {tok.text_on_accent};
            border-color: {tok.accent};
        }}
        QDialog#ResizePhotoDialog QPushButton#InsertMetaBtn {{
            padding: 4px 20px 4px 10px;
        }}
        QDialog#ResizePhotoDialog QPushButton#InsertMetaBtn::menu-indicator {{
            image: url({chevron_url});
            subcontrol-origin: padding;
            subcontrol-position: center right;
            right: 6px;
            width: 9px;
            height: 9px;
        }}
        QDialog#ResizePhotoDialog QProgressBar {{
            border: 1px solid {tok.border_subtle};
            border-radius: 5px;
            background-color: {tok.bg_card};
            color: {tok.text_primary};
            text-align: center;
            min-height: 18px;
        }}
        QDialog#ResizePhotoDialog QProgressBar::chunk {{
            background-color: {tok.accent};
            border-radius: 4px;
        }}
        """
        + build_combobox_qss(tok.is_dark)
        + scrollbar_qss(theme_name=tok.name)
    )


class _PercentLineEdit(QLineEdit):
    """Lightweight integer percentage input styled like sibling dimension QLineEdits."""

    valueChanged = Signal(int)

    def __init__(self, min_val: int = 10, max_val: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._min_val = int(min_val)
        self._max_val = int(max_val)
        self._value = max(self._min_val, min(self._max_val, 50))
        self._validator = QIntValidator(self._min_val, self._max_val, self)
        self.setValidator(self._validator)
        self.setText(str(self._value))
        self.textEdited.connect(self._on_text_edited)
        self.editingFinished.connect(self._commit_text)

    def _clamp(self, val: int) -> int:
        return max(self._min_val, min(self._max_val, int(val)))

    def setRange(self, lo: int, hi: int) -> None:
        self._min_val = int(lo)
        self._max_val = int(hi)
        self._validator.setRange(self._min_val, self._max_val)
        self.setValue(self._value)

    def value(self) -> int:
        raw = self.text().strip()
        if raw:
            try:
                return self._clamp(int(raw))
            except ValueError:
                pass
        return self._value

    def setValue(self, val: int) -> None:
        clamped = self._clamp(val)
        changed = clamped != self._value
        self._value = clamped
        self.setText(str(clamped))
        if changed and not self.signalsBlocked():
            self.valueChanged.emit(clamped)

    def _on_text_edited(self, text: str) -> None:
        raw = text.strip()
        if not raw:
            return
        try:
            parsed = int(raw)
        except ValueError:
            return
        if self._min_val <= parsed <= self._max_val and parsed != self._value:
            self._value = parsed
            self.valueChanged.emit(parsed)

    def _commit_text(self) -> None:
        self.setValue(self.value())


class _ResizeModeContainer(QGroupBox):
    """Photo Size group box retaining checked/toggled API compatibility."""

    toggled = Signal(bool)

    def __init__(self, title: str, parent_w: QWidget | None = None) -> None:
        super().__init__(title, parent_w)
        self._checked_state: bool = False

    def isChecked(self) -> bool:
        return self._checked_state

    def setChecked(self, checked: bool) -> None:
        new_v = bool(checked)
        if self._checked_state != new_v:
            self._checked_state = new_v
            if not self.signalsBlocked():
                self.toggled.emit(new_v)


class ResizePhotoDialog(QDialog):
    """
    Unified Export dialog for both Gallery batch export and Single Image View.
    Supports built-in and user-saved ExportPresets, Fit within (Long Edge),
    Exact W×H (with aspect lock and optional center-crop to fill), Percentage (%),
    live resolution/size readout, format/quality, metadata stripping, and safe naming.
    """

    _SETTINGS_KEY = _LEGACY_SETTINGS_KEY
    _session_state: dict[str, Any] | None = None

    def __init__(
        self,
        file_paths: Sequence[Path | str],
        parent: QWidget | None = None,
        *,
        in_memory_image: Image.Image | None = None,
        presets_path: Path | str | None = None,
        theme_name: str | None = None,
        zip_output: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self.file_paths = [Path(p) for p in file_paths]
        self._in_memory_image = in_memory_image
        self._presets_path = Path(presets_path) if presets_path is not None else None
        self._explicit_zip_output = zip_output
        self.generated_files: list[Path] = []
        self._updating_exact_inputs = False
        self._applying_preset = False

        _maybe_migrate_legacy_presets(self._presets_path)

        title_text = "Export" if len(self.file_paths) <= 1 else "Export Photos"
        self.setWindowTitle(title_text)
        self.setWindowIcon(make_wlpg_icon("gallery", 16))
        self.setMinimumWidth(500)

        # Probe single-image source dimensions for live preview
        self._single_src_size: tuple[int, int] | None = None
        if len(self.file_paths) == 1:
            if self._in_memory_image is not None:
                self._single_src_size = self._in_memory_image.size
            elif self.file_paths[0].exists():
                try:
                    from src.utils.paths import is_cloud_only_stat

                    if not is_cloud_only_stat(self.file_paths[0].stat()):
                        with Image.open(self.file_paths[0]) as im:
                            im_t = ImageOps.exif_transpose(im)
                            self._single_src_size = im_t.size
                except Exception:
                    self._single_src_size = None

        initial_dir = Path.home()
        for p in self.file_paths:
            if p.parent.exists():
                initial_dir = p.parent
                break

        self._user_presets: list[ExportPreset] = load_user_export_presets(self._presets_path)
        self._catalog_meta_map: dict[str, dict[str, Any]] = _fetch_catalog_metadata_map(parent, self.file_paths)

        if theme_name:
            tok = get_theme_tokens(theme_name, is_dark=is_dark_theme(theme_name))
        else:
            is_dark = _resolve_dialog_is_dark(parent)
            tok = get_theme_tokens(getattr(parent, "current_theme", None), is_dark=is_dark)
        self._is_dark = bool(tok.is_dark)
        self._tokens = tok
        self.setObjectName("ResizePhotoDialog")
        self.setStyleSheet(_build_export_dialog_qss(tok))

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(18, 16, 18, 16)
        vbox.setSpacing(10)

        # 1. Header + Subtitle
        lbl_title = QLabel(title_text, self)
        lbl_title.setFont(QFont("Segoe UI", 14, QFont.DemiBold))
        lbl_title.setProperty("uiRole", "heading")
        vbox.addWidget(lbl_title)

        n_files = len(self.file_paths)
        lbl_sub = QLabel(
            f"Exporting {n_files} {'photo' if n_files == 1 else 'photos'} — originals on disk are never modified.",
            self,
        )
        lbl_sub.setFont(QFont("Segoe UI", 8.5))
        lbl_sub.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
        vbox.addWidget(lbl_sub)

        # 2. Top Preset Bar (above group boxes)
        preset_bar = QHBoxLayout()
        preset_bar.setSpacing(6)
        lbl_preset = QLabel("Preset:", self)
        lbl_preset.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        preset_bar.addWidget(lbl_preset)

        self.cmb_preset = QComboBox(self)
        self.cmb_preset.setFont(QFont("Segoe UI", 9))
        self.cmb_size = self.cmb_preset  # Alias for callers inspecting cmb_size
        preset_bar.addWidget(self.cmb_preset, 1)

        self.btn_save_preset = QPushButton("Save…", self)
        self.btn_save_preset.setFont(QFont("Segoe UI", 8.5))
        self.btn_save_preset.setToolTip("Save the current export settings as a reusable preset")
        self.btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        preset_bar.addWidget(self.btn_save_preset)

        self.btn_delete_preset = QPushButton("Delete", self)
        self.btn_delete_preset.setFont(QFont("Segoe UI", 8.5))
        self.btn_delete_preset.setMinimumWidth(56)
        self.btn_delete_preset.setToolTip("Delete selected user preset")
        self.btn_delete_preset.clicked.connect(self._on_delete_preset_clicked)
        self.btn_delete_preset.setVisible(False)
        preset_bar.addWidget(self.btn_delete_preset)
        vbox.addLayout(preset_bar)

        # 3. Photo Size Group Box
        self.mode_group = _ResizeModeContainer("Photo Size", self)
        mode_layout = QVBoxLayout(self.mode_group)
        mode_layout.setSpacing(7)

        self.chk_resize_enabled = QCheckBox("Resize photo", self.mode_group)
        self.chk_resize_enabled.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        self.chk_resize_enabled.setChecked(False)
        mode_layout.addWidget(self.chk_resize_enabled)

        self._resize_options_box = QWidget(self.mode_group)
        opts_lay = QVBoxLayout(self._resize_options_box)
        opts_lay.setContentsMargins(18, 2, 0, 2)
        opts_lay.setSpacing(7)

        self.mode_btn_group = QButtonGroup(self)

        # Mode A: Fit within (Long Edge) + quick-pick pills
        row_long = QHBoxLayout()
        row_long.setSpacing(6)
        self.rb_mode_long_edge = QRadioButton("Fit within (Long Edge):", self._resize_options_box)
        self.rb_mode_long_edge.setChecked(True)
        self.mode_btn_group.addButton(self.rb_mode_long_edge)
        row_long.addWidget(self.rb_mode_long_edge)

        self.txt_dim = QLineEdit(self._resize_options_box)
        self.txt_dim.setValidator(QIntValidator(1, 99999, self))
        self.txt_dim.setText("1920")
        self.txt_dim.setFixedWidth(70)
        row_long.addWidget(self.txt_dim)
        row_long.addWidget(QLabel("px", self._resize_options_box))

        self._edge_pill_buttons: dict[int, QPushButton] = {}
        for px_val in _QUICK_EDGE_PILLS:
            pill = QPushButton(f"{px_val} px", self._resize_options_box)
            pill.setProperty("pill", True)
            pill.setProperty("active", False)
            pill.setCursor(Qt.PointingHandCursor)
            pill.clicked.connect(lambda _checked=False, v=px_val: self._on_edge_pill_clicked(v))
            self._edge_pill_buttons[px_val] = pill
            row_long.addWidget(pill)
        row_long.addStretch(1)
        opts_lay.addLayout(row_long)

        # Mode B: Exact W x H
        row_exact = QHBoxLayout()
        row_exact.setSpacing(6)
        self.rb_mode_exact = QRadioButton("Exact W × H:", self._resize_options_box)
        self.mode_btn_group.addButton(self.rb_mode_exact)
        row_exact.addWidget(self.rb_mode_exact)

        init_w = str(self._single_src_size[0]) if self._single_src_size else "1024"
        init_h = str(self._single_src_size[1]) if self._single_src_size else "768"
        self.txt_exact_w = QLineEdit(init_w, self._resize_options_box)
        self.txt_exact_w.setValidator(QIntValidator(1, 99999, self))
        self.txt_exact_w.setFixedWidth(68)
        self.txt_exact_h = QLineEdit(init_h, self._resize_options_box)
        self.txt_exact_h.setValidator(QIntValidator(1, 99999, self))
        self.txt_exact_h.setFixedWidth(68)
        row_exact.addWidget(self.txt_exact_w)
        row_exact.addWidget(QLabel("×", self._resize_options_box))
        row_exact.addWidget(self.txt_exact_h)
        row_exact.addWidget(QLabel("px", self._resize_options_box))
        row_exact.addStretch(1)
        opts_lay.addLayout(row_exact)

        row_exact_opts = QHBoxLayout()
        row_exact_opts.setContentsMargins(22, 0, 0, 0)
        self.chk_lock_aspect = QCheckBox("Lock aspect ratio", self._resize_options_box)
        self.chk_lock_aspect.setChecked(True)
        self.chk_center_crop = QCheckBox("Center-crop to fill", self._resize_options_box)
        self.chk_center_crop.setChecked(False)
        self.chk_center_crop.setEnabled(False)
        row_exact_opts.addWidget(self.chk_lock_aspect)
        row_exact_opts.addWidget(self.chk_center_crop)
        row_exact_opts.addStretch(1)
        opts_lay.addLayout(row_exact_opts)

        # Mode C: Percentage (%)
        row_pct = QHBoxLayout()
        row_pct.setSpacing(6)
        self.rb_mode_percent = QRadioButton("Percentage:", self._resize_options_box)
        self.mode_btn_group.addButton(self.rb_mode_percent)
        row_pct.addWidget(self.rb_mode_percent)

        self.spin_percent = _PercentLineEdit(10, 100, self._resize_options_box)
        self.spin_percent.setValue(50)
        self.spin_percent.setFixedWidth(60)
        row_pct.addWidget(self.spin_percent)
        row_pct.addWidget(QLabel("%", self._resize_options_box))
        row_pct.addStretch(1)
        opts_lay.addLayout(row_pct)

        self.chk_no_upscale = QCheckBox("Do not enlarge smaller photos", self._resize_options_box)
        self.chk_no_upscale.setChecked(True)
        opts_lay.addWidget(self.chk_no_upscale)

        self._resize_options_box.setVisible(False)
        mode_layout.addWidget(self._resize_options_box)
        vbox.addWidget(self.mode_group)

        # 4. Output Format, Quality & Privacy
        out_group = QGroupBox("Format && Privacy", self)
        out_grid = QGridLayout(out_group)
        out_grid.setHorizontalSpacing(10)
        out_grid.setVerticalSpacing(6)

        out_grid.addWidget(QLabel("Format:", out_group), 0, 0)
        self.cmb_format = QComboBox(out_group)
        self.cmb_format.addItem("Same as original", "same")
        self.cmb_format.addItem("JPEG", "jpeg")
        self.cmb_format.addItem("WebP", "webp")
        self.cmb_format.addItem("PNG", "png")
        out_grid.addWidget(self.cmb_format, 0, 1)

        out_grid.addWidget(QLabel("Quality:", out_group), 0, 2)
        q_row = QHBoxLayout()
        self.slider_quality = QSlider(Qt.Horizontal, out_group)
        self.slider_quality.setRange(50, 100)
        self.slider_quality.setValue(90)
        self.lbl_quality_val = QLabel("90%", out_group)
        self.lbl_quality_val.setFixedWidth(36)
        q_row.addWidget(self.slider_quality, 1)
        q_row.addWidget(self.lbl_quality_val)
        out_grid.addLayout(q_row, 0, 3)

        out_grid.addWidget(QLabel("Metadata:", out_group), 1, 0)
        self.cmb_metadata_mode = QComboBox(out_group)
        self.cmb_metadata_mode.addItem("Keep original file metadata only", EXPORT_META_FILE_ONLY)
        self.cmb_metadata_mode.addItem("All metadata (file + catalog)", EXPORT_META_ALL_WITH_CATALOG)
        self.cmb_metadata_mode.addItem("Camera & catalog (No GPS)", EXPORT_META_NO_GPS_WITH_CATALOG)
        self.cmb_metadata_mode.addItem("Strip all metadata (Privacy)", EXPORT_META_STRIP_ALL)
        out_grid.addWidget(self.cmb_metadata_mode, 1, 1, 1, 3)

        self._include_people_row = QWidget(out_group)
        ppl_lay = QHBoxLayout(self._include_people_row)
        ppl_lay.setContentsMargins(20, 0, 0, 0)
        ppl_lay.setSpacing(6)
        self.chk_include_people = QCheckBox("Include confirmed people tags", self._include_people_row)
        self.chk_include_people.setChecked(False)
        self.chk_include_people.setEnabled(False)
        ppl_lay.addWidget(self.chk_include_people)
        ppl_lay.addStretch(1)
        self._include_people_row.setVisible(False)
        out_grid.addWidget(self._include_people_row, 2, 0, 1, 4)

        self.chk_zip_output = QCheckBox("Package into a .zip archive", out_group)
        self.chk_zip_output.setChecked(bool(self._explicit_zip_output) if self._explicit_zip_output is not None else False)
        out_grid.addWidget(self.chk_zip_output, 5, 0, 1, 4)

        self._zip_name_row = QWidget(out_group)
        zip_lay = QHBoxLayout(self._zip_name_row)
        zip_lay.setContentsMargins(20, 0, 0, 0)
        zip_lay.setSpacing(6)
        zip_lay.addWidget(QLabel("Archive name:", self._zip_name_row))
        self.txt_zip_name = QLineEdit(_default_zip_name(), self._zip_name_row)
        self.txt_zip_name.setPlaceholderText(_default_zip_name())
        zip_lay.addWidget(self.txt_zip_name, 1)
        self._zip_name_row.setVisible(self.chk_zip_output.isChecked())
        out_grid.addWidget(self._zip_name_row, 6, 0, 1, 4)

        out_grid.addWidget(QLabel("File name:", out_group), 3, 0)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self.cmb_naming = QComboBox(out_group)
        self.cmb_naming.addItem("Auto (name + size / _export)", "auto")
        self.cmb_naming.addItem("name_export", "{stem}_export")
        self.cmb_naming.addItem("name_size (e.g. _1024px)", "{stem}_{size}")
        self.cmb_naming.addItem("name_web", "{stem}_web")
        self.cmb_naming.addItem("name_1024px", "{stem}_1024px")
        self.cmb_naming.addItem("name_edited", "{stem}_edited")
        self.cmb_naming.addItem("Keep original name", "{stem}")
        self.cmb_naming.addItem("Custom...", _CUSTOM_SENTINEL)
        name_row.addWidget(self.cmb_naming, 1)

        self.txt_naming_custom = QLineEdit(out_group)
        self.txt_naming_custom.setPlaceholderText("{stem}_{size}")
        self.txt_naming_custom.setToolTip("Combine text with metadata tokens such as {stem}, {date}, {camera}, {city}, {seq}, {size}")
        self.txt_naming_custom.setVisible(False)
        name_row.addWidget(self.txt_naming_custom, 1)
        out_grid.addLayout(name_row, 3, 1, 1, 3)

        # Custom naming controls (shown only when File name is set to Custom…)
        self._custom_naming_panel = QWidget(out_group)
        cn_grid = QGridLayout(self._custom_naming_panel)
        cn_grid.setContentsMargins(0, 4, 0, 0)
        cn_grid.setHorizontalSpacing(6)
        cn_grid.setVerticalSpacing(5)

        self.btn_insert_meta = QPushButton("+ Insert", self._custom_naming_panel)
        self.btn_insert_meta.setObjectName("InsertMetaBtn")
        self.btn_insert_meta.setCursor(Qt.PointingHandCursor)
        self._meta_menu = build_metadata_token_menu(
            self.btn_insert_meta,
            lambda token: insert_token_at_cursor(self.txt_naming_custom, token),
            include_export_tokens=True,
            is_dark=self._is_dark,
            theme_name=tok.name,
        )
        self.btn_insert_meta.setMenu(self._meta_menu)
        cn_grid.addWidget(self.btn_insert_meta, 0, 0)

        cn_grid.addWidget(QLabel("Case:", self._custom_naming_panel), 0, 1)
        self.cmb_naming_case = QComboBox(self._custom_naming_panel)
        self.cmb_naming_case.addItem("Keep", "keep")
        self.cmb_naming_case.addItem("lowercase", "lower")
        self.cmb_naming_case.addItem("UPPERCASE", "upper")
        self.cmb_naming_case.addItem("Title Case", "title")
        self.cmb_naming_case.addItem("Sentence case", "sentence")
        cn_grid.addWidget(self.cmb_naming_case, 0, 2)

        cn_grid.addWidget(QLabel("Spaces:", self._custom_naming_panel), 0, 3)
        self.cmb_naming_spaces = QComboBox(self._custom_naming_panel)
        self.cmb_naming_spaces.addItem("Keep", "keep")
        self.cmb_naming_spaces.addItem("Replace with _", "underscore")
        self.cmb_naming_spaces.addItem("Replace with -", "hyphen")
        self.cmb_naming_spaces.addItem("Remove all", "remove")
        self.cmb_naming_spaces.addItem("Collapse multiple", "collapse")
        cn_grid.addWidget(self.cmb_naming_spaces, 0, 4)

        fr_row = QHBoxLayout()
        fr_row.setSpacing(6)
        fr_row.addWidget(QLabel("Find:", self._custom_naming_panel))
        self.txt_naming_find = QLineEdit(self._custom_naming_panel)
        self.txt_naming_find.setPlaceholderText("Find text")
        fr_row.addWidget(self.txt_naming_find, 1)
        lbl_arrow = QLabel("→", self._custom_naming_panel)
        lbl_arrow.setAlignment(Qt.AlignCenter)
        fr_row.addWidget(lbl_arrow)
        self.txt_naming_replace = QLineEdit(self._custom_naming_panel)
        self.txt_naming_replace.setPlaceholderText("Replace with")
        fr_row.addWidget(self.txt_naming_replace, 1)
        cn_grid.addLayout(fr_row, 1, 0, 1, 5)

        self._custom_naming_panel.setVisible(False)
        out_grid.addWidget(self._custom_naming_panel, 4, 1, 1, 3)

        vbox.addWidget(out_group)

        # 5. Live Output Size Summary
        self.lbl_preview_summary = QLabel("", self)
        self.lbl_preview_summary.setProperty("uiRole", "muted")
        self.lbl_preview_summary.setWordWrap(True)
        self.lbl_preview_summary.setStyleSheet(
            f"color: {tok.text_secondary}; background: transparent; border: none; font-size: 9pt;"
        )
        vbox.addWidget(self.lbl_preview_summary)

        # 6. Save to folder: Path + Browse…
        lbl_save = QLabel("Save to folder:", self)
        lbl_save.setFont(QFont("Segoe UI", 9))
        vbox.addWidget(lbl_save)

        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self.txt_save_path = QLineEdit(str(initial_dir), self)
        self.txt_save_path.setFont(QFont("Segoe UI", 9))
        save_row.addWidget(self.txt_save_path, 1)

        self.btn_browse = QPushButton("Browse…", self)
        self.btn_browse.setFont(QFont("Segoe UI", 9))
        self.btn_browse.clicked.connect(self._on_browse_clicked)
        save_row.addWidget(self.btn_browse)
        vbox.addLayout(save_row)

        self.lbl_preview_filename = QLabel("", self)
        self.lbl_preview_filename.setProperty("uiRole", "muted")
        self.lbl_preview_filename.setWordWrap(True)
        self.lbl_preview_filename.setStyleSheet(
            f"color: {tok.text_secondary}; background: transparent; border: none; "
            "font-size: 9pt; font-style: italic;"
        )
        vbox.addWidget(self.lbl_preview_filename)

        # Progress bar (visible during batch export)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(18)
        self.progress_bar.setVisible(False)
        vbox.addWidget(self.progress_bar)

        # 7. Action Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setFont(QFont("Segoe UI", 9))
        self.btn_cancel.setMinimumWidth(84)
        self.btn_cancel.setFixedHeight(30)
        self.btn_cancel.clicked.connect(self.reject)

        export_label = "Export" if len(self.file_paths) <= 1 else f"Export {len(self.file_paths)} Photos"
        self.btn_resize = QPushButton(export_label, self)
        self.btn_resize.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        self.btn_resize.setDefault(True)
        self.btn_resize.setMinimumWidth(120)
        self.btn_resize.setFixedHeight(30)
        self.btn_resize.setStyleSheet(
            f"QPushButton {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border: none; border-radius: 5px; padding: 0 16px; }}"
            f"QPushButton:hover {{ background-color: {tok.accent_hover}; }}"
            f"QPushButton:disabled {{ background-color: {tok.bg_card}; color: {tok.text_secondary}; "
            f"border: 1px solid {tok.border_subtle}; }}"
        )
        self.btn_resize.clicked.connect(self._on_resize_clicked)

        btn_row.addWidget(self.btn_resize)
        btn_row.addWidget(self.btn_cancel)
        vbox.addLayout(btn_row)

        self._worker: _ResizeWorker | None = None

        # Populate presets & default to "Original Size (No Resize)"
        self._rebuild_presets_combo(select_id="original")

        # Wire signals
        self.cmb_preset.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.chk_resize_enabled.toggled.connect(self._on_resize_toggled)
        self.mode_group.toggled.connect(self._on_resize_toggled)
        self.txt_dim.textChanged.connect(self._on_dim_text_changed)
        self.rb_mode_long_edge.toggled.connect(self._on_mode_changed)
        self.rb_mode_exact.toggled.connect(self._on_mode_changed)
        self.rb_mode_percent.toggled.connect(self._on_mode_changed)
        self.txt_exact_w.textEdited.connect(self._on_exact_w_edited)
        self.txt_exact_h.textEdited.connect(self._on_exact_h_edited)
        self.chk_lock_aspect.toggled.connect(self._on_lock_aspect_toggled)
        self.chk_center_crop.toggled.connect(self._on_user_tweaked_setting)
        self.spin_percent.valueChanged.connect(self._on_user_tweaked_setting)
        self.chk_no_upscale.toggled.connect(self._on_user_tweaked_setting)
        self.cmb_format.currentIndexChanged.connect(self._on_format_or_quality_changed)
        self.slider_quality.valueChanged.connect(self._on_format_or_quality_changed)
        self.cmb_metadata_mode.currentIndexChanged.connect(self._on_metadata_mode_changed)
        self.chk_include_people.toggled.connect(self._on_user_tweaked_setting)
        self.chk_zip_output.toggled.connect(self._on_zip_output_toggled)
        self.txt_zip_name.textChanged.connect(self._on_user_tweaked_setting)
        self.cmb_naming.currentIndexChanged.connect(self._on_naming_combo_changed)
        self.txt_naming_custom.textChanged.connect(self._on_user_tweaked_setting)
        self.cmb_naming_case.currentIndexChanged.connect(self._on_user_tweaked_setting)
        self.cmb_naming_spaces.currentIndexChanged.connect(self._on_user_tweaked_setting)
        self.txt_naming_find.textChanged.connect(self._on_user_tweaked_setting)
        self.txt_naming_replace.textChanged.connect(self._on_user_tweaked_setting)

        self._restore_session_state()
        if self._explicit_zip_output is not None:
            self.chk_zip_output.blockSignals(True)
            self.chk_zip_output.setChecked(bool(self._explicit_zip_output))
            self.chk_zip_output.blockSignals(False)
            self._zip_name_row.setVisible(bool(self._explicit_zip_output))
        self._sync_mode_enabled_states()
        self._sync_edge_pill_styles()
        self._on_format_or_quality_changed(mark_custom=False)
        self._update_preview_summary()
        self.adjustSize()

    # ------------------------------------------------------------------
    # Preset Store & Combo Synchronization
    # ------------------------------------------------------------------
    def _rebuild_presets_combo(self, *, select_id: str | None = None, select_name: str | None = None) -> None:
        self._user_presets = load_user_export_presets(self._presets_path)
        self.cmb_preset.blockSignals(True)
        try:
            self.cmb_preset.clear()
            for preset in BUILTIN_EXPORT_PRESETS:
                self.cmb_preset.addItem(preset.name, preset)
            if self._user_presets:
                self.cmb_preset.insertSeparator(self.cmb_preset.count())
                for preset in self._user_presets:
                    self.cmb_preset.addItem(preset.name, preset)
            self.cmb_preset.insertSeparator(self.cmb_preset.count())
            self.cmb_preset.addItem("Custom", _CUSTOM_SENTINEL)

            target_idx = 0
            if select_id is not None:
                for i in range(self.cmb_preset.count()):
                    data = self.cmb_preset.itemData(i)
                    if isinstance(data, ExportPreset) and data.id == select_id:
                        target_idx = i
                        break
                    if select_id == _CUSTOM_SENTINEL and data == _CUSTOM_SENTINEL:
                        target_idx = i
                        break
            elif select_name is not None:
                idx = self.cmb_preset.findText(select_name)
                target_idx = idx if idx >= 0 else self.cmb_preset.count() - 1
            self.cmb_preset.setCurrentIndex(target_idx)
            self._sync_delete_button_state()
        finally:
            self.cmb_preset.blockSignals(False)

    def _sync_delete_button_state(self) -> None:
        data = self.cmb_preset.currentData()
        is_user = isinstance(data, ExportPreset) and not data.is_builtin
        self.btn_delete_preset.setVisible(is_user)
        self.btn_delete_preset.setEnabled(is_user)

    def _mark_preset_custom(self) -> None:
        if self._applying_preset:
            return
        idx = self.cmb_preset.findData(_CUSTOM_SENTINEL)
        if idx >= 0 and self.cmb_preset.currentIndex() != idx:
            self.cmb_preset.blockSignals(True)
            self.cmb_preset.setCurrentIndex(idx)
            self.cmb_preset.blockSignals(False)
            self._sync_delete_button_state()

    def apply_preset(self, preset: ExportPreset) -> None:
        """Apply an ``ExportPreset`` to all dialog controls without marking it Custom."""
        self._applying_preset = True
        try:
            self.chk_resize_enabled.blockSignals(True)
            self.chk_resize_enabled.setChecked(bool(preset.resize_enabled))
            self.chk_resize_enabled.blockSignals(False)
            self.mode_group.blockSignals(True)
            self.mode_group.setChecked(bool(preset.resize_enabled))
            self.mode_group.blockSignals(False)

            if preset.mode == "exact":
                self.rb_mode_exact.setChecked(True)
            elif preset.mode == "percent":
                self.rb_mode_percent.setChecked(True)
            else:
                self.rb_mode_long_edge.setChecked(True)

            self.txt_dim.blockSignals(True)
            self.txt_dim.setText(str(int(preset.max_dim)))
            self.txt_dim.blockSignals(False)

            self._updating_exact_inputs = True
            try:
                self.txt_exact_w.setText(str(int(preset.target_w)))
                self.txt_exact_h.setText(str(int(preset.target_h)))
                self.chk_lock_aspect.setChecked(bool(preset.lock_aspect))
                self.chk_center_crop.setChecked(bool(preset.center_crop))
            finally:
                self._updating_exact_inputs = False

            self.spin_percent.blockSignals(True)
            self.spin_percent.setValue(int(preset.percent))
            self.spin_percent.blockSignals(False)

            self.chk_no_upscale.blockSignals(True)
            self.chk_no_upscale.setChecked(bool(preset.no_upscale))
            self.chk_no_upscale.blockSignals(False)

            fmt_idx = self.cmb_format.findData(str(preset.out_format))
            if fmt_idx >= 0:
                self.cmb_format.blockSignals(True)
                self.cmb_format.setCurrentIndex(fmt_idx)
                self.cmb_format.blockSignals(False)

            self.slider_quality.blockSignals(True)
            self.slider_quality.setValue(int(preset.quality))
            self.slider_quality.blockSignals(False)

            meta_mode = normalize_export_metadata_mode(
                getattr(preset, "metadata_mode", None),
                strip_metadata=bool(preset.strip_metadata),
            )
            mm_idx = self.cmb_metadata_mode.findData(meta_mode)
            if mm_idx >= 0:
                self.cmb_metadata_mode.blockSignals(True)
                self.cmb_metadata_mode.setCurrentIndex(mm_idx)
                self.cmb_metadata_mode.blockSignals(False)
            self.chk_include_people.blockSignals(True)
            self.chk_include_people.setChecked(bool(getattr(preset, "include_people_metadata", False)))
            self.chk_include_people.blockSignals(False)
            self._sync_include_people_visibility()

            p_zip = bool(getattr(preset, "zip_output", False))
            self.chk_zip_output.blockSignals(True)
            self.chk_zip_output.setChecked(p_zip)
            self.chk_zip_output.blockSignals(False)
            self._zip_name_row.setVisible(p_zip)

            pat = str(preset.naming_pattern or "auto").strip() or "auto"
            p_case = str(getattr(preset, "naming_case", "keep") or "keep")
            p_spaces = str(getattr(preset, "naming_spaces", "keep") or "keep")
            p_find = str(getattr(preset, "naming_find", "") or "")
            p_replace = str(getattr(preset, "naming_replace", "") or "")
            has_transforms = p_case != "keep" or p_spaces != "keep" or bool(p_find)

            n_idx = self.cmb_naming.findData(pat)
            self.cmb_naming.blockSignals(True)
            if n_idx >= 0 and not has_transforms:
                self.cmb_naming.setCurrentIndex(n_idx)
                self.txt_naming_custom.setVisible(False)
                self._custom_naming_panel.setVisible(False)
            else:
                cust_idx = self.cmb_naming.findData(_CUSTOM_SENTINEL)
                if cust_idx >= 0:
                    self.cmb_naming.setCurrentIndex(cust_idx)
                self.txt_naming_custom.setText(pat)
                self.txt_naming_custom.setVisible(True)
                self._custom_naming_panel.setVisible(True)
            self.cmb_naming.blockSignals(False)

            nc_idx = self.cmb_naming_case.findData(p_case)
            if nc_idx >= 0:
                self.cmb_naming_case.blockSignals(True)
                self.cmb_naming_case.setCurrentIndex(nc_idx)
                self.cmb_naming_case.blockSignals(False)
            ns_idx = self.cmb_naming_spaces.findData(p_spaces)
            if ns_idx >= 0:
                self.cmb_naming_spaces.blockSignals(True)
                self.cmb_naming_spaces.setCurrentIndex(ns_idx)
                self.cmb_naming_spaces.blockSignals(False)
            self.txt_naming_find.blockSignals(True)
            self.txt_naming_find.setText(p_find)
            self.txt_naming_find.blockSignals(False)
            self.txt_naming_replace.blockSignals(True)
            self.txt_naming_replace.setText(p_replace)
            self.txt_naming_replace.blockSignals(False)
            self._naming_seq_start = int(getattr(preset, "naming_seq_start", 1) or 1)
            self._naming_seq_digits = int(getattr(preset, "naming_seq_digits", 3) or 3)

            if preset.dest_folder and Path(preset.dest_folder).exists():
                self.txt_save_path.setText(preset.dest_folder)

            self._sync_delete_button_state()
            self._sync_mode_enabled_states()
            self._sync_edge_pill_styles()
            self._on_format_or_quality_changed(mark_custom=False)
            self._update_preview_summary()
            self.adjustSize()
        finally:
            self._applying_preset = False

    def _on_preset_combo_changed(self, _index: int) -> None:
        data = self.cmb_preset.currentData()
        self._sync_delete_button_state()
        if isinstance(data, ExportPreset):
            self.apply_preset(data)
        elif data == _CUSTOM_SENTINEL:
            self._sync_mode_enabled_states()
            self._update_preview_summary()
            self.adjustSize()

    def save_custom_preset(self, name: str, *, include_dest_folder: bool = False) -> ExportPreset:
        """Save the current dialog settings as a user ``ExportPreset`` in ``export_presets.json``."""
        cfg = self._current_resize_config()
        preset = ExportPreset(
            id="",
            name=name.strip(),
            is_builtin=False,
            resize_enabled=bool(cfg["resize_enabled"]),
            mode=cfg["mode"],
            max_dim=int(cfg["max_dim"]),
            target_w=int(cfg["target_w"]),
            target_h=int(cfg["target_h"]),
            percent=int(cfg["percent"]),
            lock_aspect=bool(cfg["lock_aspect"]),
            center_crop=bool(cfg["center_crop"]),
            no_upscale=bool(cfg["no_upscale"]),
            out_format=cfg["out_format"],
            quality=int(cfg["quality"]),
            strip_metadata=bool(cfg["strip_metadata"]),
            metadata_mode=str(cfg["metadata_mode"]),
            include_people_metadata=bool(cfg["include_people_metadata"]),
            naming_pattern=str(cfg["naming_pattern"]),
            dest_folder=self.txt_save_path.text().strip() if include_dest_folder else "",
            naming_case=str(cfg["naming_case"]),
            naming_spaces=str(cfg["naming_spaces"]),
            naming_find=str(cfg["naming_find"]),
            naming_replace=str(cfg["naming_replace"]),
            naming_seq_start=int(cfg["naming_seq_start"]),
            naming_seq_digits=int(cfg["naming_seq_digits"]),
            zip_output=bool(cfg["zip_output"]),
        )
        saved = save_user_export_preset(preset, presets_path=self._presets_path)
        self._rebuild_presets_combo(select_id=saved.id)
        return saved

    def _on_save_preset_clicked(self) -> None:
        cfg = self._current_resize_config()
        if not cfg["resize_enabled"]:
            fmt = str(cfg["out_format"]).upper() if cfg["out_format"] != "same" else "Original"
            default_name = f"Original ({fmt})"
        elif cfg["mode"] == "long_edge":
            default_name = f"Custom {cfg['max_dim']} px"
        elif cfg["mode"] == "exact":
            default_name = f"Custom {cfg['target_w']}×{cfg['target_h']}"
        else:
            default_name = f"Scale {cfg['percent']}%"
        name, ok = QInputDialog.getText(self, "Save Export Preset", "Preset name:", text=default_name)
        if ok and name.strip():
            self.save_custom_preset(name.strip())

    def _on_delete_preset_clicked(self) -> None:
        data = self.cmb_preset.currentData()
        if not isinstance(data, ExportPreset) or data.is_builtin:
            return
        if delete_user_export_preset(data.id, presets_path=self._presets_path):
            self._rebuild_presets_combo(select_id="original")
            self.apply_preset(BUILTIN_EXPORT_PRESETS[0])

    # ------------------------------------------------------------------
    # Mode & Input Synchronization
    # ------------------------------------------------------------------
    def active_mode(self) -> str:
        if self.rb_mode_exact.isChecked():
            return "exact"
        if self.rb_mode_percent.isChecked():
            return "percent"
        return "long_edge"

    def _sync_edge_pill_styles(self) -> None:
        dim_str = self.txt_dim.text().strip()
        cur_val = int(dim_str) if dim_str.isdigit() else None
        is_long = self.mode_group.isChecked() and self.active_mode() == "long_edge"
        for px_val, btn in self._edge_pill_buttons.items():
            active = is_long and cur_val == px_val
            btn.setProperty("active", active)
            btn.setEnabled(is_long)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_edge_pill_clicked(self, px_val: int) -> None:
        self.rb_mode_long_edge.setChecked(True)
        self.txt_dim.setText(str(int(px_val)))
        self._sync_edge_pill_styles()

    def _on_resize_toggled(self, checked: bool) -> None:
        checked = bool(checked)
        self.chk_resize_enabled.blockSignals(True)
        self.chk_resize_enabled.setChecked(checked)
        self.chk_resize_enabled.blockSignals(False)
        self.mode_group.blockSignals(True)
        self.mode_group.setChecked(checked)
        self.mode_group.blockSignals(False)
        self._mark_preset_custom()
        self._sync_mode_enabled_states()
        self._sync_edge_pill_styles()
        self._update_preview_summary()
        self.adjustSize()

    def _sync_mode_enabled_states(self) -> None:
        is_resizing = self.mode_group.isChecked()
        self._resize_options_box.setVisible(is_resizing)
        if not is_resizing:
            return
        mode = self.active_mode()
        self.txt_dim.setEnabled(mode == "long_edge")
        self.txt_exact_w.setEnabled(mode == "exact")
        self.txt_exact_h.setEnabled(mode == "exact")
        self.chk_lock_aspect.setEnabled(mode == "exact")
        self.chk_center_crop.setEnabled(mode == "exact" and not self.chk_lock_aspect.isChecked())
        self.spin_percent.setEnabled(mode == "percent")
        self._sync_edge_pill_styles()

    def _on_mode_changed(self) -> None:
        if not self.mode_group.isChecked():
            return
        self._mark_preset_custom()
        self._sync_mode_enabled_states()
        self._update_preview_summary()

    def _on_dim_text_changed(self, _text: str) -> None:
        self._mark_preset_custom()
        self._sync_edge_pill_styles()
        self._update_preview_summary()

    def _on_exact_w_edited(self, text: str) -> None:
        if self._updating_exact_inputs:
            return
        if self.chk_lock_aspect.isChecked() and self._single_src_size and text.strip().isdigit():
            w_val = int(text.strip())
            sw, sh = self._single_src_size
            if w_val > 0 and sw > 0 and sh > 0:
                self._updating_exact_inputs = True
                try:
                    self.txt_exact_h.setText(str(max(1, int(round(w_val * (sh / float(sw)))))))
                finally:
                    self._updating_exact_inputs = False
        self._mark_preset_custom()
        self._update_preview_summary()

    def _on_exact_h_edited(self, text: str) -> None:
        if self._updating_exact_inputs:
            return
        if self.chk_lock_aspect.isChecked() and self._single_src_size and text.strip().isdigit():
            h_val = int(text.strip())
            sw, sh = self._single_src_size
            if h_val > 0 and sw > 0 and sh > 0:
                self._updating_exact_inputs = True
                try:
                    self.txt_exact_w.setText(str(max(1, int(round(h_val * (sw / float(sh)))))))
                finally:
                    self._updating_exact_inputs = False
        self._mark_preset_custom()
        self._update_preview_summary()

    def _on_lock_aspect_toggled(self, checked: bool) -> None:
        self.chk_center_crop.setEnabled(self.active_mode() == "exact" and not checked)
        if checked:
            self.chk_center_crop.setChecked(False)
        self._mark_preset_custom()
        self._update_preview_summary()

    def _sync_include_people_visibility(self) -> None:
        is_all = (
            str(self.cmb_metadata_mode.currentData() or EXPORT_META_FILE_ONLY)
            == EXPORT_META_ALL_WITH_CATALOG
        )
        self._include_people_row.setVisible(is_all)
        self.chk_include_people.setEnabled(is_all)

    def _on_metadata_mode_changed(self) -> None:
        self._sync_include_people_visibility()
        self._on_user_tweaked_setting()
        self.adjustSize()

    def _persist_metadata_preference(self, metadata_mode: str, include_people: bool) -> None:
        try:
            settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
            settings.setValue(_LAST_METADATA_MODE_KEY, str(metadata_mode))
            settings.setValue(_LAST_INCLUDE_PEOPLE_KEY, bool(include_people))
        except Exception:
            pass

    def _on_zip_output_toggled(self, checked: bool) -> None:
        self._zip_name_row.setVisible(bool(checked))
        self._mark_preset_custom()
        self._update_preview_summary()
        self.adjustSize()

    def _on_user_tweaked_setting(self) -> None:
        self._mark_preset_custom()
        self._update_preview_summary()

    def _on_format_or_quality_changed(self, _value: Any = None, *, mark_custom: bool = True) -> None:
        q = self.slider_quality.value()
        self.lbl_quality_val.setText(f"{q}%")
        fmt_choice = str(self.cmb_format.currentData() or "same")
        src_ext = self.file_paths[0].suffix if self.file_paths else ".jpg"
        pil_fmt, _ = _resolve_output_format_and_ext(src_ext, fmt_choice)
        self.slider_quality.setEnabled(pil_fmt != "PNG")
        if mark_custom:
            self._mark_preset_custom()
        self._update_preview_summary()

    def _on_naming_combo_changed(self) -> None:
        is_custom = str(self.cmb_naming.currentData() or "auto") == _CUSTOM_SENTINEL
        was_custom = self._custom_naming_panel.isVisible()
        if is_custom and not was_custom:
            self._pre_custom_naming_height = self.height()
        self.txt_naming_custom.setVisible(is_custom)
        self._custom_naming_panel.setVisible(is_custom)
        if is_custom and not self.txt_naming_custom.text().strip():
            self.txt_naming_custom.setText("{stem}_{size}")
        self._mark_preset_custom()
        self._update_preview_summary()
        if self.layout() is not None:
            self.layout().activate()
        if not is_custom and was_custom:
            prev_h = getattr(self, "_pre_custom_naming_height", None)
            self._pre_custom_naming_height = None
            target_h = max(self.minimumHeight(), self.sizeHint().height(), int(prev_h or 0))
            self.resize(self.width(), target_h)
        else:
            self.adjustSize()

    def _effective_naming_pattern(self) -> str:
        val = str(self.cmb_naming.currentData() or "auto")
        if val == _CUSTOM_SENTINEL:
            return self.txt_naming_custom.text().strip() or "{stem}_export"
        return val

    def _save_session_state(self) -> None:
        cfg = self._current_resize_config()
        data = self.cmb_preset.currentData()
        preset_id = data.id if isinstance(data, ExportPreset) else _CUSTOM_SENTINEL
        ResizePhotoDialog._session_state = {
            **cfg,
            "preset_id": preset_id,
            "naming_data": str(self.cmb_naming.currentData() or "auto"),
            "naming_custom": self.txt_naming_custom.text(),
        }

    def _restore_session_state(self) -> None:
        st = ResizePhotoDialog._session_state
        if not isinstance(st, dict):
            # Fresh dialog open: restore persisted user metadata preference if it differs from default
            try:
                settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
                saved_mode_raw = settings.value(_LAST_METADATA_MODE_KEY, None)
                saved_mode = str(saved_mode_raw).strip().lower() if saved_mode_raw is not None else ""
                if saved_mode in VALID_EXPORT_METADATA_MODES and saved_mode != EXPORT_META_FILE_ONLY:
                    saved_people = bool(settings.value(_LAST_INCLUDE_PEOPLE_KEY, False, type=bool))
                    self._applying_preset = True
                    try:
                        mm_idx = self.cmb_metadata_mode.findData(saved_mode)
                        if mm_idx >= 0:
                            self.cmb_metadata_mode.blockSignals(True)
                            self.cmb_metadata_mode.setCurrentIndex(mm_idx)
                            self.cmb_metadata_mode.blockSignals(False)
                        self.chk_include_people.blockSignals(True)
                        self.chk_include_people.setChecked(saved_people)
                        self.chk_include_people.blockSignals(False)
                        self._sync_include_people_visibility()
                    finally:
                        self._applying_preset = False
                    self._mark_preset_custom()
            except Exception:
                pass
            return
        self._applying_preset = True
        try:
            preset_id = str(st.get("preset_id") or "")
            if preset_id:
                for i in range(self.cmb_preset.count()):
                    data = self.cmb_preset.itemData(i)
                    if (isinstance(data, ExportPreset) and data.id == preset_id) or (
                        preset_id == _CUSTOM_SENTINEL and data == _CUSTOM_SENTINEL
                    ):
                        self.cmb_preset.blockSignals(True)
                        self.cmb_preset.setCurrentIndex(i)
                        self.cmb_preset.blockSignals(False)
                        break
            self._sync_delete_button_state()

            res_on = bool(st.get("resize_enabled", False))
            self.chk_resize_enabled.blockSignals(True)
            self.chk_resize_enabled.setChecked(res_on)
            self.chk_resize_enabled.blockSignals(False)
            self.mode_group.blockSignals(True)
            self.mode_group.setChecked(res_on)
            self.mode_group.blockSignals(False)

            mode = str(st.get("mode") or "long_edge")
            if mode == "exact":
                self.rb_mode_exact.setChecked(True)
            elif mode == "percent":
                self.rb_mode_percent.setChecked(True)
            else:
                self.rb_mode_long_edge.setChecked(True)

            self.txt_dim.blockSignals(True)
            self.txt_dim.setText(str(int(st.get("max_dim", 1920))))
            self.txt_dim.blockSignals(False)

            self._updating_exact_inputs = True
            try:
                if "target_w" in st and len(self.file_paths) != 1:
                    self.txt_exact_w.setText(str(int(st["target_w"])))
                if "target_h" in st and len(self.file_paths) != 1:
                    self.txt_exact_h.setText(str(int(st["target_h"])))
            finally:
                self._updating_exact_inputs = False

            self.spin_percent.setValue(int(st.get("percent", 50)))
            self.chk_lock_aspect.setChecked(bool(st.get("lock_aspect", True)))
            self.chk_center_crop.setChecked(bool(st.get("center_crop", False)))
            self.chk_no_upscale.setChecked(bool(st.get("no_upscale", True)))

            fmt_idx = self.cmb_format.findData(str(st.get("out_format", "same")))
            if fmt_idx >= 0:
                self.cmb_format.setCurrentIndex(fmt_idx)
            self.slider_quality.setValue(int(st.get("quality", 90)))
            st_meta_mode = normalize_export_metadata_mode(
                st.get("metadata_mode"),
                strip_metadata=st.get("strip_metadata"),
            )
            mm_idx = self.cmb_metadata_mode.findData(st_meta_mode)
            if mm_idx >= 0:
                self.cmb_metadata_mode.setCurrentIndex(mm_idx)
            self.chk_include_people.setChecked(bool(st.get("include_people_metadata", False)))
            self._sync_include_people_visibility()

            n_idx = self.cmb_naming.findData(str(st.get("naming_data", "auto")))
            if n_idx >= 0:
                self.cmb_naming.setCurrentIndex(n_idx)
            self.txt_naming_custom.setText(str(st.get("naming_custom") or ""))
            is_cust = str(st.get("naming_data")) == _CUSTOM_SENTINEL
            self.txt_naming_custom.setVisible(is_cust)
            self._custom_naming_panel.setVisible(is_cust)
            nc_idx = self.cmb_naming_case.findData(str(st.get("naming_case", "keep")))
            if nc_idx >= 0:
                self.cmb_naming_case.setCurrentIndex(nc_idx)
            ns_idx = self.cmb_naming_spaces.findData(str(st.get("naming_spaces", "keep")))
            if ns_idx >= 0:
                self.cmb_naming_spaces.setCurrentIndex(ns_idx)
            self.txt_naming_find.setText(str(st.get("naming_find") or ""))
            self.txt_naming_replace.setText(str(st.get("naming_replace") or ""))
            self._naming_seq_start = int(st.get("naming_seq_start", 1) or 1)
            self._naming_seq_digits = int(st.get("naming_seq_digits", 3) or 3)
        finally:
            self._applying_preset = False

    def _current_resize_config(self) -> dict[str, Any]:
        dim_str = self.txt_dim.text().strip()
        w_str = self.txt_exact_w.text().strip()
        h_str = self.txt_exact_h.text().strip()
        is_custom_naming = (
            str(self.cmb_naming.currentData() or "auto") == _CUSTOM_SENTINEL
            and not self._custom_naming_panel.isHidden()
        )
        return {
            "resize_enabled": self.mode_group.isChecked(),
            "mode": self.active_mode(),
            "max_dim": int(dim_str) if dim_str.isdigit() and int(dim_str) > 0 else 1920,
            "target_w": int(w_str) if w_str.isdigit() and int(w_str) > 0 else 1024,
            "target_h": int(h_str) if h_str.isdigit() and int(h_str) > 0 else 768,
            "percent": int(self.spin_percent.value()),
            "lock_aspect": self.chk_lock_aspect.isChecked(),
            "center_crop": self.chk_center_crop.isChecked(),
            "no_upscale": self.chk_no_upscale.isChecked(),
            "out_format": str(self.cmb_format.currentData() or "same"),
            "quality": int(self.slider_quality.value()),
            "metadata_mode": str(self.cmb_metadata_mode.currentData() or EXPORT_META_FILE_ONLY),
            "include_people_metadata": bool(
                self.chk_include_people.isChecked()
                and str(self.cmb_metadata_mode.currentData() or EXPORT_META_FILE_ONLY)
                == EXPORT_META_ALL_WITH_CATALOG
            ),
            "strip_metadata": (
                str(self.cmb_metadata_mode.currentData() or EXPORT_META_FILE_ONLY)
                == EXPORT_META_STRIP_ALL
            ),
            "naming_pattern": self._effective_naming_pattern(),
            "naming_case": str(self.cmb_naming_case.currentData() or "keep") if is_custom_naming else "keep",
            "naming_spaces": str(self.cmb_naming_spaces.currentData() or "keep") if is_custom_naming else "keep",
            "naming_find": self.txt_naming_find.text() if is_custom_naming else "",
            "naming_replace": self.txt_naming_replace.text() if is_custom_naming else "",
            "naming_seq_start": int(getattr(self, "_naming_seq_start", 1)),
            "naming_seq_digits": int(getattr(self, "_naming_seq_digits", 3)),
            "zip_output": self.chk_zip_output.isChecked(),
            "zip_name": self.txt_zip_name.text().strip() or _default_zip_name(),
        }

    def _update_preview_summary(self) -> None:
        cfg = self._current_resize_config()
        if len(self.file_paths) == 1 and self._single_src_size is not None:
            sw, sh = self._single_src_size
            if cfg["resize_enabled"]:
                ow, oh, _ = compute_resize_target(
                    sw,
                    sh,
                    mode=cfg["mode"],
                    max_dim=cfg["max_dim"],
                    target_w=cfg["target_w"],
                    target_h=cfg["target_h"],
                    percent=cfg["percent"],
                    lock_aspect=cfg["lock_aspect"],
                    center_crop=cfg["center_crop"],
                    no_upscale=cfg["no_upscale"],
                )
            else:
                ow, oh = sw, sh
            _, ext = _resolve_output_format_and_ext(self.file_paths[0].suffix or ".jpg", cfg["out_format"])
            out_stem = _resolve_export_filename_stem(
                self.file_paths[0],
                naming_pattern=cfg["naming_pattern"],
                resize_enabled=cfg["resize_enabled"],
                mode=cfg["mode"],
                out_w=ow,
                out_h=oh,
                ext=ext,
                seq_index=0,
                file_meta=self._catalog_meta_map.get(str(self.file_paths[0]).lower()),
                naming_case=cfg["naming_case"],
                naming_spaces=cfg["naming_spaces"],
                naming_find=cfg["naming_find"],
                naming_replace=cfg["naming_replace"],
                naming_seq_start=cfg["naming_seq_start"],
                naming_seq_digits=cfg["naming_seq_digits"],
            )
            est = _format_bytes_human(_estimate_resized_file_bytes(ow, oh, ext, cfg["quality"]))
            self.lbl_preview_summary.setText(f"Original: {sw} × {sh} px  →  Output: {ow} × {oh} px ({est})")
            if cfg["zip_output"]:
                zname = _sanitize_zip_filename(cfg["zip_name"])
                self.lbl_preview_filename.setText(f"Archive: {zname} (1 file)")
            else:
                self.lbl_preview_filename.setText(f"Filename: {out_stem}{ext}")
        else:
            count = len(self.file_paths)
            if not cfg["resize_enabled"]:
                detail = "Original resolution"
            elif cfg["mode"] == "long_edge":
                detail = f"Longest edge capped at {cfg['max_dim']} px"
            elif cfg["mode"] == "exact":
                sub = (
                    "center-crop"
                    if (not cfg["lock_aspect"] and cfg["center_crop"])
                    else ("fit" if cfg["lock_aspect"] else "exact")
                )
                detail = f"Target size: {cfg['target_w']} × {cfg['target_h']} px ({sub})"
            else:
                detail = f"Scaled to {cfg['percent']}%"
            self.lbl_preview_summary.setText(f"{count} photos selected • {detail}")
            if cfg["zip_output"]:
                zname = _sanitize_zip_filename(cfg["zip_name"])
                self.lbl_preview_filename.setText(f"Archive: {zname} ({count} {'file' if count == 1 else 'files'})")
            elif self.file_paths:
                _, s_ext = _resolve_output_format_and_ext(self.file_paths[0].suffix or ".jpg", cfg["out_format"])
                s_stem = _resolve_export_filename_stem(
                    self.file_paths[0],
                    naming_pattern=cfg["naming_pattern"],
                    resize_enabled=cfg["resize_enabled"],
                    mode=cfg["mode"],
                    out_w=cfg["max_dim"] if cfg["mode"] == "long_edge" else cfg["target_w"],
                    out_h=cfg["max_dim"] if cfg["mode"] == "long_edge" else cfg["target_h"],
                    ext=s_ext,
                    seq_index=0,
                    file_meta=self._catalog_meta_map.get(str(self.file_paths[0]).lower()),
                    naming_case=cfg["naming_case"],
                    naming_spaces=cfg["naming_spaces"],
                    naming_find=cfg["naming_find"],
                    naming_replace=cfg["naming_replace"],
                    naming_seq_start=cfg["naming_seq_start"],
                    naming_seq_digits=cfg["naming_seq_digits"],
                )
                self.lbl_preview_filename.setText(f"Filename: {s_stem}{s_ext} (example)")
            else:
                self.lbl_preview_filename.setText("")

    def _on_browse_clicked(self) -> None:
        curr = self.txt_save_path.text()
        chosen = QFileDialog.getExistingDirectory(self, "Select Folder to Save Exported Photos", curr)
        if chosen:
            self.txt_save_path.setText(chosen)

    def _on_resize_clicked(self) -> None:
        self._save_session_state()
        cfg = self._current_resize_config()
        self._persist_metadata_preference(cfg["metadata_mode"], cfg["include_people_metadata"])
        out_dir = Path(self.txt_save_path.text().strip() or ".")
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        self.btn_resize.setEnabled(False)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        self._worker = _ResizeWorker(
            self.file_paths,
            cfg["max_dim"],
            out_dir,
            self,
            resize_enabled=cfg["resize_enabled"],
            mode=cfg["mode"],
            target_w=cfg["target_w"],
            target_h=cfg["target_h"],
            percent=cfg["percent"],
            lock_aspect=cfg["lock_aspect"],
            center_crop=cfg["center_crop"],
            no_upscale=cfg["no_upscale"],
            out_format=cfg["out_format"],
            quality=cfg["quality"],
            strip_metadata=cfg["strip_metadata"],
            metadata_mode=cfg["metadata_mode"],
            include_people_metadata=cfg["include_people_metadata"],
            naming_pattern=cfg["naming_pattern"],
            in_memory_image=self._in_memory_image,
            metadata_map=self._catalog_meta_map,
            naming_case=cfg["naming_case"],
            naming_spaces=cfg["naming_spaces"],
            naming_find=cfg["naming_find"],
            naming_replace=cfg["naming_replace"],
            naming_seq_start=cfg["naming_seq_start"],
            naming_seq_digits=cfg["naming_seq_digits"],
            zip_output=cfg["zip_output"],
            zip_name=cfg["zip_name"],
        )
        self._worker.progress.connect(
            self._on_resize_progress, Qt.ConnectionType.QueuedConnection
        )
        self._worker.finished_batch.connect(
            self._on_resize_finished, Qt.ConnectionType.QueuedConnection
        )
        self._worker.start()

    def _on_resize_progress(self, current: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setValue(int(100 * current / total))

    def _on_resize_finished(self, generated: list[Path]) -> None:
        self.generated_files = generated
        self.accept()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_dialog_dark_titlebar(self, self._is_dark)

    def _stop_resize_worker(self) -> None:
        if self._worker is not None:
            from src.ui.create_studio.shared_widgets import stop_qthread_safely

            stop_qthread_safely(self._worker, timeout_ms=2000)
            self._worker = None

    def reject(self) -> None:
        self._stop_resize_worker()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        self._stop_resize_worker()
        super().closeEvent(event)

    def execute_resize(self) -> list[Path]:
        """Synchronously export all input photos using the current dialog configuration."""
        self._save_session_state()
        cfg = self._current_resize_config()
        self._persist_metadata_preference(cfg["metadata_mode"], cfg["include_people_metadata"])
        out_dir = Path(self.txt_save_path.text().strip() or ".")
        generated = _export_batch_with_optional_zip(
            self.file_paths,
            out_dir,
            zip_output=cfg["zip_output"],
            zip_name=cfg["zip_name"],
            resize_enabled=cfg["resize_enabled"],
            mode=cfg["mode"],
            max_dim=cfg["max_dim"],
            target_w=cfg["target_w"],
            target_h=cfg["target_h"],
            percent=cfg["percent"],
            lock_aspect=cfg["lock_aspect"],
            center_crop=cfg["center_crop"],
            no_upscale=cfg["no_upscale"],
            out_format=cfg["out_format"],
            quality=cfg["quality"],
            strip_metadata=cfg["strip_metadata"],
            metadata_mode=cfg["metadata_mode"],
            include_people_metadata=cfg["include_people_metadata"],
            naming_pattern=cfg["naming_pattern"],
            in_memory_image=self._in_memory_image,
            metadata_map=self._catalog_meta_map,
            naming_case=cfg["naming_case"],
            naming_spaces=cfg["naming_spaces"],
            naming_find=cfg["naming_find"],
            naming_replace=cfg["naming_replace"],
            naming_seq_start=cfg["naming_seq_start"],
            naming_seq_digits=cfg["naming_seq_digits"],
        )
        self.generated_files = generated
        return generated


ExportDialog = ResizePhotoDialog


def populate_export_menu(
    menu: QMenu,
    on_open_dialog: Callable[[], Any] | None,
    on_run_preset: Callable[[ExportPreset], Any] | None,
    *,
    presets_path: Path | str | None = None,
    on_export_zip: Callable[[], Any] | None = None,
    on_copy_resized: Callable[[], Any] | None = None,
    copy_resized_enabled: bool = True,
) -> QMenu:
    """Populate an ``Export ▸`` submenu with ``Export…``, optional zip/copy actions, and presets."""
    _maybe_migrate_legacy_presets(presets_path)
    act_open = menu.addAction(make_wlpg_icon("make_copy", 16), "Export…")
    if on_open_dialog is not None:
        act_open.triggered.connect(lambda _checked=False: on_open_dialog())

    if on_export_zip is not None:
        act_zip = menu.addAction(make_wlpg_icon("folder", 16), "Export to .zip…")
        act_zip.triggered.connect(lambda _checked=False: on_export_zip())

    if on_copy_resized is not None:
        act_copy_res = menu.addAction(
            make_wlpg_icon("copy", 16), "Copy resized to clipboard\tCtrl+Shift+Alt+C"
        )
        act_copy_res.setEnabled(bool(copy_resized_enabled))
        act_copy_res.triggered.connect(lambda _checked=False: on_copy_resized())

    menu.addSeparator()
    for preset in get_all_export_presets(presets_path):
        label = str(preset.name or "").replace("&", "&&")
        act = menu.addAction(label)
        if on_run_preset is not None:
            act.triggered.connect(lambda _checked=False, p=preset: on_run_preset(p))
    return menu


def run_quick_export_preset(
    parent: QWidget,
    file_paths: Sequence[Path | str],
    preset: ExportPreset,
    *,
    out_dir: Path | str | None = None,
    on_done: Callable[[list[Path], ExportPreset], Any] | None = None,
) -> _ResizeWorker | None:
    """Prompt for a destination folder (unless provided) and run a 1-click preset export."""
    paths = [Path(p) for p in file_paths if Path(p).exists()]
    if not paths:
        return None

    if out_dir is None:
        start_dir = preset.dest_folder if (preset.dest_folder and Path(preset.dest_folder).exists()) else str(paths[0].parent)
        chosen = QFileDialog.getExistingDirectory(parent, f"Export with '{preset.name}'", start_dir)
        if not chosen:
            return None
        target_dir = Path(chosen)
    else:
        target_dir = Path(out_dir)

    metadata_map = _fetch_catalog_metadata_map(parent, paths)
    worker = _ResizeWorker(
        paths,
        preset.max_dim,
        target_dir,
        parent,
        resize_enabled=preset.resize_enabled,
        mode=preset.mode,
        target_w=preset.target_w,
        target_h=preset.target_h,
        percent=preset.percent,
        lock_aspect=preset.lock_aspect,
        center_crop=preset.center_crop,
        no_upscale=preset.no_upscale,
        out_format=preset.out_format,
        quality=preset.quality,
        strip_metadata=preset.strip_metadata,
        metadata_mode=preset.metadata_mode,
        include_people_metadata=bool(getattr(preset, "include_people_metadata", False)),
        naming_pattern=preset.naming_pattern,
        metadata_map=metadata_map,
        naming_case=getattr(preset, "naming_case", "keep"),
        naming_spaces=getattr(preset, "naming_spaces", "keep"),
        naming_find=getattr(preset, "naming_find", ""),
        naming_replace=getattr(preset, "naming_replace", ""),
        naming_seq_start=int(getattr(preset, "naming_seq_start", 1) or 1),
        naming_seq_digits=int(getattr(preset, "naming_seq_digits", 3) or 3),
        zip_output=bool(getattr(preset, "zip_output", False)),
    )

    def _finish(generated: list[Path]) -> None:
        if on_done is not None:
            on_done(generated, preset)
        elif hasattr(parent, "show_status_message"):
            parent.show_status_message(f"✓ Exported {len(generated)} photo(s) using '{preset.name}'", 5000)

    worker.finished_batch.connect(_finish, Qt.ConnectionType.QueuedConnection)
    # Keep a reference on parent so Python GC doesn't destroy the running QThread
    active = getattr(parent, "_quick_export_workers", None)
    if not isinstance(active, list):
        active = []
        setattr(parent, "_quick_export_workers", active)
    active.append(worker)
    worker.finished_batch.connect(
        lambda _g, w=worker: active.remove(w) if w in active else None,
        Qt.ConnectionType.QueuedConnection,
    )
    worker.finished.connect(worker.deleteLater)
    worker.start()
    return worker
