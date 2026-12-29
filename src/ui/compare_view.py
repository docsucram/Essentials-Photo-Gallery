"""
Essentials Photo Gallery — Multi-Photo Compare / Light Table View (`CompareMediaView`).
Supports 2-Up (Side-by-Side / Top-Bottom), 3-Up, 2x2 Quad, and Split-Wipe layouts,
normalized [0.0..1.0] pan/zoom synchronization with Shift-nudge override,
1-click multi-face "Zoom to Face", async decode + Laplacian sharpness + Focus Peaking +
Clipping + Mini RGB Histogram + EVF AF brackets, virtualized Candidate Filmstrip,
Solo mode, drag-to-swap headers, and inline culling controls.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import QEvent, QMimeData, QPointF, QRectF, QSettings, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.ui.compare_widgets import (
    COMPARE_MIME_MEDIA_ID,
    COMPARE_MIME_SLOT_SWAP,
    CompareFilmstripBar,
    _CompareLoadWorker,
    _CompareOverlayWorker,
    _decode_media_image,
    _format_exif_summary,
    _is_cloud_only_file,
    compute_clipping_overlay,
    compute_focus_peaking_overlay,
    compute_laplacian_sharpness,
    detect_faces_fallback,
    paint_af_brackets,
    paint_mini_histogram,
)
from src.ui.split_curtain import SplitCurtainState, paint_split_curtain_chrome
from src.ui.theme_tokens import get_theme_tokens

logger = logging.getLogger(__name__)


def _make_vector_pin_icon(color: str, pinned: bool = False) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    col = QColor(color)
    p.setPen(QPen(col, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(col if pinned else Qt.BrushStyle.NoBrush)
    # Tilted pushpin
    p.drawPolygon(QPolygonF([QPointF(5, 2), QPointF(11, 4), QPointF(9, 8), QPointF(3, 6)]))
    p.drawLine(QPointF(6, 7), QPointF(2.5, 11.5))
    p.end()
    return QIcon(pm)


def _make_vector_trash_icon(color: str, size: int = 15) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 14.0
    p.setPen(QPen(QColor(color), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(2.5 * s, 4.0 * s), QPointF(11.5 * s, 4.0 * s))
    p.drawRect(QRectF(5.0 * s, 2.0 * s, 4.0 * s, 2.0 * s))
    p.drawRect(QRectF(3.5 * s, 4.0 * s, 7.0 * s, 8.0 * s))
    p.drawLine(QPointF(5.7 * s, 6.0 * s), QPointF(5.7 * s, 10.0 * s))
    p.drawLine(QPointF(8.3 * s, 6.0 * s), QPointF(8.3 * s, 10.0 * s))
    p.end()
    return QIcon(pm)


def _resolve_theme_palette(theme_name: str, dark_backdrop: bool) -> dict[str, str]:
    tok = get_theme_tokens(theme_name)
    if not tok.is_dark and dark_backdrop:
        return {
            "is_dark": "1",
            "canvas_bg": "#121212",
            "chrome_bg": "#1B1D21",
            "card_bg": "#23262C",
            "text_primary": "#F1F5F9",
            "text_secondary": "#9CA3AF",
            "border_subtle": "#2E323A",
            "accent": tok.accent,
            "warning": "#FBBF24",
            "danger": "#EF4444",
            "success": "#16A34A",
        }
    return {
        "is_dark": "1" if tok.is_dark else "0",
        "canvas_bg": "#111317" if tok.is_dark else "#E5E9F0",
        "chrome_bg": tok.bg_surface,
        "card_bg": tok.bg_elevated,
        "text_primary": tok.text_primary,
        "text_secondary": tok.text_secondary,
        "border_subtle": tok.border_subtle,
        "accent": tok.accent,
        "warning": tok.warning,
        "danger": tok.danger,
        "success": tok.success,
    }


class _CompareCanvas(QWidget):
    """Zoomable, pannable single-image canvas with normalized [0..1] viewport coordinates."""

    viewport_changed = Signal(float, float, float)  # cx_norm, cy_norm, zoom_factor
    zoom_display_changed = Signal(int)               # live zoom percentage
    focused = Signal()

    def __init__(self, is_dark: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dark = is_dark
        self._canvas_bg = "#121212" if is_dark else "#E5E9F0"
        self._muted_fg = "#9CA3AF" if is_dark else "#475569"
        self._raw_qimg: QImage = QImage()
        self._qimg: QImage = QImage()
        self._pixmap: QPixmap = QPixmap()
        self._rotation_deg: int = 0
        self._status_text: str = "No image loaded"
        self._peaking_pixmap: QPixmap | None = None
        self._focus_peaking: bool = False
        self._clipping_pixmap: QPixmap | None = None
        self._clipping_warnings: bool = False
        self._histogram_visible: bool = False
        self._hist_rgb: tuple[Sequence[float], Sequence[float], Sequence[float]] | None = None
        self._af_overlay: bool = False
        self._af_areas: list[Any] = []
        self._cx_norm: float = 0.5
        self._cy_norm: float = 0.5
        self._zoom_factor: float = 1.0
        self._fit_mode: bool = True
        self._minimap_allowed: bool = True
        self._dragging: bool = False
        self._drag_last_pos = QPointF()
        self._drag_shift: bool = False
        self._face_boxes: list[tuple[float, float, float, float]] = []
        self._active_face_idx: int = -1

        self.setMouseTracking(True)
        self.setMinimumSize(140, 120)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        from src.ui.zoom_minimap import ZoomMinimapOverlay

        self._minimap = ZoomMinimapOverlay(self)
        self._minimap.navigate_requested.connect(self._on_minimap_navigate)
        self._minimap.zoom_requested.connect(self._on_minimap_zoom)
        self._minimap.hide()

    def set_palette_colors(self, is_dark: bool, canvas_bg: str, muted_fg: str) -> None:
        self._is_dark = bool(is_dark)
        self._canvas_bg = canvas_bg
        self._muted_fg = muted_fg
        self.update()

    def set_dark_mode(self, is_dark: bool) -> None:
        self.set_palette_colors(is_dark, "#121212" if is_dark else "#E5E9F0", "#9CA3AF" if is_dark else "#475569")

    def set_minimap_allowed(self, allowed: bool) -> None:
        self._minimap_allowed = bool(allowed)
        self._sync_minimap()

    def _sync_minimap(self) -> None:
        mm = getattr(self, "_minimap", None)
        if mm is None:
            return
        if (
            not self._minimap_allowed
            or self._pixmap.isNull()
            or self._fit_mode
            or self._zoom_factor <= 1.15
            or self.width() < 240
            or self.height() < 180
        ):
            mm.hide()
            return
        rect = self._target_draw_rect()
        if rect.width() <= 1.0 or rect.height() <= 1.0:
            mm.hide()
            return
        x0 = max(0.0, (0.0 - rect.left()) / rect.width())
        y0 = max(0.0, (0.0 - rect.top()) / rect.height())
        x1 = min(1.0, (float(self.width()) - rect.left()) / rect.width())
        y1 = min(1.0, (float(self.height()) - rect.top()) / rect.height())
        if x0 <= 0.01 and y0 <= 0.01 and x1 >= 0.99 and y1 >= 0.99:
            mm.hide()
            return
        mm.set_image(self._pixmap, source_key=(id(self._pixmap), self._pixmap.width(), self._pixmap.height()))
        mm.set_viewport_norm(x0, y0, x1, y1)
        margin = 10
        mm.move(max(margin, self.width() - mm.width() - margin), max(margin, self.height() - mm.height() - margin))
        mm.show()
        mm.raise_()

    def _on_minimap_navigate(self, nx: float, ny: float) -> None:
        self._fit_mode = False
        self._cx_norm = max(0.0, min(1.0, float(nx)))
        self._cy_norm = max(0.0, min(1.0, float(ny)))
        self.update()
        self._sync_minimap()
        self.viewport_changed.emit(self._cx_norm, self._cy_norm, self._zoom_factor)

    def _on_minimap_zoom(self, factor: float) -> None:
        if factor == 0.0:
            cx, cy, z = self.zoom_fit()
        else:
            self._fit_mode = False
            self._zoom_factor = max(0.25, min(24.0, self._zoom_factor * factor))
            self.update()
            self._sync_minimap()
            self.zoom_display_changed.emit(self.current_zoom_percent())
            cx, cy, z = (self._cx_norm, self._cy_norm, self._zoom_factor)
        self.viewport_changed.emit(cx, cy, z)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def set_status_text(self, text: str) -> None:
        self._status_text = text or "No image loaded"
        if self._pixmap.isNull():
            self.update()

    def clear_media(self, status_text: str = "No image loaded") -> None:
        self._raw_qimg = QImage()
        self._qimg = QImage()
        self._pixmap = QPixmap()
        self._peaking_pixmap = None
        self._clipping_pixmap = None
        self._hist_rgb = None
        self._status_text = status_text
        self._sync_minimap()
        self.update()

    def set_image(
        self,
        qimg: QImage,
        face_boxes: Sequence[tuple[float, float, float, float]] = (),
        rotation_deg: int = 0,
        status_text: str = "No image loaded",
    ) -> None:
        self._raw_qimg = qimg
        self._rotation_deg = int(rotation_deg) % 360
        self._face_boxes = list(face_boxes)
        self._active_face_idx = -1
        self._status_text = status_text
        self._rebuild_rotated_pixmap()

    def _rebuild_rotated_pixmap(self) -> None:
        if self._raw_qimg.isNull():
            self._qimg = QImage()
            self._pixmap = QPixmap()
        elif self._rotation_deg % 360:
            self._qimg = self._raw_qimg.transformed(
                QTransform().rotate(self._rotation_deg),
                Qt.TransformationMode.SmoothTransformation,
            )
            self._pixmap = QPixmap.fromImage(self._qimg)
        else:
            self._qimg = self._raw_qimg
            self._pixmap = QPixmap.fromImage(self._qimg)

        self._peaking_pixmap = None
        self._clipping_pixmap = None
        self._hist_rgb = None
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def set_overlay_results(
        self,
        peaking_qimg: QImage | None = None,
        clipping_qimg: QImage | None = None,
        hist_rgb: Any = None,
    ) -> None:
        if peaking_qimg is not None and not peaking_qimg.isNull():
            self._peaking_pixmap = QPixmap.fromImage(peaking_qimg)
        if clipping_qimg is not None and not clipping_qimg.isNull():
            self._clipping_pixmap = QPixmap.fromImage(clipping_qimg)
        if hist_rgb is not None:
            self._hist_rgb = hist_rgb
        self.update()

    def rotate_by(self, delta_deg: int) -> int:
        self._rotation_deg = (self._rotation_deg + delta_deg) % 360
        self._rebuild_rotated_pixmap()
        return self._rotation_deg

    def set_face_boxes(self, face_boxes: Sequence[tuple[float, float, float, float]]) -> None:
        self._face_boxes = list(face_boxes)
        self.update()

    def set_focus_peaking(self, enabled: bool) -> None:
        self._focus_peaking = bool(enabled)
        self.update()

    def set_clipping_warnings(self, enabled: bool) -> None:
        self._clipping_warnings = bool(enabled)
        self.update()

    def set_histogram_visible(self, enabled: bool) -> None:
        self._histogram_visible = bool(enabled)
        self.update()

    def set_af_overlay(self, enabled: bool, areas: Sequence[Any] | None = None) -> None:
        self._af_overlay = bool(enabled)
        self._af_areas = list(areas) if areas else []
        self.update()

    def current_zoom_percent(self) -> int:
        if self._pixmap.isNull():
            return 100
        fit = self._compute_fit_scale()
        scale = fit if self._fit_mode else fit * self._zoom_factor
        return max(1, int(round(scale * 100.0)))

    def viewport_state(self) -> tuple[float, float, float, bool]:
        return (self._cx_norm, self._cy_norm, self._zoom_factor, self._fit_mode)

    def set_normalized_viewport(
        self, cx_norm: float, cy_norm: float, zoom_factor: float, *, fit_mode: bool | None = None
    ) -> None:
        self._cx_norm = max(0.0, min(1.0, float(cx_norm)))
        self._cy_norm = max(0.0, min(1.0, float(cy_norm)))
        self._zoom_factor = max(0.25, min(24.0, float(zoom_factor)))
        if fit_mode is not None:
            self._fit_mode = bool(fit_mode)
        else:
            self._fit_mode = False
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def zoom_fit(self) -> tuple[float, float, float]:
        self._cx_norm = 0.5
        self._cy_norm = 0.5
        self._zoom_factor = 1.0
        self._fit_mode = True
        self._active_face_idx = -1
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())
        return (self._cx_norm, self._cy_norm, self._zoom_factor)

    def zoom_actual_1_to_1(self) -> tuple[float, float, float]:
        if self._pixmap.isNull():
            return (0.5, 0.5, 1.0)
        fit_scale = self._compute_fit_scale()
        if fit_scale > 1e-4:
            self._zoom_factor = max(0.25, min(24.0, 1.0 / fit_scale))
        self._fit_mode = False
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())
        return (self._cx_norm, self._cy_norm, self._zoom_factor)

    def zoom_to_face_index(self, face_idx: int) -> bool:
        if not self._face_boxes or self._pixmap.isNull():
            return False
        idx = face_idx % len(self._face_boxes)
        self._active_face_idx = idx
        rx, ry, rw, rh = self._face_boxes[idx]
        self._cx_norm = max(0.0, min(1.0, rx + rw * 0.5))
        self._cy_norm = max(0.0, min(1.0, ry + rh * 0.5))
        self._zoom_factor = max(1.5, min(12.0, 0.45 / max(0.05, rh)))
        self._fit_mode = False
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())
        return True

    def _compute_fit_scale(self) -> float:
        if self._pixmap.isNull():
            return 1.0
        vw = max(1.0, float(self.width()))
        vh = max(1.0, float(self.height()))
        iw = max(1.0, float(self._pixmap.width()))
        ih = max(1.0, float(self._pixmap.height()))
        return min(vw / iw, vh / ih)

    def _target_draw_rect(self) -> QRectF:
        if self._pixmap.isNull():
            return QRectF()
        vw = float(self.width())
        vh = float(self.height())
        iw = float(self._pixmap.width())
        ih = float(self._pixmap.height())
        fit_scale = self._compute_fit_scale()
        scale = fit_scale if self._fit_mode else fit_scale * self._zoom_factor
        dw = iw * scale
        dh = ih * scale
        left = (vw * 0.5) - (self._cx_norm * dw)
        top = (vh * 0.5) - (self._cy_norm * dh)
        return QRectF(left, top, dw, dh)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor(self._canvas_bg))

        if self._pixmap.isNull():
            painter.setPen(QColor(self._muted_fg))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._status_text)
            painter.end()
            return

        target_rect = self._target_draw_rect()
        src_rect = QRectF(0, 0, self._pixmap.width(), self._pixmap.height())
        painter.drawPixmap(target_rect, self._pixmap, src_rect)

        if self._focus_peaking and self._peaking_pixmap is not None and not self._peaking_pixmap.isNull():
            ov_src = QRectF(0, 0, self._peaking_pixmap.width(), self._peaking_pixmap.height())
            painter.drawPixmap(target_rect, self._peaking_pixmap, ov_src)

        if self._clipping_warnings and self._clipping_pixmap is not None and not self._clipping_pixmap.isNull():
            cl_src = QRectF(0, 0, self._clipping_pixmap.width(), self._clipping_pixmap.height())
            painter.drawPixmap(target_rect, self._clipping_pixmap, cl_src)

        if self._af_overlay and self._af_areas:
            paint_af_brackets(painter, target_rect, self._af_areas, rotation_deg=self._rotation_deg)

        if 0 <= self._active_face_idx < len(self._face_boxes) and not self._fit_mode:
            rx, ry, rw, rh = self._face_boxes[self._active_face_idx]
            face_rect = QRectF(
                target_rect.left() + rx * target_rect.width(),
                target_rect.top() + ry * target_rect.height(),
                rw * target_rect.width(),
                rh * target_rect.height(),
            )
            painter.setPen(QPen(QColor("#38BDF8"), 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(face_rect)

        if self._histogram_visible and self._hist_rgb is not None:
            paint_mini_histogram(painter, QRectF(self.rect()), self._hist_rgb)

        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.focused.emit()
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_last_pos = event.position()
            self._drag_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and not self._pixmap.isNull():
            cur = event.position()
            dx = cur.x() - self._drag_last_pos.x()
            dy = cur.y() - self._drag_last_pos.y()
            self._drag_last_pos = cur
            rect = self._target_draw_rect()
            if rect.width() > 1 and rect.height() > 1:
                self._fit_mode = False
                self._cx_norm = max(0.0, min(1.0, self._cx_norm - dx / rect.width()))
                self._cy_norm = max(0.0, min(1.0, self._cy_norm - dy / rect.height()))
                self.update()
                self._sync_minimap()
                is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier) or self._drag_shift
                if not is_shift:
                    self.viewport_changed.emit(self._cx_norm, self._cy_norm, self._zoom_factor)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        self.focused.emit()
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.18 if delta > 0 else (1.0 / 1.18)
        new_zoom = max(0.25, min(24.0, self._zoom_factor * factor))
        self._fit_mode = False
        self._zoom_factor = new_zoom
        self.update()
        self._sync_minimap()
        self.zoom_display_changed.emit(self.current_zoom_percent())
        if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.viewport_changed.emit(self._cx_norm, self._cy_norm, self._zoom_factor)
        event.accept()


class _CompareWipeCanvas(QWidget):
    """Before/After Split-Wipe curtain canvas comparing Slot A (left) and Slot B (right)."""

    zoom_display_changed = Signal(int)

    def __init__(self, is_dark: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dark = is_dark
        self._canvas_bg = "#121212" if is_dark else "#E5E9F0"
        self._qimg_a = QImage()
        self._qimg_b = QImage()
        self._pix_a = QPixmap()
        self._pix_b = QPixmap()
        self._name_a = "A"
        self._name_b = "B"
        self._rot_a = 0
        self._rot_b = 0
        self._peak_a: QPixmap | None = None
        self._peak_b: QPixmap | None = None
        self._clip_a: QPixmap | None = None
        self._clip_b: QPixmap | None = None
        self._af_overlay = False
        self._af_areas_a: list[Any] = []
        self._af_areas_b: list[Any] = []
        self._histogram_visible = False
        self._hist_a: tuple[Sequence[float], Sequence[float], Sequence[float]] | None = None
        self._focus_peaking = False
        self._clipping_warnings = False
        self._cx_norm = 0.5
        self._cy_norm = 0.5
        self._zoom_factor = 1.0
        self._fit_mode = True
        self._curtain = SplitCurtainState()
        self._dragging_pan = False
        self._drag_last_pos = QPointF()
        self.setMouseTracking(True)
        self.setMinimumSize(200, 160)

    def set_palette_colors(self, is_dark: bool, canvas_bg: str) -> None:
        self._is_dark = bool(is_dark)
        self._canvas_bg = canvas_bg
        self.update()

    def set_dark_mode(self, is_dark: bool) -> None:
        self.set_palette_colors(is_dark, "#121212" if is_dark else "#E5E9F0")

    def set_images(
        self,
        qimg_a: QImage,
        qimg_b: QImage,
        name_a: str = "A",
        name_b: str = "B",
        rot_a: int = 0,
        rot_b: int = 0,
    ) -> None:
        self._rot_a = int(rot_a) % 360
        self._rot_b = int(rot_b) % 360
        if self._rot_a and not qimg_a.isNull():
            qimg_a = qimg_a.transformed(QTransform().rotate(self._rot_a), Qt.TransformationMode.SmoothTransformation)
        if self._rot_b and not qimg_b.isNull():
            qimg_b = qimg_b.transformed(QTransform().rotate(self._rot_b), Qt.TransformationMode.SmoothTransformation)
        self._qimg_a = qimg_a
        self._qimg_b = qimg_b
        self._pix_a = QPixmap.fromImage(qimg_a) if not qimg_a.isNull() else QPixmap()
        self._pix_b = QPixmap.fromImage(qimg_b) if not qimg_b.isNull() else QPixmap()
        self._name_a = name_a or "A"
        self._name_b = name_b or "B"
        self._peak_a = None
        self._peak_b = None
        self._clip_a = None
        self._clip_b = None
        self._hist_a = None
        self.update()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def set_overlay_results(
        self,
        slot: int,
        peaking_qimg: QImage | None = None,
        clipping_qimg: QImage | None = None,
        hist_rgb: Any = None,
    ) -> None:
        if slot == 0:
            if peaking_qimg is not None and not peaking_qimg.isNull():
                self._peak_a = QPixmap.fromImage(peaking_qimg)
            if clipping_qimg is not None and not clipping_qimg.isNull():
                self._clip_a = QPixmap.fromImage(clipping_qimg)
            if hist_rgb is not None:
                self._hist_a = hist_rgb
        else:
            if peaking_qimg is not None and not peaking_qimg.isNull():
                self._peak_b = QPixmap.fromImage(peaking_qimg)
            if clipping_qimg is not None and not clipping_qimg.isNull():
                self._clip_b = QPixmap.fromImage(clipping_qimg)
        self.update()

    def set_focus_peaking(self, enabled: bool) -> None:
        self._focus_peaking = bool(enabled)
        self.update()

    def set_clipping_warnings(self, enabled: bool) -> None:
        self._clipping_warnings = bool(enabled)
        self.update()

    def set_histogram_visible(self, enabled: bool) -> None:
        self._histogram_visible = bool(enabled)
        self.update()

    def set_af_overlay(self, enabled: bool, areas_a: Sequence[Any] = (), areas_b: Sequence[Any] = ()) -> None:
        self._af_overlay = bool(enabled)
        self._af_areas_a = list(areas_a)
        self._af_areas_b = list(areas_b)
        self.update()

    def current_zoom_percent(self) -> int:
        ref = self._pix_a if not self._pix_a.isNull() else self._pix_b
        if ref.isNull():
            return 100
        vw = max(1.0, float(self.width()))
        vh = max(1.0, float(self.height()))
        fit = min(vw / max(1.0, float(ref.width())), vh / max(1.0, float(ref.height())))
        scale = fit if self._fit_mode else fit * self._zoom_factor
        return max(1, int(round(scale * 100.0)))

    def zoom_fit(self) -> None:
        self._cx_norm = 0.5
        self._cy_norm = 0.5
        self._zoom_factor = 1.0
        self._fit_mode = True
        self.update()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def zoom_actual_1_to_1(self) -> None:
        ref = self._pix_a if not self._pix_a.isNull() else self._pix_b
        if ref.isNull():
            return
        fit = min(max(1, self.width()) / max(1, ref.width()), max(1, self.height()) / max(1, ref.height()))
        self._zoom_factor = max(0.25, min(24.0, 1.0 / max(1e-4, fit)))
        self._fit_mode = False
        self.update()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def zoom_to_face(self, face_box: tuple[float, float, float, float]) -> None:
        rx, ry, rw, rh = face_box
        self._cx_norm = rx + rw * 0.5
        self._cy_norm = ry + rh * 0.5
        self._zoom_factor = max(1.5, min(12.0, 0.45 / max(0.05, rh)))
        self._fit_mode = False
        self.update()
        self.zoom_display_changed.emit(self.current_zoom_percent())

    def _target_rect_for(self, pix: QPixmap) -> QRectF:
        if pix.isNull():
            return QRectF()
        vw = max(1.0, float(self.width()))
        vh = max(1.0, float(self.height()))
        iw = float(pix.width())
        ih = float(pix.height())
        fit_scale = min(vw / iw, vh / ih)
        scale = fit_scale if self._fit_mode else fit_scale * self._zoom_factor
        dw = iw * scale
        dh = ih * scale
        left = vw * 0.5 - self._cx_norm * dw
        top = vh * 0.5 - self._cy_norm * dh
        return QRectF(left, top, dw, dh)

    def _visible_image_rect(self) -> QRectF:
        bounds = QRectF(self.rect())
        ra = self._target_rect_for(self._pix_a) if not self._pix_a.isNull() else QRectF()
        rb = self._target_rect_for(self._pix_b) if not self._pix_b.isNull() else QRectF()
        union = ra.united(rb) if (not ra.isEmpty() and not rb.isEmpty()) else (ra if not ra.isEmpty() else rb)
        if union.isEmpty():
            return bounds
        clipped = union.intersected(bounds)
        return clipped if clipped.width() >= 16.0 and clipped.height() >= 16.0 else bounds

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor(self._canvas_bg))

        img_rect = self._visible_image_rect()
        split_x = self._curtain.split_x_in_rect(img_rect)

        if not self._pix_a.isNull():
            painter.save()
            painter.setClipRect(QRectF(0, 0, split_x, float(self.height())))
            ra = self._target_rect_for(self._pix_a)
            painter.drawPixmap(ra, self._pix_a, QRectF(0, 0, self._pix_a.width(), self._pix_a.height()))
            if self._focus_peaking and self._peak_a and not self._peak_a.isNull():
                painter.drawPixmap(ra, self._peak_a, QRectF(0, 0, self._peak_a.width(), self._peak_a.height()))
            if self._clipping_warnings and self._clip_a and not self._clip_a.isNull():
                painter.drawPixmap(ra, self._clip_a, QRectF(0, 0, self._clip_a.width(), self._clip_a.height()))
            if self._af_overlay and self._af_areas_a:
                paint_af_brackets(painter, ra, self._af_areas_a, rotation_deg=self._rot_a)
            painter.restore()

        if not self._pix_b.isNull():
            painter.save()
            painter.setClipRect(QRectF(split_x, 0, float(self.width()) - split_x, float(self.height())))
            rb = self._target_rect_for(self._pix_b)
            painter.drawPixmap(rb, self._pix_b, QRectF(0, 0, self._pix_b.width(), self._pix_b.height()))
            if self._focus_peaking and self._peak_b and not self._peak_b.isNull():
                painter.drawPixmap(rb, self._peak_b, QRectF(0, 0, self._peak_b.width(), self._peak_b.height()))
            if self._clipping_warnings and self._clip_b and not self._clip_b.isNull():
                painter.drawPixmap(rb, self._clip_b, QRectF(0, 0, self._clip_b.width(), self._clip_b.height()))
            if self._af_overlay and self._af_areas_b:
                paint_af_brackets(painter, rb, self._af_areas_b, rotation_deg=self._rot_b)
            painter.restore()

        paint_split_curtain_chrome(
            painter,
            img_rect,
            self._curtain,
            left_label=f"A: {self._name_a}",
            right_label=f"B: {self._name_b}",
            is_dark=self._is_dark,
        )
        if self._histogram_visible and self._hist_a is not None:
            paint_mini_histogram(painter, QRectF(self.rect()), self._hist_a)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._curtain.hit_test_in_rect(event.position(), self._visible_image_rect()):
                self._curtain.dragging = True
                self.setCursor(Qt.CursorShape.SplitHCursor)
            else:
                self._dragging_pan = True
                self._drag_last_pos = event.position()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        cur = event.position()
        img_rect = self._visible_image_rect()
        if self._curtain.dragging:
            self._curtain.set_ratio_from_x_in_rect(cur.x(), img_rect)
            self.update()
            event.accept()
            return
        if self._dragging_pan:
            dx = cur.x() - self._drag_last_pos.x()
            dy = cur.y() - self._drag_last_pos.y()
            self._drag_last_pos = cur
            ref = self._pix_a if not self._pix_a.isNull() else self._pix_b
            rect = self._target_rect_for(ref)
            if rect.width() > 1 and rect.height() > 1:
                self._fit_mode = False
                self._cx_norm = max(0.0, min(1.0, self._cx_norm - dx / rect.width()))
                self._cy_norm = max(0.0, min(1.0, self._cy_norm - dy / rect.height()))
                self.update()
            event.accept()
            return
        over = self._curtain.hit_test_in_rect(cur, img_rect)
        if over != self._curtain.hovering:
            self._curtain.hovering = over
            self.update()
        self.setCursor(Qt.CursorShape.SplitHCursor if over else Qt.CursorShape.OpenHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._curtain.dragging = False
            self._dragging_pan = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._curtain.reset()
        self.update()
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        self._fit_mode = False
        self._zoom_factor = max(0.25, min(24.0, self._zoom_factor * factor))
        self.update()
        self.zoom_display_changed.emit(self.current_zoom_percent())
        event.accept()


class _PaneHeaderBar(QWidget):
    """Slim 26px top header supporting drag-to-swap and double-click Solo mode."""

    swap_drag_started = Signal(int)
    double_clicked = Signal(int)

    def __init__(self, slot_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot_index = slot_index
        self._press_pos = QPointF()
        self._drag_started = False
        self.setFixedHeight(26)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            not self._drag_started
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position() - self._press_pos).manhattanLength() >= 10
        ):
            self._drag_started = True
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(COMPARE_MIME_SLOT_SWAP, str(self.slot_index).encode("utf-8"))
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.slot_index)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _ComparePane(QFrame):
    """Single photo comparison pane with slim 26px header, canvas, and calm 28px culling footer."""

    focused = Signal(int)
    pin_toggled = Signal(int, bool)
    rating_changed = Signal(int, int)
    flag_toggled = Signal(int, int)
    favourite_toggled = Signal(int, bool)
    dismiss_requested = Signal(int)
    delete_requested = Signal(int)
    rotate_requested = Signal(int, int)
    viewport_changed = Signal(int, float, float, float)
    zoom_display_changed = Signal(int, int)
    swap_drop_requested = Signal(int, int)      # source_slot, target_slot
    media_drop_requested = Signal(int, int)     # media_id, target_slot
    header_double_clicked = Signal(int)         # slot_index

    def __init__(self, slot_index: int, theme_name: str = "wlpg_aero", dark_backdrop: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot_index = slot_index
        self._theme_name = theme_name
        self._dark_backdrop = dark_backdrop
        self._palette = _resolve_theme_palette(theme_name, dark_backdrop)
        self._is_dark = self._palette["is_dark"] == "1"

        self.media_id: int | None = None
        self.detail: dict[str, Any] = {}
        self.exif_parts: dict[str, str] = {}
        self.sharpness_score: float = 0.0
        self.is_pinned: bool = False
        self.is_focused: bool = False
        self._rating: int = 0
        self._flag: int = 0
        self._is_fav: bool = False

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAcceptDrops(True)
        self._build_ui()
        self._refresh_chrome_style()

    def _slot_letter(self) -> str:
        return ("A", "B", "C", "D")[self.slot_index] if self.slot_index < 4 else str(self.slot_index + 1)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Slim 26px top header
        self.header = _PaneHeaderBar(self.slot_index, self)
        self.header.double_clicked.connect(self.header_double_clicked.emit)
        h_lay = QHBoxLayout(self.header)
        h_lay.setContentsMargins(6, 2, 6, 2)
        h_lay.setSpacing(5)

        self.btn_pin = QPushButton("", self.header)
        self.btn_pin.setCheckable(True)
        self.btn_pin.setFixedSize(22, 20)
        self.btn_pin.setIconSize(QSize(13, 13))
        self.btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_pin.setToolTip(
            "Pin this pane as your reference ('champion') photo.\n"
            "While pinned, Left/Right or clicking the filmstrip cycles the other pane."
        )
        self.btn_pin.clicked.connect(lambda checked: self.pin_toggled.emit(self.slot_index, checked))
        h_lay.addWidget(self.btn_pin)

        self.lbl_slot_badge = QLabel(self._slot_letter(), self.header)
        self.lbl_slot_badge.setFixedSize(18, 18)
        self.lbl_slot_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_slot_badge.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        h_lay.addWidget(self.lbl_slot_badge)

        self.lbl_title = QLabel("Empty Slot", self.header)
        self.lbl_title.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_title.setMinimumWidth(40)
        h_lay.addWidget(self.lbl_title, 1)

        self.lbl_exif = QLabel("", self.header)
        self.lbl_exif.setFont(QFont("Segoe UI", 8))
        self.lbl_exif.setToolTip("Compact exposure details (amber where 2+ panes differ)")
        h_lay.addWidget(self.lbl_exif)

        self.lbl_sharpest = QLabel("★ Sharpest", self.header)
        self.lbl_sharpest.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        self.lbl_sharpest.setVisible(False)
        self.lbl_sharpest.setToolTip("Highest Laplacian sharpness score among visible panes")
        self.lbl_sharpest.setStyleSheet(
            "background-color: #16A34A; color: #FFFFFF; border-radius: 8px; padding: 1px 6px;"
        )
        h_lay.addWidget(self.lbl_sharpest)

        root.addWidget(self.header)

        # Center zoomable canvas
        self.canvas = _CompareCanvas(is_dark=self._is_dark, parent=self)
        self.canvas.focused.connect(lambda: self.focused.emit(self.slot_index))
        self.canvas.viewport_changed.connect(
            lambda cx, cy, z: self.viewport_changed.emit(self.slot_index, cx, cy, z)
        )
        self.canvas.zoom_display_changed.connect(
            lambda pct: self.zoom_display_changed.emit(self.slot_index, pct)
        )
        root.addWidget(self.canvas, 1)

        # Calm 30px bottom culling bar
        self.footer = QWidget(self)
        self.footer.setFixedHeight(30)
        f_lay = QHBoxLayout(self.footer)
        f_lay.setContentsMargins(8, 2, 8, 2)
        f_lay.setSpacing(4)

        self.star_btns: list[QPushButton] = []
        for s in range(1, 6):
            b = QPushButton("☆", self.footer)
            b.setFixedSize(24, 24)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"Rate {s} star{'s' if s > 1 else ''} (Key {s}; click active to clear)")
            b.clicked.connect(lambda _chk=False, star=s: self._on_star_clicked(star))
            self.star_btns.append(b)
            f_lay.addWidget(b)

        self.btn_fav = QPushButton("♥", self.footer)
        self.btn_fav.setCheckable(True)
        self.btn_fav.setFixedSize(25, 24)
        self.btn_fav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_fav.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fav.setToolTip("Toggle Favourite (F)")
        self.btn_fav.clicked.connect(self._on_fav_clicked)
        f_lay.addWidget(self.btn_fav)

        self.btn_flag = QPushButton("⚑", self.footer)
        self.btn_flag.setCheckable(True)
        self.btn_flag.setFixedSize(25, 24)
        self.btn_flag.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_flag.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_flag.setToolTip("Pick / Flag photo (Z)")
        self.btn_flag.clicked.connect(self._on_pick_clicked)
        f_lay.addWidget(self.btn_flag)

        self.btn_reject = QPushButton("✕", self.footer)
        self.btn_reject.setCheckable(True)
        self.btn_reject.setFixedSize(25, 24)
        self.btn_reject.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_reject.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reject.setToolTip("Reject photo (X)")
        self.btn_reject.clicked.connect(self._on_reject_clicked)
        f_lay.addWidget(self.btn_reject)

        self.btn_rot_ccw = QPushButton("⟲", self.footer)
        self.btn_rot_ccw.setFixedSize(25, 24)
        self.btn_rot_ccw.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_rot_ccw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rot_ccw.setToolTip("Rotate left 90° (view only)")
        self.btn_rot_ccw.clicked.connect(lambda: self.rotate_requested.emit(self.slot_index, -90))
        f_lay.addWidget(self.btn_rot_ccw)

        self.btn_rot_cw = QPushButton("⟳", self.footer)
        self.btn_rot_cw.setFixedSize(25, 24)
        self.btn_rot_cw.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_rot_cw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rot_cw.setToolTip("Rotate right 90° (view only)")
        self.btn_rot_cw.clicked.connect(lambda: self.rotate_requested.emit(self.slot_index, 90))
        f_lay.addWidget(self.btn_rot_cw)

        f_lay.addStretch(1)

        self.btn_dismiss = QPushButton("×", self.footer)
        self.btn_dismiss.setFixedSize(25, 24)
        self.btn_dismiss.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dismiss.setToolTip("Dismiss from Compare (Backspace)")
        self.btn_dismiss.clicked.connect(lambda: self.dismiss_requested.emit(self.slot_index))
        f_lay.addWidget(self.btn_dismiss)

        self.btn_delete = QPushButton("", self.footer)
        self.btn_delete.setFixedSize(25, 24)
        self.btn_delete.setIconSize(QSize(15, 15))
        self.btn_delete.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete.setToolTip("Delete photo (Del)")
        self.btn_delete.clicked.connect(lambda: self.delete_requested.emit(self.slot_index))
        f_lay.addWidget(self.btn_delete)

        root.addWidget(self.footer)

    def dragEnterEvent(self, event: Any) -> None:
        md = event.mimeData()
        if md and (md.hasFormat(COMPARE_MIME_MEDIA_ID) or md.hasFormat(COMPARE_MIME_SLOT_SWAP)):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: Any) -> None:
        md = event.mimeData()
        if md and md.hasFormat(COMPARE_MIME_SLOT_SWAP):
            try:
                src_slot = int(bytes(md.data(COMPARE_MIME_SLOT_SWAP)).decode("utf-8"))
                if src_slot != self.slot_index:
                    self.swap_drop_requested.emit(src_slot, self.slot_index)
                event.acceptProposedAction()
                return
            except Exception:
                pass
        if md and md.hasFormat(COMPARE_MIME_MEDIA_ID):
            try:
                mid = int(bytes(md.data(COMPARE_MIME_MEDIA_ID)).decode("utf-8"))
                self.media_drop_requested.emit(mid, self.slot_index)
                event.acceptProposedAction()
                return
            except Exception:
                pass
        super().dropEvent(event)

    def apply_theme(self, theme_name: str, dark_backdrop: bool) -> None:
        self._theme_name = theme_name
        self._dark_backdrop = dark_backdrop
        self._palette = _resolve_theme_palette(theme_name, dark_backdrop)
        self._is_dark = self._palette["is_dark"] == "1"
        self.canvas.set_palette_colors(self._is_dark, self._palette["canvas_bg"], self._palette["text_secondary"])
        self._refresh_chrome_style()

    def set_dark_mode(self, is_dark: bool) -> None:
        self.apply_theme("dark" if is_dark else "wlpg_aero", is_dark)

    def set_focused(self, focused: bool) -> None:
        self.is_focused = focused
        self._refresh_chrome_style()

    def set_pinned(self, pinned: bool) -> None:
        self.is_pinned = pinned
        self.btn_pin.blockSignals(True)
        self.btn_pin.setChecked(pinned)
        self.btn_pin.blockSignals(False)
        self._refresh_chrome_style()

    def _refresh_chrome_style(self) -> None:
        pal = self._palette
        accent = pal["accent"]
        border_col = accent if self.is_focused else pal["border_subtle"]
        border_w = 2 if self.is_focused else 1
        bar_bg = pal["chrome_bg"]
        bar_fg = pal["text_primary"] if self.is_focused else pal["text_secondary"]
        muted = pal["text_secondary"]
        card_bg = pal["card_bg"]

        self.setStyleSheet(f"_ComparePane {{ border: {border_w}px solid {border_col}; background: {bar_bg}; }}")
        self.header.setObjectName(self.header.objectName() or 'CompareView_header')
        self.header.setStyleSheet("QWidget#" + self.header.objectName() + " { " + (f"background-color: {bar_bg}; color: {bar_fg}; border-bottom: 1px solid {pal['border_subtle']};") + " }")
        self.footer.setObjectName(self.footer.objectName() or 'CompareView_footer')
        self.footer.setStyleSheet("QWidget#" + self.footer.objectName() + " { " + (f"background-color: {bar_bg}; color: {bar_fg}; border-top: 1px solid {pal['border_subtle']};") + " }")
        self.lbl_title.setStyleSheet(f"color: {pal['text_primary']}; border: none; background: transparent;")

        self.lbl_slot_badge.setStyleSheet(
            f"background-color: {accent if self.is_focused else card_bg}; "
            f"color: {'#FFFFFF' if self.is_focused else muted}; "
            f"border: 1px solid {accent if self.is_focused else pal['border_subtle']}; border-radius: 4px;"
        )

        self.btn_pin.setIcon(_make_vector_pin_icon("#FFFFFF" if self.is_pinned else muted, pinned=self.is_pinned))
        self.btn_pin.setStyleSheet(
            f"QPushButton {{ background-color: {accent}; border: 1px solid {accent}; border-radius: 4px; }}"
            if self.is_pinned
            else f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px; }}"
            f"QPushButton:hover {{ background: {card_bg}; border-color: {pal['border_subtle']}; }}"
        )

        idle_fg = ("#94A3B8" if self.is_focused else "#7B899D") if self._is_dark else ("#475569" if self.is_focused else "#64748B")
        hover_fg = "#F8FAFC" if self._is_dark else "#0F172A"
        subtle_btn = (
            f"QPushButton {{ background: transparent; color: {idle_fg}; border: 1px solid transparent; border-radius: 4px; font-size: 14px; padding: 0; }}"
            f"QPushButton:hover {{ background: {card_bg}; border-color: {pal['border_subtle']}; color: {hover_fg}; }}"
        )
        self.btn_rot_ccw.setStyleSheet(subtle_btn)
        self.btn_rot_cw.setStyleSheet(subtle_btn)
        self.btn_dismiss.setStyleSheet(subtle_btn)

        self.btn_delete.setIcon(_make_vector_trash_icon(idle_fg, size=15))
        self.btn_delete.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0; }}"
            f"QPushButton:hover {{ background: #EF4444; border-color: #EF4444; }}"
        )
        self._refresh_rating_flag_buttons()

    def _refresh_rating_flag_buttons(self) -> None:
        pal = self._palette
        idle_fg = ("#94A3B8" if self.is_focused else "#7B899D") if self._is_dark else ("#475569" if self.is_focused else "#64748B")
        hover_fg = "#F8FAFC" if self._is_dark else "#0F172A"
        for idx, b in enumerate(self.star_btns, start=1):
            filled = idx <= self._rating
            b.setText("★" if filled else "☆")
            b.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {'#F59E0B' if filled else idle_fg}; font-size: 14px; padding: 0; }}"
                f"QPushButton:hover {{ color: {'#F59E0B' if filled else hover_fg}; }}"
            )

        self.btn_fav.blockSignals(True)
        self.btn_fav.setChecked(self._is_fav)
        self.btn_fav.blockSignals(False)
        self.btn_fav.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {'#FB7185' if self._is_fav else idle_fg}; font-size: 14px; padding: 0; }}"
            f"QPushButton:hover {{ color: {'#FB7185' if self._is_fav else hover_fg}; }}"
        )

        self.btn_flag.blockSignals(True)
        self.btn_flag.setChecked(self._flag == 1)
        self.btn_flag.blockSignals(False)
        self.btn_flag.setStyleSheet(
            "QPushButton { background-color: #22C55E; color: #FFFFFF; border: 1px solid #22C55E; border-radius: 4px; font-size: 13px; padding: 0; }"
            if self._flag == 1
            else f"QPushButton {{ background: transparent; color: {idle_fg}; border: 1px solid transparent; border-radius: 4px; font-size: 13px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {pal['border_subtle']}; color: {hover_fg}; }}"
        )

        self.btn_reject.blockSignals(True)
        self.btn_reject.setChecked(self._flag == -1)
        self.btn_reject.blockSignals(False)
        self.btn_reject.setStyleSheet(
            "QPushButton { background-color: #EF4444; color: #FFFFFF; border: 1px solid #EF4444; border-radius: 4px; font-size: 13px; padding: 0; }"
            if self._flag == -1
            else f"QPushButton {{ background: transparent; color: {idle_fg}; border: 1px solid transparent; border-radius: 4px; font-size: 13px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {pal['border_subtle']}; color: {hover_fg}; }}"
        )

    def _on_star_clicked(self, star: int) -> None:
        if self.media_id is None:
            return
        new_rating = 0 if self._rating == star else star
        self.set_rating_ui(new_rating)
        self.rating_changed.emit(self.media_id, new_rating)

    def _on_fav_clicked(self, checked: bool) -> None:
        if self.media_id is None:
            return
        self.set_favourite_ui(checked)
        self.favourite_toggled.emit(self.media_id, bool(checked))

    def _on_pick_clicked(self, checked: bool) -> None:
        if self.media_id is None:
            return
        new_flag = 1 if checked else 0
        self.set_flag_ui(new_flag)
        self.flag_toggled.emit(self.media_id, new_flag)

    def _on_reject_clicked(self, checked: bool) -> None:
        if self.media_id is None:
            return
        new_flag = -1 if checked else 0
        self.set_flag_ui(new_flag)
        self.flag_toggled.emit(self.media_id, new_flag)

    def set_rating_ui(self, rating: int) -> None:
        self._rating = max(0, min(5, int(rating)))
        self._refresh_rating_flag_buttons()

    def set_flag_ui(self, flag: int) -> None:
        ival = int(flag or 0)
        self._flag = 1 if ival > 0 else (-1 if ival < 0 else 0)
        self._refresh_rating_flag_buttons()

    def set_favourite_ui(self, is_fav: bool) -> None:
        self._is_fav = bool(is_fav)
        self._refresh_rating_flag_buttons()

    def load_metadata_only(self, media_id: int, detail: dict[str, Any], status_text: str = "Loading…") -> None:
        self.media_id = int(media_id)
        self.detail = dict(detail)
        self.exif_parts = _format_exif_summary(detail)
        self.sharpness_score = 0.0
        self._rating = int(detail.get("rating") or 0)
        if int(detail.get("is_rejected") or 0) == 1:
            self._flag = -1
        else:
            self._flag = 1 if int(detail.get("flag") or 0) > 0 else 0
        self._is_fav = bool(detail.get("is_favourite") or 0)

        fname = str(detail.get("filename") or f"Media #{media_id}")
        fm = self.lbl_title.fontMetrics()
        self.lbl_title.setText(fm.elidedText(fname, Qt.TextElideMode.ElideMiddle, 220))
        self.lbl_title.setToolTip(fname)
        self.lbl_sharpest.setVisible(False)
        self.canvas.clear_media(status_text)
        self._refresh_rating_flag_buttons()

    def load_media(
        self,
        media_id: int,
        detail: dict[str, Any],
        qimg: QImage,
        face_boxes: Sequence[tuple[float, float, float, float]],
        sharpness: float,
        *,
        rotation_deg: int = 0,
        cloud_only: bool = False,
    ) -> None:
        self.media_id = int(media_id)
        self.detail = dict(detail)
        self.exif_parts = _format_exif_summary(detail)
        self.sharpness_score = float(sharpness)
        self._rating = int(detail.get("rating") or 0)
        if int(detail.get("is_rejected") or 0) == 1:
            self._flag = -1
        else:
            self._flag = 1 if int(detail.get("flag") or 0) > 0 else 0
        self._is_fav = bool(detail.get("is_favourite") or 0)

        fname = str(detail.get("filename") or f"Media #{media_id}")
        fm = self.lbl_title.fontMetrics()
        self.lbl_title.setText(fm.elidedText(fname, Qt.TextElideMode.ElideMiddle, 220))
        self.lbl_title.setToolTip(fname)
        status = "Online-only file" if cloud_only else ("Unable to load image" if qimg.isNull() else "No image loaded")
        self.canvas.set_image(qimg, face_boxes=face_boxes, rotation_deg=rotation_deg, status_text=status)
        self._refresh_rating_flag_buttons()

    def update_exif_html(self, differing_keys: set[str]) -> None:
        hl_color = self._palette["warning"]
        muted = self._palette["text_secondary"]
        spans: list[str] = []
        for k in ("exposure", "aperture", "iso", "focal"):
            val = self.exif_parts.get(k, "")
            if not val:
                continue
            if k in differing_keys:
                spans.append(f"<span style='color:{hl_color}; font-weight:bold;'>{val}</span>")
            else:
                spans.append(f"<span style='color:{muted};'>{val}</span>")
        self.lbl_exif.setText(" · ".join(spans))


class CompareMediaView(QWidget):
    """Multi-Photo Compare / Light Table View integrated into MainWindow's central_stack."""

    close_requested = Signal(object)
    rating_changed = Signal(int, int)
    flag_toggled = Signal(int, int)
    favourite_changed = Signal(int, bool)
    media_deleted = Signal(int)
    delete_requested = Signal(int)
    open_in_editor_requested = Signal(int)
    keep_winner_requested = Signal(int)
    focused_media_changed = Signal(object)
    controls_state_changed = Signal()

    _SETTINGS_DARK_BACKDROP = "ui/compare_dark_backdrop"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CompareMediaView")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._repo: Any = None
        self._thumb_repo: Any = None
        self._theme_name: str = "wlpg_aero"
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        self._dark_backdrop: bool = bool(settings.value(self._SETTINGS_DARK_BACKDROP, False, type=bool))
        self._is_dark: bool = False

        self._lock_sync: bool = True
        self._focus_peaking: bool = False
        self._clipping_warnings: bool = False
        self._histogram_visible: bool = False
        self._af_overlay: bool = False
        self._auto_advance: bool = False
        self._solo_mode: bool = False
        self._layout_mode: str = "side_by_side"
        self._all_grid_ids: list[int] = []
        self._candidate_ids: list[int] = []
        self._active_ids: list[int] = []
        self._pinned_slot: int | None = None
        self._focused_slot: int = 0
        self._face_cycle_index: int = -1
        self._sync_guard: bool = False

        self._load_gen: int = 0
        self._overlay_gen: int = 0
        self._pool = QThreadPool.globalInstance()
        self._inflight_loads: set[int] = set()

        self._detail_cache: dict[int, dict[str, Any]] = {}
        self._image_cache: dict[int, QImage] = {}
        self._cloud_only_ids: set[int] = set()
        self._faces_cache: dict[int, list[tuple[float, float, float, float]]] = {}
        self._sharpness_cache: dict[int, float] = {}
        self._overlay_cache: dict[tuple[int, int], tuple[QImage, QImage, Any]] = {}
        self._rotation_map: dict[int, int] = {}

        self._panes: list[_ComparePane] = []
        self._wipe_canvas: _CompareWipeCanvas | None = None

        self._build_ui()
        self.apply_theme_mode("wlpg_aero")

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.workspace_host = QWidget(self)
        self.workspace_layout = QVBoxLayout(self.workspace_host)
        self.workspace_layout.setContentsMargins(0, 0, 0, 0)
        self.workspace_layout.setSpacing(0)
        root.addWidget(self.workspace_host, 1)

        # Shared Bottom Info Strip (between workspace and filmstrip)
        self.info_strip = QFrame(self)
        self.info_strip.setFixedHeight(24)
        is_lay = QHBoxLayout(self.info_strip)
        is_lay.setContentsMargins(10, 0, 10, 0)
        is_lay.setSpacing(8)
        self.lbl_info_strip = QLabel("", self.info_strip)
        self.lbl_info_strip.setFont(QFont("Segoe UI", 8))
        is_lay.addWidget(self.lbl_info_strip, 1)
        self.lbl_zoom_strip = QLabel("Zoom: 100%", self.info_strip)
        self.lbl_zoom_strip.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        is_lay.addWidget(self.lbl_zoom_strip)
        root.addWidget(self.info_strip)

        # Virtualized Candidate Filmstrip
        self.filmstrip_bar = CompareFilmstripBar(self)
        self.filmstrip_bar.media_clicked.connect(self._on_filmstrip_clicked)
        self.filmstrip_bar.setVisible(False)
        root.addWidget(self.filmstrip_bar)

    def bind_repositories(self, repo: Any, thumb_repo: Any = None) -> None:
        self._repo = repo
        self._thumb_repo = thumb_repo

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name or "wlpg_aero"
        self._apply_effective_theme()

    def set_dark_mode(self, is_dark: bool) -> None:
        tok = get_theme_tokens(self._theme_name)
        if not tok.is_dark:
            self._dark_backdrop = bool(is_dark)
        self._apply_effective_theme()

    def set_dark_backdrop(self, enabled: bool) -> None:
        self._dark_backdrop = bool(enabled)
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(self._SETTINGS_DARK_BACKDROP, self._dark_backdrop)
        self._apply_effective_theme()
        self.controls_state_changed.emit()

    @property
    def dark_backdrop(self) -> bool:
        return self._dark_backdrop

    def is_app_theme_dark(self) -> bool:
        return bool(get_theme_tokens(self._theme_name).is_dark)

    def _apply_effective_theme(self) -> None:
        pal = _resolve_theme_palette(self._theme_name, self._dark_backdrop)
        self._is_dark = pal["is_dark"] == "1"
        dark_override = not self.is_app_theme_dark() and self._dark_backdrop
        bg = pal["chrome_bg"]
        bd = pal["border_subtle"]
        self.setStyleSheet(
            f"#CompareMediaView {{ background-color: {pal['canvas_bg']}; }}\n"
            f"#CompareMediaView QSplitter {{ background-color: {pal['canvas_bg']}; }}\n"
            f"#CompareMediaView QSplitter::handle {{ background-color: {bd}; }}\n"
            f"#CompareMediaView QSplitter::handle:hover {{ background-color: {pal['accent']}; }}"
        )
        self.info_strip.setObjectName(self.info_strip.objectName() or "CompareView_info_strip")
        self.info_strip.setStyleSheet(
            f"QWidget#{self.info_strip.objectName()} {{ background-color: {bg}; border-top: 1px solid {bd}; color: {pal['text_secondary']}; }}"
        )
        self.lbl_info_strip.setStyleSheet(f"color: {pal['text_secondary']}; border: none; background: transparent;")
        self.lbl_zoom_strip.setStyleSheet(f"color: {pal['text_primary']}; border: none; background: transparent;")
        for p in self._panes:
            p.apply_theme(self._theme_name, dark_override)
        if self._wipe_canvas is not None:
            self._wipe_canvas.set_palette_colors(self._is_dark, pal["canvas_bg"])
        self.filmstrip_bar.apply_theme(self._theme_name, dark_override=dark_override)

    @property
    def active_media_ids(self) -> list[int]:
        return list(self._active_ids)

    @property
    def layout_mode(self) -> str:
        return self._layout_mode

    @property
    def pinned_slot(self) -> int | None:
        return self._pinned_slot

    @property
    def lock_sync(self) -> bool:
        return self._lock_sync

    @property
    def focus_peaking(self) -> bool:
        return self._focus_peaking

    @property
    def clipping_warnings(self) -> bool:
        return self._clipping_warnings

    @property
    def histogram_visible(self) -> bool:
        return self._histogram_visible

    @property
    def auto_advance(self) -> bool:
        return self._auto_advance

    def is_solo_mode(self) -> bool:
        return self._solo_mode

    def _pool_ids(self) -> list[int]:
        seen: set[int] = set()
        out: list[int] = []
        for mid in [*self._candidate_ids, *self._all_grid_ids]:
            imid = int(mid)
            if imid not in seen:
                seen.add(imid)
                out.append(imid)
        return out

    def can_three_up(self) -> bool:
        return len(self._pool_ids()) >= 3

    def can_quad(self) -> bool:
        return len(self._pool_ids()) >= 4

    def can_auto_advance(self) -> bool:
        return len(self._candidate_ids) > len(self._active_ids)

    def open_media_ids(
        self,
        selected_ids: Sequence[int],
        all_grid_ids: Sequence[int] | None = None,
        repo: Any = None,
        thumb_repo: Any = None,
    ) -> None:
        if repo is not None:
            self._repo = repo
        if thumb_repo is not None:
            self._thumb_repo = thumb_repo

        self._clear_caches()
        self._load_gen += 1
        self._overlay_gen += 1
        self._pinned_slot = None
        self._focused_slot = 0
        self._face_cycle_index = -1
        self._solo_mode = False
        self._all_grid_ids = [int(mid) for mid in dict.fromkeys(all_grid_ids or [])]

        clean_ids = [int(mid) for mid in dict.fromkeys(selected_ids)]
        if len(clean_ids) == 1:
            pair_id = self._find_auto_pair(clean_ids[0], self._all_grid_ids)
            if pair_id is not None and pair_id != clean_ids[0]:
                clean_ids.append(pair_id)

        self._candidate_ids = list(clean_ids)
        if len(clean_ids) >= 5:
            self._active_ids = clean_ids[:2]
            self._layout_mode = "side_by_side"
        elif len(clean_ids) == 4:
            self._active_ids = clean_ids[:4]
            self._layout_mode = "quad"
        elif len(clean_ids) == 3:
            self._active_ids = clean_ids[:3]
            self._layout_mode = "three_up"
        else:
            self._active_ids = clean_ids[:2]
            self._layout_mode = "side_by_side"

        self._rebuild_panes_and_filmstrip()
        self._refresh_all_panes()
        self.controls_state_changed.emit()

    def _find_auto_pair(self, media_id: int, all_grid_ids: Sequence[int]) -> int | None:
        grid_list = [int(x) for x in all_grid_ids]
        if media_id in grid_list:
            idx = grid_list.index(media_id)
            if idx + 1 < len(grid_list):
                return grid_list[idx + 1]
            if idx - 1 >= 0:
                return grid_list[idx - 1]
        if self._repo is not None:
            try:
                conn = self._repo.engine.catalog_conn()
                row = conn.execute("SELECT date_taken FROM media WHERE id = ?;", (media_id,)).fetchone()
                if row and row["date_taken"]:
                    dt = int(row["date_taken"])
                    nbr = conn.execute(
                        "SELECT id FROM media WHERE id != ? AND COALESCE(is_missing, 0) = 0 AND COALESCE(is_video, 0) = 0 "
                        "AND ABS(date_taken - ?) <= 3 ORDER BY ABS(date_taken - ?) ASC LIMIT 1;",
                        (media_id, dt, dt),
                    ).fetchone()
                    if nbr:
                        return int(nbr["id"])
            except Exception:
                pass
        return None

    def _pull_neighbors_to_count(self, target_count: int) -> None:
        if len(self._candidate_ids) >= target_count:
            return
        pool = self._all_grid_ids
        if not pool:
            return
        existing = set(self._candidate_ids)
        anchor = self._active_ids[-1] if self._active_ids else self._candidate_ids[-1]
        start_idx = pool.index(anchor) if anchor in pool else 0
        # Search forward from anchor, then backward
        order = list(range(start_idx + 1, len(pool))) + list(range(start_idx - 1, -1, -1))
        for i in order:
            mid = pool[i]
            if mid not in existing:
                existing.add(mid)
                self._candidate_ids.append(mid)
                if len(self._candidate_ids) >= target_count:
                    break

    def _get_detail(self, media_id: int) -> dict[str, Any]:
        mid = int(media_id)
        if mid not in self._detail_cache:
            detail: dict[str, Any] = {"id": mid, "filename": f"Media #{mid}"}
            if self._repo is not None:
                try:
                    detail = self._repo.get_media_detail(mid) or detail
                except Exception:
                    pass
            self._detail_cache[mid] = detail
        return self._detail_cache[mid]

    def _resolve_file_path(self, detail: dict[str, Any]) -> str:
        fpath = str(detail.get("file_path") or detail.get("full_path") or "")
        if not fpath and detail.get("folder_path") and detail.get("filename"):
            fpath = str(Path(str(detail["folder_path"])) / str(detail["filename"]))
        return fpath

    def _get_db_faces(self, media_id: int) -> list[tuple[float, float, float, float]]:
        mid = int(media_id)
        if mid in self._faces_cache:
            return self._faces_cache[mid]
        boxes: list[tuple[float, float, float, float]] = []
        if self._repo is not None:
            try:
                conn = self._repo.engine.catalog_conn()
                rows = conn.execute(
                    "SELECT rect_x, rect_y, rect_w, rect_h FROM media_people "
                    "WHERE media_id = ? AND COALESCE(state, 0) >= 0 ORDER BY rect_x ASC;",
                    (mid,),
                ).fetchall()
                boxes = [
                    (float(r["rect_x"]), float(r["rect_y"]), float(r["rect_w"]), float(r["rect_h"]))
                    for r in rows
                    if float(r["rect_w"] or 0.0) > 0 and float(r["rect_h"] or 0.0) > 0
                ]
            except Exception:
                boxes = []
        return boxes

    def _ensure_loaded(self, media_id: int) -> tuple[dict[str, Any], QImage, list[tuple[float, float, float, float]], float]:
        """Synchronous helper (also used by tests when caches are pre-populated)."""
        mid = int(media_id)
        detail = self._get_detail(mid)
        if mid not in self._image_cache:
            fpath = self._resolve_file_path(detail)
            if _is_cloud_only_file(fpath):
                self._cloud_only_ids.add(mid)
                self._image_cache[mid] = QImage()
            else:
                self._image_cache[mid] = _decode_media_image(fpath)
        qimg = self._image_cache[mid]
        if mid not in self._faces_cache:
            boxes = self._get_db_faces(mid)
            if not boxes and not qimg.isNull():
                boxes = detect_faces_fallback(qimg)
            self._faces_cache[mid] = boxes
        faces = self._faces_cache[mid]
        if mid not in self._sharpness_cache:
            self._sharpness_cache[mid] = compute_laplacian_sharpness(qimg, face_boxes=faces)
        return detail, qimg, faces, self._sharpness_cache[mid]

    def _request_async_load(self, media_id: int) -> None:
        mid = int(media_id)
        if mid in self._image_cache or mid in self._inflight_loads:
            return
        detail = self._get_detail(mid)
        fpath = self._resolve_file_path(detail)
        if _is_cloud_only_file(fpath):
            self._cloud_only_ids.add(mid)
            self._image_cache[mid] = QImage()
            self._faces_cache[mid] = self._get_db_faces(mid)
            self._sharpness_cache[mid] = 0.0
            self._apply_loaded_to_panes(mid)
            return

        self._inflight_loads.add(mid)
        worker = _CompareLoadWorker(self._load_gen, mid, fpath, self._get_db_faces(mid))
        worker.signals.finished.connect(self._on_worker_loaded, Qt.ConnectionType.QueuedConnection)
        self._pool.start(worker)

    def _on_worker_loaded(
        self,
        gen: int,
        media_id: int,
        qimg: QImage,
        face_boxes: list[tuple[float, float, float, float]],
        sharpness: float,
        cloud_only: bool,
    ) -> None:
        mid = int(media_id)
        self._inflight_loads.discard(mid)
        if gen != self._load_gen:
            return
        if cloud_only:
            self._cloud_only_ids.add(mid)
        self._image_cache[mid] = qimg
        self._faces_cache[mid] = list(face_boxes)
        self._sharpness_cache[mid] = float(sharpness)
        self._apply_loaded_to_panes(mid)

    def _apply_loaded_to_panes(self, media_id: int) -> None:
        mid = int(media_id)
        if mid not in self._active_ids:
            return
        if self._wipe_canvas is not None and len(self._active_ids) >= 2:
            if mid in self._active_ids[:2]:
                self._refresh_all_panes()
            return
        detail = self._get_detail(mid)
        qimg = self._image_cache.get(mid, QImage())
        faces = self._faces_cache.get(mid, [])
        sharp = self._sharpness_cache.get(mid, 0.0)
        rot = self._rotation_map.get(mid, 0)
        cloud_only = mid in self._cloud_only_ids
        for p in self._panes:
            if p.media_id == mid:
                p.load_media(mid, detail, qimg, faces, sharp, rotation_deg=rot, cloud_only=cloud_only)
                self._maybe_request_overlays(mid, rot, qimg)
        self._update_sharpness_and_exif_highlights()
        self._update_info_strip()

    def _maybe_request_overlays(self, media_id: int, rot_deg: int, qimg: QImage) -> None:
        if qimg.isNull():
            return
        if not (self._focus_peaking or self._clipping_warnings or self._histogram_visible):
            return
        rot = int(rot_deg) % 360
        key = (int(media_id), rot)
        cached = self._overlay_cache.get(key)
        if cached is not None:
            pk, cl, hist = cached
            need_pk = self._focus_peaking and pk.isNull()
            need_cl = self._clipping_warnings and cl.isNull()
            need_hi = self._histogram_visible and hist is None
            if not (need_pk or need_cl or need_hi):
                self._apply_overlay_to_ui(media_id, rot, pk, cl, hist)
                return

        work_img = qimg.transformed(QTransform().rotate(rot), Qt.TransformationMode.SmoothTransformation) if rot else qimg
        worker = _CompareOverlayWorker(
            self._overlay_gen,
            int(media_id),
            rot,
            work_img,
            want_peaking=self._focus_peaking,
            want_clipping=self._clipping_warnings,
            want_histogram=self._histogram_visible,
        )
        worker.signals.finished.connect(self._on_overlay_ready, Qt.ConnectionType.QueuedConnection)
        self._pool.start(worker)

    def _on_overlay_ready(
        self,
        gen: int,
        media_id: int,
        rot_deg: int,
        peaking_qimg: QImage,
        clipping_qimg: QImage,
        hist_rgb: Any,
    ) -> None:
        if gen != self._overlay_gen:
            return
        key = (int(media_id), int(rot_deg) % 360)
        prev_pk, prev_cl, prev_hist = self._overlay_cache.get(key, (QImage(), QImage(), None))
        pk = peaking_qimg if not peaking_qimg.isNull() else prev_pk
        cl = clipping_qimg if not clipping_qimg.isNull() else prev_cl
        hi = hist_rgb if hist_rgb is not None else prev_hist
        self._overlay_cache[key] = (pk, cl, hi)
        self._apply_overlay_to_ui(media_id, rot_deg, pk, cl, hi)

    def _apply_overlay_to_ui(
        self, media_id: int, rot_deg: int, peaking: QImage, clipping: QImage, hist: Any
    ) -> None:
        for p in self._panes:
            if p.media_id == media_id and (self._rotation_map.get(media_id, 0) % 360) == (rot_deg % 360):
                p.canvas.set_overlay_results(peaking, clipping, hist)
        if self._wipe_canvas is not None and len(self._active_ids) >= 2:
            if self._active_ids[0] == media_id:
                self._wipe_canvas.set_overlay_results(0, peaking, clipping, hist)
            elif self._active_ids[1] == media_id:
                self._wipe_canvas.set_overlay_results(1, peaking, clipping, hist)

    def _clear_workspace(self) -> None:
        while self.workspace_layout.count() > 0:
            item = self.workspace_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._panes.clear()
        self._wipe_canvas = None

    def _make_pane(self, slot_idx: int) -> _ComparePane:
        dark_override = not self.is_app_theme_dark() and self._dark_backdrop
        pane = _ComparePane(slot_idx, theme_name=self._theme_name, dark_backdrop=dark_override, parent=self.workspace_host)
        pane.focused.connect(self._on_pane_focused)
        pane.pin_toggled.connect(self._on_pane_pin_toggled)
        pane.rating_changed.connect(self._on_pane_rating_changed)
        pane.flag_toggled.connect(self._on_pane_flag_toggled)
        pane.favourite_toggled.connect(self._on_pane_favourite_toggled)
        pane.dismiss_requested.connect(self.dismiss_slot)
        pane.delete_requested.connect(self.delete_slot)
        pane.rotate_requested.connect(self._on_pane_rotate_requested)
        pane.viewport_changed.connect(self._on_pane_viewport_changed)
        pane.zoom_display_changed.connect(self._on_pane_zoom_display_changed)
        pane.swap_drop_requested.connect(self._on_pane_swap_drop)
        pane.media_drop_requested.connect(self._on_pane_media_drop)
        pane.header_double_clicked.connect(self._on_header_double_clicked)
        pane.canvas.set_focus_peaking(self._focus_peaking)
        pane.canvas.set_clipping_warnings(self._clipping_warnings)
        pane.canvas.set_histogram_visible(self._histogram_visible)
        return pane

    def _rebuild_panes_and_filmstrip(self) -> None:
        self._clear_workspace()
        count = len(self._active_ids)
        if count == 0:
            return

        mode = self._layout_mode
        if mode == "wipe" and count >= 2:
            pal = _resolve_theme_palette(self._theme_name, self._dark_backdrop)
            self._wipe_canvas = _CompareWipeCanvas(is_dark=self._is_dark, parent=self.workspace_host)
            self._wipe_canvas.set_palette_colors(self._is_dark, pal["canvas_bg"])
            self._wipe_canvas.set_focus_peaking(self._focus_peaking)
            self._wipe_canvas.set_clipping_warnings(self._clipping_warnings)
            self._wipe_canvas.set_histogram_visible(self._histogram_visible)
            self._wipe_canvas.zoom_display_changed.connect(lambda pct: self.lbl_zoom_strip.setText(f"Zoom: {pct}%"))
            self.workspace_layout.addWidget(self._wipe_canvas)
            self._rebuild_filmstrip()
            return

        for idx in range(count):
            self._panes.append(self._make_pane(idx))

        if count == 1:
            self.workspace_layout.addWidget(self._panes[0])
        elif count == 2:
            orient = Qt.Orientation.Vertical if mode == "top_bottom" else Qt.Orientation.Horizontal
            sp = QSplitter(orient, self.workspace_host)
            sp.addWidget(self._panes[0])
            sp.addWidget(self._panes[1])
            sp.setSizes([500, 500])
            self.workspace_layout.addWidget(sp)
        elif count == 3:
            sp = QSplitter(Qt.Orientation.Horizontal, self.workspace_host)
            for p in self._panes:
                sp.addWidget(p)
            sp.setSizes([333, 333, 333])
            self.workspace_layout.addWidget(sp)
        else:
            v_sp = QSplitter(Qt.Orientation.Vertical, self.workspace_host)
            top_sp = QSplitter(Qt.Orientation.Horizontal, v_sp)
            bot_sp = QSplitter(Qt.Orientation.Horizontal, v_sp)
            top_sp.addWidget(self._panes[0])
            top_sp.addWidget(self._panes[1])
            bot_sp.addWidget(self._panes[2])
            if len(self._panes) > 3:
                bot_sp.addWidget(self._panes[3])
            top_sp.setSizes([500, 500])
            bot_sp.setSizes([500, 500])
            v_sp.addWidget(top_sp)
            v_sp.addWidget(bot_sp)
            v_sp.setSizes([500, 500])
            self.workspace_layout.addWidget(v_sp)

        if self._focused_slot >= len(self._panes):
            self._focused_slot = 0
        self._apply_focus_and_solo_state()
        self._rebuild_filmstrip()

    def _apply_focus_and_solo_state(self) -> None:
        for idx, p in enumerate(self._panes):
            is_foc = idx == self._focused_slot
            p.set_focused(is_foc)
            p.set_pinned(self._pinned_slot == idx)
            p.canvas.set_minimap_allowed(is_foc or not self._lock_sync)
            p.setVisible((not self._solo_mode) or is_foc)

    def _rebuild_filmstrip(self) -> None:
        show_strip = len(self._candidate_ids) > len(self._active_ids) or len(self._candidate_ids) >= 5
        self.filmstrip_bar.setVisible(show_strip)
        if not show_strip:
            return
        for mid in self._candidate_ids:
            self._get_detail(mid)
        self.filmstrip_bar.set_items(
            self._candidate_ids,
            self._active_ids,
            self._pinned_slot,
            self._detail_cache,
            self._thumb_repo,
        )
        if self._af_overlay:
            self.set_af_overlay(True)

    def _refresh_filmstrip_badges(self) -> None:
        self.filmstrip_bar.update_active_state(self._active_ids, self._pinned_slot)

    def _refresh_all_panes(self) -> None:
        if self._wipe_canvas is not None and len(self._active_ids) >= 2:
            mid_a, mid_b = self._active_ids[0], self._active_ids[1]
            det_a = self._get_detail(mid_a)
            det_b = self._get_detail(mid_b)
            q_a = self._image_cache.get(mid_a)
            q_b = self._image_cache.get(mid_b)
            if q_a is None:
                self._request_async_load(mid_a)
                q_a = QImage()
            if q_b is None:
                self._request_async_load(mid_b)
                q_b = QImage()
            rot_a = self._rotation_map.get(mid_a, 0)
            rot_b = self._rotation_map.get(mid_b, 0)
            self._wipe_canvas.set_images(
                q_a,
                q_b,
                name_a=str(det_a.get("filename") or f"#{mid_a}"),
                name_b=str(det_b.get("filename") or f"#{mid_b}"),
                rot_a=rot_a,
                rot_b=rot_b,
            )
            self._maybe_request_overlays(mid_a, rot_a, q_a)
            self._maybe_request_overlays(mid_b, rot_b, q_b)
            self._refresh_filmstrip_badges()
            self._update_info_strip()
            if self._af_overlay:
                self.set_af_overlay(True)
            return

        if not self._panes:
            return
        for pane, mid in zip(self._panes, self._active_ids):
            detail = self._get_detail(mid)
            if mid in self._image_cache:
                qimg = self._image_cache[mid]
                faces = self._faces_cache.get(mid, [])
                sharp = self._sharpness_cache.get(mid, 0.0)
                rot = self._rotation_map.get(mid, 0)
                pane.load_media(mid, detail, qimg, faces, sharp, rotation_deg=rot, cloud_only=mid in self._cloud_only_ids)
                self._maybe_request_overlays(mid, rot, qimg)
            else:
                pane.load_metadata_only(mid, detail, status_text="Loading…")
                self._request_async_load(mid)

        self._update_sharpness_and_exif_highlights()
        self._refresh_filmstrip_badges()
        self._update_info_strip()
        if self._af_overlay:
            self.set_af_overlay(True)

    def _update_sharpness_and_exif_highlights(self) -> None:
        if len(self._panes) >= 2:
            best_score = max(p.sharpness_score for p in self._panes)
            best_assigned = False
            for p in self._panes:
                is_best = best_score > 0 and abs(p.sharpness_score - best_score) < 1e-6 and not best_assigned
                p.lbl_sharpest.setVisible(is_best)
                if is_best:
                    best_assigned = True
        else:
            for p in self._panes:
                p.lbl_sharpest.setVisible(False)

        diff_keys: set[str] = set()
        if len(self._panes) >= 2:
            for k in ("exposure", "aperture", "iso", "focal"):
                non_empty_vals = {p.exif_parts.get(k, "") for p in self._panes if p.exif_parts.get(k, "")}
                if len(non_empty_vals) >= 2:
                    diff_keys.add(k)
        for p in self._panes:
            p.update_exif_html(diff_keys)

    def _update_info_strip(self) -> None:
        slot = min(self._focused_slot, max(0, len(self._active_ids) - 1))
        if not self._active_ids:
            self.lbl_info_strip.setText("")
            self.lbl_zoom_strip.setText("Zoom: 100%")
            return
        mid = self._active_ids[slot]
        det = self._get_detail(mid)
        letter = ("A", "B", "C", "D")[slot] if slot < 4 else str(slot + 1)
        fname = str(det.get("filename") or f"Media #{mid}")
        parts: list[str] = [f"{letter}: {fname}"]

        w = int(det.get("width") or 0)
        h = int(det.get("height") or 0)
        if (w <= 0 or h <= 0) and mid in self._image_cache and not self._image_cache[mid].isNull():
            w = self._image_cache[mid].width()
            h = self._image_cache[mid].height()
        if w > 0 and h > 0:
            mp = (w * h) / 1_000_000.0
            parts.append(f"{w} × {h} ({mp:.1f} MP)")

        fsize = det.get("file_size")
        if fsize in (None, 0):
            fpath = self._resolve_file_path(det)
            if fpath and os.path.exists(fpath) and not _is_cloud_only_file(fpath):
                try:
                    fsize = os.path.getsize(fpath)
                except OSError:
                    fsize = 0
        if fsize and int(fsize) > 0:
            mb = int(fsize) / (1024.0 * 1024.0)
            parts.append(f"{mb:.1f} MB" if mb >= 0.1 else f"{int(fsize) // 1024} KB")

        exif = _format_exif_summary(det)
        for key in ("camera", "lens", "film_mode"):
            if exif.get(key):
                parts.append(exif[key])

        self.lbl_info_strip.setText(" · ".join(parts))
        if self._wipe_canvas is not None:
            pct = self._wipe_canvas.current_zoom_percent()
        elif 0 <= slot < len(self._panes):
            pct = self._panes[slot].canvas.current_zoom_percent()
        else:
            pct = 100
        self.lbl_zoom_strip.setText(f"Zoom: {pct}%")

    # ------------------------------------------------------------------
    # Public Ribbon / Keyboard Actions
    # ------------------------------------------------------------------
    def set_layout_mode(self, mode: str) -> None:
        self._solo_mode = False
        if mode == "quad":
            self._pull_neighbors_to_count(4)
            if len(self._candidate_ids) >= 4:
                for mid in self._candidate_ids:
                    if mid not in self._active_ids and len(self._active_ids) < 4:
                        self._active_ids.append(mid)
        elif mode == "three_up":
            self._pull_neighbors_to_count(3)
            if len(self._candidate_ids) >= 3:
                for mid in self._candidate_ids:
                    if mid not in self._active_ids and len(self._active_ids) < 3:
                        self._active_ids.append(mid)
        elif mode in ("side_by_side", "top_bottom", "wipe") and len(self._active_ids) > 2:
            self._active_ids = list(self._active_ids[:2])
        self._layout_mode = mode
        self._rebuild_panes_and_filmstrip()
        self._refresh_all_panes()
        self.controls_state_changed.emit()

    def swap_panes(self) -> None:
        n = len(self._active_ids)
        if n < 2:
            return
        if self._layout_mode in ("side_by_side", "top_bottom", "wipe") or n == 2:
            a, b = 0, 1
        else:
            a = min(self._focused_slot, n - 1)
            b = (a + 1) % n
        self._active_ids[a], self._active_ids[b] = self._active_ids[b], self._active_ids[a]
        self._refresh_all_panes()

    def _on_pane_swap_drop(self, src_slot: int, dst_slot: int) -> None:
        if 0 <= src_slot < len(self._active_ids) and 0 <= dst_slot < len(self._active_ids) and src_slot != dst_slot:
            self._active_ids[src_slot], self._active_ids[dst_slot] = self._active_ids[dst_slot], self._active_ids[src_slot]
            self._focused_slot = dst_slot
            self._apply_focus_and_solo_state()
            self._refresh_all_panes()

    def _on_pane_media_drop(self, media_id: int, target_slot: int) -> None:
        if target_slot < 0 or target_slot >= len(self._active_ids):
            return
        mid = int(media_id)
        if mid in self._active_ids:
            other_slot = self._active_ids.index(mid)
            if other_slot != target_slot:
                self._active_ids[other_slot], self._active_ids[target_slot] = self._active_ids[target_slot], self._active_ids[other_slot]
        else:
            self._active_ids[target_slot] = mid
        self._focused_slot = target_slot
        self._apply_focus_and_solo_state()
        self._refresh_all_panes()

    def toggle_solo_mode(self) -> None:
        if len(self._panes) <= 1:
            self._solo_mode = False
            return
        self._solo_mode = not self._solo_mode
        self._apply_focus_and_solo_state()
        self.controls_state_changed.emit()

    def _on_header_double_clicked(self, slot_idx: int) -> None:
        self._focused_slot = slot_idx
        self.toggle_solo_mode()

    def set_lock_sync(self, enabled: bool) -> None:
        self._lock_sync = bool(enabled)
        self._apply_focus_and_solo_state()

    def set_focus_peaking(self, enabled: bool) -> None:
        self._focus_peaking = bool(enabled)
        for p in self._panes:
            p.canvas.set_focus_peaking(self._focus_peaking)
            if p.media_id is not None and p.media_id in self._image_cache:
                self._maybe_request_overlays(p.media_id, self._rotation_map.get(p.media_id, 0), self._image_cache[p.media_id])
        if self._wipe_canvas is not None:
            self._wipe_canvas.set_focus_peaking(self._focus_peaking)
            for mid in self._active_ids[:2]:
                if mid in self._image_cache:
                    self._maybe_request_overlays(mid, self._rotation_map.get(mid, 0), self._image_cache[mid])

    def set_clipping_warnings(self, enabled: bool) -> None:
        self._clipping_warnings = bool(enabled)
        for p in self._panes:
            p.canvas.set_clipping_warnings(self._clipping_warnings)
            if p.media_id is not None and p.media_id in self._image_cache:
                self._maybe_request_overlays(p.media_id, self._rotation_map.get(p.media_id, 0), self._image_cache[p.media_id])
        if self._wipe_canvas is not None:
            self._wipe_canvas.set_clipping_warnings(self._clipping_warnings)
            for mid in self._active_ids[:2]:
                if mid in self._image_cache:
                    self._maybe_request_overlays(mid, self._rotation_map.get(mid, 0), self._image_cache[mid])

    def set_histogram_visible(self, enabled: bool) -> None:
        self._histogram_visible = bool(enabled)
        for p in self._panes:
            p.canvas.set_histogram_visible(self._histogram_visible)
            if p.media_id is not None and p.media_id in self._image_cache:
                self._maybe_request_overlays(p.media_id, self._rotation_map.get(p.media_id, 0), self._image_cache[p.media_id])
        if self._wipe_canvas is not None:
            self._wipe_canvas.set_histogram_visible(self._histogram_visible)
            if self._active_ids and self._active_ids[0] in self._image_cache:
                mid = self._active_ids[0]
                self._maybe_request_overlays(mid, self._rotation_map.get(mid, 0), self._image_cache[mid])

    def set_af_overlay(self, enabled: bool) -> int:
        """Toggle camera MakerNote AF focus point boxes across Compare panes; returns count of AF boxes found."""
        self._af_overlay = bool(enabled)
        total_areas = 0
        from src.core.af_area_parser import get_af_areas

        def _areas_for(mid: int) -> list[Any]:
            det = self._get_detail(mid)
            fp = self._resolve_file_path(det)
            if not fp or _is_cloud_only_file(fp):
                return []
            try:
                return list(get_af_areas(fp) or [])
            except Exception:
                return []

        if self._wipe_canvas is not None:
            a_areas = _areas_for(self._active_ids[0]) if (self._af_overlay and len(self._active_ids) >= 1) else []
            b_areas = _areas_for(self._active_ids[1]) if (self._af_overlay and len(self._active_ids) >= 2) else []
            total_areas = len(a_areas) + len(b_areas)
            self._wipe_canvas.set_af_overlay(self._af_overlay, a_areas, b_areas)
            return total_areas

        for idx, p in enumerate(self._panes):
            areas = _areas_for(self._active_ids[idx]) if (self._af_overlay and idx < len(self._active_ids)) else []
            total_areas += len(areas)
            p.canvas.set_af_overlay(self._af_overlay, areas)
        return total_areas

    def set_auto_advance(self, enabled: bool) -> None:
        self._auto_advance = bool(enabled)

    def zoom_actual_1_to_1(self) -> None:
        if self._wipe_canvas is not None:
            self._wipe_canvas.zoom_actual_1_to_1()
            return
        if not self._panes:
            return
        idx = min(self._focused_slot, len(self._panes) - 1)
        cx, cy, z = self._panes[idx].canvas.zoom_actual_1_to_1()
        if self._lock_sync:
            self._broadcast_viewport(idx, cx, cy, z, fit_mode=False)

    def zoom_fit(self) -> None:
        self._face_cycle_index = -1
        if self._wipe_canvas is not None:
            self._wipe_canvas.zoom_fit()
            return
        for p in self._panes:
            p.canvas.zoom_fit()

    def zoom_to_faces(self) -> None:
        if self._wipe_canvas is not None and self._active_ids:
            faces = self._faces_cache.get(self._active_ids[0], [])
            if faces:
                self._face_cycle_index = (self._face_cycle_index + 1) % len(faces)
                self._wipe_canvas.zoom_to_face(faces[self._face_cycle_index])
            else:
                self._wipe_canvas.zoom_to_face((0.35, 0.35, 0.3, 0.2))
            return
        if not self._panes:
            return
        max_faces = max((len(p.canvas._face_boxes) for p in self._panes), default=0)
        if max_faces <= 0:
            for p in self._panes:
                p.canvas.set_normalized_viewport(0.5, 0.5, 2.5, fit_mode=False)
            return
        self._face_cycle_index = (self._face_cycle_index + 1) % max_faces
        for p in self._panes:
            if not p.canvas.zoom_to_face_index(self._face_cycle_index):
                p.canvas.set_normalized_viewport(0.5, 0.5, 2.5, fit_mode=False)

    def toggle_pin_focused_pane(self) -> None:
        if not self._panes:
            return
        idx = min(self._focused_slot, len(self._panes) - 1)
        self._on_pane_pin_toggled(idx, self._pinned_slot != idx)

    def cycle_challenger(self, delta: int) -> None:
        if len(self._candidate_ids) <= 1 or len(self._active_ids) < 2:
            return
        target_slot = 1 if self._pinned_slot != 1 else 0
        current_mid = self._active_ids[target_slot]
        other_active = {mid for i, mid in enumerate(self._active_ids) if i != target_slot}
        available = [mid for mid in self._candidate_ids if mid not in other_active]
        if not available:
            return
        cur_pos = available.index(current_mid) if current_mid in available else 0
        next_mid = available[(cur_pos + delta) % len(available)]
        self._active_ids[target_slot] = next_mid
        self._refresh_all_panes()

    def dismiss_focused_pane(self) -> None:
        if self._panes:
            self.dismiss_slot(min(self._focused_slot, len(self._panes) - 1))

    def dismiss_slot(self, slot_idx: int) -> None:
        if slot_idx < 0 or slot_idx >= len(self._active_ids):
            return
        removed_mid = self._active_ids[slot_idx]
        if removed_mid in self._candidate_ids:
            self._candidate_ids.remove(removed_mid)

        replacement = next((m for m in self._candidate_ids if m not in self._active_ids), None)
        if replacement is not None:
            self._active_ids[slot_idx] = replacement
            self._refresh_all_panes()
            self._rebuild_filmstrip()
            self.controls_state_changed.emit()
            return

        self._active_ids.pop(slot_idx)
        if self._pinned_slot == slot_idx:
            self._pinned_slot = None
        elif self._pinned_slot is not None and self._pinned_slot > slot_idx:
            self._pinned_slot -= 1

        if len(self._active_ids) <= 1:
            winner = self._active_ids[0] if self._active_ids else None
            self.close_compare(winner_override=winner)
            return

        if len(self._active_ids) == 3:
            self._layout_mode = "three_up"
        elif len(self._active_ids) == 2 and self._layout_mode in ("three_up", "quad"):
            self._layout_mode = "side_by_side"
        self._solo_mode = False
        self._rebuild_panes_and_filmstrip()
        self._refresh_all_panes()
        self.controls_state_changed.emit()

    def on_external_media_deleted(self, media_id: int) -> None:
        mid = int(media_id)
        if mid in self._active_ids:
            self.dismiss_slot(self._active_ids.index(mid))
        elif mid in self._candidate_ids:
            self._candidate_ids.remove(mid)
            self._rebuild_filmstrip()
            self.controls_state_changed.emit()

    def delete_slot(self, slot_idx: int) -> None:
        if slot_idx < 0 or slot_idx >= len(self._active_ids):
            return
        mid = self._active_ids[slot_idx]
        if self.receivers(self.delete_requested) > 0:
            self.delete_requested.emit(mid)
            return
        detail = self._detail_cache.get(mid) or {}
        fpath = self._resolve_file_path(detail)
        from src.ui.trash_helpers import show_trash_failures_warning, trash_file_safe

        if fpath:
            ok, err = trash_file_safe(fpath)
            if not ok:
                show_trash_failures_warning(
                    self,
                    [(fpath, err or "Failed to move file to Recycle Bin.")],
                )
                return
        if self._repo is not None:
            try:
                conn = self._repo.engine.catalog_conn()
                with self._repo.engine.write_lock:
                    conn.execute("DELETE FROM media WHERE id = ?;", (mid,))
                    conn.commit()
            except Exception as exc:
                logger.warning("Failed to delete media %s from catalog: %s", mid, exc)
        self.media_deleted.emit(mid)
        self.dismiss_slot(slot_idx)

    def keep_winner_only(self) -> None:
        winner_slot = self._pinned_slot if self._pinned_slot is not None else self._focused_slot
        if 0 <= winner_slot < len(self._active_ids):
            self._on_keep_winner_only(self._active_ids[winner_slot])

    def open_winner_in_editor(self) -> None:
        winner_slot = self._pinned_slot if self._pinned_slot is not None else self._focused_slot
        if 0 <= winner_slot < len(self._active_ids):
            self.open_in_editor_requested.emit(self._active_ids[winner_slot])

    def _clear_caches(self) -> None:
        self._load_gen += 1
        self._overlay_gen += 1
        self._inflight_loads.clear()
        self._detail_cache.clear()
        self._image_cache.clear()
        self._cloud_only_ids.clear()
        self._faces_cache.clear()
        self._sharpness_cache.clear()
        self._overlay_cache.clear()
        self.filmstrip_bar.clear_cache()

    def close_compare(self, winner_override: int | None = None) -> None:
        winner_id = winner_override
        if winner_id is None:
            winner_slot = self._pinned_slot if self._pinned_slot is not None else self._focused_slot
            winner_id = self._active_ids[winner_slot] if 0 <= winner_slot < len(self._active_ids) else None
        self._solo_mode = False
        self._clear_caches()
        self.close_requested.emit(winner_id)

    def hideEvent(self, event: Any) -> None:
        self._clear_caches()
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # Internal Slots
    # ------------------------------------------------------------------
    def focused_media_id(self) -> int | None:
        if 0 <= self._focused_slot < len(self._active_ids):
            return int(self._active_ids[self._focused_slot])
        if self._active_ids:
            return int(self._active_ids[0])
        return None

    def _on_pane_focused(self, slot_idx: int) -> None:
        self._focused_slot = slot_idx
        self._apply_focus_and_solo_state()
        self._update_info_strip()
        self.focused_media_changed.emit(self.focused_media_id())

    def _on_pane_pin_toggled(self, slot_idx: int, checked: bool) -> None:
        self._pinned_slot = slot_idx if checked else None
        self._apply_focus_and_solo_state()
        self._refresh_filmstrip_badges()

    def _on_pane_rotate_requested(self, slot_idx: int, delta_deg: int) -> None:
        if 0 <= slot_idx < len(self._active_ids) and slot_idx < len(self._panes):
            mid = self._active_ids[slot_idx]
            new_deg = self._panes[slot_idx].canvas.rotate_by(delta_deg)
            self._rotation_map[mid] = new_deg
            if mid in self._image_cache:
                self._maybe_request_overlays(mid, new_deg, self._image_cache[mid])

    def _on_pane_zoom_display_changed(self, slot_idx: int, pct: int) -> None:
        if slot_idx == self._focused_slot:
            self.lbl_zoom_strip.setText(f"Zoom: {pct}%")

    def _maybe_auto_advance_for_media(self, media_id: int) -> None:
        if not self._auto_advance or len(self._candidate_ids) <= len(self._active_ids):
            return
        if media_id not in self._active_ids:
            return
        if self._pinned_slot is not None:
            pinned_mid = (
                self._active_ids[self._pinned_slot]
                if 0 <= self._pinned_slot < len(self._active_ids)
                else None
            )
            if media_id != pinned_mid:
                self.cycle_challenger(1)
            return
        slot_idx = self._active_ids.index(media_id)
        other_active = {mid for i, mid in enumerate(self._active_ids) if i != slot_idx}
        available = [mid for mid in self._candidate_ids if mid not in other_active]
        if not available:
            return
        cur_pos = available.index(media_id) if media_id in available else 0
        self._active_ids[slot_idx] = available[(cur_pos + 1) % len(available)]
        self._refresh_all_panes()

    def rate_focused_pane(self, rating: int) -> None:
        if 0 <= self._focused_slot < len(self._panes):
            p = self._panes[self._focused_slot]
            if p.media_id is not None:
                p.set_rating_ui(rating)
                self._on_pane_rating_changed(p.media_id, rating)

    def _on_pane_rating_changed(self, media_id: int, rating: int) -> None:
        if self._repo is not None:
            try:
                self._repo.set_rating([media_id], rating)
            except Exception:
                pass
        det = self._get_detail(media_id)
        det["rating"] = rating
        self.filmstrip_bar.update_media_detail(media_id, det)
        self.rating_changed.emit(media_id, rating)
        self._maybe_auto_advance_for_media(media_id)

    def _on_pane_flag_toggled(self, media_id: int, flag: int) -> None:
        if self._repo is not None:
            try:
                self._repo.set_flag([media_id], flag)
            except Exception:
                pass
        det = self._get_detail(media_id)
        det["flag"] = 1 if flag > 0 else 0
        det["is_rejected"] = 1 if flag < 0 else 0
        self.filmstrip_bar.update_media_detail(media_id, det)
        self.flag_toggled.emit(media_id, flag)
        self._maybe_auto_advance_for_media(media_id)

    def _on_pane_favourite_toggled(self, media_id: int, is_fav: bool) -> None:
        if self._repo is not None:
            try:
                self._repo.batch_update_favourite([media_id], bool(is_fav))
            except Exception:
                pass
        det = self._get_detail(media_id)
        det["is_favourite"] = 1 if is_fav else 0
        self.filmstrip_bar.update_media_detail(media_id, det)
        self.favourite_changed.emit(media_id, bool(is_fav))

    def _on_keep_winner_only(self, media_id: int) -> None:
        self._on_pane_flag_toggled(media_id, 1)
        self.keep_winner_requested.emit(media_id)
        self.close_compare(winner_override=media_id)

    def _on_filmstrip_clicked(self, media_id: int) -> None:
        if len(self._active_ids) < 1:
            return
        mid = int(media_id)
        if mid in self._active_ids:
            other_slot = self._active_ids.index(mid)
            foc = min(self._focused_slot, len(self._active_ids) - 1)
            if other_slot != foc:
                self._active_ids[other_slot], self._active_ids[foc] = self._active_ids[foc], self._active_ids[other_slot]
                self._refresh_all_panes()
            return
        foc = min(self._focused_slot, len(self._active_ids) - 1)
        if self._pinned_slot != foc:
            target_slot = foc
        else:
            target_slot = next((i for i in range(len(self._active_ids)) if i != self._pinned_slot), foc)
        self._active_ids[target_slot] = mid
        self._refresh_all_panes()

    def _on_pane_viewport_changed(self, source_slot: int, cx_norm: float, cy_norm: float, zoom_factor: float) -> None:
        if not self._lock_sync or self._sync_guard:
            return
        self._broadcast_viewport(source_slot, cx_norm, cy_norm, zoom_factor, fit_mode=False)

    def _broadcast_viewport(
        self, source_slot: int, cx_norm: float, cy_norm: float, zoom_factor: float, *, fit_mode: bool | None = None
    ) -> None:
        self._sync_guard = True
        try:
            for idx, pane in enumerate(self._panes):
                if idx != source_slot:
                    pane.canvas.set_normalized_viewport(cx_norm, cy_norm, zoom_factor, fit_mode=fit_mode)
        finally:
            self._sync_guard = False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Escape:
            if self._solo_mode:
                self.toggle_solo_mode()
            else:
                self.close_compare()
            event.accept()
            return
        if key == Qt.Key.Key_Space and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            self.toggle_solo_mode()
            event.accept()
            return
        if key == Qt.Key.Key_Right:
            self.cycle_challenger(+1)
            event.accept()
            return
        if key == Qt.Key.Key_Left:
            self.cycle_challenger(-1)
            event.accept()
            return
        if key == Qt.Key.Key_F and (mods & Qt.KeyboardModifier.ShiftModifier):
            self.zoom_to_faces()
            event.accept()
            return
        if key == Qt.Key.Key_F and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            if 0 <= self._focused_slot < len(self._panes):
                p = self._panes[self._focused_slot]
                if p.media_id is not None:
                    p._on_fav_clicked(not p._is_fav)
            event.accept()
            return
        if key == Qt.Key.Key_Backspace:
            self.dismiss_focused_pane()
            event.accept()
            return
        if key == Qt.Key.Key_Delete and 0 <= self._focused_slot < len(self._panes):
            self.delete_slot(self._focused_slot)
            event.accept()
            return
        if (
            key in (Qt.Key.Key_Z, Qt.Key.Key_Insert)
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            and 0 <= self._focused_slot < len(self._panes)
        ):
            p = self._panes[self._focused_slot]
            if p.media_id is not None:
                p._on_pick_clicked(p._flag != 1)
            event.accept()
            return
        if (
            key == Qt.Key.Key_X
            and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            and 0 <= self._focused_slot < len(self._panes)
        ):
            p = self._panes[self._focused_slot]
            if p.media_id is not None:
                p._on_reject_clicked(p._flag != -1)
            event.accept()
            return
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_5 and 0 <= self._focused_slot < len(self._panes):
            self.rate_focused_pane(key - Qt.Key.Key_0)
            event.accept()
            return
        super().keyPressEvent(event)
