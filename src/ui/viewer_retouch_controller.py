"""
Spot Fix (Blemish Healing, Object Eraser, Red Eye Removal) & Async Inpainting Controller
for SingleMediaViewer.

Extracted from ``src/ui/media_viewer.py`` to keep interactive retouching,
cursor caching, and background worker threads modular with zero circular imports.
"""

from __future__ import annotations

import math
import os
import threading
from typing import Any, Literal

import cv2
import numpy as np
from PySide6.QtCore import QMetaObject, QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QPainter, QPen, QPixmap, QUndoCommand
from PySide6.QtWidgets import QMessageBox

from src.ui.legacy_widgets import ImageGraphicsView


class PixelArrayUndoCommand(QUndoCommand):
    """
    High-efficiency undo/redo command for destructive raster operations.
    Stores only the modified bounding box slice (patch) when dimensions match,
    reducing memory consumption by >95% compared to full-frame copying.
    """

    def __init__(
        self,
        viewer: Any,
        before_np: np.ndarray,
        after_np: np.ndarray,
        description: str,
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        if viewer is not None:
            viewer._has_destructive_pixel_edits = True

        # If array shapes and dtypes match, compute the minimal bounding box of modified pixels
        if before_np.shape == after_np.shape and before_np.dtype == after_np.dtype and before_np.size > 0:
            diff = np.any(before_np != after_np, axis=-1) if before_np.ndim == 3 else (before_np != after_np)
            if np.any(diff):
                rows = np.any(diff, axis=1)
                cols = np.any(diff, axis=0)
                rmin, rmax = np.where(rows)[0][[0, -1]]
                cmin, cmax = np.where(cols)[0][[0, -1]]
                # 1-pixel margin bounded by image extent
                y1 = max(0, int(rmin))
                y2 = min(before_np.shape[0], int(rmax) + 1)
                x1 = max(0, int(cmin))
                x2 = min(before_np.shape[1], int(cmax) + 1)

                self.bbox = (y1, y2, x1, x2)
                self.before_patch = before_np[y1:y2, x1:x2].copy()
                self.after_patch = after_np[y1:y2, x1:x2].copy()
                self.full_frame = False
            else:
                self.bbox = (0, 0, 0, 0)
                self.before_patch = np.empty(
                    (0, 0, before_np.shape[2] if before_np.ndim == 3 else 1), dtype=before_np.dtype
                )
                self.after_patch = self.before_patch.copy()
                self.full_frame = False
        else:
            self.full_frame = True
            self.before_patch = before_np.copy()
            self.after_patch = after_np.copy()
            self.bbox = None
        self._first_redo = True

    @classmethod
    def from_roi_patch(
        cls,
        viewer: Any,
        bbox: tuple[int, int, int, int],
        before_patch: np.ndarray,
        after_patch: np.ndarray,
        description: str,
        parent=None,
    ) -> PixelArrayUndoCommand:
        """Fast constructor using a pre-computed ROI patch without scanning full-frame arrays."""
        obj = cls.__new__(cls)
        QUndoCommand.__init__(obj, description, parent)
        obj.viewer = viewer
        obj.bbox = bbox
        obj.before_patch = before_patch.copy()
        obj.after_patch = after_patch.copy()
        obj.full_frame = False
        obj._first_redo = True
        return obj

    def undo(self) -> None:
        self._first_redo = False
        if getattr(self, "_before_markup_elements", None) is not None:
            self.viewer._markup_elements = [
                self.viewer._clone_markup_element(e) for e in self._before_markup_elements
            ]
        if self.full_frame:
            self.viewer.master_np_rgb = self.before_patch.copy()
            self.viewer._update_display_proxy()
            self.viewer._render_current_recipe()
            self.viewer.set_zoom_mode("fit")
            return
        if self.bbox and self.viewer.master_np_rgb is not None:
            y1, y2, x1, x2 = self.bbox
            if y2 > y1 and x2 > x1:
                self.viewer.master_np_rgb[y1:y2, x1:x2] = self.before_patch
                self.viewer._refresh_viewport_after_master_roi(self.bbox)
                return
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        if getattr(self, "_after_markup_elements", None) is not None:
            self.viewer._markup_elements = [
                self.viewer._clone_markup_element(e) for e in self._after_markup_elements
            ]
        if self.full_frame:
            self.viewer.master_np_rgb = self.after_patch.copy()
            self.viewer._update_display_proxy()
            self.viewer._render_current_recipe()
            self.viewer.set_zoom_mode("fit")
            return
        if self.bbox and self.viewer.master_np_rgb is not None:
            y1, y2, x1, x2 = self.bbox
            if y2 > y1 and x2 > x1:
                self.viewer.master_np_rgb[y1:y2, x1:x2] = self.after_patch
                self.viewer._refresh_viewport_after_master_roi(self.bbox)
                return
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()


class _EraseSig(QObject):
    """Signal carrier for background LaMa Object Eraser inpainting."""

    done = Signal(object, object)


class _EraseWorker(QRunnable):
    """Background runnable executing LaMa / structure-texture object inpainting."""

    def __init__(self, img_arr: np.ndarray, m_arr: np.ndarray, sig: _EraseSig) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._img = img_arr
        self._mask = m_arr
        self._sig = sig

    def run(self) -> None:
        try:
            from src.imaging.creative_effects import inpaint_object_lama

            res = inpaint_object_lama(self._img, self._mask)
            self._sig.done.emit(res, None)
        except Exception as exc:
            try:
                self._sig.done.emit(None, exc)
            except RuntimeError:
                pass


class _RetouchSig(QObject):
    """Signal carrier for background frequency-separation blemish healing."""

    done = Signal(object, object)


class _RetouchWorker(QRunnable):
    """Background runnable executing frequency-separation blemish transfer."""

    def __init__(
        self,
        r_img: np.ndarray,
        r_msk: np.ndarray,
        r_m: int,
        inp_r: int,
        box_w: int,
        box_h: int,
        sig_obj: _RetouchSig,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._r_img = r_img
        self._r_msk = r_msk
        self._r_m = r_m
        self._inp_r = inp_r
        self._box_w = box_w
        self._box_h = box_h
        self._sig = sig_obj

    def run(self) -> None:
        try:
            res = compute_blemish_roi(
                self._r_img, self._r_msk, self._r_m, self._inp_r, self._box_w, self._box_h
            )
            self._sig.done.emit(res, None)
        except Exception as exc:
            try:
                self._sig.done.emit(None, exc)
            except RuntimeError:
                pass


def compute_blemish_roi(
    r_img: np.ndarray,
    r_msk: np.ndarray,
    r_m: int,
    inp_r: int,
    box_w: int,
    box_h: int,
) -> np.ndarray:
    """Frequency-separation blemish healing with directional donor texture transfer."""
    # 1. Frequency Separation: Decompose local ROI into Low and High frequencies
    sigma = max(2.0, min(8.0, float(r_m) / 3.0))
    k = int(2 * round(2 * sigma) + 1)
    roi_low = cv2.GaussianBlur(r_img, (k, k), sigma)
    roi_high = r_img.astype(np.float32) - roi_low.astype(np.float32)

    # 2. Inpaint low frequencies across the blemish to seamlessly interpolate color & lighting
    roi_low_inpainted = cv2.inpaint(
        roi_low,
        r_msk,
        inpaintRadius=inp_r,
        flags=cv2.INPAINT_TELEA,
    )

    # 3. Donor ring for sampling authentic surrounding skin texture
    outer_k = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE,
        (max(7, inp_r * 2 + 1), max(7, inp_r * 2 + 1)),
    )
    donor_ring = cv2.dilate(r_msk, outer_k, iterations=1) - r_msk

    # 4. Best-match directional donor texture transfer from the unblemished perimeter
    from src.imaging.creative_effects import transfer_best_donor_texture

    transferred_high, _ = transfer_best_donor_texture(
        r_img, roi_high, r_msk, donor_ring, box_w, box_h
    )

    # 5. Frequency Recombination: Base Low + Transferred High
    restored_roi = np.clip(
        roi_low_inpainted.astype(np.float32) + transferred_high, 0, 255
    ).astype(np.uint8)

    # 6. Feathered alpha blending along mask boundary for invisible edges
    soft_mask = cv2.GaussianBlur(
        r_msk.astype(np.float32) / 255.0, (5, 5), 1.2
    )[:, :, None]
    return np.clip(
        r_img.astype(np.float32) * (1.0 - soft_mask) + restored_roi.astype(np.float32) * soft_mask,
        0,
        255,
    ).astype(np.uint8)


def close_spot_fix_toolbar(viewer: Any) -> None:
    viewer.set_retouch_mode(False)
    viewer.set_red_eye_mode(False)
    viewer._show_status("Spot Fix closed", 2000)


def get_effective_brush_radius(viewer: Any) -> tuple[float, int]:
    """Calculates (scene_radius, master_radius) matching the screen cursor radius exactly."""
    tr = viewer.graphics_view.transform()
    scale = max(0.001, float(tr.m11()))
    r_screen = float(max(4, getattr(viewer, "retouch_radius", 20)))
    r_scene = max(1.0, r_screen / scale)
    r_master = max(2, int(round(r_scene)))
    return r_scene, r_master


def set_spot_fix_sub_mode(
    viewer: SingleMediaViewer, mode: Literal["retouch", "erase", "red_eye"]
) -> None:
    """Switches between Blemish healing, Object eraser (LaMa), and Red Eye removal under the shared spot fix toolbar."""
    viewer.spot_fix_sub_mode = mode
    if hasattr(viewer, "btn_spot_retouch"):
        viewer.btn_spot_retouch.blockSignals(True)
        viewer.btn_spot_retouch.setChecked(mode == "retouch")
        viewer.btn_spot_retouch.blockSignals(False)
    if hasattr(viewer, "btn_spot_erase"):
        viewer.btn_spot_erase.blockSignals(True)
        viewer.btn_spot_erase.setChecked(mode == "erase")
        viewer.btn_spot_erase.blockSignals(False)
    if hasattr(viewer, "btn_spot_red_eye"):
        viewer.btn_spot_red_eye.blockSignals(True)
        viewer.btn_spot_red_eye.setChecked(mode == "red_eye")
        viewer.btn_spot_red_eye.blockSignals(False)

    if mode == "retouch":
        viewer.is_retouch_mode = True
        viewer.is_red_eye_mode = False
        viewer._show_status(
            "Spot Fix (Blemish): Click or brush blemishes to heal • Shift+Drag for straight line • [ / ] to resize",
            5000,
        )
    elif mode == "erase":
        from src.ui.dialogs import prompt_and_download_lama_addon

        if not prompt_and_download_lama_addon(viewer, "Object Eraser"):
            viewer.set_spot_fix_sub_mode("retouch")
            return
        viewer.is_retouch_mode = True
        viewer.is_red_eye_mode = False
        viewer._show_status(
            "Spot Fix (Object Eraser): Paint over objects to erase • Shift+Drag for straight line • [ / ] to resize",
            5000,
        )
    else:
        viewer.is_retouch_mode = False
        viewer.is_red_eye_mode = True
        viewer._show_status(
            "Spot Fix (Red Eye): Click pupil or drag over eyes to neutralize flash glare • [ / ] to resize",
            5000,
        )

    if hasattr(viewer, "btn_lama_model"):
        viewer.btn_lama_model.setVisible(mode == "erase")
        if mode == "erase":
            from src.imaging.creative_effects import get_lama_model_status, is_lama_enabled

            status = get_lama_model_status()
            if not status["installed"] or not is_lama_enabled():
                viewer._refresh_lama_model_button()
            elif getattr(viewer, "_lama_warmup_in_progress", False):
                viewer.btn_lama_model.setText("AI Loading...")
                viewer.btn_lama_model.setEnabled(False)
            elif getattr(viewer, "_lama_warmup_done", False):
                viewer._refresh_lama_model_button()
            else:
                viewer.btn_lama_model.setText("AI Loading...")
                viewer.btn_lama_model.setEnabled(False)
                viewer._warmup_lama_async()
        if hasattr(viewer, "retouch_toolbar"):
            viewer.retouch_toolbar.adjustSize()
            viewer._position_floating_toolbars()

    viewer._update_retouch_cursor()


def warmup_lama_async(viewer: Any) -> None:
    """Pre-load LaMa ONNX session on a daemon thread so Object Eraser never stalls the UI."""
    if getattr(viewer, "_lama_warmup_started", False):
        return
    viewer._lama_warmup_started = True
    viewer._lama_warmup_in_progress = True

    def _worker() -> None:
        try:
            from src.imaging.creative_effects import (
                get_lama_inpaint_engine,
                get_lama_model_status,
                is_lama_enabled,
            )

            if get_lama_model_status().get("installed") and is_lama_enabled():
                get_lama_inpaint_engine()
        except Exception:
            pass
        finally:
            viewer._lama_warmup_in_progress = False
            viewer._lama_warmup_done = True
            # Marshal back onto the GUI thread (QTimer.singleShot from a raw Python thread has no Qt event loop)
            if not getattr(viewer, "_is_shutting_down", False):
                try:
                    QMetaObject.invokeMethod(viewer, "_on_lama_warmup_finished", Qt.QueuedConnection)
                except RuntimeError:
                    pass

    t = threading.Thread(target=_worker, daemon=True, name="LaMaWarmup")
    viewer._lama_warmup_thread = t
    t.start()


def on_lama_warmup_finished(viewer: Any) -> None:
    if hasattr(viewer, "btn_lama_model") and getattr(viewer, "spot_fix_sub_mode", "retouch") == "erase":
        viewer._refresh_lama_model_button()
        if hasattr(viewer, "retouch_toolbar"):
            viewer.retouch_toolbar.adjustSize()
            viewer._position_floating_toolbars()


def refresh_lama_model_button(viewer: Any) -> None:
    if not hasattr(viewer, "btn_lama_model"):
        return
    if viewer._lama_dl_thread is not None and viewer._lama_dl_thread.isRunning():
        return
    owner = viewer.window()
    if owner is not None and hasattr(owner, "get_active_addon_download"):
        active_dl = owner.get_active_addon_download("lama")
        if active_dl is not None:
            viewer._attach_lama_dl_thread(active_dl)
            return
    from src.imaging.creative_effects import get_lama_model_status, is_lama_enabled

    status = get_lama_model_status()
    if status["installed"]:
        if is_lama_enabled():
            viewer.btn_lama_model.setText("AI Model ✓")
            viewer.btn_lama_model.setToolTip(
                "Neural LaMa AI model is active. Click to disable and use basic inpainting (uninstall in Options → Add-ons)."
            )
        else:
            viewer.btn_lama_model.setText("AI Model (Off)")
            viewer.btn_lama_model.setToolTip(
                "Neural LaMa AI model is disabled (using basic inpainting). Click to re-enable."
            )
        viewer.btn_lama_model.setEnabled(True)
    else:
        viewer.btn_lama_model.setText(f"Enable AI ({status['size_mb']} MB)")
        viewer.btn_lama_model.setToolTip(
            f"Download optional LaMa neural model (~{status['size_mb']} MB) to AppData for higher-quality object removal"
        )
        viewer.btn_lama_model.setEnabled(True)


def attach_lama_dl_thread(viewer: Any, worker: Any) -> None:
    viewer._lama_dl_thread = worker
    viewer.btn_lama_model.setEnabled(True)
    viewer.btn_lama_model.setText("Downloading 0% (Cancel)")
    viewer.btn_lama_model.setToolTip("Downloading LaMa neural model — click to cancel")

    def _on_prog(done: int, total: int) -> None:
        try:
            pct = f"{int(min(99, (done * 100) // total))}%" if total > 0 else f"{done // (1024 * 1024)} MB"
            viewer.btn_lama_model.setText(f"Downloading {pct} (Cancel)")
        except RuntimeError:
            pass

    def _on_done(ok: bool, cancelled: bool, _err_msg: str) -> None:
        try:
            viewer._lama_dl_thread = None
            viewer._refresh_lama_model_button()
            if ok:
                viewer._show_status("AI Object Eraser (LaMa) downloaded and enabled.", 5000)
            elif cancelled:
                viewer._show_status("AI model download paused (partial file kept to resume later).", 4500)
            else:
                viewer._show_status("AI model download failed. Using built-in synthesizer.", 5000)
        except RuntimeError:
            pass

    worker.progress.connect(_on_prog)
    worker.finished_result.connect(_on_done)


def on_lama_model_clicked(viewer: Any) -> None:
    from src.imaging.creative_effects import (
        get_lama_model_status,
        is_lama_enabled,
        set_lama_enabled,
    )
    from src.workers.addon_download_worker import AddonDownloadThread

    if viewer._lama_dl_thread is not None and viewer._lama_dl_thread.isRunning():
        viewer._lama_dl_thread.cancel()
        return

    status = get_lama_model_status()
    if status["installed"]:
        new_state = not is_lama_enabled()
        set_lama_enabled(new_state)
        viewer._refresh_lama_model_button()
        if hasattr(viewer, "retouch_toolbar"):
            viewer.retouch_toolbar.adjustSize()
            viewer._position_floating_toolbars()
        if new_state:
            viewer._show_status("AI Object Eraser (LaMa) enabled.", 4000)
        else:
            viewer._show_status("AI Object Eraser (LaMa) disabled. Using basic inpainting.", 4000)
        return

    reply = QMessageBox.question(
        viewer,
        "Enable AI Object Eraser",
        f"Download the optional LaMa neural inpainting model (~{status['size_mb']} MB) "
        "to your local AppData folder?\n\n"
        "This also upgrades 3D Cinematic Motion background fill and Panorama corner gap filling. "
        "You can uninstall it anytime from this button.",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.Yes,
    )
    if reply != QMessageBox.Yes:
        return

    owner = viewer.window()
    if owner is not None and hasattr(owner, "start_background_addon_download"):
        worker = owner.start_background_addon_download("lama")
    else:
        worker = AddonDownloadThread("lama", viewer)
        worker.finished.connect(worker.deleteLater)
        worker.start()
    viewer._attach_lama_dl_thread(worker)


def set_retouch_mode(viewer: Any, enabled: bool) -> None:
    viewer.is_retouch_mode = bool(enabled)
    if viewer.is_retouch_mode:
        viewer.set_split_compare_mode(False)
        viewer._dismiss_depth_light_pane_if_active()
        viewer.stop_face_tagging_mode()
        viewer.set_crop_mode(False)
        viewer.set_markup_mode(False)
        viewer.is_red_eye_mode = False
        viewer.set_spot_fix_sub_mode("retouch")
        viewer._update_face_overlays_visibility()
        viewer.graphics_view.setDragMode(ImageGraphicsView.NoDrag)
        viewer.graphics_view.viewport().setMouseTracking(True)
        viewer._update_retouch_cursor()
        viewer.retouch_toolbar.show()
        viewer._position_floating_toolbars()
        viewer.retouch_toolbar.raise_()
    else:
        if not getattr(viewer, "is_red_eye_mode", False):
            viewer.retouch_toolbar.hide()
            viewer._show_status("", 0)
        viewer._clear_retouch_overlay()
        viewer._update_face_overlays_visibility()
        if not viewer.is_crop_mode and not getattr(viewer, "is_red_eye_mode", False):
            viewer.graphics_view.viewport().unsetCursor()
            viewer.graphics_view.setDragMode(ImageGraphicsView.ScrollHandDrag)


def update_retouch_cursor(viewer: Any, scene_pos: QPointF | None = None) -> None:
    """Constructs a high-visibility dual-ring circular cursor showing exact brush radius."""
    rad = max(4, int(getattr(viewer, "retouch_radius", 20)))
    sub_mode = getattr(viewer, "spot_fix_sub_mode", "retouch")
    cache_key = (sub_mode, rad)
    cursor = getattr(viewer, "_cached_retouch_cursor", None)
    if getattr(viewer, "_cached_retouch_cursor_key", None) != cache_key or cursor is None:
        d = rad * 2
        size = d + 6
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)

        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        center = size / 2.0
        r = d / 2.0

        is_red_eye = sub_mode == "red_eye"
        is_erase = sub_mode == "erase"

        # Outer dark shadow ring for high contrast over highlights and skin
        p.setPen(QPen(QColor(0, 0, 0, 210), 2.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(center - r, center - r, d, d)

        # Inner ring: amber/gold for blemish, magenta/violet for object eraser, soft cyan for red eye
        if is_red_eye:
            ring_color = QColor(100, 220, 255, 240)
            dot_color = QColor(255, 70, 70, 240)
        elif is_erase:
            ring_color = QColor(225, 110, 255, 240)
            dot_color = QColor(240, 160, 255, 240)
        else:
            ring_color = QColor(255, 200, 100, 240)
            dot_color = QColor(255, 255, 255, 240)

        p.setPen(QPen(ring_color, 1.2))
        p.drawEllipse(center - r, center - r, d, d)

        # Precise center targeting dot
        p.setPen(Qt.NoPen)
        p.setBrush(dot_color)
        p.drawEllipse(center - 1.5, center - 1.5, 3.0, 3.0)
        p.end()

        cursor = QCursor(pm, int(center), int(center))
        viewer._cached_retouch_cursor_key = cache_key
        viewer._cached_retouch_cursor = cursor

    if scene_pos is not None:
        if not viewer._is_scene_pos_on_canvas(scene_pos):
            viewer.graphics_view.viewport().setCursor(Qt.ArrowCursor)
            return
    else:
        pos_vp = viewer.graphics_view.viewport().mapFromGlobal(QCursor.pos())
        if viewer.graphics_view.viewport().rect().contains(pos_vp):
            sp = viewer.graphics_view.mapToScene(pos_vp)
            if not viewer._is_scene_pos_on_canvas(sp):
                viewer.graphics_view.viewport().setCursor(Qt.ArrowCursor)
                return

    viewer.graphics_view.viewport().setCursor(cursor)


def on_retouch_size_changed(viewer: Any, val: int) -> None:
    viewer.retouch_radius = max(6, int(val))
    if hasattr(viewer, "slider_retouch_size") and viewer.slider_retouch_size.value() != viewer.retouch_radius:
        viewer.slider_retouch_size.blockSignals(True)
        viewer.slider_retouch_size.setValue(viewer.retouch_radius)
        viewer.slider_retouch_size.blockSignals(False)
    if getattr(viewer, "is_retouch_mode", False) or getattr(viewer, "is_red_eye_mode", False):
        viewer._update_retouch_cursor()


def clear_retouch_overlay(viewer: Any) -> None:
    for it in viewer._retouch_preview_items:
        try:
            viewer.scene.removeItem(it)
        except Exception:
            pass
    viewer._retouch_preview_items.clear()
    viewer._retouch_mask = None
    viewer._retouch_active = False
    viewer._retouch_straight_line = False
    viewer._retouch_line_item = None
    viewer._retouch_guide_item = None
    viewer._retouch_line_start_scene = None
    viewer._retouch_line_start_master = None
    viewer._retouch_line_end_master = None


def is_scene_pos_on_canvas(viewer: Any, scene_pos: QPointF) -> bool:
    """Returns True only when scene_pos falls within the displayed photo canvas."""
    if viewer.master_np_rgb is None:
        return False
    if viewer.pixmap_item is not None:
        rect = viewer.pixmap_item.sceneBoundingRect()
        if not rect.isEmpty():
            return rect.contains(scene_pos)
    mh, mw = viewer.master_np_rgb.shape[:2]
    return 0.0 <= scene_pos.x() < float(mw) and 0.0 <= scene_pos.y() < float(mh)


def start_retouch(viewer: Any, scene_pos: QPointF, straight_line: bool = False) -> None:
    if not viewer._is_scene_pos_on_canvas(scene_pos):
        return
    mx, my = viewer._scene_to_master(scene_pos.x(), scene_pos.y())
    viewer._retouch_mask = np.zeros(viewer.master_np_rgb.shape[:2], dtype=np.uint8)
    r_scene, r_master = viewer._get_effective_brush_radius()
    viewer._retouch_straight_line = bool(straight_line)
    viewer._retouch_line_start_scene = QPointF(scene_pos)
    viewer._retouch_line_start_master = (mx, my)
    viewer._retouch_line_end_master = (mx, my)
    viewer._retouch_line_radius_master = r_master
    is_erase = getattr(viewer, "spot_fix_sub_mode", "retouch") == "erase"
    pen_col = QColor("#C040FF") if is_erase else QColor("#FF9900")
    brush_col = QColor(192, 64, 255, 110) if is_erase else QColor(255, 153, 0, 110)

    if viewer._retouch_straight_line:
        stroke_pen = QPen(brush_col, max(2.0, r_scene * 2.0), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        line_item = viewer.scene.addLine(
            scene_pos.x(), scene_pos.y(), scene_pos.x(), scene_pos.y(), stroke_pen
        )
        guide_pen = QPen(QColor(255, 255, 255, 230), 1.5, Qt.DashLine)
        guide_pen.setCosmetic(True)
        guide_item = viewer.scene.addLine(
            scene_pos.x(), scene_pos.y(), scene_pos.x(), scene_pos.y(), guide_pen
        )
        viewer._retouch_line_item = line_item
        viewer._retouch_guide_item = guide_item
        viewer._retouch_preview_items.extend([line_item, guide_item])
    else:
        cv2.circle(viewer._retouch_mask, (mx, my), r_master, 255, -1)
        c_item = viewer.scene.addEllipse(
            scene_pos.x() - r_scene,
            scene_pos.y() - r_scene,
            r_scene * 2,
            r_scene * 2,
            QPen(pen_col, 1),
            QBrush(brush_col),
        )
        viewer._retouch_preview_items.append(c_item)
    viewer._retouch_last_master_pt = (mx, my)
    viewer._retouch_active = True


def drag_retouch(viewer: Any, scene_pos: QPointF) -> None:
    if not viewer._retouch_active or viewer._retouch_mask is None or viewer.master_np_rgb is None:
        return
    if getattr(viewer, "_retouch_straight_line", False):
        # Clamp endpoint cleanly to the displayed canvas bounds so edge-to-edge scratches work smoothly
        if viewer.pixmap_item is not None and not viewer.pixmap_item.sceneBoundingRect().isEmpty():
            rect = viewer.pixmap_item.sceneBoundingRect()
            cx = max(rect.left(), min(rect.right(), scene_pos.x()))
            cy = max(rect.top(), min(rect.bottom(), scene_pos.y()))
        else:
            mh, mw = viewer.master_np_rgb.shape[:2]
            cx = max(0.0, min(float(mw - 1), scene_pos.x()))
            cy = max(0.0, min(float(mh - 1), scene_pos.y()))
        clamped = QPointF(cx, cy)
        start_s = viewer._retouch_line_start_scene or clamped
        if getattr(viewer, "_retouch_line_item", None) is not None:
            viewer._retouch_line_item.setLine(start_s.x(), start_s.y(), clamped.x(), clamped.y())
        if getattr(viewer, "_retouch_guide_item", None) is not None:
            viewer._retouch_guide_item.setLine(start_s.x(), start_s.y(), clamped.x(), clamped.y())
        viewer._retouch_line_end_master = viewer._scene_to_master(clamped.x(), clamped.y())
        return

    if not viewer._is_scene_pos_on_canvas(scene_pos):
        viewer._retouch_last_master_pt = None
        return
    mx, my = viewer._scene_to_master(scene_pos.x(), scene_pos.y())
    r_scene, r_master = viewer._get_effective_brush_radius()
    if viewer._retouch_last_master_pt is not None:
        cv2.line(viewer._retouch_mask, viewer._retouch_last_master_pt, (mx, my), 255, thickness=r_master * 2)
    cv2.circle(viewer._retouch_mask, (mx, my), r_master, 255, -1)
    is_erase = getattr(viewer, "spot_fix_sub_mode", "retouch") == "erase"
    brush_col = QColor(192, 64, 255, 110) if is_erase else QColor(255, 153, 0, 110)
    c_item = viewer.scene.addEllipse(
        scene_pos.x() - r_scene,
        scene_pos.y() - r_scene,
        r_scene * 2,
        r_scene * 2,
        QPen(Qt.NoPen),
        QBrush(brush_col),
    )
    viewer._retouch_preview_items.append(c_item)
    viewer._retouch_last_master_pt = (mx, my)


def finish_retouch(viewer: Any) -> None:
    if not viewer._retouch_active or viewer._retouch_mask is None or viewer.master_np_rgb is None:
        viewer._clear_retouch_overlay()
        return
    if getattr(viewer, "_retouch_straight_line", False):
        start_m = getattr(viewer, "_retouch_line_start_master", None)
        end_m = getattr(viewer, "_retouch_line_end_master", None)
        r_m = max(1, int(getattr(viewer, "_retouch_line_radius_master", 8)))
        if start_m is not None and end_m is not None:
            cv2.line(viewer._retouch_mask, start_m, end_m, 255, thickness=max(2, r_m * 2))
            cv2.circle(viewer._retouch_mask, start_m, r_m, 255, -1)
            cv2.circle(viewer._retouch_mask, end_m, r_m, 255, -1)
    viewer._retouch_active = False

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask_dilated = cv2.dilate(viewer._retouch_mask, kernel, iterations=1)
    if not np.any(mask_dilated > 0):
        viewer._clear_retouch_overlay()
        return

    before = viewer.master_np_rgb.copy()

    # If in Object Eraser mode, use LaMa ONNX / Multi-Scale Structure-Texture Inpainting
    if getattr(viewer, "spot_fix_sub_mode", "retouch") == "erase":
        from src.imaging.creative_effects import inpaint_object_lama

        def _apply_erased_result(result_rgb: np.ndarray | None, err: Exception | None) -> None:
            viewer._lama_erase_in_progress = False
            viewer._clear_retouch_overlay()
            if err is not None or result_rgb is None:
                viewer._show_status("Object Eraser failed — please try again", 3000)
                if getattr(viewer, "is_retouch_mode", False):
                    viewer._update_retouch_cursor()
                return
            viewer.master_np_rgb = result_rgb
            viewer._update_display_proxy()
            cmd = PixelArrayUndoCommand(viewer, before, viewer.master_np_rgb.copy(), "Erase Object")
            viewer.undo_stack.push(cmd)
            viewer._render_current_recipe()
            viewer._show_status("✓ Object erased", 3000)
            if viewer.current_media_id is not None:
                viewer.pixel_edit_saved.emit(viewer.current_media_id, "")
            if getattr(viewer, "is_retouch_mode", False):
                viewer._update_retouch_cursor()

        if "PYTEST_CURRENT_TEST" in os.environ:
            try:
                out_rgb = inpaint_object_lama(before, mask_dilated)
                _apply_erased_result(out_rgb, None)
            except Exception as exc:
                _apply_erased_result(None, exc)
            return

        if getattr(viewer, "_lama_erase_in_progress", False):
            viewer._clear_retouch_overlay()
            return
        viewer._lama_erase_in_progress = True
        viewer._show_status("Applying AI Object Eraser...", 0)
        req_media_id = viewer.current_media_id
        req_gen = viewer._master_render_gen
        mask_copy = mask_dilated.copy()

        pool = getattr(viewer, "_lama_erase_pool", None)
        if pool is None:
            pool = QThreadPool(viewer)
            pool.setMaxThreadCount(1)
            viewer._lama_erase_pool = pool
            viewer._lama_erase_workers = set()

        sig = _EraseSig(viewer)
        worker = _EraseWorker(before, mask_copy, sig)
        viewer._lama_erase_workers.add(worker)

        def _on_done(res_rgb: Any, err: Any, w: Any = worker, s: Any = sig) -> None:
            try:
                viewer._lama_erase_workers.discard(w)
                s.deleteLater()
            except RuntimeError:
                pass
            try:
                if viewer.current_media_id != req_media_id or viewer._master_render_gen != req_gen:
                    viewer._lama_erase_in_progress = False
                    viewer._clear_retouch_overlay()
                    return
                _apply_erased_result(res_rgb, err)
            except RuntimeError:
                pass

        sig.done.connect(_on_done, Qt.QueuedConnection)
        pool.start(worker)
        return

    h_full, w_full = viewer.master_np_rgb.shape[:2]
    _, r_master = viewer._get_effective_brush_radius()

    # Localize bounding box for high-performance sub-millisecond execution
    pts_y, pts_x = np.where(mask_dilated > 0)
    bw = int(np.max(pts_x) - np.min(pts_x)) + 1
    bh = int(np.max(pts_y) - np.min(pts_y)) + 1

    pad = max(32, int(max(bw, bh) * 1.5))
    y1 = max(0, int(np.min(pts_y)) - pad)
    y2 = min(h_full, int(np.max(pts_y)) + pad)
    x1 = max(0, int(np.min(pts_x)) - pad)
    x2 = min(w_full, int(np.max(pts_x)) + pad)

    roi_img = viewer.master_np_rgb[y1:y2, x1:x2].copy()
    roi_mask = mask_dilated[y1:y2, x1:x2].copy()
    inpaint_r = max(3, min(25, r_master // 2))

    def _commit_blemish_roi(blended_roi: np.ndarray) -> None:
        viewer._retouch_in_progress = False
        viewer.master_np_rgb[y1:y2, x1:x2] = blended_roi
        viewer._update_display_proxy()
        viewer._clear_retouch_overlay()
        cmd = PixelArrayUndoCommand.from_roi_patch(
            viewer, (y1, y2, x1, x2), roi_img, blended_roi, "Retouch Blemish"
        )
        viewer.undo_stack.push(cmd)
        viewer._render_current_recipe()
        if viewer.current_media_id is not None:
            viewer.pixel_edit_saved.emit(viewer.current_media_id, "")

    # Fast-path tiny blemish strokes (<400x400 ROI, ~10ms); offload larger strokes to avoid GUI stalls
    if (y2 - y1) * (x2 - x1) <= 160_000 or "PYTEST_CURRENT_TEST" in os.environ:
        _commit_blemish_roi(compute_blemish_roi(roi_img, roi_mask, r_master, inpaint_r, bw, bh))
        return

    if getattr(viewer, "_retouch_in_progress", False):
        viewer._clear_retouch_overlay()
        return
    viewer._retouch_in_progress = True
    viewer._show_status("Applying Retouch...", 0)
    req_media_id = viewer.current_media_id
    req_gen = viewer._master_render_gen

    pool = getattr(viewer, "_retouch_pool", None)
    if pool is None:
        pool = QThreadPool(viewer)
        pool.setMaxThreadCount(1)
        viewer._retouch_pool = pool
        viewer._retouch_workers = set()

    rsig = _RetouchSig(viewer)
    rworker = _RetouchWorker(roi_img, roi_mask, r_master, inpaint_r, bw, bh, rsig)
    viewer._retouch_workers.add(rworker)

    def _on_retouch_done(res_roi: Any, err: Any, w: Any = rworker, s: Any = rsig) -> None:
        try:
            viewer._retouch_workers.discard(w)
            s.deleteLater()
        except RuntimeError:
            pass
        try:
            if (
                err is not None
                or res_roi is None
                or viewer.current_media_id != req_media_id
                or viewer._master_render_gen != req_gen
            ):
                viewer._retouch_in_progress = False
                viewer._clear_retouch_overlay()
                viewer._show_status("", 0)
                return
            viewer._show_status("", 0)
            _commit_blemish_roi(res_roi)
        except RuntimeError:
            pass

    rsig.done.connect(_on_retouch_done, Qt.QueuedConnection)
    pool.start(rworker)


def set_red_eye_mode(viewer: Any, enabled: bool) -> None:
    viewer.is_red_eye_mode = bool(enabled)
    if viewer.is_red_eye_mode:
        viewer.set_split_compare_mode(False)
        viewer._dismiss_depth_light_pane_if_active()
        viewer.stop_face_tagging_mode()
        viewer.set_crop_mode(False)
        viewer.set_markup_mode(False)
        viewer.is_retouch_mode = False
        viewer.set_spot_fix_sub_mode("red_eye")
        viewer._update_face_overlays_visibility()
        viewer.graphics_view.setDragMode(ImageGraphicsView.NoDrag)
        viewer.graphics_view.viewport().setMouseTracking(True)
        viewer._update_retouch_cursor()
        viewer.retouch_toolbar.show()
        viewer._position_floating_toolbars()
        viewer.retouch_toolbar.raise_()
    else:
        if not getattr(viewer, "is_retouch_mode", False):
            viewer.retouch_toolbar.hide()
            viewer._show_status("", 0)
        if viewer._red_eye_item is not None:
            try:
                viewer.scene.removeItem(viewer._red_eye_item)
            except Exception:
                pass
            viewer._red_eye_item = None
        viewer._update_face_overlays_visibility()
        if not viewer.is_crop_mode and not getattr(viewer, "is_retouch_mode", False):
            viewer.graphics_view.viewport().unsetCursor()
            viewer.graphics_view.setDragMode(ImageGraphicsView.ScrollHandDrag)


def neutralize_red_eye_patch(
    patch: np.ndarray,
    in_region: np.ndarray,
    center_yx: tuple[float, float],
) -> np.ndarray | None:
    """
    Detects and neutralizes flash red-eye inside patch (float32 HxWx3 RGB):
    1. Isolates the connected red pupil core closest to center_yx.
    2. Dilates the pupil mask by 3px into the anti-aliased pupil-iris transition zone and weights by
       continuous redness excess so no maroon/brownish outer fringe remains.
    3. Preserves bright corneal specular catchlights (where min(G, B) > 110) while neutralizing excess red.
    4. Smoothly shades the pupil interior with radial darkening from center to edge.
    """
    r = patch[:, :, 0]
    g = patch[:, :, 1]
    b = patch[:, :, 2]

    gb_sum = g + b + 1.0
    max_gb = np.maximum(g, b)
    r_ratio = r / gb_sum
    r_diff = r - max_gb

    # Detect strong red core pixels inside the brush/selection region
    is_red = (r > 55.0) & (r_ratio >= 1.05) & (r_diff >= 18.0) & in_region
    if not np.any(is_red):
        is_red = (r > 45.0) & (r_ratio >= 0.90) & (r_diff >= 14.0) & in_region
    if not np.any(is_red):
        return None

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
        is_red.astype(np.uint8) * 255, connectivity=8
    )
    if num_labels <= 1:
        return None

    best_label = 1
    best_dist = float("inf")
    for lbl in range(1, num_labels):
        area = stats[lbl, cv2.CC_STAT_AREA]
        if area < 2:
            continue
        cy, cx = centroids[lbl][1], centroids[lbl][0]
        dist = math.hypot(cy - center_yx[0], cx - center_yx[1])
        if dist < best_dist:
            best_dist = dist
            best_label = lbl

    pupil_core = (labels == best_label).astype(np.uint8) * 255
    p_cy, p_cx = float(centroids[best_label][1]), float(centroids[best_label][0])
    p_area = float(max(4, stats[best_label, cv2.CC_STAT_AREA]))
    p_radius = max(2.0, math.sqrt(p_area / math.pi))

    # Close internal specular catchlight holes so geometry covers the full pupil disc
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    pupil_closed = cv2.morphologyEx(pupil_core, cv2.MORPH_CLOSE, k_close)

    # Precise 1px dilation into the iris transition zone to capture the maroon fringe without swallowing the iris
    k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    pupil_dilated = cv2.dilate(pupil_closed, k_dil, iterations=1)

    # Continuous redness weight: 1.0 in vivid red core, smooth roll-off across maroon fringe, 0.0 on blue/green/skin
    w_diff = np.clip((r_diff - 4.0) / 16.0, 0.0, 1.0)
    w_ratio = np.clip((r_ratio - 0.52) / 0.35, 0.0, 1.0)
    w_red = np.clip(w_diff * w_ratio * 1.35, 0.0, 1.0)

    core_f = cv2.GaussianBlur(pupil_closed.astype(np.float32) / 255.0, (3, 3), 0.7)
    fringe_f = cv2.GaussianBlur(pupil_dilated.astype(np.float32) / 255.0, (3, 3), 1.0) * w_red
    alpha_2d = np.clip(np.maximum(core_f * np.maximum(w_red, 0.75), fringe_f), 0.0, 1.0)

    if float(np.max(alpha_2d)) < 0.05:
        return None

    # Radial pupil shading: authentic photographic pupil depth, avoiding pitch-black void
    ph, pw = patch.shape[:2]
    yy, xx = np.ogrid[0:ph, 0:pw]
    norm_r = np.sqrt((yy - p_cy) ** 2 + (xx - p_cx) ** 2) / max(1.5, p_radius * 1.25)
    radial_t = np.clip(norm_r, 0.0, 1.0)
    gb_mean = (g + b) * 0.5
    shade_factor = 0.40 * (1.0 - radial_t) + 0.60 * radial_t
    pupil_luma = np.clip(gb_mean * shade_factor, 20.0, 58.0)
    dark_pupil = np.stack([pupil_luma, pupil_luma, pupil_luma * 1.02], axis=-1)

    # Preserve corneal specular catchlight (glint) where G and B channels are bright
    glint_w = np.clip((gb_mean - 75.0) / 45.0, 0.0, 1.0)[..., None]
    glint_r = np.minimum(r, gb_mean)
    glint_rgb = np.stack([glint_r, g, b], axis=-1)

    target_rgb = dark_pupil * (1.0 - glint_w) + glint_rgb * glint_w
    alpha = alpha_2d[..., None]
    new_patch = patch * (1.0 - alpha) + target_rgb * alpha
    return np.clip(new_patch, 0.0, 255.0).astype(np.uint8)


def apply_brush_red_eye(viewer: Any, scene_pos: QPointF) -> None:
    """Applies pupil detection and neutral dark replacement using the circular brush area."""
    if not viewer._is_scene_pos_on_canvas(scene_pos):
        return
    _, r_master = viewer._get_effective_brush_radius()
    mx, my = viewer._scene_to_master(scene_pos.x(), scene_pos.y())
    mh, mw = viewer.master_np_rgb.shape[:2]

    pad_r = r_master + 4
    x1 = max(0, mx - pad_r)
    x2 = min(mw, mx + pad_r + 1)
    y1 = max(0, my - pad_r)
    y2 = min(mh, my + pad_r + 1)
    if x2 <= x1 or y2 <= y1:
        return

    before_roi = viewer.master_np_rgb[y1:y2, x1:x2].copy()
    patch = before_roi.astype(np.float32)
    grid_y, grid_x = np.ogrid[y1:y2, x1:x2]
    dist_sq = (grid_x - mx) ** 2 + (grid_y - my) ** 2
    in_circle = dist_sq <= (r_master ** 2)

    updated_patch = viewer._neutralize_red_eye_patch(
        patch, in_circle, (float(my - y1), float(mx - x1))
    )
    if updated_patch is None:
        return

    viewer.master_np_rgb[y1:y2, x1:x2] = updated_patch
    viewer._update_display_proxy()
    cmd = PixelArrayUndoCommand.from_roi_patch(
        viewer, (y1, y2, x1, x2), before_roi, updated_patch, "Fix Red Eye"
    )
    viewer.undo_stack.push(cmd)
    viewer._render_current_recipe()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(viewer.current_media_id, "")


def start_red_eye(viewer: Any, scene_pos: QPointF) -> None:
    viewer._red_eye_start_pos = scene_pos
    viewer._red_eye_active = True
    viewer._red_eye_item = viewer.scene.addRect(
        QRectF(scene_pos, scene_pos),
        QPen(QColor("#00FFCC"), 2, Qt.DashLine),
        QBrush(QColor(0, 255, 204, 30)),
    )


def drag_red_eye(viewer: Any, scene_pos: QPointF) -> None:
    if not viewer._red_eye_active or viewer._red_eye_item is None or viewer._red_eye_start_pos is None:
        return
    rect = QRectF(viewer._red_eye_start_pos, scene_pos).normalized()
    viewer._red_eye_item.setRect(rect)


def finish_red_eye(viewer: Any) -> None:
    if not viewer._red_eye_active or viewer._red_eye_item is None or viewer.master_np_rgb is None:
        viewer._red_eye_active = False
        return
    viewer._red_eye_active = False
    rect = viewer._red_eye_item.rect()
    try:
        viewer.scene.removeItem(viewer._red_eye_item)
    except Exception:
        pass
    viewer._red_eye_item = None

    if rect.width() < 3 or rect.height() < 3:
        return

    mx1, my1 = viewer._scene_to_master(rect.left(), rect.top())
    mx2, my2 = viewer._scene_to_master(rect.right(), rect.bottom())
    x1, x2 = min(mx1, mx2), max(mx1, mx2)
    y1, y2 = min(my1, my2), max(my1, my2)
    if x2 <= x1 or y2 <= y1:
        return

    before_roi = viewer.master_np_rgb[y1:y2, x1:x2].copy()
    patch = before_roi.astype(np.float32)
    in_box = np.ones(patch.shape[:2], dtype=bool)
    updated_patch = viewer._neutralize_red_eye_patch(
        patch, in_box, (patch.shape[0] / 2.0, patch.shape[1] / 2.0)
    )
    if updated_patch is None:
        return

    viewer.master_np_rgb[y1:y2, x1:x2] = updated_patch
    viewer._update_display_proxy()
    cmd = PixelArrayUndoCommand.from_roi_patch(
        viewer, (y1, y2, x1, x2), before_roi, updated_patch, "Fix Red Eye"
    )
    viewer.undo_stack.push(cmd)
    viewer._render_current_recipe()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(viewer.current_media_id, "")
