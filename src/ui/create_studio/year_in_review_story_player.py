"""
Native Qt 60 FPS Cinema Story Player & Fullscreen Host for Year in Review.

Renders beat-synced per-element ``SlideScene`` sprites built by
``year_in_review_motion`` with a pure double-buffered ``QPainter`` compositor
mirroring ``year_in_review_video.py`` frame-for-frame: zero Chromium, zero D3D11
shared-texture tearing, shared ``QPixmap``s for instant fullscreen launch,
clickable bottom segmented progress bar, floating auto-hide HUD, end-of-story
Replay overlay, and lazy ``PySide6.QtMultimedia`` looping background music with
instant hot-swap and full Windows file-handle release on cleanup.
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

LIVE_STORY_MAX_DIM: dict[str, tuple[int, int]] = {
    "widescreen": (1280, 720),
    "portrait": (720, 900),
    "story": (640, 1138),
}

_ASPECT_RATIOS: dict[str, tuple[float, float]] = {
    "widescreen": (16.0, 9.0),
    "portrait": (4.0, 5.0),
    "story": (9.0, 16.0),
}

_TRANS_S = 0.45
_OPEN_FADE_S = 0.50
_CLOSE_FADE_S = 0.45


def make_story_hud_icon(kind: str, color: str = "#F8FAFC", size: int = 16) -> QIcon:
    """Draw a crisp 2x HiDPI vector icon for story player HUD controls."""
    dpr = 2.0
    px = max(16, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(size)
    col = QColor(color)
    stroke = QPen(col, max(1.4, s * 0.115))
    stroke.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroke.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    if kind == "prev":
        p.setPen(stroke)
        p.drawPolyline(QPolygonF([QPointF(s * 0.62, s * 0.22), QPointF(s * 0.34, s * 0.50), QPointF(s * 0.62, s * 0.78)]))
    elif kind == "next":
        p.setPen(stroke)
        p.drawPolyline(QPolygonF([QPointF(s * 0.38, s * 0.22), QPointF(s * 0.66, s * 0.50), QPointF(s * 0.38, s * 0.78)]))
    elif kind == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(s * 0.30, s * 0.18), QPointF(s * 0.80, s * 0.50), QPointF(s * 0.30, s * 0.82)]))
    elif kind == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        bw = s * 0.20
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.20, bw, s * 0.60), 1.2, 1.2)
        p.drawRoundedRect(QRectF(s * 0.56, s * 0.20, bw, s * 0.60), 1.2, 1.2)
    elif kind in ("sound_on", "sound_off"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(s * 0.14, s * 0.38),
                    QPointF(s * 0.32, s * 0.38),
                    QPointF(s * 0.52, s * 0.20),
                    QPointF(s * 0.52, s * 0.80),
                    QPointF(s * 0.32, s * 0.62),
                    QPointF(s * 0.14, s * 0.62),
                ]
            )
        )
        p.setPen(stroke)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "sound_on":
            p.drawArc(QRectF(s * 0.44, s * 0.33, s * 0.26, s * 0.34), -55 * 16, 110 * 16)
            p.drawArc(QRectF(s * 0.42, s * 0.20, s * 0.44, s * 0.60), -52 * 16, 104 * 16)
        else:
            p.drawLine(QPointF(s * 0.64, s * 0.36), QPointF(s * 0.88, s * 0.64))
            p.drawLine(QPointF(s * 0.88, s * 0.36), QPointF(s * 0.64, s * 0.64))
    elif kind == "fullscreen":
        p.setPen(stroke)
        m = s * 0.18
        ln = s * 0.22
        p.drawPolyline(QPolygonF([QPointF(m, m + ln), QPointF(m, m), QPointF(m + ln, m)]))
        p.drawPolyline(QPolygonF([QPointF(s - m - ln, m), QPointF(s - m, m), QPointF(s - m, m + ln)]))
        p.drawPolyline(QPolygonF([QPointF(m, s - m - ln), QPointF(m, s - m), QPointF(m + ln, s - m)]))
        p.drawPolyline(QPolygonF([QPointF(s - m - ln, s - m), QPointF(s - m, s - m), QPointF(s - m, s - m - ln)]))
    elif kind == "exit_fullscreen":
        p.setPen(stroke)
        a = s * 0.16
        b = s * 0.38
        p.drawPolyline(QPolygonF([QPointF(a, b), QPointF(b, b), QPointF(b, a)]))
        p.drawPolyline(QPolygonF([QPointF(s - b, a), QPointF(s - b, b), QPointF(s - a, b)]))
        p.drawPolyline(QPolygonF([QPointF(a, s - b), QPointF(b, s - b), QPointF(b, s - a)]))
        p.drawPolyline(QPolygonF([QPointF(s - b, s - a), QPointF(s - b, s - b), QPointF(s - a, s - b)]))

    p.end()
    return QIcon(pm)


def _clamp01(t: float) -> float:
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def _smoothstep(t: float) -> float:
    c = _clamp01(t)
    return c * c * (3.0 - 2.0 * c)


def _ease_out_cubic(t: float) -> float:
    u = 1.0 - _clamp01(t)
    return 1.0 - u * u * u


def _ease_out_back(t: float) -> float:
    c = _clamp01(t)
    c1 = 1.70158
    c3 = c1 + 1.0
    u = c - 1.0
    return 1.0 + c3 * u * u * u + c1 * u * u


def _prepare_scene_for_gui(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert raw QImage scene dicts to shared QPixmap dicts once on the GUI thread."""
    if "bg_pm" in raw and isinstance(raw["bg_pm"], QPixmap):
        return raw
    bg_qimg = raw.get("bg_qimg")
    bg_pm = QPixmap.fromImage(bg_qimg) if isinstance(bg_qimg, QImage) and not bg_qimg.isNull() else QPixmap()
    layers: list[dict[str, Any]] = []
    max_settle = 0.0
    for ly in raw.get("layers", []):
        if "pm" in ly and isinstance(ly["pm"], QPixmap):
            pm = ly["pm"]
        else:
            qimg = ly.get("qimg")
            pm = QPixmap.fromImage(qimg) if isinstance(qimg, QImage) and not qimg.isNull() else QPixmap()
        if pm.isNull():
            continue
        enter_at = float(ly.get("enter_at_s", 0.0))
        enter_dur = max(0.05, float(ly.get("enter_dur_s", 0.5)))
        max_settle = max(max_settle, enter_at + enter_dur)
        layers.append(
            {
                "pm": pm,
                "x": float(ly.get("x", 0.0)),
                "y": float(ly.get("y", 0.0)),
                "w": float(ly.get("w", pm.width())),
                "h": float(ly.get("h", pm.height())),
                "enter_at_s": enter_at,
                "enter_dur_s": enter_dur,
                "motion_kind": str(ly.get("motion_kind", "fade")),
                "origin_x": ly.get("origin_x"),
                "origin_y": ly.get("origin_y"),
                "start_angle": float(ly.get("start_angle", 0.0)),
            }
        )
    return {
        "id": str(raw.get("id", "")),
        "title": str(raw.get("title", "")),
        "w": max(1, int(raw.get("w", bg_pm.width() or 1280))),
        "h": max(1, int(raw.get("h", bg_pm.height() or 720))),
        "duration_s": max(2.0, float(raw.get("duration_s", 4.0))),
        "bg_pm": bg_pm,
        "amb1": str(raw.get("amb1", "#1E293B")),
        "amb2": str(raw.get("amb2", "#334155")),
        "shake_at_s": raw.get("shake_at_s"),
        "layers": layers,
        "last_settle_s": max_settle,
    }


class YearInReviewStoryPlayer(QWidget):
    """Double-buffered native Qt 60 FPS story player matching MP4 choreography."""

    slide_changed = Signal(str)
    fullscreen_requested = Signal()
    exit_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        is_fullscreen: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._is_fullscreen = bool(is_fullscreen)

        self._scenes: list[dict[str, Any]] = []
        self._settled_cache: dict[int, QPixmap] = {}
        self._scene_buf: QPixmap = QPixmap()
        self._prev_buf: QPixmap = QPixmap()
        self._scene_w: int = 1280
        self._scene_h: int = 720
        self._aspect_id: str = "widescreen"
        self._year_label: str = ""

        self._index: int = 0
        self._initial_index: int = 0
        self._paused: bool = False
        self._ended: bool = False
        self._has_started: bool = False
        self._in_transition: bool = False
        self._trans_elapsed_s: float = 0.0
        self._elapsed_s: float = 0.0
        self._open_fade_s: float = 0.0
        self._last_tick_mono: float | None = None
        self._stage_rect: QRectF = QRectF()
        self._seg_rects: list[QRectF] = []

        # Lazy QtMultimedia music state
        self._music_path: Path | None = None
        self._music_player: Any = None
        self._audio_output: Any = None
        self._muted: bool = False
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(45)
        self._fade_timer.timeout.connect(self._on_audio_fade_tick)

        self._tick_timer = QTimer(self)
        self._tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)

        self._hud_hide_timer = QTimer(self)
        self._hud_hide_timer.setSingleShot(True)
        self._hud_hide_timer.setInterval(2200)
        self._hud_hide_timer.timeout.connect(self._hide_hud)

        self._build_overlay_ui()

    def _build_overlay_ui(self) -> None:
        # Floating translucent HUD pill
        self._hud = QFrame(self)
        self._hud.setObjectName("StoryHudPill")
        self._hud.setStyleSheet(
            "QFrame#StoryHudPill { background-color: rgba(12, 16, 26, 226); "
            "border: 1px solid rgba(255, 255, 255, 48); border-radius: 19px; }"
            "QFrame#StoryHudPill QPushButton { background-color: rgba(30, 41, 59, 214); "
            "color: #F8FAFC; border: 1px solid rgba(255, 255, 255, 44); border-radius: 14px; "
            "padding: 0px; }"
            "QFrame#StoryHudPill QPushButton:hover { background-color: #2563EB; border-color: #60A5FA; }"
            "QFrame#StoryHudPill QLabel { color: #F8FAFC; background: transparent; border: none; "
            "font-size: 9pt; font-weight: 600; padding: 0 6px; }"
        )
        hl = QHBoxLayout(self._hud)
        hl.setContentsMargins(7, 5, 7, 5)
        hl.setSpacing(5)

        def _make_hud_btn(icon_kind: str, tip: str) -> QPushButton:
            b = QPushButton("", self._hud)
            b.setFixedSize(28, 28)
            b.setIcon(make_story_hud_icon(icon_kind, "#F8FAFC", 15))
            b.setIconSize(QSize(15, 15))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            return b

        self.btn_prev = _make_hud_btn("prev", "Previous slide (Left Arrow)")
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        hl.addWidget(self.btn_prev)

        self.btn_play = _make_hud_btn("pause", "Pause (Space)")
        self.btn_play.clicked.connect(self.toggle_pause)
        hl.addWidget(self.btn_play)

        self.btn_next = _make_hud_btn("next", "Next slide (Right Arrow)")
        self.btn_next.clicked.connect(lambda: self.step(1))
        hl.addWidget(self.btn_next)

        self._raw_info_text = ""
        self.lbl_info = QLabel("", self._hud)
        hl.addWidget(self.lbl_info)

        self.btn_mute = _make_hud_btn("sound_on", "Mute (M)")
        self.btn_mute.clicked.connect(self.toggle_mute)
        self.btn_mute.hide()
        hl.addWidget(self.btn_mute)

        fs_kind = "exit_fullscreen" if self._is_fullscreen else "fullscreen"
        fs_tip = "Exit Fullscreen (Esc / F)" if self._is_fullscreen else "Fullscreen (F)"
        self.btn_fs = _make_hud_btn(fs_kind, fs_tip)
        self.btn_fs.clicked.connect(self._on_fs_clicked)
        hl.addWidget(self.btn_fs)
        self._hud.hide()

        # End-of-story Replay curtain
        self._replay = QFrame(self)
        self._replay.setStyleSheet(
            "QFrame { background-color: rgba(8, 10, 14, 218); border: none; }"
            "QLabel { color: #F8FAFC; background: transparent; border: none; }"
            "QPushButton { background-color: #FFFFFF; color: #0F172A; border: none; "
            "border-radius: 20px; padding: 10px 26px; font-size: 11pt; font-weight: 700; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
        )
        rl = QVBoxLayout(self._replay)
        rl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rl.setSpacing(12)
        self._lbl_replay_title = QLabel("Year in Review", self._replay)
        self._lbl_replay_title.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        self._lbl_replay_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rl.addWidget(self._lbl_replay_title)

        self._lbl_replay_meta = QLabel("", self._replay)
        self._lbl_replay_meta.setFont(QFont("Segoe UI", 10))
        self._lbl_replay_meta.setStyleSheet("color: rgba(248, 250, 252, 192);")
        self._lbl_replay_meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rl.addWidget(self._lbl_replay_meta)

        self.btn_replay = QPushButton("Replay Story", self._replay)
        self.btn_replay.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_replay.clicked.connect(self.replay)
        rl.addWidget(self.btn_replay, 0, Qt.AlignmentFlag.AlignHCenter)
        self._replay.hide()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def has_scenes(self) -> bool:
        return bool(self._scenes)

    def prepared_scenes(self) -> list[dict[str, Any]]:
        """Return prepared QPixmap-backed scenes for instant zero-copy fullscreen handoff."""
        return self._scenes

    def current_index(self) -> int:
        return self._index

    def current_slide_id(self) -> str:
        if 0 <= self._index < len(self._scenes):
            return self._scenes[self._index]["id"]
        return ""

    def _sync_play_btn(self) -> None:
        self.btn_play.setIcon(make_story_hud_icon("play" if self._paused else "pause", "#F8FAFC", 15))
        tip = "Play (Space)" if self._paused else "Pause (Space)"
        self.btn_play.setToolTip(tip)
        self.btn_play.setAccessibleName(tip)

    def _sync_mute_btn(self) -> None:
        self.btn_mute.setIcon(make_story_hud_icon("sound_off" if self._muted else "sound_on", "#F8FAFC", 15))
        tip = "Unmute (M)" if self._muted else "Mute (M)"
        self.btn_mute.setToolTip(tip)
        self.btn_mute.setAccessibleName(tip)

    def set_scenes(
        self,
        scenes: list[dict[str, Any]],
        *,
        aspect_id: str = "widescreen",
        year_label: str = "",
        start_index: int = 0,
        auto_play: bool = True,
    ) -> None:
        self._scenes = [_prepare_scene_for_gui(s) for s in scenes if s]
        self._settled_cache.clear()
        self._aspect_id = aspect_id if aspect_id in _ASPECT_RATIOS else "widescreen"
        self._year_label = year_label or "Year in Review"
        if not self._scenes:
            self._tick_timer.stop()
            self._hud.hide()
            self._replay.hide()
            self.update()
            return

        self._scene_w = int(self._scenes[0]["w"])
        self._scene_h = int(self._scenes[0]["h"])
        self._scene_buf = QPixmap(self._scene_w, self._scene_h)
        self._scene_buf.fill(QColor("#080A0C"))
        self._prev_buf = QPixmap(self._scene_w, self._scene_h)
        self._prev_buf.fill(QColor("#080A0C"))

        self._lbl_replay_title.setText(f"{self._year_label} — Year in Review")
        n = len(self._scenes)
        self._lbl_replay_meta.setText(f"{n} chapter" if n == 1 else f"{n} chapters")

        self._initial_index = max(0, min(len(self._scenes) - 1, int(start_index)))
        self._index = self._initial_index
        self._has_started = False
        self._ended = False
        self._in_transition = False
        self._open_fade_s = 0.0
        self._paused = not bool(auto_play)
        self._sync_play_btn()
        self._replay.hide()
        self._layout_overlays()
        self.go_to(self._initial_index, transition=False)

    def go_to(self, target_idx: int, *, transition: bool = True) -> None:
        if not self._scenes:
            return
        next_idx = int(target_idx) % len(self._scenes)
        is_cut = bool(transition and self._has_started and next_idx != self._index)
        if is_cut and not self._prev_buf.isNull():
            self._render_composited_to_pixmap(self._prev_buf)
            self._in_transition = True
            self._trans_elapsed_s = 0.0
        else:
            self._in_transition = False
            self._trans_elapsed_s = 0.0

        self._has_started = True
        self._ended = False
        self._replay.hide()
        self._index = next_idx
        self._elapsed_s = 0.0
        self._last_tick_mono = time.monotonic()

        sc = self._scenes[self._index]
        self._raw_info_text = f"{self._index + 1} / {len(self._scenes)} — {sc['title']}"
        self.lbl_info.setText(self._raw_info_text)
        self._layout_overlays()
        self._show_hud()
        self.slide_changed.emit(sc["id"])

        if not self._paused:
            self._start_audio()
            if not self._tick_timer.isActive():
                self._tick_timer.start()
        self.update()

    def step(self, delta: int) -> None:
        if self._scenes:
            self.go_to(self._index + int(delta), transition=True)

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        self._sync_play_btn()
        if self._paused:
            self._tick_timer.stop()
            self._last_tick_mono = None
            self._pause_audio()
            self._show_hud()
        else:
            if self._ended:
                self.replay()
                return
            self._last_tick_mono = time.monotonic()
            self._start_audio()
            if self._scenes and not self._tick_timer.isActive():
                self._tick_timer.start()
            self._show_hud()

    def toggle_pause(self) -> None:
        self.set_paused(not self._paused)

    def replay(self) -> None:
        self._paused = False
        self._ended = False
        self._open_fade_s = 0.0
        self._sync_play_btn()
        self._rewind_audio()
        self.go_to(0, transition=False)

    def set_music_path(self, path: str | Path | None) -> None:
        """Hot-swap or clear background music instantly without touching any slide sprites."""
        self._fade_timer.stop()
        new_path = Path(path) if path else None
        if new_path is not None and not new_path.is_file():
            new_path = None
        if new_path == self._music_path:
            return
        self._music_path = new_path
        if new_path is None:
            self._release_audio()
            self.btn_mute.hide()
            self._layout_overlays()
            return

        # Lazy-import QtMultimedia only when a soundtrack is actually selected
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            if self._music_player is None:
                self._audio_output = QAudioOutput(self)
                self._music_player = QMediaPlayer(self)
                self._music_player.setAudioOutput(self._audio_output)
                self._music_player.setLoops(QMediaPlayer.Loops.Infinite)
            self._audio_output.setVolume(0.0 if self._muted else 0.72)
            self._music_player.setSource(QUrl.fromLocalFile(str(new_path.resolve())))
            self._sync_mute_btn()
            self.btn_mute.show()
            self._layout_overlays()
            if not self._paused and not self._ended and self._scenes:
                self._music_player.play()
        except Exception:
            self._release_audio()
            self.btn_mute.hide()
            self._layout_overlays()

    def toggle_mute(self) -> None:
        self._muted = not self._muted
        if self._audio_output is not None:
            self._audio_output.setVolume(0.0 if self._muted else 0.72)
        self._sync_mute_btn()

    def cleanup(self) -> None:
        self._tick_timer.stop()
        self._hud_hide_timer.stop()
        self._fade_timer.stop()
        self._release_audio()
        self._settled_cache.clear()

    # ------------------------------------------------------------------
    # Audio Helpers (strictly lazy QtMultimedia)
    # ------------------------------------------------------------------

    def _start_audio(self) -> None:
        self._fade_timer.stop()
        if self._music_player is None or self._music_path is None:
            return
        try:
            if self._audio_output is not None:
                self._audio_output.setVolume(0.0 if self._muted else 0.72)
            self._music_player.play()
        except Exception:
            pass

    def _pause_audio(self) -> None:
        self._fade_timer.stop()
        if self._music_player is None:
            return
        try:
            self._music_player.pause()
        except Exception:
            pass

    def _rewind_audio(self) -> None:
        self._fade_timer.stop()
        if self._music_player is None:
            return
        try:
            self._music_player.setPosition(0)
            if self._audio_output is not None:
                self._audio_output.setVolume(0.0 if self._muted else 0.72)
        except Exception:
            pass

    def _fade_out_audio(self) -> None:
        if self._music_player is None or self._audio_output is None or self._muted:
            return
        self._fade_timer.start()

    def _on_audio_fade_tick(self) -> None:
        if self._audio_output is None or self._music_player is None:
            self._fade_timer.stop()
            return
        vol = max(0.0, float(self._audio_output.volume()) - 0.05)
        self._audio_output.setVolume(vol)
        if vol <= 0.005:
            self._fade_timer.stop()
            try:
                self._music_player.pause()
                self._audio_output.setVolume(0.0 if self._muted else 0.72)
            except Exception:
                pass

    def _release_audio(self) -> None:
        p = self._music_player
        ao = self._audio_output
        self._music_player = None
        self._audio_output = None
        if p is not None:
            try:
                p.stop()
                p.setSource(QUrl())
                p.deleteLater()
            except Exception:
                pass
        if ao is not None:
            try:
                ao.deleteLater()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Overlays & Timing
    # ------------------------------------------------------------------

    def _on_fs_clicked(self) -> None:
        if self._is_fullscreen:
            self.exit_requested.emit()
        else:
            self.fullscreen_requested.emit()

    def _show_hud(self) -> None:
        if not self._scenes:
            return
        self._layout_overlays()
        self._hud.show()
        self._hud.raise_()
        if not self._paused and not self._ended:
            self._hud_hide_timer.start()
        else:
            self._hud_hide_timer.stop()

    def _hide_hud(self) -> None:
        if not self._paused and not self._ended:
            self._hud.hide()

    def _compute_stage_rect(self) -> QRectF:
        pad = 0.0 if self._is_fullscreen else 10.0
        aw = max(120.0, float(self.width()) - pad * 2.0)
        ah = max(120.0, float(self.height()) - pad * 2.0)
        rw, rh = _ASPECT_RATIOS.get(self._aspect_id, (16.0, 9.0))
        ratio = rw / rh
        w = aw
        h = w / ratio
        if h > ah:
            h = ah
            w = h * ratio
        x = (float(self.width()) - w) * 0.5
        y = (float(self.height()) - h) * 0.5
        return QRectF(x, y, w, h)

    def _layout_overlays(self) -> None:
        self._stage_rect = self._compute_stage_rect()
        sr = self._stage_rect
        self._replay.setGeometry(int(round(sr.x())), int(round(sr.y())), int(round(sr.width())), int(round(sr.height())))

        n_vis_btns = 4 + (0 if self.btn_mute.isHidden() else 1)
        buttons_w = 14 + n_vis_btns * 28 + (n_vis_btns - 1) * 5
        avail_info_w = max(0, int(sr.width()) - 28 - buttons_w)
        if self._scenes and avail_info_w >= 110:
            fm = QFontMetrics(self.lbl_info.font())
            cap_w = min(230, avail_info_w)
            elided = fm.elidedText(self._raw_info_text, Qt.TextElideMode.ElideRight, max(40, cap_w - 14))
            self.lbl_info.setText(elided)
            self.lbl_info.show()
        elif self._scenes and avail_info_w >= 46:
            self.lbl_info.setText(f"{self._index + 1}/{len(self._scenes)}")
            self.lbl_info.show()
        else:
            self.lbl_info.hide()

        self._hud.adjustSize()
        hw = min(max(buttons_w, int(sr.width() - 16)), self._hud.sizeHint().width())
        hh = max(38, self._hud.sizeHint().height())
        hx = int(round(sr.center().x() - hw * 0.5))
        hy = int(round(sr.bottom() - hh - 28))
        self._hud.setGeometry(hx, hy, hw, hh)

    def _on_tick(self) -> None:
        if self._paused or self._ended or not self._scenes:
            self._tick_timer.stop()
            return
        now = time.monotonic()
        if self._last_tick_mono is None:
            self._last_tick_mono = now
        dt = max(0.0, min(0.10, now - self._last_tick_mono))
        self._last_tick_mono = now

        if self._in_transition:
            self._trans_elapsed_s += dt
            if self._trans_elapsed_s >= _TRANS_S:
                self._in_transition = False
                self._elapsed_s = 0.0
        else:
            if self._index == self._initial_index and self._open_fade_s < _OPEN_FADE_S:
                self._open_fade_s += dt
            self._elapsed_s += dt
            dur = float(self._scenes[self._index]["duration_s"])
            if self._elapsed_s >= dur:
                if self._index + 1 < len(self._scenes):
                    self.go_to(self._index + 1, transition=True)
                    return
                self._ended = True
                self._tick_timer.stop()
                self._fade_out_audio()
                self._replay.show()
                self._replay.raise_()
                self._show_hud()
                self.update()
                return
        self.update()

    # ------------------------------------------------------------------
    # Frame Compositor (100% Double-Buffered Native QPainter)
    # ------------------------------------------------------------------

    def _draw_scene_layers(self, p: QPainter, sc: dict[str, Any], local_t_s: float) -> None:
        sw, sh = float(sc["w"]), float(sc["h"])
        bg_pm: QPixmap = sc["bg_pm"]
        if not bg_pm.isNull():
            p.drawPixmap(QRectF(0, 0, sw, sh), bg_pm, QRectF(0, 0, bg_pm.width(), bg_pm.height()))
        else:
            p.fillRect(QRectF(0, 0, sw, sh), QColor("#080A0C"))

        for ly in sc["layers"]:
            enter_at = ly["enter_at_s"]
            if local_t_s < enter_at:
                continue
            pm: QPixmap = ly["pm"]
            raw_p = (local_t_s - enter_at) / ly["enter_dur_s"]
            x, y, w, h = ly["x"], ly["y"], ly["w"], ly["h"]
            if raw_p >= 1.0:
                p.setOpacity(1.0)
                p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
                continue

            kind = ly["motion_kind"]
            if kind == "rise_mask":
                ep = _ease_out_cubic(raw_p)
                vis_frac = max(1.0 / max(1.0, pm.height()), ep)
                src_h = pm.height() * vis_frac
                dst_h = h * vis_frac
                dy = (1.0 - ep) * h * 0.40
                p.setOpacity(min(1.0, raw_p * 2.2))
                p.drawPixmap(QRectF(x, y + dy, w, dst_h), pm, QRectF(0, 0, pm.width(), src_h))
            elif kind == "grow_up":
                ep = _ease_out_cubic(raw_p)
                sy_cur = max(0.03, ep)
                bottom_y = y + h
                p.save()
                p.setOpacity(min(1.0, raw_p * 2.5))
                p.translate(x + w * 0.5, bottom_y - (h * sy_cur) * 0.5)
                p.scale(1.0, sy_cur)
                p.drawPixmap(QRectF(-w * 0.5, -h * 0.5, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
                p.restore()
            elif kind == "pop_spring":
                sc_p = 0.72 + 0.28 * _ease_out_back(raw_p)
                p.save()
                p.setOpacity(min(1.0, raw_p * 2.8))
                p.translate(x + w * 0.5, y + h * 0.5)
                p.scale(sc_p, sc_p)
                p.drawPixmap(QRectF(-w * 0.5, -h * 0.5, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
                p.restore()
            elif kind == "fan_card":
                ep = _ease_out_back(raw_p)
                p_cl = _clamp01(raw_p)
                ox = float(ly["origin_x"]) if ly["origin_x"] is not None else (sw - w) * 0.5
                oy = float(ly["origin_y"]) if ly["origin_y"] is not None else (sh - h) * 0.5
                cx = ox + (x - ox) * ep + w * 0.5
                cy = oy + (y - oy) * ep + h * 0.5
                sc_p = 0.58 + 0.42 * min(1.06, ep)
                ang = ly["start_angle"] * (1.0 - _ease_out_cubic(p_cl))
                p.save()
                p.setOpacity(min(1.0, raw_p * 2.6))
                p.translate(cx, cy)
                p.rotate(ang)
                p.scale(sc_p, sc_p)
                p.drawPixmap(QRectF(-w * 0.5, -h * 0.5, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
                p.restore()
            elif kind == "slide_up":
                ep = _ease_out_cubic(raw_p)
                dy = (1.0 - ep) * max(26.0, sh * 0.055)
                p.setOpacity(min(1.0, raw_p * 2.0))
                p.drawPixmap(QRectF(x, y + dy, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
            elif kind == "slide_right":
                ep = _ease_out_cubic(raw_p)
                dx = -(1.0 - ep) * max(40.0, sw * 0.07)
                p.setOpacity(min(1.0, raw_p * 2.1))
                p.drawPixmap(QRectF(x + dx, y, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
            elif kind == "slide_left":
                ep = _ease_out_cubic(raw_p)
                dx = (1.0 - ep) * max(40.0, sw * 0.07)
                p.setOpacity(min(1.0, raw_p * 2.1))
                p.drawPixmap(QRectF(x + dx, y, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
            elif kind == "wipe_right":
                ep = _ease_out_cubic(raw_p)
                vis_frac = max(1.0 / max(1.0, pm.width()), ep)
                src_w = pm.width() * vis_frac
                dst_w = w * vis_frac
                p.setOpacity(1.0)
                p.drawPixmap(QRectF(x, y, dst_w, h), pm, QRectF(0, 0, src_w, pm.height()))
            else:
                p.setOpacity(_smoothstep(raw_p))
                p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(0, 0, pm.width(), pm.height()))
        p.setOpacity(1.0)

    def _get_settled_pixmap(self, idx: int) -> QPixmap:
        cached = self._settled_cache.get(idx)
        if cached is not None:
            return cached
        sc = self._scenes[idx]
        pm = QPixmap(sc["w"], sc["h"])
        pm.fill(QColor("#080A0C"))
        bp = QPainter(pm)
        bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self._draw_scene_layers(bp, sc, sc["duration_s"])
        bp.end()
        self._settled_cache[idx] = pm
        return pm

    def _blit_camera(self, p: QPainter, src: QPixmap, dst: QRectF, zoom: float, sx: float, sy: float) -> None:
        z = max(1.0, zoom)
        p.save()
        scale_x = dst.width() / max(1.0, float(src.width()))
        scale_y = dst.height() / max(1.0, float(src.height()))
        p.translate(dst.center().x() - sx * scale_x, dst.center().y() - sy * scale_y)
        p.scale(z, z)
        p.drawPixmap(
            QRectF(-dst.width() * 0.5, -dst.height() * 0.5, dst.width(), dst.height()),
            src,
            QRectF(0, 0, src.width(), src.height()),
        )
        p.restore()

    def _render_composited_to_pixmap(self, target: QPixmap) -> None:
        if not self._scenes or target.isNull():
            return
        sc = self._scenes[self._index]
        dur = float(sc["duration_s"])
        prog = _clamp01(self._elapsed_s / dur)
        zoom = 1.0 + 0.038 * prog
        tp = QPainter(target)
        tp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        tp.fillRect(QRectF(0, 0, target.width(), target.height()), QColor("#080A0C"))
        if self._elapsed_s > sc["last_settle_s"] + 0.04:
            src = self._get_settled_pixmap(self._index)
        else:
            bp = QPainter(self._scene_buf)
            bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            self._draw_scene_layers(bp, sc, self._elapsed_s)
            bp.end()
            src = self._scene_buf
        self._blit_camera(tp, src, QRectF(0, 0, target.width(), target.height()), zoom, 0.0, 0.0)
        tp.end()

    def _paint_ambient(self, p: QPainter, amb1: str, amb2: str) -> None:
        w, h = float(self.width()), float(self.height())
        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0.0, QColor("#090C12"))
        base.setColorAt(0.55, QColor("#0D111A"))
        base.setColorAt(1.0, QColor("#080A0F"))
        p.fillRect(self.rect(), base)

        c1 = QColor(amb1)
        c1.setAlpha(72)
        g1 = QRadialGradient(w * 0.22, h * 0.18, max(w, h) * 0.65)
        g1.setColorAt(0.0, c1)
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g1)

        c2 = QColor(amb2)
        c2.setAlpha(68)
        g2 = QRadialGradient(w * 0.80, h * 0.84, max(w, h) * 0.65)
        g2.setColorAt(0.0, c2)
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g2)

    def _paint_progress_bar(self, p: QPainter, sr: QRectF) -> None:
        n = len(self._scenes)
        self._seg_rects = []
        if n <= 0:
            return
        # Subtle bottom legibility gradient
        grad_h = max(34.0, sr.height() * 0.075)
        bg = QLinearGradient(0, sr.bottom() - grad_h, 0, sr.bottom())
        bg.setColorAt(0.0, QColor(7, 9, 13, 0))
        bg.setColorAt(1.0, QColor(7, 9, 13, 148))
        p.fillRect(QRectF(sr.x(), sr.bottom() - grad_h, sr.width(), grad_h), bg)

        margin = max(14.0, sr.width() * 0.024)
        gap = 6.0
        bar_h = 3.5
        y = sr.bottom() - 13.0 - bar_h
        avail = max(10.0, sr.width() - margin * 2.0 - gap * (n - 1))
        seg_w = avail / float(n)
        cur_p = 0.0 if self._in_transition else _clamp01(self._elapsed_s / float(self._scenes[self._index]["duration_s"]))

        for i in range(n):
            sx = sr.x() + margin + i * (seg_w + gap)
            r_track = QRectF(sx, y, seg_w, bar_h)
            self._seg_rects.append(QRectF(sx, y - 12.0, seg_w, bar_h + 22.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 78))
            p.drawRoundedRect(r_track, 2.0, 2.0)

            frac = 1.0 if (self._ended or i < self._index) else (cur_p if i == self._index else 0.0)
            if frac > 0.002:
                p.setBrush(QColor(255, 255, 255, 245))
                p.drawRoundedRect(QRectF(sx, y, seg_w * frac, bar_h), 2.0, 2.0)

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if not self._scenes:
            p.fillRect(self.rect(), QColor("#080A0C"))
            p.end()
            return

        sc = self._scenes[self._index]
        self._paint_ambient(p, sc["amb1"], sc["amb2"])

        sr = self._compute_stage_rect()
        self._stage_rect = sr

        p.save()
        if not self._is_fullscreen:
            clip = QPainterPath()
            clip.addRoundedRect(sr, 12.0, 12.0)
            p.setClipPath(clip)
        else:
            p.setClipRect(sr)

        p.fillRect(sr, QColor("#080A0C"))

        if self._in_transition:
            e = _smoothstep(self._trans_elapsed_s / _TRANS_S)
            if not self._prev_buf.isNull():
                self._blit_camera(p, self._prev_buf, sr, 1.0 + 0.055 * e, 0.0, 0.0)
            next_bg: QPixmap = sc["bg_pm"]
            if not next_bg.isNull():
                p.setOpacity(e)
                p.drawPixmap(sr, next_bg, QRectF(0, 0, next_bg.width(), next_bg.height()))
                p.setOpacity(1.0)
        else:
            dur = float(sc["duration_s"])
            prog = _clamp01(self._elapsed_s / dur)
            zoom = 1.0 + 0.038 * prog
            sx = sy = 0.0
            shake_at = sc.get("shake_at_s")
            if isinstance(shake_at, (int, float)):
                dt_sh = self._elapsed_s - float(shake_at)
                if 0.0 <= dt_sh <= 0.30:
                    decay = (1.0 - dt_sh / 0.30) ** 2
                    amp = max(6.0, float(sc["w"]) * 0.011) * decay
                    sx = math.sin(dt_sh * 58.0) * amp
                    sy = math.cos(dt_sh * 47.0) * amp * 0.6
                    zoom += 0.012 * decay

            if self._elapsed_s > sc["last_settle_s"] + 0.04:
                src = self._get_settled_pixmap(self._index)
            else:
                bp = QPainter(self._scene_buf)
                bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                self._draw_scene_layers(bp, sc, self._elapsed_s)
                bp.end()
                src = self._scene_buf
            self._blit_camera(p, src, sr, zoom, sx, sy)

            if self._index == self._initial_index and self._open_fade_s < _OPEN_FADE_S:
                a_open = 1.0 - _smoothstep(self._open_fade_s / _OPEN_FADE_S)
                if a_open > 0.005:
                    p.fillRect(sr, QColor(8, 10, 12, int(round(a_open * 255.0))))

            if self._index == len(self._scenes) - 1 and not self._ended:
                rem = dur - self._elapsed_s
                if rem < _CLOSE_FADE_S:
                    a_close = 1.0 - _smoothstep(rem / _CLOSE_FADE_S)
                    if a_close > 0.005:
                        p.fillRect(sr, QColor(8, 10, 12, int(round(a_close * 255.0))))

        self._paint_progress_bar(p, sr)
        p.restore()
        p.end()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._layout_overlays()

    def mouseMoveEvent(self, event: Any) -> None:
        self._show_hud()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._scenes:
            pos = event.position()
            for i, seg in enumerate(self._seg_rects):
                if seg.contains(pos):
                    self.go_to(i, transition=True)
                    event.accept()
                    return
            if not self._ended and self._stage_rect.contains(pos):
                rel_x = pos.x() - self._stage_rect.x()
                self.step(-1 if rel_x < self._stage_rect.width() * 0.25 else 1)
                event.accept()
                return
        super().mousePressEvent(event)


class YearInReviewFullscreenStoryDialog(QDialog):
    """Frameless fullscreen host reusing shared QPixmap scenes with 0 ms launch."""

    def __init__(
        self,
        scenes: list[dict[str, Any]],
        *,
        aspect_id: str = "widescreen",
        year_label: str = "",
        start_index: int = 0,
        music_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #080A0C; }")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.player = YearInReviewStoryPlayer(self, is_fullscreen=True)
        self.player.exit_requested.connect(self.accept)
        lay.addWidget(self.player, 1)

        self._sc_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._sc_esc.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_esc.activated.connect(self.accept)

        self._sc_f = QShortcut(QKeySequence(Qt.Key.Key_F), self)
        self._sc_f.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_f.activated.connect(self.accept)

        self.player.set_scenes(
            scenes,
            aspect_id=aspect_id,
            year_label=year_label,
            start_index=start_index,
            auto_play=True,
        )
        if music_path is not None:
            self.player.set_music_path(music_path)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        k = event.key()
        if k in (Qt.Key.Key_Escape, Qt.Key.Key_F):
            self.accept()
            event.accept()
            return
        if k == Qt.Key.Key_Space:
            self.player.toggle_pause()
            event.accept()
            return
        if k == Qt.Key.Key_Left:
            self.player.step(-1)
            event.accept()
            return
        if k == Qt.Key.Key_Right:
            self.player.step(1)
            event.accept()
            return
        if k == Qt.Key.Key_M:
            self.player.toggle_mute()
            event.accept()
            return
        super().keyPressEvent(event)

    def cleanup(self) -> None:
        self.player.cleanup()

    def closeEvent(self, event: Any) -> None:
        self.cleanup()
        super().closeEvent(event)
