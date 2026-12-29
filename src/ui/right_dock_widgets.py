"""Standalone sub-widgets for the Right Tag & Caption / Fine-Tune Dock."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    import numpy as np

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, QStringListModel, QTimer, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.ui.icon_provider import make_person_avatar_pixmap, make_symbol_icon, make_wlpg_icon
from src.ui.people_autocomplete import RankedPeopleCompleter
from src.ui.theme_tokens import set_ui_role


class _AeroFineTuneSlider(QSlider):
    """High-fidelity Aero horizontal slider with double-click to reset."""

    def __init__(self, min_val: int, max_val: int, default_val: int, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Horizontal, parent)
        self.default_val = default_val
        self._header_widget: QWidget | None = None
        self.setRange(min_val, max_val)
        self.setValue(default_val)
        self.setFixedHeight(18)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.SizeHorCursor)
        self.set_track_gradient(None)

    def setEnabled(self, enabled: bool) -> None:
        super().setEnabled(bool(enabled))
        if self._header_widget is not None:
            self._header_widget.setEnabled(bool(enabled))

    def set_track_gradient(self, stops: list[tuple[float, str]] | None) -> None:
        """Apply a neutral or color-coded linear gradient groove to the slider."""
        if stops:
            stops_css = ", ".join(f"stop:{pos:.2f} {col}" for pos, col in stops)
            groove_bg = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, {stops_css})"
            groove_h = "5px"
        else:
            groove_bg = "#D8DFE6"
            groove_h = "4px"
        self.setStyleSheet(
            f"""
            QSlider::groove:horizontal {{
                height: {groove_h};
                background: {groove_bg};
                border-radius: 2px;
            }}
            QSlider::groove:horizontal:disabled {{
                background: rgba(148, 163, 184, 0.25);
            }}
            QSlider::handle:horizontal {{
                background: #0078D7;
                border: 1px solid #005A9E;
                width: 8px;
                margin: -6px 0;
                border-radius: 2px;
            }}
            QSlider::handle:horizontal:hover {{
                background: #2B88D8;
            }}
            QSlider::handle:horizontal:disabled {{
                background: #94A3B8;
                border: 1px solid #64748B;
            }}
            """
        )

    def mousePressEvent(self, event: Any) -> None:
        self.sliderPressed.emit()
        if event.button() == Qt.LeftButton:
            opt_min, opt_max = self.minimum(), self.maximum()
            if self.orientation() == Qt.Horizontal and self.width() > 0:
                pos = event.position().x() if hasattr(event, "position") else event.x()
                val = opt_min + (opt_max - opt_min) * (pos / float(self.width()))
                self.setValue(int(round(val)))
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        super().mouseReleaseEvent(event)

        self.sliderReleased.emit()

    def mouseDoubleClickEvent(self, event: Any) -> None:
        self.setValue(self.default_val)
        event.accept()

    def wheelEvent(self, event: Any) -> None:
        """Ignore wheel events when unfocused so sidebar scrolling never nudges sliders."""
        if not (self.hasFocus() or (event.modifiers() & Qt.AltModifier)):
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        step = 5 if (event.modifiers() & Qt.ShiftModifier) else 1
        self.setValue(self.value() + (step if delta > 0 else -step))
        event.accept()


class HistogramWidget(QWidget):
    """Renders the dark luminance histogram with interactive Black/White point markers."""

    points_changed = Signal(int, int)  # (black_point, white_point)
    slider_pressed = Signal()
    slider_released = Signal(str)
    histogram_updated = Signal(object, object, object, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(94)
        self._counts: list[int] = [0] * 256
        self._r_counts: list[int] = [0] * 256
        self._g_counts: list[int] = [0] * 256
        self._b_counts: list[int] = [0] * 256
        self._show_rgb_channels: bool = False
        self._handles_enabled: bool = True
        self._hist_mask: np.ndarray | None = None
        self._last_image_data: Any = None
        self.black_point: int = 0      # 0 .. 255
        self.white_point: int = 255    # 0 .. 255
        self._drag_handle: str | None = None
        self._hover_handle: str | None = None
        self.setMouseTracking(True)

    def set_handles_enabled(self, enabled: bool) -> None:
        self._handles_enabled = bool(enabled)
        if not self._handles_enabled:
            self._drag_handle = None
            self._hover_handle = None
            self.unsetCursor()
        self.update()

    def set_histogram_mask(self, mask: np.ndarray | None) -> None:
        self._hist_mask = mask
        if self._last_image_data is not None:
            self.set_histogram_data(self._last_image_data)

    def set_rgb_mode(self, enabled: bool) -> None:
        enabled_b = bool(enabled)
        target_h = 128 if enabled_b else 94
        if self.height() != target_h:
            self.setFixedHeight(target_h)
        if self._show_rgb_channels != enabled_b:
            self._show_rgb_channels = enabled_b
        self.update()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if getattr(self, "_histogram_pending", False):
            self._histogram_pending = False
            self.set_histogram_data(self._last_image_data)

    def set_histogram_data(self, image_data: Any) -> None:
        self._last_image_data = image_data
        if not self.isVisible():
            self._histogram_pending = True
            return
        self._histogram_pending = False
        empty = [0] * 256
        if image_data is None:
            self._counts = list(empty)
            self._r_counts = list(empty)
            self._g_counts = list(empty)
            self._b_counts = list(empty)
            self.update()
            return
        try:
            import cv2
            import numpy as np
            from PIL import Image

            if isinstance(image_data, np.ndarray):
                h_i, w_i = image_data.shape[:2]
                step = max(1, max(h_i, w_i) // 256)
                arr = image_data[::step, ::step] if step > 1 else image_data
                ah, aw = arr.shape[:2]
                cv_mask = None
                if self._hist_mask is not None and self._hist_mask.size > 0:
                    m_res = self._hist_mask
                    if m_res.shape[:2] != (ah, aw):
                        m_res = cv2.resize(m_res.astype(np.float32), (aw, ah), interpolation=cv2.INTER_LINEAR)
                    cand_m = (m_res > 0.25).astype(np.uint8) * 255
                    if np.any(cand_m > 0):
                        cv_mask = cand_m
                if arr.ndim == 3 and arr.shape[2] >= 3:
                    rgb = arr[:, :, :3]
                    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
                    r_h = cv2.calcHist([rgb], [0], cv_mask, [256], [0, 256]).flatten()
                    g_h = cv2.calcHist([rgb], [1], cv_mask, [256], [0, 256]).flatten()
                    b_h = cv2.calcHist([rgb], [2], cv_mask, [256], [0, 256]).flatten()
                    max_rgb = max(float(r_h.max()), float(g_h.max()), float(b_h.max()), 1.0)
                    self._r_counts = [int((val / max_rgb) * 1000) for val in r_h]
                    self._g_counts = [int((val / max_rgb) * 1000) for val in g_h]
                    self._b_counts = [int((val / max_rgb) * 1000) for val in b_h]
                else:
                    gray = arr if arr.ndim <= 2 else arr[:, :, 0]
                    self._r_counts = list(empty)
                    self._g_counts = list(empty)
                    self._b_counts = list(empty)
                hist = cv2.calcHist([gray], [0], cv_mask, [256], [0, 256]).flatten()
                max_val = float(hist.max()) if hist.max() > 0 else 1.0
                self._counts = [int((val / max_val) * 1000) for val in hist]
            elif isinstance(image_data, Image.Image):
                pil_rgb = image_data if image_data.mode == "RGB" else image_data.convert("RGB")
                full_arr = np.asarray(pil_rgb)
                h_i, w_i = full_arr.shape[:2]
                step = max(1, max(h_i, w_i) // 256)
                rgb_arr = full_arr[::step, ::step] if step > 1 else full_arr
                r_h = cv2.calcHist([rgb_arr], [0], None, [256], [0, 256]).flatten()
                g_h = cv2.calcHist([rgb_arr], [1], None, [256], [0, 256]).flatten()
                b_h = cv2.calcHist([rgb_arr], [2], None, [256], [0, 256]).flatten()
                max_rgb = max(float(r_h.max()), float(g_h.max()), float(b_h.max()), 1.0)
                self._r_counts = [int((val / max_rgb) * 1000) for val in r_h]
                self._g_counts = [int((val / max_rgb) * 1000) for val in g_h]
                self._b_counts = [int((val / max_rgb) * 1000) for val in b_h]
                gray = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2GRAY)
                hist = cv2.calcHist([gray], [0], None, [256], [0, 256]).flatten()
                max_val = float(hist.max()) if hist.max() > 0 else 1.0
                self._counts = [int((val / max_val) * 1000) for val in hist]
            else:
                self._counts = list(empty)
                self._r_counts = list(empty)
                self._g_counts = list(empty)
                self._b_counts = list(empty)
        except Exception:
            self._counts = list(empty)
            self._r_counts = list(empty)
            self._g_counts = list(empty)
            self._b_counts = list(empty)
        self.histogram_updated.emit(self._counts, self._r_counts, self._g_counts, self._b_counts)
        self.update()

    def reset_points(self) -> None:
        self.black_point = 0
        self.white_point = 255
        self.update()

    def _get_handle_x(self, val: int) -> float:
        x_min = 6.0
        x_max = max(7.0, float(self.width() - 6.0))
        return x_min + (val / 255.0) * (x_max - x_min)

    def _get_val_from_x(self, x: float) -> int:
        x_min = 6.0
        x_max = max(7.0, float(self.width() - 6.0))
        norm = (x - x_min) / max(1.0, x_max - x_min)
        return max(0, min(255, int(round(norm * 255.0))))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.width()
        h = self.height()
        graph_bottom = max(40.0, float(h) - 26.0)

        # Black background with subtle rounded border
        p.setPen(QPen(QColor("#7B8B9B"), 1))
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(QRectF(1, 1, w - 2, graph_bottom), 2, 2)

        # Subtle dark grey grid lines
        p.setPen(QPen(QColor("#2C2C2C"), 1))
        p.drawLine(QPointF(1, graph_bottom / 2.0), QPointF(w - 2, graph_bottom / 2.0))
        p.drawLine(QPointF(w * 0.33, 1), QPointF(w * 0.33, graph_bottom))
        p.drawLine(QPointF(w * 0.66, 1), QPointF(w * 0.66, graph_bottom))

        # Histogram curve polygons (RGB channels behind Luminance)
        usable_w = max(1.0, float(w - 12))
        usable_h = graph_bottom - 4
        step = usable_w / 255.0

        def _build_hist_path(counts: list[int]) -> QPainterPath:
            path = QPainterPath()
            path.moveTo(6, graph_bottom - 2)
            for i in range(256):
                x = 6 + i * step
                y = (graph_bottom - 2) - (counts[i] / 1000.0) * usable_h
                path.lineTo(x, y)
            path.lineTo(w - 6, graph_bottom - 2)
            path.closeSubpath()
            return path

        has_rgb = self._show_rgb_channels and (
            any(self._r_counts) or any(self._g_counts) or any(self._b_counts)
        )
        if has_rgb:
            for counts, fill_col, stroke_col in (
                (self._r_counts, QColor(235, 75, 75, 70), QColor(255, 95, 95, 165)),
                (self._g_counts, QColor(75, 210, 95, 70), QColor(95, 235, 115, 165)),
                (self._b_counts, QColor(75, 145, 255, 70), QColor(100, 170, 255, 165)),
            ):
                if any(counts):
                    p.setPen(QPen(stroke_col, 1))
                    p.setBrush(fill_col)
                    p.drawPath(_build_hist_path(counts))

        if any(self._counts):
            grad = QLinearGradient(0, 0, 0, graph_bottom)
            grad.setColorAt(0.0, QColor(220, 225, 230, 150 if has_rgb else 220))
            grad.setColorAt(1.0, QColor(140, 150, 160, 100 if has_rgb else 180))
            p.setPen(QPen(QColor("#D0D5DA"), 1))
            p.setBrush(grad)
            p.drawPath(_build_hist_path(self._counts))

        # Draw interactive upward-pointing arrow handles at black and white points
        bx = self._get_handle_x(self.black_point)
        wx = self._get_handle_x(self.white_point)

        def draw_marker(cx: float, is_active: bool, is_black: bool) -> None:
            # Upward arrow / pentagon shape pointing directly at the level axis
            poly = [
                QPointF(cx, graph_bottom + 1.0),
                QPointF(cx - 5.5, graph_bottom + 6.5),
                QPointF(cx - 5.5, graph_bottom + 17.5),
                QPointF(cx + 5.5, graph_bottom + 17.5),
                QPointF(cx + 5.5, graph_bottom + 6.5),
            ]
            if is_black:
                fill_col = QColor("#222222") if not is_active else QColor("#444444")
                border_col = QColor("#111111") if not is_active else QColor("#0078D7")
            else:
                fill_col = QColor("#E0E0E0") if not is_active else QColor("#FFFFFF")
                border_col = QColor("#888888") if not is_active else QColor("#0078D7")

            p.setPen(QPen(border_col, 1.2))
            p.setBrush(fill_col)
            p.drawPolygon(poly)

            # Center accent line
            accent_col = QColor(255, 255, 255, 180) if is_black else QColor(40, 40, 40, 180)
            p.setPen(QPen(accent_col, 1))
            p.drawLine(QPointF(cx, graph_bottom + 8.0), QPointF(cx, graph_bottom + 15.0))

        draw_marker(bx, self._drag_handle == "black" or self._hover_handle == "black", True)
        draw_marker(wx, self._drag_handle == "white" or self._hover_handle == "white", False)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._handles_enabled:
            bx = self._get_handle_x(self.black_point)
            wx = self._get_handle_x(self.white_point)
            pos_x = float(event.pos().x())
            pos_y = float(event.pos().y())

            dist_b = abs(pos_x - bx)
            dist_w = abs(pos_x - wx)

            if dist_b <= 14.0 and dist_b <= dist_w:
                self._drag_handle = "black"
                self.slider_pressed.emit()
                self.update()
                event.accept()
                return
            elif dist_w <= 14.0:
                self._drag_handle = "white"
                self.slider_pressed.emit()
                self.update()
                event.accept()
                return
            elif pos_y >= max(40.0, float(self.height()) - 26.0) - 8.0:
                if dist_b < dist_w:
                    self._drag_handle = "black"
                    val = self._get_val_from_x(pos_x)
                    self.black_point = max(0, min(val, self.white_point - 4))
                    self.points_changed.emit(self.black_point, self.white_point)
                else:
                    self._drag_handle = "white"
                    val = self._get_val_from_x(pos_x)
                    self.white_point = max(self.black_point + 4, min(val, 255))
                    self.points_changed.emit(self.black_point, self.white_point)
                self.slider_pressed.emit()
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self._handles_enabled:
            super().mouseMoveEvent(event)
            return
        pos_x = float(event.pos().x())
        pos_y = float(event.pos().y())

        if self._drag_handle == "black":
            val = self._get_val_from_x(pos_x)
            self.black_point = max(0, min(val, self.white_point - 4))
            self.points_changed.emit(self.black_point, self.white_point)
            self.update()
            event.accept()
            return
        elif self._drag_handle == "white":
            val = self._get_val_from_x(pos_x)
            self.white_point = max(self.black_point + 4, min(val, 255))
            self.points_changed.emit(self.black_point, self.white_point)
            self.update()
            event.accept()
            return

        bx = self._get_handle_x(self.black_point)
        wx = self._get_handle_x(self.white_point)
        dist_b = abs(pos_x - bx)
        dist_w = abs(pos_x - wx)
        prev_hover = self._hover_handle

        handle_y_thresh = max(40.0, float(self.height()) - 26.0) - 13.0
        if (pos_y >= handle_y_thresh and dist_b <= 14.0) or dist_b <= 10.0:
            self._hover_handle = "black"
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip(f"Black point (Shadows clip): {self.black_point}")
        elif (pos_y >= handle_y_thresh and dist_w <= 14.0) or dist_w <= 10.0:
            self._hover_handle = "white"
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip(f"White point (Highlights clip): {self.white_point}")
        else:
            self._hover_handle = None
            self.unsetCursor()
            self.setToolTip("")

        if self._hover_handle != prev_hover:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_handle is not None:
            self._drag_handle = None
            self.slider_released.emit("Histogram Levels")
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)


    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_points()
        self.points_changed.emit(0, 255)
        self.slider_released.emit("Reset Levels")
        event.accept()


class _ToneCurveCanvas(QWidget):
    """Interactive spline Tone Curve editor for RGB / Red / Green / Blue channels."""

    curve_changed = Signal()
    curve_pressed = Signal()
    curve_released = Signal()

    _CHANNEL_COLORS = {
        "rgb": "#E6ECF2",
        "r": "#F06464",
        "g": "#58C870",
        "b": "#5EA0F5",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(192)
        self.setMouseTracking(True)
        self._active_channel: str = "rgb"
        self._curves: dict[str, list[tuple[float, float]]] = {
            "rgb": [(0.0, 0.0), (1.0, 1.0)],
            "r": [(0.0, 0.0), (1.0, 1.0)],
            "g": [(0.0, 0.0), (1.0, 1.0)],
            "b": [(0.0, 0.0), (1.0, 1.0)],
        }
        self._hist_counts: dict[str, list[int]] = {
            "rgb": [],
            "r": [],
            "g": [],
            "b": [],
        }
        self._drag_idx: int | None = None
        self._hover_idx: int | None = None

    def set_histogram_counts(
        self,
        luma: list[int] | None,
        r: list[int] | None,
        g: list[int] | None,
        b: list[int] | None,
    ) -> None:
        self._hist_counts = {
            "rgb": list(luma or []),
            "r": list(r or []),
            "g": list(g or []),
            "b": list(b or []),
        }
        self.update()

    def set_active_channel(self, channel: str) -> None:
        if channel in self._curves and self._active_channel != channel:
            self._active_channel = channel
            self._drag_idx = None
            self._hover_idx = None
            self.update()

    def get_curves(self) -> dict[str, list[tuple[float, float]]]:
        return {k: [tuple(p) for p in v] for k, v in self._curves.items()}

    def set_curves(self, curves: dict[str, list[tuple[float, float]]]) -> None:
        for ch in ("rgb", "r", "g", "b"):
            pts = curves.get(ch)
            if pts and len(pts) >= 2:
                self._curves[ch] = sorted((float(x), float(y)) for x, y in pts)
            else:
                self._curves[ch] = [(0.0, 0.0), (1.0, 1.0)]
        self.update()

    def apply_s_curve_preset(self) -> None:
        self._curves[self._active_channel] = [
            (0.0, 0.0),
            (0.25, 0.20),
            (0.50, 0.50),
            (0.75, 0.80),
            (1.0, 1.0),
        ]
        self.update()
        self.curve_changed.emit()
        self.curve_released.emit()

    def reset_active_channel(self) -> None:
        self._curves[self._active_channel] = [(0.0, 0.0), (1.0, 1.0)]
        self.update()
        self.curve_changed.emit()
        self.curve_released.emit()

    def _plot_rect(self) -> QRectF:
        return QRectF(8.0, 8.0, max(20.0, float(self.width() - 16)), max(20.0, float(self.height() - 16)))

    def _pt_to_px(self, pt: tuple[float, float]) -> QPointF:
        r = self._plot_rect()
        return QPointF(r.left() + pt[0] * r.width(), r.bottom() - pt[1] * r.height())

    def _px_to_pt(self, pos: QPointF) -> tuple[float, float]:
        r = self._plot_rect()
        nx = max(0.0, min(1.0, (pos.x() - r.left()) / max(1.0, r.width())))
        ny = max(0.0, min(1.0, (r.bottom() - pos.y()) / max(1.0, r.height())))
        return (round(nx, 4), round(ny, 4))

    def paintEvent(self, _event) -> None:
        from src.imaging.opencv_engine import _build_curve_lut

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self._plot_rect()

        # Clean dark studio background + color-dependent histogram + 4x4 grid
        p.setPen(QPen(QColor("#363D49"), 1))
        p.setBrush(QColor("#1A1D22"))
        p.drawRoundedRect(r, 3, 3)

        hist = self._hist_counts.get(self._active_channel, [])
        if hist and any(hist):
            h_col = QColor(self._CHANNEL_COLORS[self._active_channel])
            h_col.setAlpha(68 if self._active_channel == "rgb" else 88)
            h_stroke = QColor(self._CHANNEL_COLORS[self._active_channel])
            h_stroke.setAlpha(115)
            h_path = QPainterPath()
            h_path.moveTo(r.left() + 1, r.bottom() - 1)
            step_x = (r.width() - 2) / max(1, len(hist) - 1)
            for idx_h, val_h in enumerate(hist):
                hx = r.left() + 1 + idx_h * step_x
                hy = (r.bottom() - 1) - (val_h / 1000.0) * (r.height() - 4)
                h_path.lineTo(hx, hy)
            h_path.lineTo(r.right() - 1, r.bottom() - 1)
            h_path.closeSubpath()
            p.setPen(QPen(h_stroke, 0.9))
            p.setBrush(h_col)
            p.drawPath(h_path)

        p.setPen(QPen(QColor("#282E38"), 1))
        for frac in (0.25, 0.5, 0.75):
            gx = r.left() + frac * r.width()
            gy = r.top() + frac * r.height()
            p.drawLine(QPointF(gx, r.top() + 1), QPointF(gx, r.bottom() - 1))
            p.drawLine(QPointF(r.left() + 1, gy), QPointF(r.right() - 1, gy))

        # Identity diagonal
        p.setPen(QPen(QColor("#38424D"), 1, Qt.DashLine))
        p.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.right(), r.top()))

        # Inactive modified channel curves subtly underneath
        for ch, pts in self._curves.items():
            if ch == self._active_channel:
                continue
            if len(pts) == 2 and pts[0] == (0.0, 0.0) and pts[1] == (1.0, 1.0):
                continue
            lut = _build_curve_lut(pts)
            col = QColor(self._CHANNEL_COLORS[ch])
            col.setAlpha(105)
            p.setPen(QPen(col, 1.3))
            path = QPainterPath()
            for i in range(0, 256, 3):
                px = r.left() + (i / 255.0) * r.width()
                py = r.bottom() - (float(lut[i]) / 255.0) * r.height()
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            px_end = r.right()
            py_end = r.bottom() - (float(lut[255]) / 255.0) * r.height()
            path.lineTo(px_end, py_end)
            p.drawPath(path)

        # Active channel curve
        active_pts = self._curves[self._active_channel]
        lut = _build_curve_lut(active_pts)
        active_col = QColor(self._CHANNEL_COLORS[self._active_channel])
        p.setPen(QPen(active_col, 2.0))
        path = QPainterPath()
        for i in range(256):
            px = r.left() + (i / 255.0) * r.width()
            py = r.bottom() - (float(lut[i]) / 255.0) * r.height()
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        p.drawPath(path)

        # Control point handles
        for idx, pt in enumerate(active_pts):
            c = self._pt_to_px(pt)
            is_hi = idx == self._drag_idx or idx == self._hover_idx
            rad = 5.0 if is_hi else 4.0
            p.setPen(QPen(QColor("#0F1419"), 1.5))
            p.setBrush(QColor("#38BDF8") if is_hi else active_col)
            p.drawEllipse(c, rad, rad)
        p.end()

    def _hit_test(self, pos: QPointF) -> int | None:
        pts = self._curves[self._active_channel]
        best_idx = None
        best_d = 10.0
        for idx, pt in enumerate(pts):
            c = self._pt_to_px(pt)
            d = ((c.x() - pos.x()) ** 2 + (c.y() - pos.y()) ** 2) ** 0.5
            if d <= best_d:
                best_d = d
                best_idx = idx
        return best_idx

    def mousePressEvent(self, event) -> None:
        pos = QPointF(event.pos())
        pts = self._curves[self._active_channel]
        hit = self._hit_test(pos)
        if event.button() == Qt.RightButton:
            if hit is not None and 0 < hit < len(pts) - 1:
                pts.pop(hit)
                self._hover_idx = None
                self.update()
                self.curve_changed.emit()
                self.curve_released.emit()
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self.curve_pressed.emit()
            if hit is not None:
                self._drag_idx = hit
            else:
                nx, ny = self._px_to_pt(pos)
                nx = max(0.02, min(0.98, nx))
                pts.append((nx, ny))
                pts.sort(key=lambda item: item[0])
                self._drag_idx = pts.index((nx, ny))
                self.curve_changed.emit()
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = QPointF(event.pos())
        pts = self._curves[self._active_channel]
        if self._drag_idx is not None:
            nx, ny = self._px_to_pt(pos)
            idx = self._drag_idx
            if idx == 0:
                nx = 0.0
            elif idx == len(pts) - 1:
                nx = 1.0
            else:
                min_x = pts[idx - 1][0] + 0.02
                max_x = pts[idx + 1][0] - 0.02
                nx = max(min_x, min(max_x, nx))
            pts[idx] = (nx, ny)
            self.update()
            self.curve_changed.emit()
            event.accept()
            return
        prev_h = self._hover_idx
        self._hover_idx = self._hit_test(pos)
        self.setCursor(Qt.PointingHandCursor if self._hover_idx is not None else Qt.CrossCursor)
        if prev_h != self._hover_idx:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_idx is not None:
            self._drag_idx = None
            self.curve_released.emit()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)


    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            hit = self._hit_test(QPointF(event.pos()))
            pts = self._curves[self._active_channel]
            if hit is not None and 0 < hit < len(pts) - 1:
                pts.pop(hit)
                self._drag_idx = None
                self._hover_idx = None
                self.update()
                self.curve_changed.emit()
                self.curve_released.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)


class _CollapsibleDrawer(QWidget):
    """Compact Lightroom-style collapsible drawer for Advanced Fine Tune controls."""

    def __init__(self, title: str, parent: QWidget | None = None, expanded: bool = False) -> None:
        super().__init__(parent)
        self._title = title
        self._expanded = bool(expanded)
        self._has_active = False
        self._chevron_color = "#64748B"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 2)
        outer.setSpacing(4)

        self.btn_toggle = QPushButton(self)
        self.btn_toggle.setObjectName("FineTuneDrawerBtn")
        self.btn_toggle.setCheckable(True)
        self.btn_toggle.setChecked(self._expanded)
        self.btn_toggle.setIconSize(QSize(12, 12))
        self.btn_toggle.setFixedHeight(24)
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setStyleSheet(
            """
            QPushButton#FineTuneDrawerBtn {
                text-align: left;
                padding: 6px 2px;
                background: transparent;
                border: none;
                border-top: 1px solid rgba(128, 145, 165, 0.25);
                border-radius: 0px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 600;
            }
            QPushButton#FineTuneDrawerBtn:hover {
                background: rgba(56, 152, 236, 0.10);
            }
            """
        )
        self.btn_toggle.clicked.connect(self._on_toggled)
        outer.addWidget(self.btn_toggle)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(4, 2, 2, 4)
        self.body_layout.setSpacing(5)
        self.body.setVisible(self._expanded)
        outer.addWidget(self.body)
        self._refresh_label()

    def _refresh_label(self) -> None:
        from src.ui.theme_tokens import make_chevron_icon

        dot = " ●" if self._has_active else ""
        safe_title = self._title.replace("&&", "&").replace("&", "&&")
        self.btn_toggle.setIcon(
            make_chevron_icon(expanded=self._expanded, color=self._chevron_color, size=12)
        )
        self.btn_toggle.setText(f"{safe_title}{dot}")

    def set_chevron_color(self, color: str) -> None:
        self._chevron_color = str(color)
        self._refresh_label()

    def _on_toggled(self, checked: bool) -> None:
        self._expanded = bool(checked)
        self.body.setVisible(self._expanded)
        self.body.updateGeometry()
        self.updateGeometry()
        if self.parentWidget() is not None:
            self.parentWidget().updateGeometry()
        self._refresh_label()

    def set_active_indicator(self, active: bool) -> None:
        active_b = bool(active)
        if self._has_active != active_b:
            self._has_active = active_b
            self._refresh_label()


class _RemovableChipWidget(QFrame):
    """Compact WLPG blue pill chip with label, optional avatar icon, and '✕' remove button."""

    remove_clicked = Signal(int)

    def __init__(
        self,
        item_id: int,
        label_text: str,
        tooltip: str = "",
        icon_pixmap: QPixmap | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item_id = item_id
        self.setStyleSheet(
            """
            QFrame {
                background-color: #EBF3FB;
                border: 1px solid #B5D2ED;
                border-radius: 3px;
            }
            QLabel {
                border: none;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                padding-left: 2px;
            }
            QPushButton {
                border: none;
                background: transparent;
                color: #5A7A9E;
                font-weight: bold;
                font-size: 9pt;
                padding: 0px 4px;
            }
            QPushButton:hover {
                color: #C50F1F;
            }
            """
        )
        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(3, 1, 3, 1)
        hbox.setSpacing(3)

        if icon_pixmap is not None and not icon_pixmap.isNull():
            icon_lbl = QLabel(self)
            icon_lbl.setPixmap(icon_pixmap)
            icon_lbl.setFixedSize(18, 18)
            hbox.addWidget(icon_lbl)

        lbl = QLabel(label_text, self)
        if tooltip:
            lbl.setToolTip(tooltip)
        hbox.addWidget(lbl, 1)

        btn_del = QPushButton("✕", self)
        btn_del.setFixedWidth(16)
        btn_del.setToolTip(f"Remove '{label_text}'")
        btn_del.clicked.connect(lambda: self.remove_clicked.emit(self.item_id))
        hbox.addWidget(btn_del)


class _AddPersonLineEdit(QLineEdit):
    """LineEdit for 'Add people tags' that emits `clicked` when clicked so SingleMediaViewer can start face tagging mode."""

    clicked = Signal()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self.clicked.emit()


class _UnknownFaceCardWidget(QFrame):
    """
    Card for an unassigned detected face (state = 0, person_id IS NULL) in RightTagDock.
    - 30x30 square face avatar thumbnail on the left
    - Clickable 'Who is this?' line edit with QCompleter of known people
    - '✕' button to dismiss false-positive box (state = -1)
    """

    assign_requested = Signal(int, str)       # (face_id, name)
    dismiss_requested = Signal(int)          # (face_id)
    hovered_changed = Signal(int, bool)       # (face_id, is_hovered)

    def __init__(
        self,
        face_id: int,
        icon_pixmap: QPixmap | None = None,
        completer: QCompleter | None = None,
        unlinked_candidates: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.face_id = int(face_id)
        self.setObjectName("UnknownFaceCard")
        self.setMouseTracking(True)
        self.setFixedHeight(40)
        self.setProperty("hovered", "false")
        self.setStyleSheet(
            """
            QFrame#UnknownFaceCard {
                background: transparent;
                border: 1px dashed #A4C2E8;
                border-radius: 3px;
            }
            QFrame#UnknownFaceCard[hovered="true"] {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F6FAFE, stop:1 #E5F1FB);
                border: 1px solid #2979CC;
            }
            """
        )
        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(3, 2, 2, 2)
        hbox.setSpacing(4)

        self.icon_lbl = QLabel(self)
        self.icon_lbl.setFixedSize(34, 34)
        self.icon_lbl.setStyleSheet("border: none; background: transparent; border-radius: 2px;")
        if icon_pixmap is not None and not icon_pixmap.isNull():
            self.icon_lbl.setPixmap(
                icon_pixmap.scaled(34, 34, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            )
        hbox.addWidget(self.icon_lbl)

        self.txt_who = QLineEdit(self)
        self.txt_who.setPlaceholderText("Who is this?")
        cands = [c.strip() for c in (unlinked_candidates or []) if c and c.strip()]
        if completer is not None and hasattr(completer, "model") and completer.model() is not None:
            existing_names: list[str] = []
            m = completer.model()
            if hasattr(m, "stringList"):
                existing_names = list(m.stringList())
            elif hasattr(m, "rowCount"):
                existing_names = [m.data(m.index(i, 0)) for i in range(m.rowCount())]
            merged_names = list(cands) + [n for n in existing_names if n not in cands]
            card_model = QStringListModel(merged_names, self.txt_who)
            card_comp = QCompleter(card_model, self.txt_who)
            card_comp.setCaseSensitivity(Qt.CaseInsensitive)
            card_comp.setFilterMode(Qt.MatchContains)
            card_comp.activated[str].connect(self._on_completer_activated)
            self.txt_who.setCompleter(card_comp)
        self.txt_who.setStyleSheet(
            """
            QLineEdit {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 2px;
                padding: 1px 4px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            QLineEdit:hover, QLineEdit:focus {
                border-color: #2979CC;
            }
            """
        )
        self.txt_who.returnPressed.connect(self._on_return)
        self.txt_who.setContextMenuPolicy(Qt.CustomContextMenu)
        self.txt_who.customContextMenuRequested.connect(self._show_txt_context_menu)
        hbox.addWidget(self.txt_who, 1)

        # Quick-link buttons for boxless person tags on this photo
        self._link_buttons: list[QPushButton] = []
        if cands:
            for cand in cands[:2]:
                btn_link = QPushButton(f"Link {cand}", self)
                btn_link.setFixedHeight(22)
                btn_link.setCursor(Qt.PointingHandCursor)
                btn_link.setToolTip(f"Link detected face to tagged person '{cand}'")
                btn_link.clicked.connect(lambda _, c=cand: self.assign_requested.emit(self.face_id, c))
                hbox.addWidget(btn_link)
                self._link_buttons.append(btn_link)
        self._apply_link_buttons_style(False)

        self.btn_del = QPushButton(self)
        self.btn_del.setIcon(make_symbol_icon("cross", 14))
        self.btn_del.setFixedSize(18, 18)
        self.btn_del.setCursor(Qt.PointingHandCursor)
        self.btn_del.setToolTip("Dismiss face")
        self.btn_del.setStyleSheet(
            """
            QPushButton {
                border: none;
                background: transparent;
                border-radius: 2px;
            }
            QPushButton:hover {
                background: #F8D7DA;
            }
            """
        )
        self.btn_del.clicked.connect(lambda: self.dismiss_requested.emit(self.face_id))
        hbox.addWidget(self.btn_del)

    def contextMenuEvent(self, event: Any) -> None:
        self._show_context_menu(event.globalPos())
        event.accept()

    def _show_txt_context_menu(self, pos: QPoint) -> None:
        self._show_context_menu(self.txt_who.mapToGlobal(pos))

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        act_tag = menu.addAction("Tag person...")
        act_tag.triggered.connect(self._focus_name_input)

        menu.addSeparator()

        act_ignore = menu.addAction("Ignore face")
        act_ignore.triggered.connect(lambda: self.dismiss_requested.emit(self.face_id))

        act_not_face = menu.addAction("Not a face")
        act_not_face.triggered.connect(lambda: self.dismiss_requested.emit(self.face_id))

        menu.exec(global_pos)

    def _focus_name_input(self) -> None:
        self.txt_who.setFocus()
        self.txt_who.selectAll()

    def _on_completer_activated(self, text: str) -> None:
        name = text.strip()
        if name:
            self.txt_who.setText(name)
            self.assign_requested.emit(self.face_id, name)

    def _on_return(self) -> None:
        text = self.txt_who.text().strip()
        if text:
            self.assign_requested.emit(self.face_id, text)

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self.setProperty("hovered", "true")
        self.style().unpolish(self)
        self.style().polish(self)
        self.hovered_changed.emit(self.face_id, True)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.setProperty("hovered", "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.hovered_changed.emit(self.face_id, False)

    def _apply_link_buttons_style(self, is_dark: bool, theme_mode: str | None = None) -> None:
        if not getattr(self, "_link_buttons", None):
            return
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_mode or ("dark" if is_dark else "wlpg_aero"))
        if tok.is_dark:
            qss = (
                f"QPushButton {{ background: {tok.selection_bg}; border: 1px solid {tok.accent}; "
                f"border-radius: 3px; color: {tok.text_primary}; font-family: 'Segoe UI'; "
                f"font-size: 8pt; font-weight: 600; padding: 0 5px; }}"
                f"QPushButton:hover {{ background: {tok.bg_hover}; border-color: {tok.accent_hover}; }}"
                f"QPushButton:pressed {{ background: {tok.bg_surface}; }}"
            )
        else:
            qss = (
                "QPushButton { background: #E8F4FD; border: 1px solid #70A6E8; border-radius: 3px; "
                "color: #104C8A; font-family: 'Segoe UI'; font-size: 8pt; font-weight: 600; padding: 0 5px; }"
                "QPushButton:hover { background: #D0E8FC; border-color: #2979CC; }"
                "QPushButton:pressed { background: #B9DCFB; }"
            )
        for btn in self._link_buttons:
            btn.setStyleSheet(qss)

    def set_dark_mode(self, is_dark: bool, theme_mode: str | None = None) -> None:
        self._apply_link_buttons_style(is_dark, theme_mode)
        if is_dark:
            self.setStyleSheet(
                """
                QFrame#UnknownFaceCard {
                    background: transparent;
                    border: 1px dashed #3E4756;
                    border-radius: 3px;
                }
                QFrame#UnknownFaceCard[hovered="true"] {
                    background: #242A36;
                    border: 1px solid #3B82F6;
                }
                """
            )
            self.txt_who.setStyleSheet(
                """
                QLineEdit {
                    background: #14171B;
                    border: 1px solid #333A45;
                    border-radius: 2px;
                    padding: 1px 4px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    color: #E2E8F0;
                }
                QLineEdit:hover, QLineEdit:focus {
                    border-color: #3B82F6;
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QFrame#UnknownFaceCard {
                    background: transparent;
                    border: 1px dashed #A4C2E8;
                    border-radius: 3px;
                }
                QFrame#UnknownFaceCard[hovered="true"] {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F6FAFE, stop:1 #E5F1FB);
                    border: 1px solid #2979CC;
                }
                """
            )
            self.txt_who.setStyleSheet(
                """
                QLineEdit {
                    background: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    border-radius: 2px;
                    padding: 1px 4px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    color: #1E395B;
                }
                QLineEdit:hover, QLineEdit:focus {
                    border-color: #2979CC;
                }
                """
            )


class _PersonTagCardWidget(QFrame):
    """
    Person tag split-button card in the right pane:
    - 30x30 square face avatar thumbnail on the left
    - Person name label in the middle (clicking searches for photos of this person)
    - If unconfirmed suggestion: inline [✓] Confirm and [✗] Reject buttons
    - If confirmed: [✕] Delete button
    - Split dropdown arrow '▾' on the right opening the WLPG context menu:
      * Search for photos of this person
      * View all suggestions
      * ---
      * Tag as someone else...
      * Remove tag
      * Set as display picture
      * ---
      * Merge...
      * Rename contact...
    """

    remove_clicked = Signal(int)
    search_clicked = Signal(int, str)
    view_suggestions_clicked = Signal(int)
    tag_as_other_clicked = Signal(int)
    set_display_pic_clicked = Signal(int)
    confirm_clicked = Signal(int, int)  # (person_id, face_id)
    reject_suggestion_clicked = Signal(int, int)  # (person_id, face_id)
    merge_clicked = Signal(int, str)
    rename_clicked = Signal(int, str)
    hovered_changed = Signal(int, bool)
    locate_face_clicked = Signal(int, str)  # (person_id, person_name)
    link_face_clicked = Signal(int, int)  # (person_id, face_id)

    def __init__(
        self,
        person_id: int,
        person_name: str,
        icon_pixmap: QPixmap | None = None,
        is_unconfirmed: bool = False,
        face_id: int | None = None,
        is_boxless: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item_id = int(person_id)
        self.person_id = int(person_id)
        self.person_name = str(person_name)
        self.is_unconfirmed = bool(is_unconfirmed)
        self.face_id = face_id
        self.is_boxless = bool(is_boxless)
        self.setObjectName("PersonTagCard")
        self.setMouseTracking(True)
        self.setFixedHeight(40)
        self.setProperty("hovered", "false")

        self.setStyleSheet(
            """
            QFrame#PersonTagCard {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
            }
            QFrame#PersonTagCard[hovered="true"] {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #F6FAFE, stop:1 #E5F1FB);
                border: 1px solid #84ACDD;
            }
            QLabel#PersonNameLabel {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9pt;
                background: transparent;
                border: none;
                padding-left: 4px;
            }
            QToolButton#PersonMenuBtn {
                border: none;
                border-left: 1px solid transparent;
                background: transparent;
                color: #1E395B;
                font-size: 8pt;
                padding: 0px 4px;
            }
            QFrame#PersonTagCard[hovered="true"] QToolButton#PersonMenuBtn {
                border-left: 1px solid #A4C2E8;
            }
            QToolButton#PersonMenuBtn:hover {
                background: rgba(132, 172, 221, 55);
            }
            """
        )

        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(3, 2, 2, 2)
        hbox.setSpacing(4)

        self.icon_lbl = QLabel(self)
        self.icon_lbl.setFixedSize(34, 34)
        self.icon_lbl.setStyleSheet("border: none; background: transparent; border-radius: 2px;")
        if icon_pixmap is not None and not icon_pixmap.isNull():
            self.icon_lbl.setPixmap(
                icon_pixmap.scaled(34, 34, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            )
        hbox.addWidget(self.icon_lbl)

        display_text = f"{self.person_name}?" if self.is_unconfirmed else self.person_name
        self.lbl_name = QLabel(display_text, self)
        self.lbl_name.setObjectName("PersonNameLabel")
        self.lbl_name.setCursor(Qt.PointingHandCursor)
        self.lbl_name.setToolTip(f"Search for photos of {self.person_name}")
        hbox.addWidget(self.lbl_name, 1)

        if self.is_boxless:
            self.btn_locate_box = QPushButton("(no box - add)", self)
            self.btn_locate_box.setObjectName("LocateBoxBtn")
            self.btn_locate_box.setCursor(Qt.PointingHandCursor)
            self.btn_locate_box.setToolTip(f"Click to place or link a face box for {self.person_name} on this photo")
            self.btn_locate_box.setStyleSheet(
                """
                QPushButton#LocateBoxBtn {
                    color: #0066CC;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    font-style: italic;
                    background: transparent;
                    border: 1px dashed #A4C2E8;
                    border-radius: 2px;
                    padding: 1px 4px;
                }
                QPushButton#LocateBoxBtn:hover {
                    color: #003366;
                    background: #EBF3FB;
                    border: 1px solid #0066CC;
                }
                """
            )
            self.btn_locate_box.clicked.connect(lambda: self.locate_face_clicked.emit(self.person_id, self.person_name))
            hbox.addWidget(self.btn_locate_box)

        if self.is_unconfirmed:
            self.btn_confirm = QPushButton(self)
            self.btn_confirm.setIcon(make_symbol_icon("check", 14))
            self.btn_confirm.setFixedSize(18, 18)
            self.btn_confirm.setCursor(Qt.PointingHandCursor)
            self.btn_confirm.setToolTip("Confirm this suggestion")
            self.btn_confirm.setStyleSheet(
                "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
                "QPushButton:hover { background: #E8F5E9; border: 1px solid #A5D6A7; }"
                "QPushButton:pressed { background: #C8E6C9; }"
            )
            self.btn_confirm.clicked.connect(lambda: self.confirm_clicked.emit(self.person_id, self.face_id or 0))
            hbox.addWidget(self.btn_confirm)

            self.btn_reject = QPushButton(self)
            self.btn_reject.setIcon(make_symbol_icon("cross", 14))
            self.btn_reject.setFixedSize(18, 18)
            self.btn_reject.setCursor(Qt.PointingHandCursor)
            self.btn_reject.setToolTip("Not this person")
            self.btn_reject.setStyleSheet(
                "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 2px; }"
                "QPushButton:hover { background: #FFEBEE; border: 1px solid #FFCDD2; }"
                "QPushButton:pressed { background: #FFCDD2; }"
            )
            self.btn_reject.clicked.connect(lambda: self.reject_suggestion_clicked.emit(self.person_id, self.face_id or 0))
            hbox.addWidget(self.btn_reject)

        self.btn_menu = QToolButton(self)
        self.btn_menu.setObjectName("PersonMenuBtn")
        self.btn_menu.setText("▾")
        self.btn_menu.setFixedSize(16, 26)
        self.btn_menu.setCursor(Qt.PointingHandCursor)
        self.btn_menu.setToolTip("Options")
        self.btn_menu.clicked.connect(self._show_dropdown_menu)
        hbox.addWidget(self.btn_menu)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.search_clicked.emit(self.person_id, self.person_name)
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        self._exec_menu(event.globalPos())
        event.accept()

    def _show_dropdown_menu(self) -> None:
        pos = self.btn_menu.mapToGlobal(QPoint(0, self.btn_menu.height()))
        self._exec_menu(pos)

    def _exec_menu(self, global_pos: QPoint) -> QMenu:
        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        if self.is_boxless:
            act_locate = menu.addAction(f"Locate {self.person_name} on photo...")
            act_locate.setIcon(make_symbol_icon("crosshair", 14) if callable(globals().get("make_symbol_icon")) else QIcon())
            act_locate.triggered.connect(lambda: self.locate_face_clicked.emit(self.person_id, self.person_name))

            detected_faces = getattr(self, "detected_unassigned_faces", [])
            if len(detected_faces) == 1:
                df = detected_faces[0]
                df_id = int(df.get("face_id") or df.get("id") or 0)
                act_link = menu.addAction("Link to detected face box")
                act_link.triggered.connect(lambda checked=False, f_id=df_id: self.link_face_clicked.emit(self.person_id, f_id))
            elif len(detected_faces) > 1:
                link_menu = menu.addMenu("Link to detected face box")
                for idx, df in enumerate(detected_faces):
                    df_id = int(df.get("face_id") or df.get("id") or 0)
                    blob = df.get("thumbnail_blob")
                    pix = make_person_avatar_pixmap(f"Face {idx + 1}", blob, size=20, circular=False) if blob else None
                    act_df = link_menu.addAction(f"Detected Face #{idx + 1}")
                    if pix and not pix.isNull():
                        act_df.setIcon(QIcon(pix))
                    act_df.triggered.connect(lambda checked=False, f_id=df_id: self.link_face_clicked.emit(self.person_id, f_id))

            menu.addSeparator()
        elif not self.is_unconfirmed:
            act_adjust = menu.addAction("Adjust face box on photo...")
            act_adjust.triggered.connect(lambda: self.locate_face_clicked.emit(self.person_id, self.person_name))
            menu.addSeparator()

        if self.is_unconfirmed:
            act_confirm = menu.addAction("Confirm")
            act_confirm.triggered.connect(
                lambda: self.confirm_clicked.emit(self.person_id, self.face_id or 0)
            )

            act_tag_other = menu.addAction("Tag as someone else...")
            act_tag_other.triggered.connect(lambda: self.tag_as_other_clicked.emit(self.person_id))

            act_display_pic = menu.addAction("Set as display picture")
            act_display_pic.triggered.connect(lambda: self.set_display_pic_clicked.emit(self.person_id))

            menu.addSeparator()

            act_search = menu.addAction("Search for photos of this person")
            act_search.triggered.connect(lambda: self.search_clicked.emit(self.person_id, self.person_name))

            act_suggest = menu.addAction("View all suggestions")
            act_suggest.triggered.connect(lambda: self.view_suggestions_clicked.emit(self.person_id))

            menu.addSeparator()

            act_reject = menu.addAction("Don't show suggestion")
            act_reject.triggered.connect(
                lambda: self.reject_suggestion_clicked.emit(self.person_id, self.face_id or 0)
            )
        else:
            act_search = menu.addAction("Search for photos of this person")
            act_search.triggered.connect(lambda: self.search_clicked.emit(self.person_id, self.person_name))

            act_suggest = menu.addAction("View all suggestions")
            act_suggest.triggered.connect(lambda: self.view_suggestions_clicked.emit(self.person_id))

            menu.addSeparator()

            act_tag_other = menu.addAction("Tag as someone else...")
            act_tag_other.triggered.connect(lambda: self.tag_as_other_clicked.emit(self.person_id))

            act_remove = menu.addAction("Remove tag")
            act_remove.triggered.connect(lambda: self.remove_clicked.emit(self.person_id))

            act_display_pic = menu.addAction("Set as display picture")
            act_display_pic.triggered.connect(lambda: self.set_display_pic_clicked.emit(self.person_id))

            menu.addSeparator()

            act_merge = menu.addAction("Merge...")
            act_merge.triggered.connect(lambda: self.merge_clicked.emit(self.person_id, self.person_name))

            act_rename = menu.addAction("Rename contact...")
            act_rename.triggered.connect(lambda: self.rename_clicked.emit(self.person_id, self.person_name))

        if not getattr(self, "_suppress_menu_exec", False):
            menu.exec(global_pos)
        return menu

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self.setProperty("hovered", "true")
        self.style().unpolish(self)
        self.style().polish(self)
        self.hovered_changed.emit(self.person_id, True)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.setProperty("hovered", "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.hovered_changed.emit(self.person_id, False)

    def set_dark_mode(self, is_dark: bool) -> None:
        if is_dark:
            self.setStyleSheet(
                """
                QFrame#PersonTagCard {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 3px;
                }
                QFrame#PersonTagCard[hovered="true"] {
                    background: #242A36;
                    border: 1px solid #3B82F6;
                }
                QLabel#PersonNameLabel {
                    color: #E2E8F0;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    background: transparent;
                    border: none;
                    padding-left: 4px;
                }
                QToolButton#PersonMenuBtn {
                    border: none;
                    border-left: 1px solid transparent;
                    background: transparent;
                    color: #94A3B8;
                    font-size: 8pt;
                    padding: 0px 4px;
                }
                QFrame#PersonTagCard[hovered="true"] QToolButton#PersonMenuBtn {
                    border-left: 1px solid #3E4756;
                }
                QToolButton#PersonMenuBtn:hover {
                    background: rgba(59, 130, 246, 55);
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QFrame#PersonTagCard {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 3px;
                }
                QFrame#PersonTagCard[hovered="true"] {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #F6FAFE, stop:1 #E5F1FB);
                    border: 1px solid #84ACDD;
                }
                QLabel#PersonNameLabel {
                    color: #1E395B;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    background: transparent;
                    border: none;
                    padding-left: 4px;
                }
                QToolButton#PersonMenuBtn {
                    border: none;
                    border-left: 1px solid transparent;
                    background: transparent;
                    color: #1E395B;
                    font-size: 8pt;
                    padding: 0px 4px;
                }
                QFrame#PersonTagCard[hovered="true"] QToolButton#PersonMenuBtn {
                    border-left: 1px solid #A4C2E8;
                }
                QToolButton#PersonMenuBtn:hover {
                    background: rgba(132, 172, 221, 55);
                }
                """
            )


class _DescriptiveTagRowWidget(QFrame):
    """
    Hoverable descriptive tag row:
    - Default state: clean hyperlink blue text, no border, no cross button.
    - Hover state: subtle light-blue border box and cross (✕) button appears.
    - Hovering specifically over the text underlines it.
    - If multiple items selected: shows tag count in parentheses, e.g. "Tag (23)".
    - Clicking the text emits tag_clicked(tag_id, tag_name).
    - Clicking the cross emits remove_clicked(tag_id).
    - Right-click opens context menu: "Remove tag" and "Assign to all".
    """

    remove_clicked = Signal(int)
    tag_clicked = Signal(int, str)
    assign_to_all_clicked = Signal(int)
    manage_tags_clicked = Signal()

    def __init__(
        self,
        item_id: int,
        label_text: str,
        tag_count: int = 1,
        total_selection_count: int = 1,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item_id = item_id
        self.label_text = label_text
        self.full_path = (tooltip or label_text or "").strip()
        self.tag_count = tag_count
        self.total_selection_count = total_selection_count
        self.setObjectName("DescriptiveTagRow")
        self.setMouseTracking(True)

        self.setStyleSheet(
            """
            QFrame#DescriptiveTagRow {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
            }
            QFrame#DescriptiveTagRow[hovered="true"] {
                background: #F0F6FC;
                border: 1px solid #7DA2CE;
            }
            QLabel#TagLabel {
                color: #0066CC;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                padding-left: 2px;
                background: transparent;
                border: none;
            }
            QLabel#TagLabel:hover {
                text-decoration: underline;
                color: #004499;
            }
            QLabel#TagCountLabel {
                color: #555555;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                background: transparent;
                border: none;
            }
            QToolButton#DeleteBtn {
                border: none;
                background: transparent;
                color: #4C4C4C;
                font-family: 'Segoe UI';
                font-size: 8pt;
                padding: 0px 2px;
            }
            QToolButton#DeleteBtn:hover {
                color: #C50F1F;
                background: rgba(0, 0, 0, 15);
                border-radius: 2px;
            }
            """
        )

        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(3, 1, 3, 1)
        hbox.setSpacing(3)

        self.lbl = QLabel(label_text, self)
        self.lbl.setObjectName("TagLabel")
        self.lbl.setCursor(Qt.PointingHandCursor)
        if tooltip:
            self.lbl.setToolTip(str(tooltip))
        self.lbl.mousePressEvent = self._on_label_mouse_press
        hbox.addWidget(self.lbl)

        if total_selection_count > 1:
            cnt_text = "(All)" if tag_count >= total_selection_count else f"({tag_count})"
            self.lbl_count = QLabel(cnt_text, self)
            self.lbl_count.setObjectName("TagCountLabel")
            hbox.addWidget(self.lbl_count)

        hbox.addStretch(1)

        self.btn_del = QToolButton(self)
        self.btn_del.setObjectName("DeleteBtn")
        self.btn_del.setText("✕")
        self.btn_del.setFixedSize(16, 16)
        self.btn_del.setCursor(Qt.PointingHandCursor)
        self.btn_del.setToolTip(f"Remove '{label_text}'")
        self.btn_del.clicked.connect(lambda: self.remove_clicked.emit(self.item_id))
        self.btn_del.hide()
        hbox.addWidget(self.btn_del)

    def _on_label_mouse_press(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.tag_clicked.emit(self.item_id, self.label_text)
            event.accept()
            return
        elif event.button() == Qt.RightButton:
            event.ignore()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        from src.ui.shortcuts_dialog import populate_quick_tag_shortcut_submenu

        menu = QMenu(self)
        act_remove = menu.addAction("Remove tag")
        act_remove.triggered.connect(lambda: self.remove_clicked.emit(self.item_id))
        if self.total_selection_count > 1:
            act_assign = menu.addAction("Assign to all")
            if self.tag_count >= self.total_selection_count:
                act_assign.setEnabled(False)
            else:
                act_assign.triggered.connect(lambda: self.assign_to_all_clicked.emit(self.item_id))
        menu.addSeparator()
        populate_quick_tag_shortcut_submenu(menu, self.full_path or self.label_text)
        act_manage = menu.addAction("Manage Tags...")
        act_manage.triggered.connect(self.manage_tags_clicked.emit)
        menu.exec(event.globalPos())
        event.accept()

    def enterEvent(self, event: Any) -> None:
        try:
            super().enterEvent(event)
        except TypeError:
            pass
        self.setProperty("hovered", "true")
        self.style().unpolish(self)
        self.style().polish(self)
        self.btn_del.show()

    def leaveEvent(self, event: Any) -> None:
        try:
            super().leaveEvent(event)
        except TypeError:
            pass
        self.setProperty("hovered", "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.btn_del.hide()

    def set_dark_mode(self, is_dark: bool) -> None:
        if is_dark:
            self.setStyleSheet(
                """
                QFrame#DescriptiveTagRow {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 2px;
                }
                QFrame#DescriptiveTagRow[hovered="true"] {
                    background: #242A36;
                    border: 1px solid #3B82F6;
                }
                QLabel#TagLabel {
                    color: #60A5FA;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    padding-left: 2px;
                    background: transparent;
                    border: none;
                }
                QLabel#TagLabel:hover {
                    text-decoration: underline;
                    color: #93C5FD;
                }
                QLabel#TagCountLabel {
                    color: #94A3B8;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    background: transparent;
                    border: none;
                }
                QToolButton#DeleteBtn {
                    border: none;
                    background: transparent;
                    color: #94A3B8;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    padding: 0px 2px;
                }
                QToolButton#DeleteBtn:hover {
                    color: #EF4444;
                    background: rgba(255, 255, 255, 20);
                    border-radius: 2px;
                }
                """
            )
        else:
            self.setStyleSheet(
                """
                QFrame#DescriptiveTagRow {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 2px;
                }
                QFrame#DescriptiveTagRow[hovered="true"] {
                    background: #F0F6FC;
                    border: 1px solid #7DA2CE;
                }
                QLabel#TagLabel {
                    color: #0066CC;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    padding-left: 2px;
                    background: transparent;
                    border: none;
                }
                QLabel#TagLabel:hover {
                    text-decoration: underline;
                    color: #004499;
                }
                QLabel#TagCountLabel {
                    color: #555555;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    background: transparent;
                    border: none;
                }
                QToolButton#DeleteBtn {
                    border: none;
                    background: transparent;
                    color: #4C4C4C;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    padding: 0px 2px;
                }
                QToolButton#DeleteBtn:hover {
                    color: #C50F1F;
                    background: rgba(0, 0, 0, 15);
                    border-radius: 2px;
                }
                """
            )


class _ClickToEditLabel(QLabel):
    """Clean plain text label that emits clicked when pressed."""

    clicked = Signal()

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setWordWrap(True)
        self.setMargin(0)
        self.setIndent(0)
        self.setStyleSheet(
            """
            QLabel {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9pt;
                border: none;
                margin: 0px;
                padding: 0px;
            }
            QLabel:hover {
                background: #F4F8FC;
                text-decoration: underline;
            }
            """
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class _ClickToEditWidget(QStackedWidget):
    """
    Displays a clean plain text label (no edit borders, spin buttons, or arrows)
    until clicked on, seamlessly switching to the editor widget, and returning
    to the plain text label when editing completes or focus is lost.
    """

    def __init__(
        self,
        editor_widget: QWidget,
        parent: QWidget | None = None,
        editable: bool = True,
        empty_placeholder: str = "-",
    ) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setLineWidth(0)
        self.setContentsMargins(0, 0, 0, 0)
        self.editor_widget = editor_widget
        self.empty_placeholder = empty_placeholder
        self._editable = editable
        self._on_click_override: Callable[[], None] | None = None

        self.view_label = _ClickToEditLabel(empty_placeholder, self)
        self.view_label.clicked.connect(self.start_edit)

        self.addWidget(self.view_label)     # index 0
        self.addWidget(self.editor_widget)  # index 1
        self.setCurrentIndex(0)

        # Monitor focus lost across the editor widget and all its children
        self._install_focus_filter(self.editor_widget)

    def _install_focus_filter(self, w: QWidget) -> None:
        w.installEventFilter(self)
        for child in w.findChildren(QWidget):
            child.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self.currentIndex() == 1 and event.type() == QEvent.FocusOut:
            QTimer.singleShot(120, self._check_focus_loss)
        return super().eventFilter(watched, event)

    def _check_focus_loss(self) -> None:
        if self.currentIndex() == 1:
            fw = QApplication.focusWidget()
            if fw is not None and (fw == self.editor_widget or self.editor_widget.isAncestorOf(fw)):
                return
            self.finish_edit()

    def set_editable(self, editable: bool) -> None:
        self._editable = editable
        is_dark = getattr(self, "_is_dark", False)
        if not editable:
            self.view_label.setCursor(Qt.ArrowCursor)
            self.view_label.setStyleSheet(
                f"""
                QLabel {{
                    color: {'#94A3B8' if is_dark else '#55687C'};
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    border: none;
                    margin: 0px;
                    padding: 0px;
                }}
                """
            )
        else:
            self.view_label.setCursor(Qt.PointingHandCursor)
            self.view_label.setStyleSheet(
                f"""
                QLabel {{
                    color: {'#E2E8F0' if is_dark else '#1E395B'};
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    border: none;
                    margin: 0px;
                    padding: 0px;
                }}
                QLabel:hover {{
                    background: {'#242A36' if is_dark else '#F4F8FC'};
                    text-decoration: underline;
                }}
                """
            )

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        self.set_editable(self._editable)

    def set_display_text(self, text: str) -> None:
        val = text.strip() if text else ""
        if not val:
            self.view_label.setText(self.empty_placeholder)
        else:
            self.view_label.setText(val)

    def start_edit(self) -> None:
        if not self._editable:
            return
        if self._on_click_override is not None:
            self._on_click_override()
            return
        self.setCurrentIndex(1)
        self.editor_widget.setFocus()
        if isinstance(self.editor_widget, QLineEdit):
            self.editor_widget.selectAll()

    def finish_edit(self, updated_text: str | None = None) -> None:
        if updated_text is not None:
            self.set_display_text(updated_text)
        self.setCurrentIndex(0)


class _StarButton(QPushButton):
    """Interactive star button with hover tracking and WLPG gold / blue outline."""

    def __init__(self, star_index: int, parent: _StarRatingHoverWidget) -> None:
        super().__init__(parent)
        self.star_index = star_index
        self._rating_widget = parent
        self.setFixedSize(18, 18)
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)
        self.setToolTip("Click a star to assign a rating. (0 - 5)")
        self.clicked.connect(lambda: self._rating_widget.on_star_clicked(self.star_index))

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self._rating_widget.set_hover_star(self.star_index)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self._rating_widget.set_hover_star(0)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        outer_r = 7.5
        inner_r = 3.2

        poly = QPolygonF([
            QPointF(
                cx + (outer_r if i % 2 == 0 else inner_r) * math.cos(math.radians(-90.0 + i * 36.0)),
                cy + (outer_r if i % 2 == 0 else inner_r) * math.sin(math.radians(-90.0 + i * 36.0)),
            )
            for i in range(10)
        ])

        hover_star = self._rating_widget.hover_star
        curr_rating = self._rating_widget.rating

        if hover_star > 0:
            if self.star_index <= hover_star and self.star_index <= curr_rating:
                # Stays active rating: solid gold
                p.setPen(QPen(QColor("#D69E00"), 1.0))
                p.setBrush(QBrush(QColor("#F5B800")))
            elif hover_star < self.star_index <= curr_rating:
                # Would be removed: faded translucent yellow to indicate removal
                p.setPen(QPen(QColor(214, 158, 0, 110), 1.0))
                p.setBrush(QBrush(QColor(245, 184, 0, 65)))
            elif curr_rating < self.star_index <= hover_star:
                # Would be added: crisp golden hover outline
                p.setPen(QPen(QColor("#E5A800"), 1.4))
                p.setBrush(Qt.NoBrush)
            else:
                # Inactive rating
                p.setPen(QPen(QColor("#D0DCE8"), 1.0))
                p.setBrush(Qt.NoBrush)
        else:
            if self.star_index <= curr_rating:
                # Active rating: solid golden fill
                p.setPen(QPen(QColor("#D69E00"), 1.0))
                p.setBrush(QBrush(QColor("#F5B800")))
            else:
                # Inactive rating: hollow slate outline
                p.setPen(QPen(QColor("#B2C7DE"), 1.0))
                p.setBrush(Qt.NoBrush)

        p.drawPolygon(poly)
        p.end()


class _StarRatingHoverWidget(QWidget):
    """5-star interactive rating widget with hover outline preview and tooltip."""

    rating_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rating = 0
        self.hover_star = 0
        self.setToolTip("Click a star to assign a rating. (0 - 5)")

        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(1)

        self.buttons: list[_StarButton] = []
        for i in range(1, 6):
            btn = _StarButton(i, self)
            hbox.addWidget(btn)
            self.buttons.append(btn)
        hbox.addStretch(1)

    def set_hover_star(self, star_idx: int) -> None:
        if self.hover_star != star_idx:
            self.hover_star = star_idx
            for btn in self.buttons:
                btn.update()

    def set_rating(self, rating: int) -> None:
        self.rating = max(0, min(5, int(rating)))
        for btn in self.buttons:
            btn.update()

    def on_star_clicked(self, star_idx: int) -> None:
        new_rating = 0 if self.rating == star_idx else star_idx
        self.set_rating(new_rating)
        self.rating_changed.emit(new_rating)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.set_hover_star(0)


class _DescriptiveTagInput(QLineEdit):
    """
    Descriptive tag line edit that lets the user type immediately while showing
    most recently used tags on click/Ctrl+T, and filtering all tags as they type.
    """

    tag_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._recent_tags: list[str] = []
        self._all_tags: list[str] = []
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchContains)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self.setCompleter(self._completer)
        self.textEdited.connect(self._on_text_edited)

    def set_tag_lists(
        self, all_tags: Sequence[str], recent_tags: Sequence[str] | None = None
    ) -> None:
        self._all_tags = list(dict.fromkeys(str(t) for t in all_tags if str(t).strip()))
        if recent_tags is not None:
            self._recent_tags = list(
                dict.fromkeys(str(t) for t in recent_tags if str(t).strip())
            )[:12]
        elif not self._recent_tags and self._all_tags:
            self._recent_tags = list(self._all_tags[:10])
        self._sync_model_for_text(self.text())

    def set_recent_tags(self, tags: Sequence[str]) -> None:
        self._recent_tags = list(
            dict.fromkeys(str(t) for t in tags if str(t).strip())
        )[:12]
        self._sync_model_for_text(self.text())

    def record_used_tag(self, tag: str) -> None:
        clean = str(tag).strip()
        if not clean:
            return
        self._recent_tags = [clean] + [
            t for t in self._recent_tags if t.lower() != clean.lower()
        ]
        self._recent_tags = self._recent_tags[:12]
        if all(t.lower() != clean.lower() for t in self._all_tags):
            self._all_tags.insert(0, clean)

    def _sync_model_for_text(self, text: str) -> None:
        val = text.strip()
        if not val:
            items = self._recent_tags if self._recent_tags else self._all_tags[:10]
            self._model.setStringList(items)
            self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
            self._completer.setCompletionPrefix("")
        else:
            # Ordered filtered list: leaf-prefix matches first, then path-prefix, then substring matches (each alphabetical)
            q = val.lower()
            all_unique = list(
                dict.fromkeys(
                    list(self._all_tags)
                    + [t for t in self._recent_tags if t.lower() not in {a.lower() for a in self._all_tags}]
                )
            )
            matched = [t for t in all_unique if q in t.lower()]

            def _sort_key(tag_str: str) -> tuple[int, str, str]:
                low = tag_str.lower()
                leaf = low.rsplit("/", 1)[-1]
                if leaf.startswith(q):
                    rank = 0
                elif low.startswith(q):
                    rank = 1
                else:
                    rank = 2
                return (rank, leaf, low)

            matched.sort(key=_sort_key)
            self._model.setStringList(matched)
            self._completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
            self._completer.setCompletionPrefix("")

    def _on_text_edited(self, text: str) -> None:
        self._sync_model_for_text(text)
        if self._model.rowCount() > 0:
            self._completer.complete()
        elif self._completer.popup() is not None:
            self._completer.popup().hide()

    def clear_draft(self) -> None:
        """Discards uncommitted draft text and dismisses the completer popup without emitting any tag."""
        popup = self._completer.popup()
        if popup is not None and popup.isVisible():
            popup.hide()
        if self.text():
            self.clear()
        self._sync_model_for_text("")

    def show_suggestions_popup(self) -> None:
        self._sync_model_for_text(self.text())
        if self._model.rowCount() > 0:
            self._completer.complete()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            QTimer.singleShot(0, self.show_suggestions_popup)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key_Down:
            popup = self._completer.popup()
            if popup is None or not popup.isVisible():
                self.show_suggestions_popup()
                return
        super().keyPressEvent(event)


# _make_cross_icon, _make_pin_icon, and _GeotagInput extracted to src/ui/geotag_input.py (v0.27.0)


class _FineTuneGroup(QFrame):
    """Rounded card group box for Fine-Tune controls with optional collapsible header."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FineTuneGroup")
        self._title = title
        self._collapsible = False
        self._expanded = True
        self._has_active = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 8)
        outer.setSpacing(4)

        self._chevron_color = "#64748B"
        self.btn_header = QPushButton(title, self)
        self.btn_header.setObjectName("FineTuneGroupTitle")
        self.btn_header.setFlat(True)
        self.btn_header.setIconSize(QSize(12, 12))
        self.btn_header.setStyleSheet(
            """
            QPushButton#FineTuneGroupTitle {
                text-align: left;
                border: none;
                background: transparent;
                padding: 0;
            }
            """
        )
        self.btn_header.clicked.connect(self._on_header_clicked)
        outer.addWidget(self.btn_header)

        self.body = QWidget(self)
        self.body.setObjectName("FineTuneGroupBody")
        self.body.setStyleSheet("QWidget#FineTuneGroupBody { background: transparent; border: none; }")
        self.vbox = QVBoxLayout(self.body)
        self.vbox.setContentsMargins(0, 0, 0, 0)
        self.vbox.setSpacing(4)
        outer.addWidget(self.body)
        self._refresh_header()

    def _refresh_header(self) -> None:
        from src.ui.theme_tokens import make_chevron_icon

        dot = " ●" if self._has_active else ""
        safe_title = self._title.replace("&&", "&").replace("&", "&&")
        if self._collapsible:
            self.btn_header.setIcon(
                make_chevron_icon(expanded=self._expanded, color=self._chevron_color, size=12)
            )
            self.btn_header.setText(f"{safe_title}{dot}")
            self.btn_header.setCursor(Qt.PointingHandCursor)
        else:
            self.btn_header.setIcon(QIcon())
            self.btn_header.setText(f"{safe_title}{dot}")
            self.btn_header.setCursor(Qt.ArrowCursor)

    def set_chevron_color(self, color: str) -> None:
        self._chevron_color = str(color)
        self._refresh_header()

    def _on_header_clicked(self) -> None:
        if self._collapsible:
            self.set_expanded(not self._expanded)

    def set_title(self, title: str) -> None:
        self._title = title
        self._refresh_header()

    def set_collapsible(self, collapsible: bool) -> None:
        self._collapsible = bool(collapsible)
        if not self._collapsible:
            self.set_expanded(True)
        self._refresh_header()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.body.setVisible(self._expanded)
        self._refresh_header()

    def set_active_indicator(self, active: bool) -> None:
        active_b = bool(active)
        if self._has_active != active_b:
            self._has_active = active_b
            self._refresh_header()


class _NoHorizontalScrollArea(QScrollArea):
    """QScrollArea that strictly suppresses horizontal scrolling and horizontal arrow key events."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.horizontalScrollBar().setEnabled(False)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        # Strictly suppress horizontal scrolling
        super().scrollContentsBy(0, dy)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            event.ignore()
            return
        super().keyPressEvent(event)


class WLPGSplitterHandle(QSplitterHandle):
    """
    Splitter handle styled like Windows Live Photo Gallery:
    - Subtle horizontal gradient line
    - Centered collapse/expand glyph (▽ / △)
    - Clicking the glyph or double-clicking toggles collapse of the bottom Information pane
    """

    def __init__(self, orientation: Qt.Orientation, parent: QSplitter) -> None:
        super().__init__(orientation, parent)
        self.setFixedHeight(12)
        self.setCursor(Qt.SplitVCursor)
        self._collapsed = False
        self._last_bottom_size = 220
        self._is_dark = False

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        mid_y = h / 2.0

        is_dark = getattr(self, "_is_dark", False)
        # Background matches pane
        p.fillRect(0, 0, int(w), int(h), QColor("#1B1E24" if is_dark else "#FFFFFF"))

        # Gradient separator line across width
        grad = QLinearGradient(0, mid_y, w, mid_y)
        if is_dark:
            grad.setColorAt(0.0, QColor("#1B1E24"))
            grad.setColorAt(0.2, QColor("#2D3542"))
            grad.setColorAt(0.5, QColor("#475569"))
            grad.setColorAt(0.8, QColor("#2D3542"))
            grad.setColorAt(1.0, QColor("#1B1E24"))
        else:
            grad.setColorAt(0.0, QColor("#E2ECF7"))
            grad.setColorAt(0.2, QColor("#B7D1EE"))
            grad.setColorAt(0.5, QColor("#7CAEDB"))
            grad.setColorAt(0.8, QColor("#B7D1EE"))
            grad.setColorAt(1.0, QColor("#E2ECF7"))
        p.setPen(QPen(grad, 1))
        p.drawLine(QPointF(4, mid_y), QPointF(w - 4, mid_y))

        # Center collapse glyph button background (small oval/pill)
        center_x = w / 2.0
        p.setPen(QPen(QColor("#3E4756" if is_dark else "#B7D1EE"), 1))
        p.setBrush(QColor("#22262E" if is_dark else "#FFFFFF"))
        p.drawRoundedRect(QRectF(center_x - 12, mid_y - 5, 24, 10), 5, 5)

        # Center triangle arrow: ▽ when expanded, △ when collapsed
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#94A3B8" if is_dark else "#4E759B"))
        if not self._collapsed:
            poly = QPolygonF([
                QPointF(center_x - 4, mid_y - 2),
                QPointF(center_x + 4, mid_y - 2),
                QPointF(center_x, mid_y + 3),
            ])
        else:
            poly = QPolygonF([
                QPointF(center_x - 4, mid_y + 2),
                QPointF(center_x + 4, mid_y + 2),
                QPointF(center_x, mid_y - 3),
            ])
        p.drawPolygon(poly)

    def mouseDoubleClickEvent(self, event: Any) -> None:
        self.toggle_collapse()

    def mousePressEvent(self, event: Any) -> None:
        if abs(event.position().x() - self.width() / 2.0) <= 16:
            self.toggle_collapse()
        else:
            super().mousePressEvent(event)

    def _on_splitter_moved(self) -> None:
        splitter = self.splitter()
        if splitter:
            sizes = splitter.sizes()
            if len(sizes) == 2:
                self._collapsed = (sizes[1] <= 35)
                self.update()

    def toggle_collapse(self) -> None:
        splitter = self.splitter()
        if splitter:
            sizes = splitter.sizes()
            if len(sizes) == 2:
                if sizes[1] > 35:
                    self._last_bottom_size = sizes[1]
                    splitter.setSizes([sizes[0] + sizes[1] - 28, 28])
                    self._collapsed = True
                else:
                    restored = max(140, self._last_bottom_size)
                    splitter.setSizes([max(100, sizes[0] + sizes[1] - restored), restored])
                    self._collapsed = False
                self.update()


class WLPGSplitter(QSplitter):
    """Vertical QSplitter handle with gradient line and collapse glyph."""

    def createHandle(self) -> QSplitterHandle:
        handle = WLPGSplitterHandle(self.orientation(), self)
        self.splitterMoved.connect(lambda pos, index: handle._on_splitter_moved())
        return handle


class _RelightSphereButton(QToolButton):
    """1-click '3D Relight' look preset button with custom-shaded 3D sphere preview."""

    def __init__(self, preset: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preset = preset
        c1, c2 = preset.get("preview_colors", ("#ffe8d5", "#23252a"))
        style = str(preset.get("preview_style", preset.get("id", "")))
        self._pix = self._render_sphere_pixmap(style, c1, c2)
        self.setIcon(QIcon(self._pix))
        self.setIconSize(QSize(32, 32))
        self.setText(str(preset.get("name", "Look")))
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(62)
        set_ui_role(self, "card")
        self.setStyleSheet(
            """
            QToolButton {
                font-size: 8pt;
                padding: 3px 2px;
                border-radius: 5px;
                border: 1px solid rgba(128, 145, 165, 0.25);
            }
            QToolButton:hover {
                border-color: rgba(59, 130, 246, 0.65);
                background: rgba(59, 130, 246, 0.08);
            }
            QToolButton:checked {
                border: 1.5px solid #2563EB;
                background: rgba(37, 99, 235, 0.16);
                font-weight: 600;
            }
            """
        )

    @staticmethod
    def _render_sphere_pixmap(style: str, hi_hex: str, lo_hex: str) -> QPixmap:
        pix = QPixmap(34, 34)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        sphere_rect = QRectF(2.0, 2.0, 30.0, 30.0)
        clip = QPainterPath()
        clip.addEllipse(sphere_rect)
        p.setClipPath(clip)

        if style == "dual_neon":
            g_l = QRadialGradient(QPointF(8.0, 17.0), 22.0, QPointF(7.0, 17.0))
            g_l.setColorAt(0.0, QColor(hi_hex))
            g_l.setColorAt(0.75, QColor("#181b24"))
            g_l.setColorAt(1.0, QColor("#12141c"))
            p.fillRect(sphere_rect, QBrush(g_l))
            g_r = QRadialGradient(QPointF(26.0, 17.0), 20.0, QPointF(27.0, 17.0))
            rc = QColor(lo_hex)
            rc.setAlpha(210)
            g_r.setColorAt(0.0, rc)
            rc2 = QColor(lo_hex)
            rc2.setAlpha(0)
            g_r.setColorAt(1.0, rc2)
            p.fillRect(sphere_rect, QBrush(g_r))
        elif style in ("golden_rim", "moonlit_backlight"):
            grad = QRadialGradient(QPointF(15.0, 17.0), 17.0, QPointF(14.0, 17.0))
            grad.setColorAt(0.0, QColor(lo_hex))
            grad.setColorAt(0.7, QColor("#12151f"))
            grad.setColorAt(1.0, QColor(hi_hex))
            p.fillRect(sphere_rect, QBrush(grad))
            rim_pen = QPen(QColor(hi_hex), 2.8)
            p.setPen(rim_pen)
            p.setBrush(Qt.NoBrush)
            if style == "golden_rim":
                p.drawArc(sphere_rect.adjusted(1.5, 1.5, -1.5, -1.5), -50 * 16, 120 * 16)
            else:
                p.drawArc(sphere_rect.adjusted(1.5, 1.5, -1.5, -1.5), 35 * 16, 110 * 16)
        elif style == "window_gobo":
            grad = QRadialGradient(QPointF(11.0, 11.0), 20.0, QPointF(10.0, 10.0))
            grad.setColorAt(0.0, QColor("#ffffff"))
            grad.setColorAt(0.35, QColor(hi_hex))
            grad.setColorAt(1.0, QColor(lo_hex))
            p.fillRect(sphere_rect, QBrush(grad))
            p.setPen(QPen(QColor(25, 22, 20, 200), 2.6))
            p.drawLine(QPointF(17.0, 2.0), QPointF(17.0, 32.0))
            p.drawLine(QPointF(2.0, 17.0), QPointF(32.0, 17.0))
        else:
            fx = 10.0 if style == "warm_streetlamp" else 12.0
            fy = 9.0 if style == "warm_streetlamp" else 11.0
            grad = QRadialGradient(QPointF(fx, fy), 20.0, QPointF(fx - 1.0, fy - 1.0))
            grad.setColorAt(0.0, QColor("#ffffff"))
            grad.setColorAt(0.30, QColor(hi_hex))
            grad.setColorAt(1.0, QColor(lo_hex))
            p.fillRect(sphere_rect, QBrush(grad))

        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(130, 145, 165, 170), 1.1))
        p.drawEllipse(sphere_rect)
        p.end()
        return pix


class _ClickableFolderLabel(QLabel):
    """Information-pane folder link label that emits `clicked` on left click when enabled."""

    clicked = Signal()

    def __init__(self, text: str = "-", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._clickable: bool = False
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setWordWrap(True)

    def set_clickable(self, clickable: bool) -> None:
        val = bool(clickable)
        self._clickable = val
        self.setCursor(Qt.CursorShape.PointingHandCursor if val else Qt.CursorShape.ArrowCursor)

    def is_clickable(self) -> bool:
        return self._clickable

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            self._clickable
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DepthAddonHintBanner(QFrame):
    """Compact one-row banner in Depth & Light 2.0 offering the optional Depth Anything V2 add-on."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DepthAddonHintBanner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 6, 4)
        lay.setSpacing(6)
        self.lbl_text = QLabel("Fast depth estimate active", self)
        self.lbl_text.setWordWrap(False)
        lay.addWidget(self.lbl_text, 1)
        self.btn_get = QPushButton("Get AI Depth…", self)
        self.btn_get.setFlat(True)
        self.btn_get.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_get.setToolTip("Download the optional Depth Anything V2 model (~99 MB) in Options → Add-ons.")
        self.btn_get.clicked.connect(self.clicked.emit)
        lay.addWidget(self.btn_get)
        self.apply_theme("wlpg_aero")

    def apply_theme(self, theme_name: str) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        bg = "#232833" if tok.is_dark else "#F1F5F9"
        self.setStyleSheet(
            f"QFrame#DepthAddonHintBanner {{ background-color: {bg}; border: 1px solid {tok.border_subtle}; border-radius: 5px; }}"
        )
        self.lbl_text.setStyleSheet(
            f"color: {tok.text_secondary}; font-size: 8pt; background: transparent; border: none;"
        )
        self.btn_get.setStyleSheet(
            f"QPushButton {{ color: {tok.accent}; font-size: 8pt; font-weight: 600; background: transparent; border: none; padding: 1px 4px; }}"
            f"QPushButton:hover {{ text-decoration: underline; }}"
        )

    def refresh_visibility(self) -> None:
        try:
            from src.imaging.relight_presets import get_depth_model_status

            st = get_depth_model_status()
            self.setVisible(not (bool(st.get("installed")) and bool(st.get("enabled", True))))
        except Exception:
            self.setVisible(False)



