"""
Lossless Video Trim Bar, Dual-Handle Timeline Slider & Background Controller.

Hosts ``TrimRangeSlider``, ``VideoTrimBar``, ``_VideoTrimWorker``, and
controller helpers for Single Image View without growing ``media_viewer.py``
or importing ``main_window.py``.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.imaging.video_trim import (
    MIN_TRIM_SPAN_MS,
    VideoTrimCancelled,
    build_trim_output_path,
    find_ffmpeg_executable,
    format_trim_duration,
    format_trim_time,
    trim_video_lossless,
)
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, is_dark_theme
from src.utils.paths import is_cloud_only_stat

logger = logging.getLogger(__name__)

_HANDLE_HALF_HIT_PX = 7.0
_HANDLE_WIDTH_PX = 8.0
_TRACK_SIDE_PAD_PX = 10.0


def _resolve_viewer_tokens(viewer: Any) -> ThemeTokens:
    tname = getattr(viewer, "_theme_name", None) or getattr(viewer, "current_theme", None)
    is_dark = bool(getattr(viewer, "_is_dark", False))
    if tname:
        return get_theme_tokens(tname, is_dark=is_dark_theme(tname))
    return get_theme_tokens(None, is_dark=is_dark)


def _show_viewer_status(viewer: Any, msg: str, timeout_ms: int = 4000) -> None:
    mw = getattr(viewer, "main_window", None)
    if mw is None and hasattr(viewer, "window"):
        try:
            mw = viewer.window()
        except Exception:
            mw = None
    if mw is not None and hasattr(mw, "show_status_message"):
        try:
            mw.show_status_message(msg, timeout_ms)
        except Exception:
            pass


def _trim_bar_qss(tok: ThemeTokens) -> str:
    """Strictly scoped ThemeTokens QSS for VideoTrimBar across all 4 themes."""
    is_aero_light = tok.style_family == "aero" and not tok.is_dark
    bar_bg = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F9FBFE, stop:1 #EAF1F8)"
        if is_aero_light
        else tok.bg_elevated
    )
    bar_border = "#B8CDE3" if is_aero_light else (tok.border_strong or tok.border_subtle)
    btn_bg = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #EBF1F8)"
        if is_aero_light
        else tok.bg_card
    )
    btn_border = "#B6C7DC" if is_aero_light else tok.border_subtle
    btn_hover_bg = "#EBF4FD" if is_aero_light else tok.bg_hover
    btn_hover_border = "#7AC1FF" if is_aero_light else tok.accent
    return f"""
        QFrame#VideoTrimBar {{
            background-color: {bar_bg};
            border-top: 1px solid {bar_border};
            color: {tok.text_primary};
        }}
        QFrame#VideoTrimBar QPushButton {{
            background: {btn_bg};
            border: 1px solid {btn_border};
            border-radius: {tok.radius_sm}px;
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            padding: 2px 9px;
            min-height: 22px;
        }}
        QFrame#VideoTrimBar QPushButton:hover {{
            background: {btn_hover_bg};
            border: 1px solid {btn_hover_border};
        }}
        QFrame#VideoTrimBar QPushButton:disabled {{
            color: {tok.text_secondary};
        }}
        QFrame#VideoTrimBar QPushButton#VideoTrimPreviewBtn:checked {{
            background: {tok.selection_bg};
            border: 1px solid {tok.accent};
            color: {tok.selection_text};
            font-weight: 600;
        }}
        QFrame#VideoTrimBar QPushButton#VideoTrimSaveBtn {{
            background: {tok.accent};
            border: 1px solid {tok.accent_hover};
            color: {tok.text_on_accent};
            font-weight: 600;
            padding: 2px 12px;
        }}
        QFrame#VideoTrimBar QPushButton#VideoTrimSaveBtn:hover {{
            background: {tok.accent_hover};
        }}
        QFrame#VideoTrimBar QLabel#VideoTrimRangeLabel {{
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            font-weight: 600;
            background: transparent;
            border: none;
            padding: 0 4px;
        }}
        QFrame#VideoTrimBar QLabel#VideoTrimHintLabel {{
            color: {tok.text_secondary};
            font-family: 'Segoe UI';
            font-size: 8pt;
            background: transparent;
            border: none;
            padding: 0 4px;
        }}
    """


def _progress_dialog_qss(tok: ThemeTokens) -> str:
    return f"""
        QDialog#VideoTrimProgressDialog {{
            background-color: {tok.bg_elevated};
            color: {tok.text_primary};
        }}
        QDialog#VideoTrimProgressDialog QLabel {{
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 9pt;
            background: transparent;
            border: none;
        }}
        QDialog#VideoTrimProgressDialog QProgressBar {{
            background-color: {tok.bg_card};
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm}px;
            min-height: 10px;
            max-height: 10px;
        }}
        QDialog#VideoTrimProgressDialog QProgressBar::chunk {{
            background-color: {tok.accent};
            border-radius: {tok.radius_sm}px;
        }}
        QDialog#VideoTrimProgressDialog QPushButton {{
            background-color: {tok.bg_card};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm}px;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            padding: 4px 14px;
        }}
        QDialog#VideoTrimProgressDialog QPushButton:hover {{
            background-color: {tok.bg_hover};
            border-color: {tok.accent};
        }}
    """


class TrimRangeSlider(QWidget):
    """Custom QPainter dual-handle timeline slider for selecting video In/Out points."""

    in_changed = Signal(int)
    out_changed = Signal(int)
    handle_scrubbed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TrimRangeSlider")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._duration_ms: int = 0
        self._in_ms: int = 0
        self._out_ms: int = 0
        self._playhead_ms: int = 0
        self._dragging: str | None = None  # "in" | "out" | None
        self._hovered: str | None = None  # "in" | "out" | None
        self._tokens: ThemeTokens = get_theme_tokens(None, is_dark=False)

    def _effective_min_span(self) -> int:
        if self._duration_ms <= 0:
            return 0
        return min(MIN_TRIM_SPAN_MS, self._duration_ms)

    def duration_ms(self) -> int:
        return self._duration_ms

    def in_ms(self) -> int:
        return self._in_ms

    def out_ms(self) -> int:
        return self._out_ms

    def playhead_ms(self) -> int:
        return self._playhead_ms

    def set_duration(self, duration_ms: int) -> None:
        dur = max(0, int(duration_ms))
        self._duration_ms = dur
        if dur <= 0:
            self._in_ms = 0
            self._out_ms = 0
            self._playhead_ms = 0
        else:
            min_span = self._effective_min_span()
            self._in_ms = max(0, min(self._in_ms, dur - min_span))
            if self._out_ms <= 0 or self._out_ms > dur:
                self._out_ms = dur
            if self._out_ms < self._in_ms + min_span:
                self._out_ms = min(dur, self._in_ms + min_span)
            self._playhead_ms = max(0, min(dur, self._playhead_ms))
        self.update()

    def set_range(self, in_ms: int, out_ms: int, *, emit_signals: bool = False) -> None:
        if self._duration_ms <= 0:
            self._in_ms = 0
            self._out_ms = 0
            self.update()
            return
        min_span = self._effective_min_span()
        prev_in, prev_out = self._in_ms, self._out_ms
        clamped_in = max(0, min(int(in_ms), self._duration_ms - min_span))
        clamped_out = max(clamped_in + min_span, min(int(out_ms), self._duration_ms))
        self._in_ms = clamped_in
        self._out_ms = clamped_out
        self.update()
        if emit_signals and clamped_in != prev_in:
            self.in_changed.emit(clamped_in)
        if emit_signals and clamped_out != prev_out:
            self.out_changed.emit(clamped_out)

    def set_in_ms(self, pos_ms: int, *, emit_signals: bool = True) -> int:
        if self._duration_ms <= 0:
            return 0
        min_span = self._effective_min_span()
        prev = self._in_ms
        clamped = max(0, min(int(pos_ms), self._out_ms - min_span))
        self._in_ms = clamped
        self.update()
        if emit_signals and clamped != prev:
            self.in_changed.emit(clamped)
        return clamped

    def set_out_ms(self, pos_ms: int, *, emit_signals: bool = True) -> int:
        if self._duration_ms <= 0:
            return 0
        min_span = self._effective_min_span()
        prev = self._out_ms
        clamped = max(self._in_ms + min_span, min(int(pos_ms), self._duration_ms))
        self._out_ms = clamped
        self.update()
        if emit_signals and clamped != prev:
            self.out_changed.emit(clamped)
        return clamped

    def set_playhead(self, pos_ms: int) -> None:
        if self._duration_ms <= 0:
            self._playhead_ms = 0
        else:
            self._playhead_ms = max(0, min(self._duration_ms, int(pos_ms)))
        self.update()

    def apply_theme_mode(self, theme_name: str, *, is_dark: bool | None = None) -> None:
        resolved_dark = is_dark_theme(theme_name) if is_dark is None else bool(is_dark)
        self._tokens = get_theme_tokens(theme_name, is_dark=resolved_dark)
        self.update()

    def _track_bounds(self) -> tuple[float, float]:
        left = _TRACK_SIDE_PAD_PX
        right = max(left + 1.0, float(self.width()) - _TRACK_SIDE_PAD_PX)
        return left, right

    def _ms_to_x(self, ms: int) -> float:
        left, right = self._track_bounds()
        if self._duration_ms <= 0:
            return left
        frac = max(0.0, min(1.0, float(ms) / float(self._duration_ms)))
        return left + frac * (right - left)

    def _x_to_ms(self, x: float) -> int:
        left, right = self._track_bounds()
        if self._duration_ms <= 0:
            return 0
        frac = max(0.0, min(1.0, (float(x) - left) / max(1.0, right - left)))
        return int(round(frac * self._duration_ms))

    def _hit_test_handle(self, x: float) -> str | None:
        if self._duration_ms <= 0:
            return None
        in_x = self._ms_to_x(self._in_ms)
        out_x = self._ms_to_x(self._out_ms)
        d_in = abs(float(x) - in_x)
        d_out = abs(float(x) - out_x)
        hit_in = d_in <= _HANDLE_HALF_HIT_PX
        hit_out = d_out <= _HANDLE_HALF_HIT_PX
        if hit_in and hit_out:
            return "in" if d_in <= d_out else "out"
        if hit_in:
            return "in"
        if hit_out:
            return "out"
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._duration_ms <= 0:
            super().mousePressEvent(event)
            return
        x = float(event.position().x())
        hit = self._hit_test_handle(x)
        if hit is not None:
            self._dragging = hit
            self._hovered = hit
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.update()
            event.accept()
            return
        clicked_ms = self._x_to_ms(x)
        self._playhead_ms = clicked_ms
        self.handle_scrubbed.emit(clicked_ms)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        x = float(event.position().x())
        if self._dragging == "in":
            val = self.set_in_ms(self._x_to_ms(x), emit_signals=True)
            self._playhead_ms = val
            self.handle_scrubbed.emit(val)
            event.accept()
            return
        if self._dragging == "out":
            val = self.set_out_ms(self._x_to_ms(x), emit_signals=True)
            self._playhead_ms = val
            self.handle_scrubbed.emit(val)
            event.accept()
            return

        hit = self._hit_test_handle(x)
        if hit != self._hovered:
            self._hovered = hit
            self.setCursor(
                Qt.CursorShape.SizeHorCursor if hit is not None else Qt.CursorShape.PointingHandCursor
            )
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging is not None:
            self._dragging = None
            hit = self._hit_test_handle(float(event.position().x()))
            self._hovered = hit
            self.setCursor(
                Qt.CursorShape.SizeHorCursor if hit is not None else Qt.CursorShape.PointingHandCursor
            )
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._dragging is None and self._hovered is not None:
            self._hovered = None
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tok = self._tokens
        h = float(self.height())
        track_h = 10.0
        track_y = (h - track_h) * 0.5
        left, right = self._track_bounds()
        track_rect = QRectF(left, track_y, max(1.0, right - left), track_h)

        # Base muted track
        base_col = QColor("#2D333B" if tok.is_dark else "#D6E0EC")
        dim_overlay = QColor(12, 15, 20, 120) if tok.is_dark else QColor(15, 23, 42, 65)
        accent_col = QColor(tok.accent)
        accent_hover_col = QColor(tok.accent_hover)

        p.setPen(QPen(QColor(tok.border_subtle), 1.0))
        p.setBrush(base_col)
        p.drawRoundedRect(track_rect, 3.0, 3.0)

        if self._duration_ms > 0:
            in_x = self._ms_to_x(self._in_ms)
            out_x = self._ms_to_x(self._out_ms)

            # Dimmed trimmed-away outer spans
            if in_x > left:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dim_overlay)
                p.drawRoundedRect(QRectF(left, track_y, max(0.0, in_x - left), track_h), 3.0, 3.0)
            if out_x < right:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dim_overlay)
                p.drawRoundedRect(QRectF(out_x, track_y, max(0.0, right - out_x), track_h), 3.0, 3.0)

            # Active [In .. Out] span
            span_w = max(2.0, out_x - in_x)
            active_fill = QColor(accent_col)
            active_fill.setAlpha(72 if tok.is_dark else 64)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(active_fill)
            p.drawRect(QRectF(in_x, track_y, span_w, track_h))

            # Crisp top/bottom accent rails around the kept clip
            p.setPen(QPen(accent_col, 2.0))
            p.drawLine(QPointF(in_x, track_y + 0.5), QPointF(out_x, track_y + 0.5))
            p.drawLine(QPointF(in_x, track_y + track_h - 0.5), QPointF(out_x, track_y + track_h - 0.5))

            # Tactile In / Out drag handles
            handle_top = 4.0
            handle_h = max(12.0, h - 8.0)
            for which, hx in (("in", in_x), ("out", out_x)):
                is_active = self._dragging == which or self._hovered == which
                h_rect = QRectF(
                    hx - _HANDLE_WIDTH_PX * 0.5,
                    handle_top,
                    _HANDLE_WIDTH_PX,
                    handle_h,
                )
                path = QPainterPath()
                path.addRoundedRect(h_rect, 2.5, 2.5)
                p.setPen(QPen(QColor("#FFFFFF" if tok.is_dark else "#0F172A"), 1.0 if is_active else 0.7))
                p.setBrush(accent_hover_col if is_active else accent_col)
                p.drawPath(path)
                # Center grip notch
                p.setPen(QPen(QColor(tok.text_on_accent), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                mid_y = h * 0.5
                p.drawLine(QPointF(hx, mid_y - 4.0), QPointF(hx, mid_y + 4.0))

            # High-contrast playhead line
            ph_x = self._ms_to_x(self._playhead_ms)
            ph_col = QColor("#F8FAFC" if tok.is_dark else "#0F172A")
            p.setPen(QPen(ph_col, 1.8))
            p.drawLine(QPointF(ph_x, 2.0), QPointF(ph_x, h - 2.0))

        p.end()


class VideoTrimBar(QFrame):
    """Compact two-row lossless video trim bar mounted above the video transport bar."""

    set_in_requested = Signal()
    set_out_requested = Signal()
    preview_toggled = Signal(bool)
    save_requested = Signal()
    cancel_requested = Signal()
    range_changed = Signal(int, int)
    handle_scrubbed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("VideoTrimBar")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 6)
        outer.setSpacing(4)

        self.range_slider = TrimRangeSlider(self)
        outer.addWidget(self.range_slider)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.btn_set_in = QPushButton("Set In", self)
        self.btn_set_in.setObjectName("VideoTrimSetInBtn")
        self.btn_set_in.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_set_in.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_set_in.setToolTip("Set trim start (In) to current playhead (I)")
        self.btn_set_in.clicked.connect(self.set_in_requested.emit)
        row.addWidget(self.btn_set_in)

        self.btn_set_out = QPushButton("Set Out", self)
        self.btn_set_out.setObjectName("VideoTrimSetOutBtn")
        self.btn_set_out.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_set_out.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_set_out.setToolTip("Set trim end (Out) to current playhead (O)")
        self.btn_set_out.clicked.connect(self.set_out_requested.emit)
        row.addWidget(self.btn_set_out)

        self.lbl_range = QLabel("00:00.0 → 00:00.0 · 0.0 s", self)
        self.lbl_range.setObjectName("VideoTrimRangeLabel")
        row.addWidget(self.lbl_range)

        self.btn_preview = QPushButton("Preview", self)
        self.btn_preview.setObjectName("VideoTrimPreviewBtn")
        self.btn_preview.setCheckable(True)
        self.btn_preview.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview.setToolTip("Play strictly from In to Out and pause at Out")
        self.btn_preview.toggled.connect(self.preview_toggled.emit)
        row.addWidget(self.btn_preview)

        row.addStretch(1)

        self.lbl_hint = QLabel("Lossless · nearest keyframe", self)
        self.lbl_hint.setObjectName("VideoTrimHintLabel")
        self.lbl_hint.setToolTip(
            "Stream-copies without re-encoding; cuts at nearest keyframe and keeps original untouched"
        )
        row.addWidget(self.lbl_hint)

        self.btn_save = QPushButton("Save Trimmed Copy…", self)
        self.btn_save.setObjectName("VideoTrimSaveBtn")
        self.btn_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.setToolTip("Save the selected range as a new lossless video file")
        self.btn_save.clicked.connect(self.save_requested.emit)
        row.addWidget(self.btn_save)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("VideoTrimCancelBtn")
        self.btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.setToolTip("Exit video trim mode (Esc)")
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)
        row.addWidget(self.btn_cancel)

        outer.addLayout(row)

        self.range_slider.in_changed.connect(self._on_range_updated)
        self.range_slider.out_changed.connect(self._on_range_updated)
        self.range_slider.handle_scrubbed.connect(self.handle_scrubbed.emit)

        self.apply_theme_mode("wlpg_aero", is_dark=False)
        self.hide()

    def _on_range_updated(self, _val: int) -> None:
        self._refresh_range_label()
        self.range_changed.emit(self.range_slider.in_ms(), self.range_slider.out_ms())

    def _refresh_range_label(self) -> None:
        in_ms = self.range_slider.in_ms()
        out_ms = self.range_slider.out_ms()
        span_ms = max(0, out_ms - in_ms)
        self.lbl_range.setText(
            f"{format_trim_time(in_ms)} → {format_trim_time(out_ms)} · {format_trim_duration(span_ms)}"
        )

    def set_duration_and_range(self, duration_ms: int, in_ms: int, out_ms: int) -> None:
        self.range_slider.set_duration(duration_ms)
        self.range_slider.set_range(in_ms, out_ms, emit_signals=False)
        self._refresh_range_label()

    def set_playhead(self, pos_ms: int) -> None:
        self.range_slider.set_playhead(pos_ms)

    def set_preview_active(self, active: bool) -> None:
        self.btn_preview.blockSignals(True)
        self.btn_preview.setChecked(bool(active))
        self.btn_preview.blockSignals(False)

    def apply_theme_mode(self, theme_name: str, *, is_dark: bool | None = None) -> None:
        resolved_dark = is_dark_theme(theme_name) if is_dark is None else bool(is_dark)
        tok = get_theme_tokens(theme_name, is_dark=resolved_dark)
        self.setStyleSheet(_trim_bar_qss(tok))
        self.range_slider.apply_theme_mode(tok.name, is_dark=tok.is_dark)


class _VideoTrimSignals(QObject):
    finished = Signal(str, int, int)
    failed = Signal(str)
    cancelled = Signal()


class _VideoTrimWorker(QRunnable):
    """Background runnable executing lossless FFmpeg stream-copy trimming."""

    def __init__(
        self,
        src_path: Path,
        output_path: Path,
        start_ms: int,
        end_ms: int,
        cancel_event: threading.Event,
        *,
        ffmpeg_exe: str | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.signals = _VideoTrimSignals()
        self._src_path = Path(src_path)
        self._output_path = Path(output_path)
        self._start_ms = int(start_ms)
        self._end_ms = int(end_ms)
        self._cancel_event = cancel_event
        self._ffmpeg_exe = ffmpeg_exe

    def _safe_emit(self, signal_name: str, *args: Any) -> None:
        try:
            sig = getattr(self.signals, signal_name)
            sig.emit(*args)
        except RuntimeError:
            pass

    def run(self) -> None:
        try:
            saved = trim_video_lossless(
                self._src_path,
                self._output_path,
                self._start_ms,
                self._end_ms,
                ffmpeg_exe=self._ffmpeg_exe,
                cancel_cb=self._cancel_event.is_set,
            )
            self._safe_emit("finished", str(saved), self._start_ms, self._end_ms)
        except VideoTrimCancelled:
            self._safe_emit("cancelled")
        except Exception as exc:
            self._safe_emit("failed", str(exc))


class _VideoTrimProgressDialog(QDialog):
    """Themed cancellable modal progress dialog shown during FFmpeg trim execution."""

    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None, tok: ThemeTokens, label_text: str) -> None:
        super().__init__(parent)
        self.setObjectName("VideoTrimProgressDialog")
        self.setWindowTitle("Saving Trimmed Video")
        self.setModal(True)
        self.setMinimumWidth(340)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.lbl_status = QLabel(label_text, self)
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.clicked.connect(self._on_cancel_clicked)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

        self.setStyleSheet(_progress_dialog_qss(tok))
        try:
            from src.ui.win32_frame import apply_windows_dark_titlebar

            apply_windows_dark_titlebar(self, tok.is_dark)
        except Exception:
            pass

    def _on_cancel_clicked(self) -> None:
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText("Cancelling trim…")
        self.cancel_requested.emit()

    def reject(self) -> None:
        self._on_cancel_clicked()


def _on_scrubbed(viewer: Any, pos_ms: int) -> None:
    mp = getattr(viewer, "media_player", None)
    if mp is not None:
        try:
            mp.setPosition(max(0, int(pos_ms)))
        except Exception:
            pass
    slider = getattr(viewer, "slider_position", None)
    if slider is not None:
        slider.blockSignals(True)
        slider.setValue(max(0, int(pos_ms)))
        slider.blockSignals(False)
    lbl = getattr(viewer, "lbl_video_time", None)
    dur_ms = get_video_duration_ms(viewer)
    if lbl is not None:
        lbl.setText(
            f"{pos_ms // 60000:02d}:{(pos_ms // 1000) % 60:02d} / "
            f"{dur_ms // 60000:02d}:{(dur_ms // 1000) % 60:02d}"
        )


def _on_preview_toggled(viewer: Any, checked: bool) -> None:
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is None:
        return
    if not checked:
        viewer._video_trim_preview_active = False
        mp = getattr(viewer, "media_player", None)
        if mp is not None and mp.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            mp.pause()
        return

    in_ms = bar.range_slider.in_ms()
    out_ms = bar.range_slider.out_ms()
    if out_ms <= in_ms:
        bar.set_preview_active(False)
        return
    viewer._video_trim_preview_active = True
    mp = viewer._ensure_media_player() if hasattr(viewer, "_ensure_media_player") else getattr(viewer, "media_player", None)
    if mp is not None:
        mp.setPosition(in_ms)
        bar.set_playhead(in_ms)
        mp.play()


def _emit_trim_mode_changed(viewer: Any, active: bool) -> None:
    sig = getattr(viewer, "video_trim_mode_changed", None)
    if sig is not None:
        try:
            sig.emit(bool(active))
        except RuntimeError:
            pass


def setup_video_trim_ui(viewer: Any, vid_vbox: QVBoxLayout, transport: QFrame) -> None:
    """Attach the hidden VideoTrimBar directly above the video transport bar."""
    viewer._video_trim_active = False
    viewer._video_trim_preview_active = False
    viewer._video_duration_ms = 0
    viewer._video_trim_worker = None
    viewer._video_trim_cancel_event = None
    viewer._video_trim_progress_dlg = None

    bar = VideoTrimBar(viewer.video_container)
    bar.set_in_requested.connect(lambda: set_trim_in_to_playhead(viewer))
    bar.set_out_requested.connect(lambda: set_trim_out_to_playhead(viewer))
    bar.preview_toggled.connect(lambda active: _on_preview_toggled(viewer, active))
    bar.save_requested.connect(lambda: save_trimmed_video_copy(viewer))
    bar.cancel_requested.connect(lambda: toggle_video_trim_mode(viewer, False))
    bar.handle_scrubbed.connect(lambda pos: _on_scrubbed(viewer, pos))
    viewer.video_trim_bar = bar

    transport_idx = vid_vbox.indexOf(transport)
    if transport_idx >= 0:
        vid_vbox.insertWidget(transport_idx, bar)
    else:
        vid_vbox.addWidget(bar)


def is_video_trim_active(viewer: Any) -> bool:
    return bool(getattr(viewer, "_video_trim_active", False))


def get_video_duration_ms(viewer: Any) -> int:
    mp = getattr(viewer, "media_player", None)
    if mp is not None:
        try:
            dur = int(mp.duration())
            if dur > 0:
                viewer._video_duration_ms = dur
                return dur
        except Exception:
            pass
    cached = int(getattr(viewer, "_video_duration_ms", 0) or 0)
    if cached > 0:
        return cached
    mid = getattr(viewer, "current_media_id", None)
    repo = getattr(viewer, "catalog_repo", None)
    if repo is None and hasattr(viewer, "window"):
        try:
            repo = getattr(viewer.window(), "catalog_repo", None)
        except Exception:
            repo = None
    if repo is not None and mid is not None:
        try:
            det = repo.get_media_detail(int(mid))
            if det and det.get("duration_ms"):
                dur = int(det["duration_ms"])
                if dur > 0:
                    viewer._video_duration_ms = dur
                    return dur
        except Exception:
            pass
    return 0


def can_trim_current_video(viewer: Any) -> bool:
    if not getattr(viewer, "current_is_video", False):
        return False
    if getattr(viewer, "is_offline_preview", False):
        return False
    fp = getattr(viewer, "current_file_path", None)
    if not fp:
        return False
    try:
        st = os.stat(fp)
    except OSError:
        return False
    if is_cloud_only_stat(st):
        return False
    return get_video_duration_ms(viewer) > MIN_TRIM_SPAN_MS


def toggle_video_trim_mode(viewer: Any, enabled: bool | None = None) -> bool:
    """Enter or exit Video Trim Mode inside Single Image View."""
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    target = (not is_video_trim_active(viewer)) if enabled is None else bool(enabled)

    if not target:
        viewer._video_trim_active = False
        viewer._video_trim_preview_active = False
        if bar is not None:
            bar.set_preview_active(False)
            bar.hide()
        _emit_trim_mode_changed(viewer, False)
        return False

    if not can_trim_current_video(viewer):
        _emit_trim_mode_changed(viewer, False)
        if getattr(viewer, "is_offline_preview", False):
            _show_viewer_status(viewer, "Reconnect drive to trim this video.", 3500)
        elif getattr(viewer, "current_file_path", None):
            try:
                if is_cloud_only_stat(os.stat(viewer.current_file_path)):
                    _show_viewer_status(
                        viewer,
                        "Download this cloud-only video locally before trimming.",
                        3500,
                    )
                    return False
            except OSError:
                pass
            _show_viewer_status(viewer, "Video duration is too short or unavailable to trim.", 3500)
        return False

    dur_ms = get_video_duration_ms(viewer)
    tok = _resolve_viewer_tokens(viewer)
    viewer._video_trim_active = True
    viewer._video_trim_preview_active = False

    if bar is not None:
        bar.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        bar.set_duration_and_range(dur_ms, 0, dur_ms)
        mp = getattr(viewer, "media_player", None)
        pos_ms = int(mp.position()) if mp is not None else 0
        bar.set_playhead(pos_ms)
        bar.set_preview_active(False)
        bar.show()
    _emit_trim_mode_changed(viewer, True)
    return True


def reset_video_trim_mode(viewer: Any, *, cancel_worker: bool = False) -> None:
    """Close/reset Video Trim Mode and optionally cancel any running trim worker."""
    viewer._video_trim_active = False
    viewer._video_trim_preview_active = False
    viewer._video_duration_ms = 0
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is not None:
        bar.set_preview_active(False)
        bar.hide()
    _emit_trim_mode_changed(viewer, False)
    if cancel_worker:
        ev: threading.Event | None = getattr(viewer, "_video_trim_cancel_event", None)
        if ev is not None:
            ev.set()
        dlg: _VideoTrimProgressDialog | None = getattr(viewer, "_video_trim_progress_dlg", None)
        if dlg is not None:
            viewer._video_trim_progress_dlg = None
            try:
                dlg.hide()
                dlg.deleteLater()
            except RuntimeError:
                pass


def _current_playhead_ms(viewer: Any) -> int:
    mp = getattr(viewer, "media_player", None)
    if mp is not None:
        try:
            return max(0, int(mp.position()))
        except Exception:
            pass
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is not None:
        return bar.range_slider.playhead_ms()
    return 0


def set_trim_in_to_playhead(viewer: Any) -> bool:
    if not is_video_trim_active(viewer):
        return False
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is None:
        return False
    pos_ms = _current_playhead_ms(viewer)
    bar.range_slider.set_in_ms(pos_ms, emit_signals=True)
    return True


def set_trim_out_to_playhead(viewer: Any) -> bool:
    if not is_video_trim_active(viewer):
        return False
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is None:
        return False
    pos_ms = _current_playhead_ms(viewer)
    bar.range_slider.set_out_ms(pos_ms, emit_signals=True)
    return True


def handle_video_trim_position_changed(viewer: Any, pos_ms: int) -> None:
    """Sync the trim bar playhead and enforce Out-point clamping during trim preview."""
    if not is_video_trim_active(viewer):
        return
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    if bar is None:
        return
    pos = max(0, int(pos_ms))
    bar.set_playhead(pos)
    if getattr(viewer, "_video_trim_preview_active", False):
        out_ms = bar.range_slider.out_ms()
        if out_ms > 0 and pos >= out_ms:
            viewer._video_trim_preview_active = False
            bar.set_preview_active(False)
            mp = getattr(viewer, "media_player", None)
            if mp is not None:
                try:
                    mp.pause()
                    mp.setPosition(out_ms)
                except Exception:
                    pass
            bar.set_playhead(out_ms)


def handle_video_trim_duration_changed(viewer: Any, dur_ms: int) -> None:
    """Update cached video duration and sync trim bar bounds if trim mode is active."""
    dur = max(0, int(dur_ms))
    if dur > 0:
        viewer._video_duration_ms = dur
    if is_video_trim_active(viewer) and dur > 0:
        bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
        if bar is not None:
            cur_in = bar.range_slider.in_ms()
            cur_out = bar.range_slider.out_ms()
            if bar.range_slider.duration_ms() != dur:
                new_out = dur if cur_out <= 0 or cur_out > dur else cur_out
                bar.set_duration_and_range(dur, cur_in, new_out)


def _find_monitored_folder_id(repo: Any, saved_dir: Path, src_det: dict[str, Any] | None) -> int | None:
    """Return folder_id if ``saved_dir`` belongs to a monitored catalog folder."""
    if repo is None:
        return None
    norm_saved = os.path.normcase(os.path.abspath(str(saved_dir)))
    if src_det and src_det.get("folder_id") is not None and src_det.get("folder_path"):
        norm_src = os.path.normcase(os.path.abspath(str(src_det["folder_path"])))
        if norm_src == norm_saved:
            return int(src_det["folder_id"])
    try:
        folders = repo.get_all_folders_with_policies()
    except Exception:
        return None
    matched_monitored = False
    for f in folders:
        fpath = f.get("path")
        if not fpath:
            continue
        mode = str(f.get("monitor_mode") or "always").lower()
        if mode == "exclude":
            continue
        norm_f = os.path.normcase(os.path.abspath(str(fpath)))
        if norm_saved == norm_f:
            return int(f["id"])
        if norm_saved.startswith(norm_f.rstrip("\\/") + os.sep):
            matched_monitored = True
    if matched_monitored:
        try:
            st = saved_dir.stat()
            return int(repo.upsert_folder(str(saved_dir), saved_dir.name, None, int(st.st_mtime)))
        except Exception:
            return None
    return None


def _upsert_trimmed_clip_in_catalog(
    viewer: Any,
    saved_path: Path,
    start_ms: int,
    end_ms: int,
) -> None:
    mw = getattr(viewer, "main_window", None)
    if mw is None and hasattr(viewer, "window"):
        try:
            mw = viewer.window()
        except Exception:
            mw = None
    repo = getattr(viewer, "catalog_repo", None) or (getattr(mw, "catalog_repo", None) if mw is not None else None)
    if repo is None:
        return
    src_mid = getattr(viewer, "current_media_id", None)
    det: dict[str, Any] | None = None
    if src_mid is not None:
        try:
            det = repo.get_media_detail(int(src_mid))
        except Exception:
            det = None

    folder_id = _find_monitored_folder_id(repo, saved_path.parent, det)
    if folder_id is None:
        return

    try:
        st = saved_path.stat()
    except OSError:
        return

    offset_sec = max(0, int(start_ms // 1000))
    base_dt = det.get("date_taken") if det else None
    if base_dt is not None and int(base_dt) != 0:
        eff_dt: int | None = int(base_dt) + offset_sec
    else:
        eff_dt = int(st.st_mtime) + offset_sec

    clip_dur_ms = max(0, int(end_ms - start_ms))
    ext = saved_path.suffix.lstrip(".").lower() or "mp4"
    lat = det.get("lat") if det else None
    lon = det.get("lon") if det else None
    try:
        new_ids = repo.bulk_upsert_media(
            [
                {
                    "folder_id": folder_id,
                    "filename": saved_path.name,
                    "ext": ext,
                    "size": int(st.st_size),
                    "mtime": int(st.st_mtime),
                    "date_taken": eff_dt,
                    "width": det.get("width") if det else None,
                    "height": det.get("height") if det else None,
                    "is_video": 1,
                    "duration_ms": clip_dur_ms,
                    "video_codec": det.get("video_codec") if det else None,
                    "video_fps": det.get("video_fps") if det else None,
                    "lat": lat,
                    "lon": lon,
                    "location_name": det.get("location_name") if det else None,
                    "location_country": det.get("location_country") if det else None,
                    "location_state": det.get("location_state") if det else None,
                    "location_city": det.get("location_city") if det else None,
                    "metadata_dirty": 0,
                }
            ]
        )
        if new_ids and mw is not None and hasattr(mw, "rebuild_and_run_query"):
            mw.rebuild_and_run_query(preserve_selection=True)
        if mw is not None and hasattr(mw, "refresh_navigation_and_autocomplete"):
            sections = {"dates", "places"} if (lat is not None and lon is not None) else {"dates"}
            mw.refresh_navigation_and_autocomplete(sections)
    except Exception as exc:
        logger.warning("Failed to catalog trimmed video %s: %s", saved_path, exc)


def save_trimmed_video_copy(viewer: Any) -> bool:
    """Prompt for destination and run background lossless FFmpeg trim."""
    bar: VideoTrimBar | None = getattr(viewer, "video_trim_bar", None)
    fp = getattr(viewer, "current_file_path", None)
    if bar is None or not fp:
        return False

    src_path = Path(fp)
    ffmpeg_exe = find_ffmpeg_executable()
    if not ffmpeg_exe:
        QMessageBox.information(
            viewer,
            "FFmpeg Required",
            "FFmpeg was not found on this computer.\n\n"
            "Install FFmpeg (or add it to PATH) to save lossless trimmed video copies.",
        )
        return False

    try:
        st = os.stat(src_path)
    except OSError as exc:
        QMessageBox.warning(viewer, "Cannot Trim Video", f"Could not access source video:\n{exc}")
        return False

    if is_cloud_only_stat(st):
        QMessageBox.information(
            viewer,
            "Download Required",
            "This video is stored online only (cloud placeholder).\n\n"
            "Download it locally before creating a trimmed copy.",
        )
        return False

    start_ms = bar.range_slider.in_ms()
    end_ms = bar.range_slider.out_ms()
    if (end_ms - start_ms) < MIN_TRIM_SPAN_MS:
        QMessageBox.information(
            viewer,
            "Selection Too Short",
            f"Please select at least {MIN_TRIM_SPAN_MS} ms to trim.",
        )
        return False

    default_out = build_trim_output_path(src_path)
    ext_filter = f"Video (*{default_out.suffix});;All Files (*.*)"
    chosen, _ = QFileDialog.getSaveFileName(
        viewer,
        "Save Trimmed Video Copy",
        str(default_out),
        ext_filter,
    )
    if not chosen:
        return False

    out_path = Path(chosen)
    if os.path.normcase(os.path.abspath(str(out_path))) == os.path.normcase(os.path.abspath(str(src_path))):
        QMessageBox.warning(
            viewer,
            "Cannot Overwrite Original",
            "Choose a new filename for the trimmed copy so the original video remains untouched.",
        )
        return False

    tok = _resolve_viewer_tokens(viewer)
    cancel_event = threading.Event()
    dlg = _VideoTrimProgressDialog(
        viewer,
        tok,
        f"Saving {out_path.name} ({format_trim_duration(end_ms - start_ms)})…",
    )
    dlg.cancel_requested.connect(cancel_event.set)

    worker = _VideoTrimWorker(
        src_path,
        out_path,
        start_ms,
        end_ms,
        cancel_event,
        ffmpeg_exe=ffmpeg_exe,
    )
    viewer._video_trim_worker = worker
    viewer._video_trim_cancel_event = cancel_event
    viewer._video_trim_progress_dlg = dlg

    def _cleanup_dialog() -> None:
        cur_dlg = getattr(viewer, "_video_trim_progress_dlg", None)
        if cur_dlg is dlg:
            viewer._video_trim_progress_dlg = None
        viewer._video_trim_worker = None
        viewer._video_trim_cancel_event = None
        try:
            dlg.hide()
            dlg.deleteLater()
        except RuntimeError:
            pass

    def _on_finished(saved_str: str, s_ms: int, e_ms: int) -> None:
        _cleanup_dialog()
        saved_p = Path(saved_str)
        _upsert_trimmed_clip_in_catalog(viewer, saved_p, s_ms, e_ms)
        _show_viewer_status(
            viewer,
            f"Saved trimmed clip: {saved_p.name} ({format_trim_duration(e_ms - s_ms)})",
            4500,
        )
        toggle_video_trim_mode(viewer, False)

    def _on_failed(err_msg: str) -> None:
        _cleanup_dialog()
        QMessageBox.warning(viewer, "Trim Failed", err_msg)

    def _on_cancelled() -> None:
        _cleanup_dialog()
        _show_viewer_status(viewer, "Video trim cancelled", 2500)

    worker.signals.finished.connect(_on_finished, Qt.ConnectionType.QueuedConnection)
    worker.signals.failed.connect(_on_failed, Qt.ConnectionType.QueuedConnection)
    worker.signals.cancelled.connect(_on_cancelled, Qt.ConnectionType.QueuedConnection)

    dlg.show()
    QThreadPool.globalInstance().start(worker)
    return True
