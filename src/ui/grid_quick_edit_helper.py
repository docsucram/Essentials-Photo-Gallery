"""
Gallery-mode Quick Adjustments & Live Hover Preview helper.

Keeps MainWindow, RibbonToolbar, and ThumbnailGridView concise and preserves
cold-boot lazy loading (numpy, PIL, and opencv_engine/cv2 are imported only
inside functions/workers, never at module import time).
"""

from __future__ import annotations

import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QSettings, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from src.core.originals_vault import (
    ORIGINALS_STORAGE_MODE_KEY,
    STORAGE_MODE_CENTRAL,
    delete_original_backup,
    resolve_db_dir_from_repo,
    resolve_original_backup_path,
    stash_original_before_edit,
)
from src.utils.paths import is_cloud_only_file

logger = logging.getLogger(__name__)

MAX_PREVIEW_CARDS = 12


def _read_only_extensions() -> set[str]:
    from src.imaging.image_loader import JXR_DOT_EXT_SET, RAW_DOT_EXT_SET

    return set(RAW_DOT_EXT_SET) | set(JXR_DOT_EXT_SET)


def qpixmap_to_rgb_array(pixmap: QPixmap) -> Any | None:
    """Convert a QPixmap to a contiguous HxWx3 uint8 RGB numpy array."""
    if pixmap is None or pixmap.isNull():
        return None
    import numpy as np

    qimg = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
    w, h = qimg.width(), qimg.height()
    if w <= 0 or h <= 0:
        return None
    bpl = qimg.bytesPerLine()
    ptr = qimg.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=h * bpl).reshape((h, bpl))
    return arr[:, : w * 3].reshape((h, w, 3)).copy()


def rgb_array_to_qpixmap(rgb: Any) -> QPixmap:
    """Convert a contiguous HxWx3 uint8 RGB numpy array to a detached QPixmap."""
    import numpy as np

    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w, _ = arr.shape
    qimg = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def _is_grid_active(mw: Any) -> bool:
    stack = getattr(mw, "central_stack", None)
    gv = getattr(mw, "grid_view", None)
    if stack is None or gv is None:
        return False
    return stack.currentWidget() == gv


def _resolve_media_path(detail: dict[str, Any]) -> Path | None:
    fpath_str = detail.get("file_path")
    if fpath_str:
        return Path(str(fpath_str))
    folder_p = detail.get("folder_path")
    fname = detail.get("filename")
    if folder_p and fname:
        return Path(str(folder_p)) / str(fname)
    return None


def _is_record_video(catalog_model: Any, media_id: int) -> bool:
    if catalog_model is None or not hasattr(catalog_model, "record_by_id"):
        return False
    rec = catalog_model.record_by_id(int(media_id))
    return bool(rec is not None and getattr(rec, "is_video", False))


class GridQuickEditPreviewController:
    """
    Zero-disk-I/O live hover preview controller for Gallery View.

    Operates exclusively on cached QPixmaps already resident in
    `catalog_model.pixmap_cache` for up to MAX_PREVIEW_CARDS visible selected
    still images. Never mutates `pixmap_cache` and never reads from disk.
    """

    def __init__(self, mw: Any) -> None:
        self._mw = mw

    def _collect_preview_sources(self) -> list[tuple[int, QPixmap]]:
        mw = self._mw
        if not _is_grid_active(mw):
            return []
        gv = getattr(mw, "grid_view", None)
        model = getattr(mw, "catalog_model", None)
        if gv is None or model is None:
            return []
        cache = getattr(model, "pixmap_cache", None)
        if cache is None:
            return []

        sel_ids = gv.selected_media_ids() if hasattr(gv, "selected_media_ids") else list(getattr(mw, "_selected_ids", []))
        if not sel_ids:
            return []

        vp_rect = gv.viewport().rect() if hasattr(gv, "viewport") and gv.viewport() is not None else None
        out: list[tuple[int, QPixmap]] = []
        for raw_mid in sel_ids:
            if len(out) >= MAX_PREVIEW_CARDS:
                break
            mid = int(raw_mid)
            if _is_record_video(model, mid):
                continue
            pm = cache.get(mid)
            if pm is None or pm.isNull():
                continue
            if vp_rect is not None and not vp_rect.isEmpty() and hasattr(model, "index_for_media_id"):
                idx = model.index_for_media_id(mid)
                if not idx.isValid():
                    continue
                rect = gv.visualRect(idx)
                if not rect.isValid() or not vp_rect.intersects(rect):
                    continue
            out.append((mid, pm))
        return out

    def _apply_preview(self, transform_fn: Callable[[Any], Any]) -> None:
        sources = self._collect_preview_sources()
        if not sources:
            return
        previews: dict[int, QPixmap] = {}
        for mid, pm in sources:
            rgb = qpixmap_to_rgb_array(pm)
            if rgb is None:
                continue
            try:
                adj = transform_fn(rgb)
                out_pm = rgb_array_to_qpixmap(adj)
                if not out_pm.isNull():
                    previews[mid] = out_pm
            except Exception:
                logger.debug("Grid hover preview failed for media_id=%s", mid, exc_info=True)
        if previews:
            self._mw.grid_view.set_edit_preview_pixmaps(previews)

    def preview_effect(self, effect_id: str) -> None:
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        eff = str(effect_id or "none")
        if eff == "none":
            self.clear()
            return
        if eff.startswith("preset:"):
            from src.core.edit_presets import get_user_preset_recipe

            preset_rec = get_user_preset_recipe(eff[7:])
            if preset_rec is None:
                self.clear()
                return
            self._apply_preview(lambda rgb: render_adjusted_image(rgb, preset_rec))
            return
        rec = PhotoAdjustmentRecipe(effect=eff)
        self._apply_preview(lambda rgb: render_adjusted_image(rgb, rec))

    def preview_exposure(self, brightness: float, contrast: float) -> None:
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        rec = PhotoAdjustmentRecipe(brightness=float(brightness), contrast=float(contrast))
        self._apply_preview(lambda rgb: render_adjusted_image(rgb, rec))

    def preview_auto_exposure(self) -> None:
        from src.imaging.opencv_engine import (
            PhotoAdjustmentRecipe,
            analyze_auto_adjust,
            render_adjusted_image,
        )

        def _tx(rgb: Any) -> Any:
            auto_rec = analyze_auto_adjust(rgb)
            exp_rec = PhotoAdjustmentRecipe(
                brightness=auto_rec.brightness,
                contrast=auto_rec.contrast,
                highlights=auto_rec.highlights,
                shadows=auto_rec.shadows,
            )
            return render_adjusted_image(rgb, exp_rec)

        self._apply_preview(_tx)

    def preview_color(self, temperature: float, tint: float) -> None:
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        rec = PhotoAdjustmentRecipe(temperature=float(temperature), tint=float(tint))
        self._apply_preview(lambda rgb: render_adjusted_image(rgb, rec))

    def preview_auto_color(self) -> None:
        from src.imaging.opencv_engine import (
            PhotoAdjustmentRecipe,
            analyze_auto_adjust,
            render_adjusted_image,
        )

        def _tx(rgb: Any) -> Any:
            auto_rec = analyze_auto_adjust(rgb)
            col_rec = PhotoAdjustmentRecipe(
                temperature=auto_rec.temperature,
                tint=auto_rec.tint,
                saturation=auto_rec.saturation,
            )
            return render_adjusted_image(rgb, col_rec)

        self._apply_preview(_tx)

    def clear(self) -> None:
        gv = getattr(self._mw, "grid_view", None)
        if gv is not None and hasattr(gv, "clear_edit_preview_pixmaps"):
            gv.clear_edit_preview_pixmaps()


def get_preview_controller(mw: Any) -> GridQuickEditPreviewController:
    ctrl = getattr(mw, "_grid_quick_edit_preview_ctrl", None)
    if ctrl is None:
        ctrl = GridQuickEditPreviewController(mw)
        mw._grid_quick_edit_preview_ctrl = ctrl
    return ctrl


def refresh_grid_edit_swatch_thumbnails(mw: Any) -> None:
    """Refresh Effects, Exposure, and Colour menu swatches from the lead cached QPixmap (zero disk I/O)."""
    if not _is_grid_active(mw):
        return
    ribbon = getattr(mw, "ribbon", None)
    if ribbon is None:
        return
    gv = getattr(mw, "grid_view", None)
    sel = gv.selected_media_ids() if gv is not None and hasattr(gv, "selected_media_ids") else []
    mid = getattr(mw, "_lead_selected_id", None) or (sel[0] if sel else None)
    if mid is None:
        return
    model = getattr(mw, "catalog_model", None)
    cache = getattr(model, "pixmap_cache", None) if model is not None else None
    if cache is None:
        cache = getattr(mw, "pixmap_cache", None)
    pm = cache.get(int(mid)) if cache is not None else None
    if pm is None or pm.isNull():
        return
    rgb = qpixmap_to_rgb_array(pm)
    if rgb is None:
        return

    if hasattr(ribbon, "exposure_menu_widget") and hasattr(ribbon.exposure_menu_widget, "refresh_thumbnails"):
        ribbon.exposure_menu_widget.refresh_thumbnails(rgb)
    if hasattr(ribbon, "color_menu_widget") and hasattr(ribbon.color_menu_widget, "refresh_thumbnails"):
        ribbon.color_menu_widget.refresh_thumbnails(rgb)
    if hasattr(ribbon, "effects_gallery") and hasattr(ribbon.effects_gallery, "update_live_thumbnails"):
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        try:
            from PIL import Image

            small = Image.fromarray(rgb)
            small.thumbnail((53, 64))
            import numpy as np

            base_small = np.asarray(small, dtype=np.uint8)
        except Exception:
            base_small = rgb
        pixmaps: dict[str, QPixmap] = {}
        for eff_id, _label, _tip in getattr(ribbon.effects_gallery, "_effects_data", []):
            rec = PhotoAdjustmentRecipe(effect=eff_id)
            rendered = base_small if eff_id == "none" else render_adjusted_image(base_small, rec)
            pixmaps[eff_id] = rgb_array_to_qpixmap(rendered)
        if pixmaps:
            ribbon.effects_gallery.update_live_thumbnails(pixmaps)


def selection_can_copy_and_revert(mw: Any, sel: list[int]) -> tuple[bool, bool]:
    """Return `(can_copy_edits, can_revert)` for the current Grid View selection."""
    if not sel:
        return False, False
    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return False, False

    db_dir = resolve_db_dir_from_repo(repo)
    can_revert = False
    for mid in sel[:25]:
        detail = repo.get_media_detail(int(mid))
        if not detail:
            continue
        b_raw = detail.get("original_backup_path") or detail.get("edit_backup_path")
        fpath = _resolve_media_path(detail)
        b_resolved = resolve_original_backup_path(
            b_raw, media_path=str(fpath) if fpath else None, db_dir=db_dir
        )
        if b_resolved and b_resolved.is_file():
            can_revert = True
            break

    can_copy_edits = False
    if len(sel) == 1:
        try:
            from src.imaging.opencv_engine import describe_recipe_changed_groups
            from src.ui.viewer_save_helper import load_saved_recipe_for_copy

            det = repo.get_media_detail(int(sel[0]))
            fpath = _resolve_media_path(det) if det else None
            rec = load_saved_recipe_for_copy(repo, int(sel[0]), fpath)
            if rec is not None and any(describe_recipe_changed_groups(rec).values()):
                can_copy_edits = True
        except Exception:
            can_copy_edits = False

    return can_copy_edits, can_revert


def _operation_label(operation: str, effect_id: str = "none") -> str:
    if operation == "auto_adjust":
        return "Auto Adjust"
    if operation == "auto_straighten":
        return "Auto Straighten"
    if operation == "exposure":
        return "Exposure"
    if operation == "auto_exposure":
        return "Auto Exposure"
    if operation == "color":
        return "Colour"
    if operation == "auto_color":
        return "Auto Colour"
    if operation == "effect":
        return f"Effect ({effect_id.replace('_', ' ').title()})"
    return operation.replace("_", " ").title()


def _save_rgb_preserving_metadata(rgb: Any, src_meta_path: Path, dst_path: Path) -> None:
    """Save RGB numpy array to `dst_path` preserving EXIF/ICC from `src_meta_path` atomically."""
    from PIL import Image

    exif_bytes = None
    icc_profile = None
    if src_meta_path.is_file():
        try:
            with Image.open(src_meta_path) as src_img:
                exif_bytes = src_img.info.get("exif")
                icc_profile = src_img.info.get("icc_profile")
        except Exception:
            pass

    out_img = Image.fromarray(rgb)
    ext = dst_path.suffix.lower()
    save_kwargs: dict[str, Any] = {}
    if ext in (".jpg", ".jpeg"):
        save_kwargs["format"] = "JPEG"
        save_kwargs["quality"] = 95
        save_kwargs["subsampling"] = 0
    elif ext == ".png":
        save_kwargs["format"] = "PNG"
    elif ext == ".webp":
        save_kwargs["format"] = "WEBP"
        save_kwargs["quality"] = 95
    if exif_bytes and ext in (".jpg", ".jpeg", ".webp", ".png"):
        save_kwargs["exif"] = exif_bytes
    if icc_profile and ext in (".jpg", ".jpeg", ".webp", ".png"):
        save_kwargs["icc_profile"] = icc_profile

    tmp = dst_path.parent / f".__qe_{os.getpid()}_{uuid.uuid4().hex[:8]}{dst_path.suffix}"
    try:
        out_img.save(tmp, **save_kwargs)
        os.replace(tmp, dst_path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _process_single_photo(
    repo: Any,
    mid: int,
    *,
    operation: str,
    storage_mode: str,
    db_dir: Path | None,
    brightness: float,
    contrast: float,
    temperature: float,
    tint: float,
    effect_id: str,
    auto_options: Any,
    ro_exts: set[str],
) -> str:
    """Returns 'applied', 'skipped_video', 'skipped_cloud', 'skipped_missing', 'skipped_ro', or 'error'."""
    detail = repo.get_media_detail(int(mid))
    if not detail:
        return "skipped_missing"
    if detail.get("is_video"):
        return "skipped_video"
    fpath = _resolve_media_path(detail)
    if fpath is None:
        return "skipped_missing"
    if fpath.suffix.lower() in ro_exts:
        return "skipped_ro"
    if is_cloud_only_file(fpath):
        return "skipped_cloud"
    if not fpath.is_file():
        return "skipped_missing"

    import numpy as np
    from PIL import Image, ImageOps

    from src.imaging.opencv_engine import (
        PhotoAdjustmentRecipe,
        analyze_auto_adjust,
        detect_auto_straighten_angle,
        render_adjusted_image,
    )
    from src.imaging.recipe_persistence import (
        compute_file_sig,
        deserialize_recipe_envelope,
        file_sig_matches,
        serialize_recipe_envelope,
    )

    try:
        existing_backup = detail.get("original_backup_path") or detail.get("edit_backup_path")
        backup_ref = stash_original_before_edit(
            fpath,
            media_id=int(mid),
            existing_backup_path=existing_backup,
            storage_mode=storage_mode,
            db_dir=db_dir,
        )
        backup_resolved = resolve_original_backup_path(
            backup_ref, media_path=str(fpath), db_dir=db_dir
        )

        # Load existing recipe if signature matches current disk file
        recipe = PhotoAdjustmentRecipe()
        source_path = fpath
        raw_json, saved_sig = repo.get_media_recipe(int(mid))
        if raw_json and file_sig_matches(fpath, saved_sig):
            loaded_rec, _meta = deserialize_recipe_envelope(raw_json)
            if loaded_rec is not None:
                recipe = loaded_rec.copy()
                if backup_resolved is not None and backup_resolved.is_file() and not is_cloud_only_file(backup_resolved):
                    source_path = backup_resolved

        with Image.open(source_path) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            base_rgb = np.array(pil_img.convert("RGB"), dtype=np.uint8)

        if operation == "auto_adjust":
            auto_rec = analyze_auto_adjust(base_rgb, options=auto_options)
            recipe.brightness = auto_rec.brightness
            recipe.contrast = auto_rec.contrast
            recipe.highlights = auto_rec.highlights
            recipe.shadows = auto_rec.shadows
            recipe.blacks = auto_rec.blacks
            recipe.clarity = auto_rec.clarity
            recipe.temperature = auto_rec.temperature
            recipe.tint = auto_rec.tint
            recipe.saturation = auto_rec.saturation
            recipe.dehaze = auto_rec.dehaze
            recipe.sharpen = auto_rec.sharpen
            recipe.denoise = auto_rec.denoise
            recipe.denoise_chroma = auto_rec.denoise_chroma
            recipe.straighten_deg = auto_rec.straighten_deg
            recipe.perspective_v = auto_rec.perspective_v
        elif operation == "auto_straighten":
            angle = float(detect_auto_straighten_angle(base_rgb) or 0.0)
            recipe.straighten_deg = angle
        elif operation == "exposure":
            recipe.brightness = float(brightness)
            recipe.contrast = float(contrast)
        elif operation == "auto_exposure":
            auto_rec = analyze_auto_adjust(base_rgb)
            recipe.brightness = auto_rec.brightness
            recipe.contrast = auto_rec.contrast
            recipe.highlights = auto_rec.highlights
            recipe.shadows = auto_rec.shadows
        elif operation == "color":
            recipe.temperature = float(temperature)
            recipe.tint = float(tint)
        elif operation == "auto_color":
            auto_rec = analyze_auto_adjust(base_rgb)
            recipe.temperature = auto_rec.temperature
            recipe.tint = auto_rec.tint
            recipe.saturation = auto_rec.saturation
        elif operation == "effect":
            eff_str = str(effect_id or "none")
            if eff_str.startswith("preset:"):
                from src.core.edit_presets import apply_preset_to_recipe, get_user_preset_recipe

                preset_rec = get_user_preset_recipe(eff_str[7:])
                if preset_rec is not None:
                    recipe = apply_preset_to_recipe(recipe, preset_rec)
                else:
                    return "skipped_missing"
            else:
                recipe.effect = eff_str

        rendered = render_adjusted_image(base_rgb, recipe)
        _save_rgb_preserving_metadata(rendered, source_path, fpath)

        new_sig = compute_file_sig(fpath)
        envelope_json = serialize_recipe_envelope(recipe)
        repo.record_pixel_edit_backup(int(mid), str(backup_ref), edited_at=int(time.time()))
        repo.set_media_recipe(int(mid), envelope_json, new_sig)
        return "applied"
    except Exception:
        logger.error("Quick edit failed for media_id=%s (%s)", mid, fpath, exc_info=True)
        return "error"


class _GridQuickEditSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(list, dict, str)


class _GridQuickEditRunnable(QRunnable):
    def __init__(
        self,
        repo: Any,
        media_ids: list[int],
        *,
        operation: str,
        label: str,
        storage_mode: str,
        db_dir: Path | None,
        brightness: float,
        contrast: float,
        temperature: float,
        tint: float,
        effect_id: str,
        auto_options: Any,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.signals = _GridQuickEditSignals()
        self._repo = repo
        self._media_ids = list(media_ids)
        self._operation = operation
        self._label = label
        self._storage_mode = storage_mode
        self._db_dir = db_dir
        self._brightness = brightness
        self._contrast = contrast
        self._temperature = temperature
        self._tint = tint
        self._effect_id = effect_id
        self._auto_options = auto_options

    def run(self) -> None:
        applied_ids: list[int] = []
        counts: dict[str, int] = {}
        try:
            ro_exts = _read_only_extensions()
            total = len(self._media_ids)
            for idx, mid in enumerate(self._media_ids, 1):
                status = _process_single_photo(
                    self._repo,
                    int(mid),
                    operation=self._operation,
                    storage_mode=self._storage_mode,
                    db_dir=self._db_dir,
                    brightness=self._brightness,
                    contrast=self._contrast,
                    temperature=self._temperature,
                    tint=self._tint,
                    effect_id=self._effect_id,
                    auto_options=self._auto_options,
                    ro_exts=ro_exts,
                )
                counts[status] = counts.get(status, 0) + 1
                if status == "applied":
                    applied_ids.append(int(mid))
                try:
                    self.signals.progress.emit(idx, total)
                except RuntimeError:
                    return
            try:
                self.signals.finished.emit(applied_ids, counts, self._label)
            except RuntimeError:
                pass
        finally:
            try:
                self._repo.engine.close_thread_connections()
            except Exception:
                pass


def _format_skip_suffix(counts: dict[str, int]) -> str:
    skipped = (
        counts.get("skipped_video", 0)
        + counts.get("skipped_cloud", 0)
        + counts.get("skipped_missing", 0)
        + counts.get("skipped_ro", 0)
    )
    if skipped <= 0:
        return ""
    parts: list[str] = []
    if counts.get("skipped_video"):
        parts.append(f"{counts['skipped_video']} video")
    if counts.get("skipped_cloud"):
        parts.append(f"{counts['skipped_cloud']} cloud-only")
    if counts.get("skipped_ro"):
        parts.append(f"{counts['skipped_ro']} read-only")
    if counts.get("skipped_missing"):
        parts.append(f"{counts['skipped_missing']} missing")
    return f" (skipped {', '.join(parts)})"


def _finalize_grid_edit(mw: Any, applied_ids: list[int], counts: dict[str, int], label: str) -> None:
    if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "clear_edit_preview_pixmaps"):
        mw.grid_view.clear_edit_preview_pixmaps()
    for mid in applied_ids:
        if hasattr(mw, "_refresh_media_after_pixel_change"):
            mw._refresh_media_after_pixel_change(int(mid))
    if hasattr(mw, "_update_revert_button_state"):
        mw._update_revert_button_state()
    skip_suffix = _format_skip_suffix(counts)
    n_applied = len(applied_ids)
    if hasattr(mw, "show_status_message"):
        if n_applied > 0:
            mw.show_status_message(f"✓ Applied {label} to {n_applied} photo(s){skip_suffix}", 4000)
        else:
            mw.show_status_message(f"No editable photos updated for {label}{skip_suffix}", 4000)


def apply_quick_edit_in_grid(
    mw: Any,
    operation: str,
    *,
    media_ids: list[int] | None = None,
    brightness: float = 0.0,
    contrast: float = 0.0,
    temperature: float = 0.0,
    tint: float = 0.0,
    effect_id: str = "none",
    auto_options: Any = None,
    synchronous: bool = False,
) -> None:
    """Apply a quick adjustment or effect to selected Gallery photos without leaving Grid View."""
    gv = getattr(mw, "grid_view", None)
    sel = list(media_ids) if media_ids is not None else (
        gv.selected_media_ids() if gv is not None and hasattr(gv, "selected_media_ids") else list(getattr(mw, "_selected_ids", []))
    )
    if not sel:
        return
    if auto_options is None and operation == "auto_adjust":
        ribbon = getattr(mw, "ribbon", None)
        if ribbon is not None and hasattr(ribbon, "get_auto_adjust_options"):
            auto_options = ribbon.get_auto_adjust_options()

    label = _operation_label(operation, effect_id=effect_id)
    storage_mode = str(
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(
            ORIGINALS_STORAGE_MODE_KEY, STORAGE_MODE_CENTRAL
        )
        or STORAGE_MODE_CENTRAL
    )
    db_dir = resolve_db_dir_from_repo(mw.catalog_repo)
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"Applying {label} to {len(sel)} photo(s)...", 5000)

    if synchronous:
        ro_exts = _read_only_extensions()
        applied_ids: list[int] = []
        counts: dict[str, int] = {}
        for mid in sel:
            status = _process_single_photo(
                mw.catalog_repo,
                int(mid),
                operation=operation,
                storage_mode=storage_mode,
                db_dir=db_dir,
                brightness=brightness,
                contrast=contrast,
                temperature=temperature,
                tint=tint,
                effect_id=effect_id,
                auto_options=auto_options,
                ro_exts=ro_exts,
            )
            counts[status] = counts.get(status, 0) + 1
            if status == "applied":
                applied_ids.append(int(mid))
        _finalize_grid_edit(mw, applied_ids, counts, label)
        return

    worker = _GridQuickEditRunnable(
        mw.catalog_repo,
        sel,
        operation=operation,
        label=label,
        storage_mode=storage_mode,
        db_dir=db_dir,
        brightness=brightness,
        contrast=contrast,
        temperature=temperature,
        tint=tint,
        effect_id=effect_id,
        auto_options=auto_options,
    )
    if not hasattr(mw, "_active_quick_edit_workers"):
        mw._active_quick_edit_workers = []
    mw._active_quick_edit_workers.append(worker)

    def _on_progress(done: int, total: int) -> None:
        try:
            if hasattr(mw, "show_status_message"):
                mw.show_status_message(f"Applying {label} ({done}/{total})...", 5000)
        except RuntimeError:
            pass

    def _on_finished(applied_ids: list[int], counts: dict[str, int], lbl: str) -> None:
        try:
            if hasattr(mw, "_active_quick_edit_workers") and worker in mw._active_quick_edit_workers:
                mw._active_quick_edit_workers.remove(worker)
            _finalize_grid_edit(mw, applied_ids, counts, lbl)
        except RuntimeError:
            pass

    worker.signals.progress.connect(_on_progress, Qt.ConnectionType.QueuedConnection)
    worker.signals.finished.connect(_on_finished, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(worker)


def revert_selection_in_grid(mw: Any, media_ids: list[int] | None = None) -> int:
    """Restore selected edited photos from the Original Images vault (or .OriginalFiles) in place."""
    gv = getattr(mw, "grid_view", None)
    sel = list(media_ids) if media_ids is not None else (
        gv.selected_media_ids() if gv is not None and hasattr(gv, "selected_media_ids") else list(getattr(mw, "_selected_ids", []))
    )
    if not sel:
        return 0
    repo = mw.catalog_repo
    db_dir = resolve_db_dir_from_repo(repo)
    reverted = 0
    for mid in sel:
        detail = repo.get_media_detail(int(mid))
        if not detail:
            continue
        fpath = _resolve_media_path(detail)
        if fpath is None:
            continue
        b_raw = detail.get("original_backup_path") or detail.get("edit_backup_path")
        b_resolved = resolve_original_backup_path(
            b_raw, media_path=str(fpath), db_dir=db_dir
        )
        if b_resolved is not None and b_resolved.is_file():
            shutil.copy2(b_resolved, fpath)
            delete_original_backup(b_raw, media_path=str(fpath), db_dir=db_dir)
            if hasattr(mw, "_on_pixel_edit_reverted"):
                mw._on_pixel_edit_reverted(int(mid))
            else:
                repo.clear_pixel_edit_backup(int(mid))
                if hasattr(mw, "_refresh_media_after_pixel_change"):
                    mw._refresh_media_after_pixel_change(int(mid))
            reverted += 1
    if hasattr(mw, "_update_revert_button_state"):
        mw._update_revert_button_state()
    if hasattr(mw, "show_status_message"):
        if reverted:
            mw.show_status_message(f"✓ Reverted {reverted} photo(s) to original", 4000)
        else:
            mw.show_status_message("No original backups found for selected photo(s)", 3000)
    return reverted
