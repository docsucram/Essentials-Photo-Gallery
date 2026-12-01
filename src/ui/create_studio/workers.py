"""
Shared background workers, canvas views, and layout helpers for the integrated
Create Studio workspaces (Panorama, Collage, Photo Fuse, Colour Pop, Cinematic Motion).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsView,
    QWidget,
)

from src.imaging.create_tools import (
    align_burst_frame,
    detect_faces_with_landmarks,
    stitch_panorama_raw,
)
from src.imaging.creative_effects import (
    compute_target_dimensions,
    load_bgr_exif_safe,
    render_3d_cinematic_motion_reel,
    render_3d_cinematic_motion_video,
)


def _cv2_to_qpixmap(img_bgr: np.ndarray) -> QPixmap:
    """Converts a BGR numpy array to QPixmap safely without dangling memory."""
    if img_bgr is None or img_bgr.size == 0:
        return QPixmap()
    if len(img_bgr.shape) == 2:
        img_bgr = cv2.cvtColor(img_bgr, cv2.COLOR_GRAY2BGR)
    elif img_bgr.shape[2] == 4:
        img_bgr = cv2.cvtColor(img_bgr, cv2.COLOR_BGRA2BGR)
    h, w = img_bgr.shape[:2]
    rgb = np.ascontiguousarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
    qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def _qcolor_to_bgr(color: QColor) -> tuple[int, int, int]:
    return color.blue(), color.green(), color.red()


class PanoramaWorker(QThread):
    """Background worker for multi-image loading & stitching."""
    progress_updated = Signal(str)
    raw_stitching_finished = Signal(bool, object, str)

    def __init__(
        self,
        images_bgr: list[np.ndarray] | None = None,
        projection_mode: str = "cylindrical",
        photo_paths: list[Path] | None = None,
    ) -> None:
        super().__init__()
        self.images_bgr = images_bgr
        self.photo_paths = photo_paths or []
        self.projection_mode = projection_mode

    def run(self) -> None:
        imgs = self.images_bgr
        if imgs is None:
            imgs = []
            for idx, p in enumerate(self.photo_paths, start=1):
                if self.isInterruptionRequested():
                    return
                self.progress_updated.emit(f"Loading photo {idx} of {len(self.photo_paths)}...")
                img = load_bgr_exif_safe(p)
                if img is not None:
                    imgs.append(img)
        if len(imgs) < 2:
            self.raw_stitching_finished.emit(False, np.empty((0, 0, 3), dtype=np.uint8), "Could not load 2+ valid images.")
            return
        if self.isInterruptionRequested():
            return
        self.progress_updated.emit("Analyzing feature keypoints & camera trajectories...")
        success, raw_bgr, msg = stitch_panorama_raw(
            imgs,
            projection_mode=self.projection_mode,
        )
        self.raw_stitching_finished.emit(success, raw_bgr, msg)


def recommended_grid_layouts(count: int) -> list[str]:
    """Returns sensible Grid / Masonry layout presets tailored to the selected photo count."""
    if count <= 1:
        return ["1x1", "Masonry"]
    if count == 2:
        return ["2x1", "1x2", "Masonry"]
    if count == 3:
        return ["3x1", "1x3", "Center Hero", "Masonry"]
    if count == 4:
        return ["2x2", "4x1", "1x4", "Center Hero", "Masonry"]
    if count in (5, 6):
        return ["3x2", "2x3", "Center Hero", "Masonry"]
    if count in (7, 8):
        return ["4x2", "2x4", "3x3", "Center Hero", "Masonry"]
    return ["3x3", "4x3", "3x4", "Center Hero", "Masonry"]


class _InteractiveFaceItem(QGraphicsRectItem):
    """Interactive face box with robust click handling, high-contrast cosmetic rendering, and hover feedback."""
    def __init__(
        self,
        rect: QRectF,
        index: int,
        on_clicked: Any,
        is_selected: bool = False,
        is_swapped: bool = False,
        on_dismiss: Any = None,
    ) -> None:
        super().__init__(rect)
        self.index = index
        self.on_clicked = on_clicked
        self.is_selected = is_selected
        self.is_swapped = is_swapped
        self.on_dismiss = on_dismiss
        self._is_hovered = False
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptHoverEvents(True)

    def hoverEnterEvent(self, event) -> None:
        self._is_hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self._is_hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.on_clicked(self.index)
            event.accept()
            return
        if event.button() == Qt.RightButton and self.on_dismiss is not None:
            self.on_dismiss(self.index)
            event.accept()
            return
        super().mousePressEvent(event)

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()

        if self.is_selected:
            fill_col = QColor(0, 120, 215, 55)
            border_col = QColor("#0078D7")
            pen_w = 2.8
        elif self.is_swapped:
            fill_col = QColor(16, 163, 74, 30)
            border_col = QColor("#16A34A")
            pen_w = 2.4
        elif self._is_hovered:
            fill_col = QColor(0, 162, 237, 45)
            border_col = QColor("#00A2ED")
            pen_w = 2.4
        else:
            fill_col = QColor(0, 120, 215, 20)
            border_col = QColor("#0086E6")
            pen_w = 2.2

        # 1. Subtle semi-transparent Aero blue fill
        painter.fillRect(r, fill_col)

        # 2. Outer high-contrast dark drop-shadow stroke (ensures visibility on white/bright backgrounds)
        outer_pen = QPen(QColor(0, 0, 0, 150), pen_w + 1.4)
        outer_pen.setCosmetic(True)
        painter.setPen(outer_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(r)

        # 3. Main vibrant frame
        main_pen = QPen(border_col, pen_w)
        main_pen.setCosmetic(True)
        painter.setPen(main_pen)
        painter.drawRect(r)

        # 4. Corner bracket accents for authentic face-detection framing
        accent_col = QColor("#FFFFFF") if self.is_selected else border_col
        accent_pen = QPen(accent_col, pen_w + 0.8)
        accent_pen.setCosmetic(True)
        painter.setPen(accent_pen)
        cw = min(r.width() * 0.2, 14.0)
        ch = min(r.height() * 0.2, 14.0)
        # Top-left corner
        painter.drawLine(QPointF(r.left(), r.top()), QPointF(r.left() + cw, r.top()))
        painter.drawLine(QPointF(r.left(), r.top()), QPointF(r.left(), r.top() + ch))
        # Top-right corner
        painter.drawLine(QPointF(r.right(), r.top()), QPointF(r.right() - cw, r.top()))
        painter.drawLine(QPointF(r.right(), r.top()), QPointF(r.right(), r.top() + ch))
        # Bottom-left corner
        painter.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.left() + cw, r.bottom()))
        painter.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.left(), r.bottom() - ch))
        # Bottom-right corner
        painter.drawLine(QPointF(r.right(), r.bottom()), QPointF(r.right() - cw, r.bottom()))
        painter.drawLine(QPointF(r.right(), r.bottom()), QPointF(r.right(), r.bottom() - ch))

        painter.restore()


class _PhotoFuseWorker(QThread):
    """Background worker for loading, aligning burst shots, and detecting faces."""
    progress_updated = Signal(str)
    finished_ok = Signal(int, object, object, object, object)  # base_idx, frames_bgr, aligned_frames_bgr, align_ok, detections
    finished_err = Signal(str)

    def __init__(
        self,
        photo_paths: list[Path],
        frames_bgr: list[np.ndarray],
        base_idx: int = 0,
    ) -> None:
        super().__init__()
        self.photo_paths = photo_paths
        self.frames_bgr = frames_bgr
        self.base_idx = base_idx

    def run(self) -> None:
        frames = list(self.frames_bgr)
        if not frames:
            for idx, p in enumerate(self.photo_paths, start=1):
                if self.isInterruptionRequested():
                    return
                self.progress_updated.emit(f"Loading photo {idx} of {len(self.photo_paths)}...")
                img = load_bgr_exif_safe(p)
                if img is not None:
                    frames.append(img)

        if len(frames) < 2:
            self.finished_err.emit("Need at least 2 valid photos to fuse.")
            return

        base_idx = max(0, min(self.base_idx, len(frames) - 1))
        base = frames[base_idx]
        aligned_frames: list[np.ndarray] = []
        align_ok: list[bool] = []

        for i, target in enumerate(frames):
            if self.isInterruptionRequested():
                return
            if i == base_idx:
                aligned_frames.append(base.copy())
                align_ok.append(True)
            else:
                self.progress_updated.emit(f"Aligning Shot {i + 1} to Base Shot {base_idx + 1}...")
                ok, aligned = align_burst_frame(base, target)
                aligned_frames.append(aligned)
                align_ok.append(bool(ok))

        if self.isInterruptionRequested():
            return
        self.progress_updated.emit("Detecting faces...")
        detections = detect_faces_with_landmarks(base)
        self.finished_ok.emit(base_idx, frames, aligned_frames, align_ok, detections)


class _BrushModeBadgeItem(QGraphicsItem):
    """Screen-space '+' / '-' badge attached beside the Colour Pop brush ring."""

    def __init__(self, parent: QGraphicsItem | None = None) -> None:
        super().__init__(parent)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setZValue(101)
        self._action: str = "add"

    def set_action(self, action: str) -> None:
        val = "remove" if action == "remove" else "add"
        if self._action != val:
            self._action = val
            self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-8.0, -8.0, 16.0, 16.0)

    def paint(self, painter: QPainter, _option: Any, _widget: Any = None) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        bg = QColor(0, 120, 215, 235) if self._action == "add" else QColor(216, 59, 1, 235)
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(QColor(255, 255, 255, 240), 1.4))
        painter.drawEllipse(QRectF(-7.0, -7.0, 14.0, 14.0))
        painter.setPen(QPen(QColor(255, 255, 255), 2.0, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(-3.2, 0.0), QPointF(3.2, 0.0))
        if self._action == "add":
            painter.drawLine(QPointF(0.0, -3.2), QPointF(0.0, 3.2))


class ColourPopCanvasView(QGraphicsView):
    """
    High-performance interactive canvas for Colour Pop brush editing:
    - Real-time circular brush cursor following the pointer with '+' / '-' badge.
    - Continuous stroke interpolation between mouse moves so fast drags do not leave gaps.
    - Eyedropper mode for clicking and sampling colours directly from the image.
    - Middle-click or Space+Drag for panning, mouse wheel for zoom, '[' / ']' for size, Alt to swap Add/Remove.
    """
    brush_applied = Signal(int, int)
    color_picked = Signal(int, int, str)
    stroke_started = Signal()
    stroke_finished = Signal()
    zoom_changed = Signal(float)
    brush_size_delta = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self.setMouseTracking(True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        self.brush_radius: int = 28
        self._brush_action: str = "add"
        self._is_painting: bool = False
        self._space_pressed: bool = False
        self.eyedropper_mode: bool = False
        self._last_pt: QPointF | None = None

        self._cursor_item = QGraphicsEllipseItem()
        self._cursor_item.setZValue(100)
        self._cursor_item.hide()
        self._cursor_badge = _BrushModeBadgeItem(self._cursor_item)
        self._sync_brush_cursor_style()

    def _get_eyedropper_cursor(self, mode: str = "normal") -> QCursor:
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)

        # Pipette nozzle path (tip at 4, 27)
        nozzle = QPolygonF([
            QPointF(4, 27),
            QPointF(7, 24),
            QPointF(9, 26),
        ])
        p.setBrush(QBrush(QColor(220, 220, 220)))
        p.setPen(QPen(QColor(20, 20, 20), 1.2))
        p.drawPolygon(nozzle)

        # Pipette glass tube
        tube = QPolygonF([
            QPointF(7, 24),
            QPointF(17, 14),
            QPointF(19, 16),
            QPointF(9, 26),
        ])
        p.setBrush(QBrush(QColor(245, 245, 250, 230)))
        p.drawPolygon(tube)

        # Rubber bulb
        bulb = QPolygonF([
            QPointF(16, 15),
            QPointF(22, 9),
            QPointF(27, 4),
            QPointF(29, 6),
            QPointF(24, 11),
            QPointF(18, 17),
        ])
        p.setBrush(QBrush(QColor(50, 50, 50)))
        p.drawPolygon(bulb)

        # Tip dot
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(0, 120, 215)))
        p.drawEllipse(QPointF(4.5, 26.5), 1.5, 1.5)

        # Mode badge
        if mode == "add":
            # Blue circle badge with white '+'
            p.setBrush(QBrush(QColor(0, 120, 215)))
            p.setPen(QPen(QColor(255, 255, 255), 1.2))
            p.drawEllipse(18, 18, 12, 12)
            # '+' symbol
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawLine(21, 24, 27, 24)
            p.drawLine(24, 21, 24, 27)
        elif mode == "remove":
            # Orange/Red circle badge with white '-'
            p.setBrush(QBrush(QColor(216, 59, 1)))
            p.setPen(QPen(QColor(255, 255, 255), 1.2))
            p.drawEllipse(18, 18, 12, 12)
            # '-' symbol
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawLine(21, 24, 27, 24)

        p.end()
        return QCursor(pm, 4, 27)

    def _update_eyedropper_cursor(self) -> None:
        if not self.eyedropper_mode:
            return
        mods = QApplication.keyboardModifiers()
        if bool(mods & (Qt.AltModifier | Qt.ControlModifier)):
            mode = "remove"
        elif bool(mods & Qt.ShiftModifier):
            mode = "add"
        else:
            mode = "normal"
        self.setCursor(self._get_eyedropper_cursor(mode))

    def effective_brush_action(self) -> str:
        """Return 'add' or 'remove', inverting temporarily while Alt is held."""
        alt_held = bool(QApplication.keyboardModifiers() & Qt.AltModifier)
        if alt_held:
            return "remove" if self._brush_action == "add" else "add"
        return self._brush_action

    def set_brush_action(self, action: str) -> None:
        self._brush_action = "remove" if action == "remove" else "add"
        self._sync_brush_cursor_style()

    def _sync_brush_cursor_style(self) -> None:
        eff = self.effective_brush_action()
        if eff == "add":
            self._cursor_item.setPen(QPen(QColor(0, 160, 255, 235), 1.5, Qt.DashLine))
            self._cursor_item.setBrush(QBrush(QColor(0, 160, 255, 32)))
        else:
            self._cursor_item.setPen(QPen(QColor(235, 80, 40, 235), 1.5, Qt.DashLine))
            self._cursor_item.setBrush(QBrush(QColor(235, 80, 40, 32)))
        if hasattr(self, "_cursor_badge"):
            self._cursor_badge.set_action(eff)
            r = self._cursor_item.rect()
            offset = self.brush_radius * 0.72
            self._cursor_badge.setPos(r.center().x() + offset, r.center().y() + offset)

    def set_brush_radius(self, r: int) -> None:
        self.brush_radius = max(4, r)
        center = self._cursor_item.rect().center()
        rad = self.brush_radius
        self._cursor_item.setRect(QRectF(center.x() - rad, center.y() - rad, 2 * rad, 2 * rad))
        self._sync_brush_cursor_style()

    def set_eyedropper_mode(self, enabled: bool) -> None:
        self.eyedropper_mode = bool(enabled)
        if self.eyedropper_mode:
            self._cursor_item.hide()
            self._update_eyedropper_cursor()
        else:
            self.setCursor(Qt.BlankCursor)
            self._sync_brush_cursor_style()
            self._cursor_item.show()

    def mousePressEvent(self, event) -> None:
        if self.eyedropper_mode and (event.button() == Qt.LeftButton or event.button() == Qt.RightButton):
            sp = self.mapToScene(event.pos())
            mods = event.modifiers()
            if event.button() == Qt.RightButton or bool(mods & (Qt.AltModifier | Qt.ControlModifier)):
                pick_mode = "remove"
            elif bool(mods & Qt.ShiftModifier):
                pick_mode = "add"
            else:
                pick_mode = "replace"
            self.color_picked.emit(int(round(sp.x())), int(round(sp.y())), pick_mode)
            self._update_eyedropper_cursor()
            event.accept()
            return

        if event.button() == Qt.LeftButton and not self._space_pressed:
            self._is_painting = True
            sp = self.mapToScene(event.pos())
            self._last_pt = sp
            self.stroke_started.emit()
            self.brush_applied.emit(int(sp.x()), int(sp.y()))
            event.accept()
            return
        elif event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._space_pressed):
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            super().mousePressEvent(event)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.eyedropper_mode:
            self._cursor_item.hide()
            self._update_eyedropper_cursor()
            super().mouseMoveEvent(event)
            return

        sp = self.mapToScene(event.pos())
        rad = self.brush_radius
        self._cursor_item.setRect(QRectF(sp.x() - rad, sp.y() - rad, 2 * rad, 2 * rad))
        self._sync_brush_cursor_style()

        if self.scene() and self._cursor_item.scene() != self.scene():
            self.scene().addItem(self._cursor_item)
        if not self._cursor_item.isVisible() and not self._space_pressed:
            self._cursor_item.show()

        if self._is_painting and (event.buttons() & Qt.LeftButton) and not self._space_pressed:
            if self._last_pt is not None:
                p1 = self._last_pt
                p2 = sp
                dx = p2.x() - p1.x()
                dy = p2.y() - p1.y()
                dist = math.hypot(dx, dy)
                step = max(3.0, self.brush_radius * 0.35)
                steps = max(1, int(dist / step))
                for i in range(1, steps + 1):
                    ix = p1.x() + (dx * i) / steps
                    iy = p1.y() + (dy * i) / steps
                    self.brush_applied.emit(int(ix), int(iy))
            else:
                self.brush_applied.emit(int(sp.x()), int(sp.y()))
            self._last_pt = sp
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._is_painting:
            self._is_painting = False
            self._last_pt = None
            self.stroke_finished.emit()
            event.accept()
            return
        elif event.button() in (Qt.MiddleButton, Qt.LeftButton):
            if not self._space_pressed:
                self.setDragMode(QGraphicsView.NoDrag)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.eyedropper_mode:
            self._update_eyedropper_cursor()
        else:
            if event.key() == Qt.Key_BracketLeft:
                self.brush_size_delta.emit(-6)
                event.accept()
                return
            if event.key() == Qt.Key_BracketRight:
                self.brush_size_delta.emit(6)
                event.accept()
                return
            if event.key() == Qt.Key_Alt:
                self._sync_brush_cursor_style()
        if event.key() == Qt.Key_Space and not self._space_pressed:
            self._space_pressed = True
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            self._cursor_item.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if self.eyedropper_mode:
            self._update_eyedropper_cursor()
        elif event.key() == Qt.Key_Alt:
            self._sync_brush_cursor_style()
        if event.key() == Qt.Key_Space:
            self._space_pressed = False
            self.setDragMode(QGraphicsView.NoDrag)
            if not self.eyedropper_mode:
                self._cursor_item.show()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        if self.eyedropper_mode:
            self._cursor_item.hide()
            self._update_eyedropper_cursor()
        else:
            self.setCursor(Qt.BlankCursor)
            if self.scene() and self._cursor_item.scene() != self.scene():
                self.scene().addItem(self._cursor_item)
            self._cursor_item.show()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.unsetCursor()
        self._cursor_item.hide()

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)
        self.zoom_changed.emit(self.transform().m11())
        event.accept()


class CinematicMotionWorker(QThread):
    progress = Signal(int)
    finished = Signal(bool, str)

    def __init__(
        self,
        image_bgr: np.ndarray | list[np.ndarray],
        out_path: Path,
        duration: float,
        motion_style: str = "orbital",
        intensity: float = 0.5,
        enable_bokeh: bool = True,
        is_reel: bool = False,
    ) -> None:
        super().__init__()
        self.image_bgr = image_bgr
        self.out_path = out_path
        self.duration = duration
        self.motion_style = motion_style
        self.intensity = intensity
        self.enable_bokeh = enable_bokeh
        self.is_reel = is_reel

    def run(self) -> None:
        try:
            if self.is_reel and isinstance(self.image_bgr, list):
                success = render_3d_cinematic_motion_reel(
                    images_bgr=self.image_bgr,
                    output_path=self.out_path,
                    duration_per_clip=self.duration,
                    transition_sec=0.8,
                    fps=30,
                    motion_style=self.motion_style,
                    intensity=self.intensity,
                    enable_bokeh=self.enable_bokeh,
                    progress_callback=self.progress.emit,
                )
            else:
                img = self.image_bgr[0] if isinstance(self.image_bgr, list) else self.image_bgr
                h, w = img.shape[:2]
                target_res = compute_target_dimensions(w, h, max_long_edge=1920)
                success = render_3d_cinematic_motion_video(
                    image_bgr=img,
                    output_path=self.out_path,
                    duration_sec=self.duration,
                    fps=30,
                    resolution=target_res,
                    motion_style=self.motion_style,
                    intensity=self.intensity,
                    enable_bokeh=self.enable_bokeh,
                    progress_callback=self.progress.emit,
                )
            self.finished.emit(success, "Video rendered successfully" if success else "Failed to open video encoder")
        except Exception as e:
            self.finished.emit(False, str(e))


__all__ = [
    "CinematicMotionWorker",
    "ColourPopCanvasView",
    "PanoramaWorker",
    "_BrushModeBadgeItem",
    "_InteractiveFaceItem",
    "_PhotoFuseWorker",
    "_cv2_to_qpixmap",
    "_qcolor_to_bgr",
    "recommended_grid_layouts",
]
