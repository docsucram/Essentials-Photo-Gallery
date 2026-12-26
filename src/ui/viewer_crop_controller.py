"""Crop, aspect ratio, straighten, perspective, flip, and AI expand controller for SingleMediaViewer."""

from __future__ import annotations

import logging
from typing import Any
import math
import os
import numpy as np
from PySide6.QtCore import QObject, QRectF, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from src.imaging.opencv_engine import detect_auto_straighten_angle
from src.ui.legacy_widgets import ImageGraphicsView
from src.ui.viewer_retouch_controller import PixelArrayUndoCommand
from src.ui.viewer_save_helper import RecipeUndoCommand

logger = logging.getLogger(__name__)


def set_crop_mode(self, enabled: bool, *, focus_straighten: bool = False, rerender: bool = True) -> None:
    was_crop_mode = bool(getattr(self, "is_crop_mode", False))
    self.is_crop_mode = bool(enabled)
    if hasattr(self, "scene") and hasattr(self.scene, "set_crop_mode"):
        self.scene.set_crop_mode(self.is_crop_mode)

    if self.is_crop_mode:
        self.hydrate_saved_recipe_if_needed()
        self._dismiss_depth_light_pane_if_active(keep_fine_tune=focus_straighten)
        self._crop_pre_existing_rect = self.current_recipe.crop_rect
        self._crop_pre_existing_straighten_deg = float(getattr(self.current_recipe, "straighten_deg", 0.0))
        self._crop_pre_existing_persp_v = float(getattr(self.current_recipe, "perspective_v", 0.0))
        self._crop_pre_existing_persp_h = float(getattr(self.current_recipe, "perspective_h", 0.0))
        self._crop_pre_existing_flip_h = bool(getattr(self.current_recipe, "flip_h", False))
        self._crop_pre_existing_flip_v = bool(getattr(self.current_recipe, "flip_v", False))
        self._crop_perspective_v = self._crop_pre_existing_persp_v
        self._crop_perspective_h = self._crop_pre_existing_persp_h
        self._crop_flip_h = self._crop_pre_existing_flip_h
        self._crop_flip_v = self._crop_pre_existing_flip_v
        self._crop_valid_inscribed_rect = None
        self._crop_committed = False

        self.stop_face_tagging_mode()
        self.set_retouch_mode(False)
        self.set_red_eye_mode(False)
        self.set_markup_mode(False)
        self._update_face_overlays_visibility()
        self.graphics_view.setDragMode(ImageGraphicsView.NoDrag)
        if not getattr(self, "_use_ribbon_crop_controls", False):
            self.crop_toolbar.show()
            self._position_floating_toolbars()
            self.crop_toolbar.raise_()
        else:
            self.crop_toolbar.hide()

        # WLPG behavior: if image was already cropped/straightened/warped, temporarily display
        # the uncropped/unrotated image with the crop/straighten overlay placed on top!
        has_pre_geo = (
            self._crop_pre_existing_rect is not None
            or abs(self._crop_pre_existing_straighten_deg) >= 0.05
            or abs(self._crop_pre_existing_persp_v) >= 0.1
            or abs(self._crop_pre_existing_persp_h) >= 0.1
            or self._crop_pre_existing_flip_h
            or self._crop_pre_existing_flip_v
        )
        if has_pre_geo:
            self.current_recipe.crop_rect = None
            self.current_recipe.straighten_deg = 0.0
            self.current_recipe.perspective_v = 0.0
            self.current_recipe.perspective_h = 0.0
            self.current_recipe.flip_h = False
            self.current_recipe.flip_v = False
            self._original_pixmap = None
            self._render_current_recipe()
        self.set_zoom_mode("fit")

        # Capture a clean base RGB for ultra-fast 60 FPS live perspective/flip preview
        if self.display_proxy_rgb is not None:
            self._crop_preview_base_rgb = self.display_proxy_rgb.copy()
        elif self.master_np_rgb is not None:
            self._crop_preview_base_rgb = self.master_np_rgb.copy()
        else:
            self._crop_preview_base_rgb = None

        self.scene.crop_rect_item.set_master_scale(1.0)

        if self._crop_pre_existing_rect is not None:
            ml, mt, mr, mb = self._crop_pre_existing_rect
            pw = max(4.0, float(mr - ml))
            ph = max(4.0, float(mb - mt))
            self.scene.crop_rect_item.setRect(QRectF(float(ml), float(mt), pw, ph))
            self.scene.crop_rect_item.show()
            self._sync_crop_ratio_from_rect(self.scene.crop_rect_item.rect())
            self._show_status("Crop & Straighten: Drag handles or corners • X swap, G grid, B compare, Enter apply, Esc cancel", 5000)
        else:
            if self.current_pil_image is not None:
                w, h = self.current_pil_image.size
                cw, ch = w * 0.85, h * 0.85
                self.scene.crop_rect_item.setRect(QRectF((w - cw) / 2.0, (h - ch) / 2.0, cw, ch))
                self.scene.crop_rect_item.show()
                self._sync_crop_ratio_from_rect(self.scene.crop_rect_item.rect())
            self._show_status("Crop & Straighten: Drag handles to frame or corners to rotate • X swap, G grid, B compare, Enter apply, Esc cancel", 5000)

        self._sync_crop_straighten_ui(self._crop_pre_existing_straighten_deg)
        if abs(self._crop_pre_existing_straighten_deg) >= 0.05:
            self.scene.set_straighten_deg(self._crop_pre_existing_straighten_deg)
        if (
            abs(self._crop_perspective_v) >= 0.1
            or abs(self._crop_perspective_h) >= 0.1
            or self._crop_flip_h
            or self._crop_flip_v
        ):
            self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)

        self._update_crop_custom_disclosure()
        self._update_crop_apply_button_text()
        if focus_straighten and hasattr(self, "btn_crop_straighten_line"):
            self.btn_crop_straighten_line.setChecked(True)
        self.crop_mode_changed.emit(True)
        self.crop_ui_state_changed.emit()
    else:
        self.set_split_compare_enabled(False)
        self.crop_toolbar.hide()
        self._crop_preview_base_rgb = None
        self._crop_valid_inscribed_rect = None
        self._crop_perspective_v = 0.0
        self._crop_perspective_h = 0.0
        self._crop_flip_h = False
        self._crop_flip_v = False
        if hasattr(self, "btn_crop_ai_expand"):
            self.btn_crop_ai_expand.setChecked(False)
        if hasattr(self, "btn_crop_straighten_line"):
            self.btn_crop_straighten_line.blockSignals(True)
            self.btn_crop_straighten_line.setChecked(False)
            self.btn_crop_straighten_line.blockSignals(False)
        self._sync_crop_straighten_ui(0.0, emit_signal=False)
        self.scene.set_allow_ai_expand(False)
        self.scene.perspective_preview_active = False
        self.scene.crop_rect_item.set_fine_grid_active(False)
        self.scene.clear_crop_rect()
        if self.pixmap_item:
            self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
            self.pixmap_item.setRotation(0.0)
            if abs(self.pixmap_item.scale() - 1.0) > 1e-4:
                self.pixmap_item.setScale(1.0)
        self._update_face_overlays_visibility()
        if not self.is_retouch_mode and not self.is_red_eye_mode and not self.is_face_tag_mode:
            self.graphics_view.viewport().unsetCursor()
            self.graphics_view.setDragMode(ImageGraphicsView.ScrollHandDrag)

        # If user exited without committing (e.g. Cancel button or Esc), restore previous crop/geometry
        had_pre_geo = (
            getattr(self, "_crop_pre_existing_rect", None) is not None
            or abs(getattr(self, "_crop_pre_existing_straighten_deg", 0.0)) >= 0.05
            or abs(getattr(self, "_crop_pre_existing_persp_v", 0.0)) >= 0.1
            or abs(getattr(self, "_crop_pre_existing_persp_h", 0.0)) >= 0.1
            or bool(getattr(self, "_crop_pre_existing_flip_h", False))
            or bool(getattr(self, "_crop_pre_existing_flip_v", False))
        )
        if not getattr(self, "_crop_committed", False):
            if had_pre_geo:
                self.current_recipe.crop_rect = self._crop_pre_existing_rect
                self.current_recipe.straighten_deg = float(getattr(self, "_crop_pre_existing_straighten_deg", 0.0))
                self.current_recipe.perspective_v = float(getattr(self, "_crop_pre_existing_persp_v", 0.0))
                self.current_recipe.perspective_h = float(getattr(self, "_crop_pre_existing_persp_h", 0.0))
                self.current_recipe.flip_h = bool(getattr(self, "_crop_pre_existing_flip_h", False))
                self.current_recipe.flip_v = bool(getattr(self, "_crop_pre_existing_flip_v", False))
                self._original_pixmap = None
            if rerender and (was_crop_mode or had_pre_geo) and self.master_np_rgb is not None:
                self._render_current_recipe()
                self.set_zoom_mode("fit")
            self.recipe_changed.emit(self.current_recipe)

        self._crop_pre_existing_rect = None
        self._crop_pre_existing_straighten_deg = 0.0
        self._crop_pre_existing_persp_v = 0.0
        self._crop_pre_existing_persp_h = 0.0
        self._crop_pre_existing_flip_h = False
        self._crop_pre_existing_flip_v = False
        self._crop_committed = False
        self._show_status("", 0)
        self.crop_mode_changed.emit(False)


def _load_saved_custom_ratios(self) -> list[dict[str, Any]]:
    import json
    from PySide6.QtCore import QSettings

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    raw = settings.value("crop/custom_ratios", "[]")
    try:
        items = json.loads(raw) if isinstance(raw, str) else list(raw or [])
    except Exception:
        items = []
    valid: list[dict[str, Any]] = []
    for it in items:
        if isinstance(it, dict) and "name" in it and "w" in it and "h" in it:
            try:
                w_v = float(it["w"])
                h_v = float(it["h"])
                if w_v > 0 and h_v > 0:
                    valid.append({"name": str(it["name"]), "w": w_v, "h": h_v})
            except (TypeError, ValueError):
                pass
    return valid


def _save_custom_ratios_to_settings(self) -> None:
    import json
    from PySide6.QtCore import QSettings

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    settings.setValue("crop/custom_ratios", json.dumps(self._saved_custom_ratios))


def _rebuild_crop_ratio_combo(self, select_text: str | None = None) -> None:
    self._updating_crop_inputs = True
    try:
        current = select_text if select_text is not None else self.combo_crop_ratio.currentText()
        self.combo_crop_ratio.clear()
        standard_items = [
            "Free",
            "Original",
            "1:1 (Square)",
            "4:3",
            "3:2",
            "5:4",
            "16:9",
            "Full Image (Uncrop)",
            "Custom",
        ]
        self.combo_crop_ratio.addItems(standard_items)
        for item in self._saved_custom_ratios:
            self.combo_crop_ratio.addItem(item["name"])
        idx = self.combo_crop_ratio.findText(current)
        self.combo_crop_ratio.setCurrentIndex(idx if idx >= 0 else 0)
    finally:
        self._updating_crop_inputs = False


def _update_crop_custom_disclosure(self) -> None:
    text = self.combo_crop_ratio.currentText()
    is_custom = text == "Custom"
    is_saved = any(it["name"] == text for it in getattr(self, "_saved_custom_ratios", []))
    if hasattr(self, "crop_custom_ratio_widget"):
        self.crop_custom_ratio_widget.setVisible(is_custom)
    if hasattr(self, "btn_crop_delete_ratio"):
        self.btn_crop_delete_ratio.setVisible(is_saved)
    if hasattr(self, "crop_toolbar"):
        self.crop_toolbar.adjustSize()
        self._position_floating_toolbars()


def _on_crop_save_ratio_clicked(self) -> None:
    w_str = self.txt_crop_w.text().strip()
    h_str = self.txt_crop_h.text().strip()
    try:
        w_val = float(w_str)
        h_val = float(h_str)
    except ValueError:
        self._show_status("Enter valid positive W and H values before saving.", 3000)
        return
    if w_val <= 0 or h_val <= 0:
        self._show_status("Enter positive W and H values before saving.", 3000)
        return

    w_disp = str(int(w_val) if w_val.is_integer() else w_val)
    h_disp = str(int(h_val) if h_val.is_integer() else h_val)
    base_name = f"{w_disp}:{h_disp}"
    existing_names = {self.combo_crop_ratio.itemText(i) for i in range(self.combo_crop_ratio.count())}
    name = base_name
    if name in existing_names:
        name = f"{base_name} (Saved)"
        idx = 2
        while name in existing_names:
            name = f"{base_name} ({idx})"
            idx += 1

    self._saved_custom_ratios.append({"name": name, "w": w_val, "h": h_val})
    self._save_custom_ratios_to_settings()
    self._rebuild_crop_ratio_combo(select_text=name)
    self._update_crop_custom_disclosure()
    self._show_status(f"Saved custom crop ratio: {name}", 2500)


def _on_crop_delete_ratio_clicked(self) -> None:
    name = self.combo_crop_ratio.currentText()
    before_len = len(self._saved_custom_ratios)
    self._saved_custom_ratios = [it for it in self._saved_custom_ratios if it["name"] != name]
    if len(self._saved_custom_ratios) != before_len:
        self._save_custom_ratios_to_settings()
        self._rebuild_crop_ratio_combo(select_text="Free")
        self._on_crop_ratio_changed("Free")
        self._show_status(f"Removed custom crop ratio: {name}", 2500)


def _on_crop_grid_clicked(self) -> None:
    mode = self.scene.crop_rect_item.cycle_grid_mode()
    self.set_crop_grid_mode(mode)


def set_crop_grid_mode(self, mode: str) -> None:
    self.scene.crop_rect_item.set_grid_mode(mode)
    labels = {
        "thirds": ("Grid: 3×3 ▾", "Rule of Thirds (3×3)"),
        "fine": ("Grid: 9×9 ▾", "Fine Grid (9×9)"),
        "golden": ("Grid: Phi ▾", "Golden Ratio (Phi)"),
        "diagonals": ("Grid: Diag ▾", "Diagonals"),
        "crosshair": ("Grid: + ▾", "Center Crosshair"),
        "none": ("Grid: Off ▾", "No Grid"),
    }
    btn_text, desc = labels.get(mode, ("Grid ▾", mode))
    if hasattr(self, "btn_crop_grid"):
        self.btn_crop_grid.setText(btn_text)
    self._show_status(f"Crop grid: {desc} (G to cycle)", 2000)
    self.crop_ui_state_changed.emit()


def set_crop_ratio_text(self, text: str) -> None:
    if hasattr(self, "combo_crop_ratio"):
        idx = self.combo_crop_ratio.findText(text)
        if idx >= 0 and self.combo_crop_ratio.currentIndex() != idx:
            self.combo_crop_ratio.setCurrentIndex(idx)
        else:
            self._on_crop_ratio_changed(text)
    self.crop_ui_state_changed.emit()


def set_crop_custom_ratio(self, w: float, h: float) -> None:
    if hasattr(self, "txt_crop_w") and hasattr(self, "txt_crop_h"):
        self.txt_crop_w.setText(f"{w:g}")
        self.txt_crop_h.setText(f"{h:g}")
        self._on_crop_custom_text_edited()
    self.crop_ui_state_changed.emit()


def set_crop_straighten_deg(self, deg: float) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    clamped = max(-15.0, min(15.0, float(deg)))
    self._sync_crop_straighten_ui(clamped)
    self.scene.set_straighten_deg(clamped)
    if (
        abs(getattr(self, "_crop_perspective_v", 0.0)) >= 0.1
        or abs(getattr(self, "_crop_perspective_h", 0.0)) >= 0.1
        or getattr(self, "_crop_flip_h", False)
        or getattr(self, "_crop_flip_v", False)
    ):
        self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def set_crop_perspective_v(self, val: float) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._crop_perspective_v = max(-100.0, min(100.0, float(val)))
    self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def set_crop_perspective_h(self, val: float) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._crop_perspective_h = max(-100.0, min(100.0, float(val)))
    self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def set_crop_flip_h(self, enabled: bool) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._crop_flip_h = bool(enabled)
    self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def set_crop_flip_v(self, enabled: bool) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._crop_flip_v = bool(enabled)
    self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def set_crop_perspective_dragging(self, active: bool) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self.scene.crop_rect_item.set_fine_grid_active(bool(active))
    if not active:
        self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)


def _update_crop_geometry_preview(self, *, fast_preview: bool = True, clamp_crop_box: bool = True) -> None:
    """Warps the cached display proxy live at 60 FPS for interactive Perspective & Flip preview."""
    if not getattr(self, "is_crop_mode", False) or self.master_np_rgb is None or self.pixmap_item is None:
        return
    from src.imaging.opencv_engine import apply_geometry_transform

    pv = float(getattr(self, "_crop_perspective_v", 0.0))
    ph = float(getattr(self, "_crop_perspective_h", 0.0))
    fh = bool(getattr(self, "_crop_flip_h", False))
    fv = bool(getattr(self, "_crop_flip_v", False))
    rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
    mh, mw = self.master_np_rgb.shape[:2]

    has_persp_or_flip = abs(pv) >= 0.1 or abs(ph) >= 0.1 or fh or fv
    self.scene.perspective_preview_active = has_persp_or_flip
    if not has_persp_or_flip:
        self._crop_valid_inscribed_rect = None
        if getattr(self, "_adjusted_pixmap", None) is not None:
            self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
            self.pixmap_item.setScale(1.0)
            self.pixmap_item.setPixmap(self._adjusted_pixmap)
            self.pixmap_item.setTransformOriginPoint(self._adjusted_pixmap.width() / 2.0, self._adjusted_pixmap.height() / 2.0)
            self.pixmap_item.setRotation(rot_deg)
        return

    base_rgb = getattr(self, "_crop_preview_base_rgb", None)
    if base_rgb is None:
        base_rgb = self.master_np_rgb
    bh, bw = base_rgb.shape[:2]
    warped, valid_sub = apply_geometry_transform(
        base_rgb,
        straighten_deg=rot_deg,
        perspective_v=pv,
        perspective_h=ph,
        flip_h=fh,
        flip_v=fv,
        auto_crop=False,
        ai_fill=False,
        fast_preview=fast_preview,
    )
    wh, ww = warped.shape[:2]
    qimg = QImage(warped.data, ww, wh, ww * 3, QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)
    # Rotation is baked into the homography; anchor origin at (0, 0) so scaling proxy -> master stays centered at (0, 0, mw, mh)!
    self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
    self.pixmap_item.setRotation(0.0)
    self.pixmap_item.setPixmap(pix)
    if ww > 0 and ww != mw:
        self.pixmap_item.setScale(float(mw) / float(ww))
    else:
        self.pixmap_item.setScale(1.0)

    if valid_sub is not None and bw > 0 and bh > 0:
        sx = float(mw) / float(bw)
        sy = float(mh) / float(bh)
        vl = max(0, min(mw - 2, int(round(valid_sub[0] * sx))))
        vt = max(0, min(mh - 2, int(round(valid_sub[1] * sy))))
        vr = max(vl + 2, min(mw, int(round(valid_sub[2] * sx))))
        vb = max(vt + 2, min(mh, int(round(valid_sub[3] * sy))))
        self._crop_valid_inscribed_rect = (vl, vt, vr, vb)

        ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
        if clamp_crop_box and not ai_on and (abs(pv) >= 0.1 or abs(ph) >= 0.1):
            cur_r = self.scene.get_crop_rect()
            if cur_r is not None:
                nl = max(float(vl), cur_r.left())
                nt = max(float(vt), cur_r.top())
                nr = min(float(vr), cur_r.right())
                nb = min(float(vb), cur_r.bottom())
                if nr - nl >= 16.0 and nb - nt >= 16.0:
                    self.scene.crop_rect_item.setRect(QRectF(nl, nt, nr - nl, nb - nt))
                else:
                    self.scene.crop_rect_item.setRect(QRectF(float(vl), float(vt), float(vr - vl), float(vb - vt)))
    else:
        self._crop_valid_inscribed_rect = None


def run_crop_auto_perspective(self, mode: str = "vertical") -> tuple[float, float, float]:
    if self.master_np_rgb is None or not getattr(self, "is_crop_mode", False):
        return (0.0, 0.0, 0.0)
    from src.imaging.opencv_engine import estimate_auto_perspective

    deg, pv, ph = estimate_auto_perspective(self.master_np_rgb, mode=mode)
    self._sync_crop_straighten_ui(deg)
    self.scene.set_straighten_deg(deg)
    self._crop_perspective_v = pv
    self._crop_perspective_h = ph
    self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=True)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()

    parts = [
        txt
        for cond, txt in (
            (abs(deg) >= 0.1, f"{deg:+.1f}° tilt"),
            (abs(pv) >= 0.5, f"{int(round(pv)):+d} Vertical"),
            (abs(ph) >= 0.5, f"{int(round(ph)):+d} Horizontal"),
        )
        if cond
    ]
    if parts:
        self._show_status("Auto Perspective: " + ", ".join(parts) + " (Enter to apply)", 3500)
    else:
        self._show_status("No strong vertical/horizontal lines detected", 3000)
    return (deg, pv, ph)


def reset_crop_geometry(self) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._crop_perspective_v = 0.0
    self._crop_perspective_h = 0.0
    self._crop_flip_h = False
    self._crop_flip_v = False
    self._sync_crop_straighten_ui(0.0)
    self.scene.set_straighten_deg(0.0)
    self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()
    self._show_status("Straighten, Perspective & Flip reset", 2200)


def get_crop_ribbon_state(self) -> dict[str, Any]:
    items: list[str] = []
    cur_txt = "Free"
    if hasattr(self, "combo_crop_ratio"):
        items = [self.combo_crop_ratio.itemText(i) for i in range(self.combo_crop_ratio.count())]
        cur_txt = self.combo_crop_ratio.currentText() or "Free"
    rect = self.scene.get_crop_rect() if hasattr(self, "scene") else None
    dims_txt = ""
    if rect is not None and rect.width() > 0 and rect.height() > 0:
        dims_txt = f"{int(round(rect.width()))} × {int(round(rect.height()))} px"
    try:
        cw = float(self.txt_crop_w.text().strip()) if hasattr(self, "txt_crop_w") and self.txt_crop_w.text().strip() else 4.0
        ch = float(self.txt_crop_h.text().strip()) if hasattr(self, "txt_crop_h") and self.txt_crop_h.text().strip() else 3.0
    except ValueError:
        cw, ch = 4.0, 3.0
    ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
    will_fill = bool(
        hasattr(self, "btn_crop_toolbar_apply")
        and "Fill" in self.btn_crop_toolbar_apply.text()
    )
    return {
        "ratio_items": items,
        "ratio_text": cur_txt,
        "show_delete_ratio": bool(hasattr(self, "btn_crop_delete_ratio") and self.btn_crop_delete_ratio.isVisible()),
        "show_custom_ratio": cur_txt == "Custom",
        "custom_w": cw,
        "custom_h": ch,
        "dims_text": dims_txt,
        "flip_h": bool(getattr(self, "_crop_flip_h", False)),
        "flip_v": bool(getattr(self, "_crop_flip_v", False)),
        "grid_mode": self.scene.crop_rect_item.grid_mode() if hasattr(self, "scene") else "thirds",
        "straighten_deg": float(getattr(self.scene, "crop_rotation_deg", 0.0)),
        "straighten_line_checked": bool(hasattr(self, "btn_crop_straighten_line") and self.btn_crop_straighten_line.isChecked()),
        "guided_upright_checked": bool(getattr(self.scene, "guided_upright_mode", False)),
        "perspective_v": float(getattr(self, "_crop_perspective_v", 0.0)),
        "perspective_h": float(getattr(self, "_crop_perspective_h", 0.0)),
        "ai_expand": ai_on,
        "will_fill": will_fill,
    }


def _on_crop_ratio_changed(self, text: str) -> None:
    if getattr(self, "_updating_crop_inputs", False):
        return
    self._update_crop_custom_disclosure()
    if self.current_pil_image is None:
        return
    img_w, img_h = self.current_pil_image.size
    if img_w <= 0 or img_h <= 0:
        return

    self._updating_crop_inputs = True
    try:
        if text in ("Free", "Ratio"):
            self.txt_crop_w.setText("")
            self.txt_crop_h.setText("")
            self.scene.crop_rect_item.set_aspect_ratio(None)
            self.scene.crop_rect_updated.emit()
            return

        if text == "Custom":
            w_str = self.txt_crop_w.text().strip()
            h_str = self.txt_crop_h.text().strip()
            try:
                w_v = float(w_str)
                h_v = float(h_str)
                if w_v > 0 and h_v > 0:
                    self.scene.crop_rect_item.set_aspect_ratio(w_v / h_v)
                    self.scene.crop_rect_updated.emit()
                    return
            except ValueError:
                pass
            self.scene.crop_rect_item.set_aspect_ratio(None)
            self.scene.crop_rect_updated.emit()
            return

        if text == "Full Image (Uncrop)":
            self.txt_crop_w.setText("")
            self.txt_crop_h.setText("")
            self.scene.crop_rect_item.set_aspect_ratio(None)
            self.scene.crop_rect_item.setRect(QRectF(0, 0, float(img_w), float(img_h)))
            self.scene.crop_rect_updated.emit()
            return

        w_val: float
        h_val: float
        saved_match = next(
            (it for it in getattr(self, "_saved_custom_ratios", []) if it["name"] == text),
            None,
        )
        if saved_match is not None:
            w_val = float(saved_match["w"])
            h_val = float(saved_match["h"])
        elif text == "Original":
            import math
            g = math.gcd(img_w, img_h)
            if g > 1 and img_w // g < 100:
                w_val = float(img_w // g)
                h_val = float(img_h // g)
            else:
                w_val = round(float(img_w) / float(img_h), 2)
                h_val = 1.0
        elif text == "1:1 (Square)":
            w_val, h_val = 1.0, 1.0
        elif text == "4:3":
            w_val, h_val = 4.0, 3.0
        elif text == "3:4":
            w_val, h_val = 3.0, 4.0
        elif text == "3:2":
            w_val, h_val = 3.0, 2.0
        elif text == "2:3":
            w_val, h_val = 2.0, 3.0
        elif text == "5:4":
            w_val, h_val = 5.0, 4.0
        elif text == "4:5":
            w_val, h_val = 4.0, 5.0
        elif text == "16:9":
            w_val, h_val = 16.0, 9.0
        elif text == "9:16":
            w_val, h_val = 9.0, 16.0
        else:
            return

        self.txt_crop_w.setText(str(int(w_val) if w_val.is_integer() else w_val))
        self.txt_crop_h.setText(str(int(h_val) if h_val.is_integer() else h_val))
        target_ratio = float(w_val) / float(h_val)
        self.scene.crop_rect_item.set_aspect_ratio(target_ratio)
        self.scene.crop_rect_updated.emit()
    finally:
        self._updating_crop_inputs = False


def _on_crop_swap_clicked(self) -> None:
    """Flips crop orientation (Portrait <-> Landscape) for both the active crop box and ratio."""
    rect = self.scene.get_crop_rect()
    cur_ratio = self.scene.crop_rect_item.aspect_ratio()

    w_str = self.txt_crop_w.text().strip()
    h_str = self.txt_crop_h.text().strip()

    self._updating_crop_inputs = True
    try:
        if cur_ratio is not None and cur_ratio > 0:
            new_ratio = 1.0 / cur_ratio
            if w_str and h_str:
                self.txt_crop_w.setText(h_str)
                self.txt_crop_h.setText(w_str)
                try:
                    self._match_crop_combo_to_inputs(float(h_str), float(w_str))
                except ValueError:
                    pass
            self.scene.crop_rect_item.set_aspect_ratio(new_ratio)
            if rect is not None and not rect.isEmpty():
                self.scene.crop_rect_item.setRect(
                    self.scene._clamp_rect_to_scene(self.scene.crop_rect_item.rect())
                )
            self.scene.crop_rect_updated.emit()
        elif rect is not None and not rect.isEmpty():
            cx, cy = rect.center().x(), rect.center().y()
            nw, nh = rect.height(), rect.width()
            bounds = self.scene._crop_bounds_rect()
            if not bounds.isEmpty() and nw > 0 and nh > 0:
                scale = min(1.0, bounds.width() / nw, bounds.height() / nh)
                nw *= scale
                nh *= scale
            flipped = QRectF(cx - nw / 2.0, cy - nh / 2.0, nw, nh)
            self.scene.crop_rect_item.setRect(self.scene._clamp_rect_to_scene(flipped))
            self.scene.crop_rect_updated.emit()
        self._update_crop_custom_disclosure()
    finally:
        self._updating_crop_inputs = False


def _on_crop_custom_text_edited(self) -> None:
    """Applies custom aspect ratio as user types in Width or Height boxes."""
    if getattr(self, "_updating_crop_inputs", False):
        return
    w_str = self.txt_crop_w.text().strip()
    h_str = self.txt_crop_h.text().strip()
    if not w_str or not h_str:
        self._updating_crop_inputs = True
        try:
            self.scene.crop_rect_item.set_aspect_ratio(None)
            self.scene.crop_rect_updated.emit()
            self.combo_crop_ratio.setCurrentText("Custom")
        finally:
            self._updating_crop_inputs = False
        return

    try:
        w_val = float(w_str)
        h_val = float(h_str)
    except ValueError:
        return

    if w_val <= 0 or h_val <= 0:
        return

    self._updating_crop_inputs = True
    try:
        target_ratio = w_val / h_val
        self.scene.crop_rect_item.set_aspect_ratio(target_ratio)
        self.scene.crop_rect_updated.emit()
        self._match_crop_combo_to_inputs(w_val, h_val)
    finally:
        self._updating_crop_inputs = False


def _sync_crop_ratio_from_rect(self, rect: QRectF) -> None:
    if self.scene.crop_rect_item.aspect_ratio() is None:
        self._updating_crop_inputs = True
        try:
            self.combo_crop_ratio.setCurrentText("Free")
        finally:
            self._updating_crop_inputs = False
        return
    if rect.width() > 0 and rect.height() > 0:
        self._match_crop_combo_to_inputs(rect.width(), rect.height())


def _match_crop_combo_to_inputs(self, w_val: float, h_val: float) -> None:
    """Updates combo box selection if the ratio matches one of the presets."""
    ratio = w_val / h_val
    presets = [
        ("1:1 (Square)", 1.0),
        ("4:3", 4.0 / 3.0),
        ("3:2", 3.0 / 2.0),
        ("5:4", 5.0 / 4.0),
        ("16:9", 16.0 / 9.0),
    ]
    for it in getattr(self, "_saved_custom_ratios", []):
        presets.append((it["name"], float(it["w"]) / float(it["h"])))
    for name, r in presets:
        if abs(ratio - r) < 0.005 or abs(ratio - (1.0 / r)) < 0.005:
            self.combo_crop_ratio.setCurrentText(name)
            return
    self.combo_crop_ratio.setCurrentText("Custom")


def _sync_crop_straighten_ui(self, deg: float, *, emit_signal: bool = True) -> None:
    clamped = max(-15.0, min(15.0, float(deg)))
    if hasattr(self, "slider_crop_straighten"):
        self.slider_crop_straighten.blockSignals(True)
        self.slider_crop_straighten.setValue(int(round(clamped * 10.0)))
        self.slider_crop_straighten.blockSignals(False)
    if hasattr(self, "lbl_crop_straighten"):
        self.lbl_crop_straighten.setText(f"{float(deg):.1f}°")
    if emit_signal:
        self.straighten_preview_changed.emit(clamped)


def _on_crop_straighten_slider_changed(self, value: int) -> None:
    if getattr(self, "_updating_crop_inputs", False) or not getattr(self, "is_crop_mode", False):
        return
    deg = float(value) / 10.0
    if hasattr(self, "lbl_crop_straighten"):
        self.lbl_crop_straighten.setText(f"{deg:.1f}°")
    self.scene.set_straighten_deg(deg)
    self._update_crop_apply_button_text()
    self.straighten_preview_changed.emit(deg)


def _on_crop_straighten_line_toggled(self, checked: bool) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self.scene.set_straighten_line_mode(bool(checked))
    if checked:
        self._show_status(
            "Straighten: Click and drag along a horizon or vertical edge to level the photo",
            4500,
        )


def _on_crop_straighten_line_finished(self, new_deg: float) -> None:
    if hasattr(self, "btn_crop_straighten_line"):
        self.btn_crop_straighten_line.blockSignals(True)
        self.btn_crop_straighten_line.setChecked(False)
        self.btn_crop_straighten_line.blockSignals(False)
    self._sync_crop_straighten_ui(new_deg)
    self._update_crop_apply_button_text()
    self._show_status(f"Straightened to {new_deg:+.1f}°", 2500)


def _reset_crop_straighten(self) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    self._sync_crop_straighten_ui(0.0)
    self.scene.set_straighten_deg(0.0)
    self._update_crop_apply_button_text()
    self._show_status("Straighten reset to 0.0°", 2000)


def _on_crop_auto_straighten_clicked(self) -> None:
    if self.master_np_rgb is None or not getattr(self, "is_crop_mode", False):
        return
    angle = max(-15.0, min(15.0, float(detect_auto_straighten_angle(self.master_np_rgb))))
    self._sync_crop_straighten_ui(angle)
    self.scene.set_straighten_deg(angle)
    self._update_crop_apply_button_text()
    self._show_status(f"Auto straighten: {angle:+.1f}° (click Apply to commit)", 3000)


def _on_crop_scene_updated(self) -> None:
    if not getattr(self, "is_crop_mode", False):
        return
    rot = float(getattr(self.scene, "crop_rotation_deg", 0.0))
    self._sync_crop_straighten_ui(rot)
    self._update_crop_apply_button_text()
    self.crop_ui_state_changed.emit()


def _update_crop_apply_button_text(self) -> None:
    if not hasattr(self, "btn_crop_toolbar_apply"):
        return
    ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
    will_fill = False
    if ai_on:
        rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
        pv = float(getattr(self, "_crop_perspective_v", 0.0))
        ph = float(getattr(self, "_crop_perspective_h", 0.0))
        rect = self.scene.get_crop_rect()
        extends_outside = False
        if rect is not None and self.master_np_rgb is not None:
            mh, mw = self.master_np_rgb.shape[:2]
            extends_outside = (
                rect.left() < -0.5
                or rect.top() < -0.5
                or rect.right() > mw + 0.5
                or rect.bottom() > mh + 0.5
            )
        will_fill = extends_outside or abs(rot_deg) >= 0.05 or abs(pv) >= 0.1 or abs(ph) >= 0.1
    self.btn_crop_toolbar_apply.setText("Apply & Fill" if will_fill else "Apply")


def _on_crop_ai_expand_toggled(self, checked: bool) -> None:
    if checked:
        from src.ui.dialogs import prompt_and_download_lama_addon
        if not prompt_and_download_lama_addon(self, "Crop AI Expand"):
            if hasattr(self, "btn_crop_ai_expand"):
                self.btn_crop_ai_expand.blockSignals(True)
                self.btn_crop_ai_expand.setChecked(False)
                self.btn_crop_ai_expand.blockSignals(False)
            self.scene.set_allow_ai_expand(False)
            self._update_crop_apply_button_text()
            return
    self.scene.set_allow_ai_expand(bool(checked))
    self._update_crop_apply_button_text()
    if checked:
        self._show_status(
            "AI Expand enabled: drag crop handles outside the photo (up to 25%) or rotate to fill margins.",
            4500,
        )


def apply_crop(self) -> bool:
    """Applies the active CropScene rectangle and rotation angle non-destructively to the recipe."""
    if self.master_np_rgb is None:
        return False
    rect = self.scene.get_crop_rect()
    if rect is None or rect.width() < 4 or rect.height() < 4:
        return False

    # Reset any live preview rotation/scale on pixmap item
    rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
    persp_v = float(getattr(self, "_crop_perspective_v", 0.0))
    persp_h = float(getattr(self, "_crop_perspective_h", 0.0))
    flip_h = bool(getattr(self, "_crop_flip_h", False))
    flip_v = bool(getattr(self, "_crop_flip_v", False))
    if self.pixmap_item:
        self.pixmap_item.setRotation(0.0)
        self.pixmap_item.setScale(1.0)

    master_h, master_w = self.master_np_rgb.shape[:2]
    raw_l = int(round(rect.left()))
    raw_t = int(round(rect.top()))
    raw_r = int(round(rect.right()))
    raw_b = int(round(rect.bottom()))

    ai_expand_on = bool(
        hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked()
    )
    extends_outside = raw_l < 0 or raw_t < 0 or raw_r > master_w or raw_b > master_h
    has_warp = abs(rot_deg) >= 0.05 or abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1

    if ai_expand_on and (extends_outside or has_warp):
        import os
        max_px_x = max(16, master_w // 4)
        max_px_y = max(16, master_h // 4)
        el = max(-max_px_x, min(master_w - 1, raw_l))
        et = max(-max_px_y, min(master_h - 1, raw_t))
        er = max(el + 4, min(master_w + max_px_x, raw_r))
        eb = max(et + 4, min(master_h + max_px_y, raw_b))

        from src.imaging.opencv_engine import (
            apply_geometry_transform,
            expand_canvas_with_ai_fill,
            straighten_with_ai_fill,
        )

        before_px = self.master_np_rgb.copy()

        def _compute_ai_expand(src_rgb: np.ndarray) -> np.ndarray:
            work_rgb = src_rgb
            if abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1 or flip_h or flip_v:
                work_rgb, _ = apply_geometry_transform(
                    work_rgb,
                    straighten_deg=rot_deg,
                    perspective_v=persp_v,
                    perspective_h=persp_h,
                    flip_h=flip_h,
                    flip_v=flip_v,
                    auto_crop=False,
                    ai_fill=True,
                    fast_preview=False,
                )
            elif abs(rot_deg) >= 0.05:
                work_rgb = straighten_with_ai_fill(work_rgb, rot_deg)
            if extends_outside:
                return expand_canvas_with_ai_fill(work_rgb, el, et, er, eb)
            if not (el <= 3 and et <= 3 and er >= master_w - 3 and eb >= master_h - 3):
                return work_rgb[max(0, et):min(master_h, eb), max(0, el):min(master_w, er)].copy()
            return work_rgb

        def _apply_ai_expand_result(result_rgb: np.ndarray | None, err: Exception | None) -> None:
            self._ai_expand_in_progress = False
            if err is not None or result_rgb is None:
                self._show_status("AI Expand / Straighten failed — please try again", 3500)
                return
            self.master_np_rgb = result_rgb
            self.current_recipe.crop_rect = None
            self.current_recipe.straighten_deg = 0.0
            self._crop_committed = True
            self._original_pixmap = None
            cmd = PixelArrayUndoCommand(self, before_px, self.master_np_rgb.copy(), "AI Expand Canvas")
            self.undo_stack.push(cmd)
            self.set_crop_mode(False)
            self._update_display_proxy()
            self._render_current_recipe()
            self.set_zoom_mode("fit")
            if self.current_media_id is not None:
                self.pixel_edit_saved.emit(self.current_media_id, "")
            self._show_status("✓ AI Expand applied", 3000)

        if "PYTEST_CURRENT_TEST" in os.environ:
            try:
                _apply_ai_expand_result(_compute_ai_expand(before_px), None)
            except Exception as exc:
                _apply_ai_expand_result(None, exc)
            return True

        if getattr(self, "_ai_expand_in_progress", False):
            return False
        self._ai_expand_in_progress = True
        self._show_status("Applying AI Expand / Straighten Fill...", 0)
        req_media_id = self.current_media_id
        req_gen = self._master_render_gen

        pool = getattr(self, "_ai_expand_pool", None)
        if pool is None:
            from PySide6.QtCore import QThreadPool
            pool = QThreadPool(self)
            pool.setMaxThreadCount(1)
            self._ai_expand_pool = pool
            self._ai_expand_workers: set[Any] = set()

        class _AiExpandSig(QObject):
            done = Signal(object, object)

        class _AiExpandWorker(QRunnable):
            def __init__(self, img_arr: np.ndarray, sig: _AiExpandSig) -> None:
                super().__init__()
                self.setAutoDelete(False)
                self._img = img_arr
                self._sig = sig

            def run(self) -> None:
                try:
                    res = _compute_ai_expand(self._img)
                    try:
                        self._sig.done.emit(res, None)
                    except RuntimeError:
                        pass
                except Exception as exc:
                    try:
                        self._sig.done.emit(None, exc)
                    except RuntimeError:
                        pass

        sig = _AiExpandSig(self)
        worker = _AiExpandWorker(before_px, sig)
        self._ai_expand_workers.add(worker)

        def _on_done(res_rgb: Any, err: Any, w: Any = worker, s: Any = sig) -> None:
            try:
                self._ai_expand_workers.discard(w)
            except RuntimeError:
                return
            try:
                s.deleteLater()
            except RuntimeError:
                pass
            try:
                if self.current_media_id != req_media_id or self._master_render_gen != req_gen:
                    self._ai_expand_in_progress = False
                    return
                _apply_ai_expand_result(res_rgb, err)
            except RuntimeError:
                return

        sig.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        pool.start(worker)
        return True

    ml = max(0, min(master_w - 1, raw_l))
    mt = max(0, min(master_h - 1, raw_t))
    mr = max(ml + 1, min(master_w, raw_r))
    mb = max(mt + 1, min(master_h, raw_b))

    # Check if crop covers virtually the entire image (within 3px margin): Uncrop!
    if ml <= 3 and mt <= 3 and mr >= master_w - 3 and mb >= master_h - 3:
        new_crop = None
    else:
        new_crop = (ml, mt, mr, mb)

    before = self.current_recipe.copy()
    before.crop_rect = getattr(self, "_crop_pre_existing_rect", None)
    before.straighten_deg = float(getattr(self, "_crop_pre_existing_straighten_deg", before.straighten_deg))
    before.perspective_v = float(getattr(self, "_crop_pre_existing_persp_v", before.perspective_v))
    before.perspective_h = float(getattr(self, "_crop_pre_existing_persp_h", before.perspective_h))
    before.flip_h = bool(getattr(self, "_crop_pre_existing_flip_h", before.flip_h))
    before.flip_v = bool(getattr(self, "_crop_pre_existing_flip_v", before.flip_v))

    self.current_recipe.straighten_deg = float(rot_deg) if abs(rot_deg) >= 0.05 else 0.0
    self.current_recipe.perspective_v = float(persp_v) if abs(persp_v) >= 0.1 else 0.0
    self.current_recipe.perspective_h = float(persp_h) if abs(persp_h) >= 0.1 else 0.0
    self.current_recipe.flip_h = bool(flip_h)
    self.current_recipe.flip_v = bool(flip_v)

    if (abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1) and not getattr(self.current_recipe, "straighten_ai_fill", False):
        from src.imaging.opencv_engine import (
            build_perspective_homography,
            compute_inscribed_rect_for_homography,
        )
        H_fin = build_perspective_homography(
            master_w, master_h,
            straighten_deg=self.current_recipe.straighten_deg,
            perspective_v=self.current_recipe.perspective_v,
            perspective_h=self.current_recipe.perspective_h,
        )
        ix1, iy1, ix2, iy2 = compute_inscribed_rect_for_homography(master_w, master_h, H_fin)
        if new_crop is not None:
            cl = max(ix1, new_crop[0])
            ct = max(iy1, new_crop[1])
            cr = min(ix2, new_crop[2])
            cb = min(iy2, new_crop[3])
            if cr > cl + 4 and cb > ct + 4:
                new_crop = (cl, ct, cr, cb)
            else:
                new_crop = (ix1, iy1, ix2, iy2)
        else:
            new_crop = (ix1, iy1, ix2, iy2)
    elif abs(rot_deg) >= 0.05:
        # Without AI Expand, clamp any explicit crop box inside the rotated inscribed rect
        # so mirrored/blank corner wedges never leak into the cropped result.
        if new_crop is not None and not getattr(self.current_recipe, "straighten_ai_fill", False):
            import math
            rad = math.radians(abs(self.current_recipe.straighten_deg))
            sin_a = math.sin(rad)
            cos_a = math.cos(rad)
            fw, fh = float(master_w), float(master_h)
            factor = 1.0 / (cos_a + (fw / fh) * sin_a if fw > fh else cos_a + (fh / fw) * sin_a)
            in_w = max(10, int(fw * factor * 0.985))
            in_h = max(10, int(fh * factor * 0.985))
            ix1 = max(0, (master_w - in_w) // 2)
            iy1 = max(0, (master_h - in_h) // 2)
            ix2 = min(master_w, ix1 + in_w)
            iy2 = min(master_h, iy1 + in_h)
            cl = max(ix1, new_crop[0])
            ct = max(iy1, new_crop[1])
            cr = min(ix2, new_crop[2])
            cb = min(iy2, new_crop[3])
            if cr > cl + 4 and cb > ct + 4:
                new_crop = (cl, ct, cr, cb)
            else:
                new_crop = None

    self.current_recipe.crop_rect = new_crop
    self._crop_committed = True
    self._original_pixmap = None

    if abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1:
        action_name = "Crop & Perspective"
    elif flip_h or flip_v:
        action_name = "Crop & Flip"
    else:
        action_name = "Crop Photo" if new_crop is not None else "Uncrop Photo"
    cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), action_name)
    self.undo_stack.push(cmd)
    self.set_crop_mode(False)
    self._render_current_recipe()
    self.set_zoom_mode("fit")
    self.recipe_changed.emit(self.current_recipe)
    self._show_status(f"{action_name} applied", 2500)
    return True
