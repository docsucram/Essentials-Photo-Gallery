"""
Video playback widget sizing, OS file-handle release, and diagnostics (v0.27.0).

Addresses two Windows video issues without inflating `media_viewer.py` or `main_window.py`:
1. `QMediaPlayer.stop()` keeps FFmpeg's file handle open on Windows until
   `setSource(QUrl())` is called; `HoverPreviewController` can also keep a
   background `cv2.VideoCapture` worker open briefly after hover ends.
2. `QVideoWidget`'s default `sizeHint()` expands to the video's native resolution
   (e.g. 2160x3840) on `LoadedMedia`, which with `QSizePolicy.Preferred` can
   disturb parent layouts. `BoundedVideoWidget` locks size policy to `Ignored`
   with bounded size hints and logs unexpected window/codec anomalies to
   `%LOCALAPPDATA%/EssentialsPhotoGallery/logs/video_playback.log`.
"""

from __future__ import annotations

import logging
from PIL import Image

logger = logging.getLogger(__name__)
from PySide6.QtCore import QPoint, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput
from PySide6.QtWidgets import QMenu
from src.ui.icon_provider import make_wlpg_icon

import datetime
import os
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from PySide6.QtCore import QEvent, QObject, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy

from src.utils.paths import get_logs_dir

_T = TypeVar("_T")

_VIDEO_LOG_LOCK = threading.Lock()
_MAX_VIDEO_LOG_BYTES = 512 * 1024
_TRIM_KEEP_BYTES = 256 * 1024


class BoundedVideoWidget(QVideoWidget):
    """Click/scroll-capable QVideoWidget whose sizeHint never expands to 4K video dimensions."""

    clicked = Signal()
    volumeWheelChanged = Signal(int)
    wheel_scrolled = Signal(int, int)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._wheel_event_filter: QObject | None = None
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_wheel_event_filter(self, flt: QObject | None) -> None:
        """Install *flt* on current and future dynamically spawned child widgets."""
        self._wheel_event_filter = flt
        if flt is not None:
            for child in self.findChildren(QObject):
                child.installEventFilter(flt)

    def event(self, ev: QEvent) -> bool:
        if ev.type() == QEvent.Type.ChildAdded and self._wheel_event_filter is not None:
            child = getattr(ev, "child", lambda: None)()
            if child is not None:
                child.installEventFilter(self._wheel_event_filter)
        return super().event(ev)

    def sizeHint(self) -> QSize:
        return QSize(320, 240)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 120)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        angle_y = int(event.angleDelta().y())
        pixel_y = int(event.pixelDelta().y())
        self.wheel_scrolled.emit(angle_y, pixel_y)
        if angle_y > 0 or (angle_y == 0 and pixel_y > 0):
            self.volumeWheelChanged.emit(1)
        elif angle_y < 0 or (angle_y == 0 and pixel_y < 0):
            self.volumeWheelChanged.emit(-1)
        event.accept()


_VIDEO_VOLUME_SETTINGS_KEY = "video/volume"


def install_video_wheel_filters(viewer: Any) -> None:
    """Install *viewer*'s wheel filter across video surface, transport controls, and children."""
    viewer._video_wheel_accum = 0
    vw = getattr(viewer, "video_widget", None)
    if vw is not None:
        if hasattr(vw, "set_wheel_event_filter"):
            vw.set_wheel_event_filter(viewer)
        if hasattr(vw, "wheel_scrolled") and not getattr(vw, "_wheel_scrolled_connected", False):
            vw.wheel_scrolled.connect(viewer._adjust_video_volume_by_wheel)
            vw._wheel_scrolled_connected = True
    for attr in (
        "video_container",
        "video_widget",
        "video_transport",
        "slider_position",
        "slider_volume",
        "btn_play_pause",
        "btn_volume",
        "lbl_video_time",
    ):
        w = getattr(viewer, attr, None)
        if w is not None:
            w.installEventFilter(viewer)


def is_video_wheel_target(viewer: Any, watched: QObject) -> bool:
    """Return True if *watched* is part of the video surface or transport controls."""
    vc = getattr(viewer, "video_container", None)
    if vc is None:
        return False
    if watched is vc:
        return True
    vw = getattr(viewer, "video_widget", None)
    if vw is not None and (watched is vw or (hasattr(watched, "parent") and _is_descendant_of(watched, vw))):
        return True
    direct = (
        getattr(viewer, "video_transport", None),
        getattr(viewer, "slider_position", None),
        getattr(viewer, "slider_volume", None),
        getattr(viewer, "btn_play_pause", None),
        getattr(viewer, "btn_volume", None),
        getattr(viewer, "lbl_video_time", None),
    )
    return any(watched is w for w in direct if w is not None)


def _is_descendant_of(obj: QObject, ancestor: QObject) -> bool:
    cur = obj.parent() if hasattr(obj, "parent") else None
    while cur is not None:
        if cur is ancestor:
            return True
        cur = cur.parent()
    return False


def _ensure_video_volume_hud(viewer: Any) -> QLabel | None:
    vc = getattr(viewer, "video_container", None)
    if vc is None:
        return None
    hud = getattr(viewer, "_video_volume_hud", None)
    if hud is None:
        hud = QLabel("", vc)
        hud.setObjectName("VideoVolumeHud")
        hud.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hud.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hud.hide()
        viewer._video_volume_hud = hud
    timer = getattr(viewer, "_video_volume_hud_timer", None)
    if timer is None:
        timer = QTimer(viewer)
        timer.setSingleShot(True)
        timer.timeout.connect(hud.hide)
        viewer._video_volume_hud_timer = timer
    return hud


def style_video_volume_hud(viewer: Any, tok: Any) -> None:
    """Apply active ThemeTokens stylesheet to the translucent video volume HUD pill."""
    hud = getattr(viewer, "_video_volume_hud", None)
    if hud is None:
        return
    from src.ui.media_viewer_theme import video_volume_hud_qss

    hud.setStyleSheet(video_volume_hud_qss(tok))


def _show_video_volume_hud(viewer: Any, text: str) -> None:
    hud = _ensure_video_volume_hud(viewer)
    vc = getattr(viewer, "video_container", None)
    if hud is None or vc is None:
        return
    if not hud.styleSheet():
        from src.ui.media_viewer_theme import video_volume_hud_qss
        from src.ui.theme_tokens import get_theme_tokens, is_dark_theme

        tname = getattr(viewer, "_theme_name", None) or getattr(viewer, "current_theme", "wlpg_aero")
        tok = get_theme_tokens(tname, is_dark=is_dark_theme(tname))
        hud.setStyleSheet(video_volume_hud_qss(tok))
    hud.setText(text)
    hud.adjustSize()
    transport = getattr(viewer, "video_transport", None)
    transport_h = transport.height() if (transport is not None and transport.isVisible()) else 40
    x = max(8, (vc.width() - hud.width()) // 2)
    y = max(8, vc.height() - transport_h - hud.height() - 16)
    hud.move(x, y)
    hud.raise_()
    hud.show()
    timer = getattr(viewer, "_video_volume_hud_timer", None)
    if timer is not None:
        timer.start(1100)


def adjust_video_volume_by_wheel(viewer: Any, angle_y: int, pixel_y: int = 0) -> bool:
    """Step video volume smoothly by mouse-wheel delta, auto-unmuting on scroll-up."""
    raw_delta = int(angle_y) if int(angle_y) != 0 else int(pixel_y) * 2
    if raw_delta == 0:
        return False

    accum = int(getattr(viewer, "_video_wheel_accum", 0)) + raw_delta
    if abs(accum) < 120:
        viewer._video_wheel_accum = accum
        return True

    steps = int(accum / 120)
    viewer._video_wheel_accum = accum - steps * 120
    vol_delta = steps * 5

    slider = getattr(viewer, "slider_volume", None)
    if slider is None:
        return False
    cur_val = int(slider.value())
    audio = getattr(viewer, "audio_output", None)
    is_muted = bool(audio.isMuted()) if audio is not None else False

    if is_muted and vol_delta > 0:
        if audio is not None:
            audio.setMuted(False)
        is_muted = False
        new_val = max(5, min(100, cur_val + vol_delta))
    else:
        new_val = max(0, min(100, cur_val + vol_delta))

    slider.blockSignals(True)
    slider.setValue(new_val)
    slider.blockSignals(False)

    if hasattr(viewer, "_on_volume_changed"):
        viewer._on_volume_changed(new_val)
    elif audio is not None:
        audio.setVolume(max(0.0, min(1.0, new_val / 100.0)))

    try:
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(
            _VIDEO_VOLUME_SETTINGS_KEY, new_val
        )
    except Exception:
        pass

    hud_text = "🔇 Muted" if (new_val == 0 or is_muted) else f"🔊 {new_val}%"
    _show_video_volume_hud(viewer, hud_text)
    return True


def get_video_playback_log_path(base_dir: Path | str | None = None) -> Path:
    """Return path to `%LOCALAPPDATA%/EssentialsPhotoGallery/logs/video_playback.log`."""
    if base_dir is not None:
        logs_dir = Path(base_dir) / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
    else:
        logs_dir = get_logs_dir(create=True)
    return logs_dir / "video_playback.log"


def log_video_diagnostic(
    event: str,
    details: str = "",
    *,
    base_dir: Path | str | None = None,
) -> None:
    """Append a bounded single-line timestamped entry to `video_playback.log`."""
    try:
        log_path = get_video_playback_log_path(base_dir)
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean_details = " ".join(str(details).splitlines()).strip()
        line = f"[{ts}] {event}: {clean_details}\n" if clean_details else f"[{ts}] {event}\n"
        with _VIDEO_LOG_LOCK:
            if log_path.exists() and log_path.stat().st_size > _MAX_VIDEO_LOG_BYTES:
                raw = log_path.read_bytes()[-_TRIM_KEEP_BYTES:]
                nl = raw.find(b"\n")
                if nl != -1:
                    raw = raw[nl + 1 :]
                log_path.write_bytes(raw)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def _reset_play_button_idle(viewer: Any) -> None:
    btn = getattr(viewer, "btn_play_pause", None)
    if btn is None:
        return
    try:
        from src.ui.icon_provider import make_wlpg_icon

        btn.setIcon(make_wlpg_icon("play", 16))
        btn.setToolTip("Play (Space)")
    except Exception:
        pass


def attach_video_player_diagnostics(viewer: Any, player: QMediaPlayer) -> None:
    """Log playback errors and keep play/pause state consistent when media fails or ends."""
    if player is None or getattr(player, "_video_diag_attached", False):
        return
    player._video_diag_attached = True  # type: ignore[attr-defined]

    def _on_error(error: QMediaPlayer.Error, error_str: str) -> None:
        src = player.source().toLocalFile() or player.source().toString()
        msg = error_str or getattr(error, "name", str(error))
        log_video_diagnostic("ERROR", f"src={src!r} code={error} msg={msg!r}")
        _reset_play_button_idle(viewer)
        mw = getattr(viewer, "main_window", None)
        if mw is None and hasattr(viewer, "window"):
            try:
                mw = viewer.window()
            except Exception:
                mw = None
        if mw is not None and hasattr(mw, "show_status_message"):
            try:
                mw.show_status_message(f"Could not play video: {msg}", 4500)
            except Exception:
                pass

    def _on_status(status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            src = player.source().toLocalFile() or player.source().toString()
            log_video_diagnostic("INVALID_MEDIA", f"src={src!r} err={player.errorString()!r}")
            _reset_play_button_idle(viewer)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            _reset_play_button_idle(viewer)

    player.errorOccurred.connect(_on_error)
    player.mediaStatusChanged.connect(_on_status)


def release_media_player_source(player: Any) -> bool:
    """Stop playback and clear `QMediaPlayer` source so OS/FFmpeg file locks close."""
    if player is None:
        return False
    try:
        had_source = not player.source().isEmpty()
        is_active = player.playbackState() != QMediaPlayer.PlaybackState.StoppedState
        player.stop()
        if had_source:
            player.setSource(QUrl())
        return bool(had_source or is_active)
    except Exception:
        return False


def _set_play_button_state(viewer: Any, *, playing: bool) -> None:
    btn = getattr(viewer, "btn_play_pause", None)
    if btn is None:
        return
    try:
        from src.ui.icon_provider import make_wlpg_icon

        if playing:
            btn.setIcon(make_wlpg_icon("pause", 16))
            btn.setToolTip("Pause (Space)")
        else:
            btn.setIcon(make_wlpg_icon("play", 16))
            btn.setToolTip("Play (Space)")
    except Exception:
        pass


def load_viewer_video_source(viewer: Any, file_path: Path | str) -> bool:
    """Prepare SingleMediaViewer and start playback cleanly for *file_path*."""
    viewer.media_stack.setCurrentIndex(1)
    slider = getattr(viewer, "slider_position", None)
    if slider is not None:
        slider.blockSignals(True)
        slider.setValue(0)
        slider.setRange(0, 1000)
        slider.blockSignals(False)
    lbl_time = getattr(viewer, "lbl_video_time", None)
    if lbl_time is not None:
        lbl_time.setText("00:00 / 00:00")
    mp = getattr(viewer, "media_player", None)
    if mp is not None:
        release_media_player_source(mp)
    mp = viewer._ensure_media_player()
    mp.setSource(QUrl.fromLocalFile(str(file_path)))
    mp.play()
    _set_play_button_state(viewer, playing=True)
    return True


def toggle_viewer_video_playback(viewer: Any) -> None:
    """Play/pause the viewer video, reloading source if previously stopped/released."""
    mp = viewer._ensure_media_player()
    if mp.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
        mp.pause()
        _set_play_button_state(viewer, playing=False)
        return
    if mp.source().isEmpty():
        cur_fp = getattr(viewer, "current_file_path", None)
        if getattr(viewer, "current_is_video", False) and cur_fp:
            p = Path(cur_fp)
            if p.is_file():
                mp.setSource(QUrl.fromLocalFile(str(p)))
    elif mp.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
        mp.setPosition(0)
    mp.play()
    _set_play_button_state(viewer, playing=True)


def _norm_path_set(paths: Sequence[Path | str] | None) -> set[str] | None:
    if paths is None:
        return None
    out: set[str] = set()
    for p in paths:
        if not p:
            continue
        try:
            out.add(os.path.normcase(os.path.abspath(str(p))))
        except Exception:
            out.add(os.path.normcase(str(p)))
    return out


def release_window_media_handles(
    win: Any,
    target_paths: Sequence[Path | str] | None = None,
    *,
    wait_ms: int = 600,
) -> bool:
    """Release `QMediaPlayer`, `QMovie`, and hover video worker locks held by *win*."""
    norm_targets = _norm_path_set(target_paths)
    released = False

    mv = getattr(win, "_media_viewer", None) if win is not None else None
    if mv is not None:
        mp = getattr(mv, "media_player", None)
        should_release_mp = norm_targets is None
        if not should_release_mp and norm_targets is not None:
            candidates: list[str] = []
            if mp is not None:
                try:
                    local_src = mp.source().toLocalFile()
                    if local_src:
                        candidates.append(local_src)
                except Exception:
                    pass
            cur_fp = getattr(mv, "current_file_path", None)
            if cur_fp:
                candidates.append(str(cur_fp))
            for cand in candidates:
                if os.path.normcase(os.path.abspath(cand)) in norm_targets:
                    should_release_mp = True
                    break

        if should_release_mp:
            if hasattr(mv, "release_video_source"):
                released = bool(mv.release_video_source()) or released
            else:
                released = release_media_player_source(mp) or released

        anim_movie = getattr(mv, "_anim_movie", None)
        if anim_movie is not None:
            movie_matches = norm_targets is None
            if not movie_matches and norm_targets is not None:
                try:
                    m_file = anim_movie.fileName()
                    if m_file and os.path.normcase(os.path.abspath(m_file)) in norm_targets:
                        movie_matches = True
                except Exception:
                    movie_matches = True
            if movie_matches and hasattr(mv, "_stop_animated_image"):
                mv._stop_animated_image()
                released = True

    gv = getattr(win, "grid_view", None) if win is not None else None
    hc = getattr(gv, "hover_preview_controller", None) if gv is not None else None
    if hc is not None and hasattr(hc, "release_handles"):
        released = bool(hc.release_handles(target_paths=target_paths, wait_ms=wait_ms)) or released

    if released:
        app = QApplication.instance()
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass
    return released


def release_window_media_handles_for_ids(
    win: Any,
    media_ids: Sequence[int],
    *,
    include_viewer: bool = False,
    wait_ms: int = 600,
) -> bool:
    """Resolve catalog paths for *media_ids* and release any matching open media handles."""
    if include_viewer:
        return release_window_media_handles(win, None, wait_ms=wait_ms)
    repo = getattr(win, "catalog_repo", None)
    paths: list[Path] = []
    if repo is not None:
        for mid in media_ids:
            try:
                det = repo.get_media_detail(int(mid))
                if det:
                    paths.append(Path(det["folder_path"]) / str(det["filename"]))
            except Exception:
                pass
    if not paths:
        return False
    return release_window_media_handles(win, paths, wait_ms=wait_ms)


def safe_filesystem_op_with_retry(
    fn: Callable[[], _T],
    *,
    attempts: int = 6,
    delay_s: float = 0.05,
) -> _T:
    """Retry *fn* briefly on transient Windows sharing violations (`PermissionError` / WinError 32/33)."""
    total = max(1, int(attempts))
    for idx in range(total):
        try:
            return fn()
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            is_lock = isinstance(exc, PermissionError) or winerr in (5, 32, 33)
            if not is_lock or idx == total - 1:
                raise
            app = QApplication.instance()
            if app is not None:
                try:
                    app.processEvents()
                except Exception:
                    pass
            time.sleep(delay_s)
    raise RuntimeError("Unreachable retry fallthrough")


def log_video_window_anomaly(win: Any, kind: str, detail: str = "") -> None:
    """Record unexpected window state or WinId transitions while a video viewer is active."""
    if win is None:
        return
    mv = getattr(win, "_media_viewer", None)
    stack = getattr(win, "central_stack", None)
    if (
        mv is not None
        and stack is not None
        and stack.currentWidget() is mv
        and getattr(mv, "current_is_video", False)
    ):
        log_video_diagnostic(f"WINDOW_{kind}", detail)

# Consolidated motion photo, video controls, frame export & context menu handlers

def _make_motion_photo_icon(size: int = 18, color: str = "#F8FAFC") -> QIcon:
    """Draw crisp Motion Photo icon (3 staggered horizontal motion lines + circle ring)."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    rect = QRectF(2, 2, size * 2 - 4, size * 2 - 4)
    cx = rect.right() - rect.width() * 0.30
    cy = rect.center().y()
    r = min(rect.width(), rect.height()) * 0.28
    stroke_w = max(2.2, r * 0.28)
    p.setPen(QPen(QColor(color), stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r, r)
    x_end = cx - r - stroke_w * 0.85
    for y_off, length_frac in ((-0.58, 1.45), (0.0, 1.0), (0.58, 0.58)):
        ly = cy + y_off * r
        p.drawLine(QPointF(x_end - r * length_frac, ly), QPointF(x_end, ly))
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def _update_live_badge(self) -> None:
    btn = getattr(self, "btn_live_play", None)
    if btn is None:
        return
    if (
        getattr(self, "current_is_video", False)
        or self.is_in_edit_mode()
        or not self.current_file_path
        or self.media_stack.currentWidget() != self.graphics_view
    ):
        self._live_motion_spec = None
        btn.hide()
        return
    from src.imaging.live_photo import detect_motion_photo_offset, find_paired_live_video

    paired = find_paired_live_video(self.current_file_path)
    if paired is not None:
        self._live_motion_spec = (paired, 0)
    else:
        off = detect_motion_photo_offset(self.current_file_path)
        self._live_motion_spec = (self.current_file_path, off) if off is not None else None

    if self._live_motion_spec is not None:
        btn.move(14, 14)
        btn.show()
        btn.raise_()
    else:
        btn.hide()


def _ensure_media_player(self) -> Any:
    """Lazily initialize QMediaPlayer & QAudioOutput (defers FFmpeg load until first video/motion photo)."""
    if self.media_player is None:
        self.media_player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoOutput(self.video_widget)
        self.media_player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.media_player.positionChanged.connect(self._on_video_position_changed)
        self.media_player.durationChanged.connect(self._on_video_duration_changed)
        if hasattr(self, "slider_volume"):
            self.audio_output.setVolume(max(0.0, min(1.0, self.slider_volume.value() / 100.0)))
    attach_video_player_diagnostics(self, self.media_player)
    return self.media_player


def release_video_source(self) -> bool:
    """Stop playback and release QMediaPlayer's open OS/FFmpeg file handle."""
    self._is_playing_live_motion = False
    from src.ui.video_trim_controller import reset_video_trim_mode
    reset_video_trim_mode(self)
    released = release_media_player_source(self.media_player)
    if hasattr(self, "btn_play_pause"):
        self.btn_play_pause.setIcon(make_wlpg_icon("play", 16))
        self.btn_play_pause.setToolTip("Play (Space)")
    return released


def _on_video_slider_moved(self, pos: int) -> None:
    if self.media_player is not None:
        self.media_player.setPosition(pos)


def toggle_live_photo_playback(self) -> bool:
    """Plays or stops the paired Live Photo .MOV or embedded Motion Photo MP4."""
    if getattr(self, "_is_playing_live_motion", False):
        self.release_video_source()
        self.media_stack.setCurrentIndex(0)
        self._update_filmstrip_toggle()
        return False
    spec = getattr(self, "_live_motion_spec", None)
    if spec is None:
        return False
    src_path, offset = spec
    if offset > 0:
        from src.imaging.live_photo import extract_motion_mp4_to_temp

        play_path = extract_motion_mp4_to_temp(src_path, offset)
    else:
        play_path = src_path
    if play_path is None or not play_path.exists():
        return False
    self._is_playing_live_motion = True
    self.media_stack.setCurrentIndex(1)
    self._update_filmstrip_toggle()
    mp = self._ensure_media_player()
    mp.setSource(QUrl.fromLocalFile(str(play_path)))
    mp.play()
    return True


def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
    if state == QMediaPlayer.PlayingState:
        self.btn_play_pause.setIcon(make_wlpg_icon("pause", 16))
        self.btn_play_pause.setToolTip("Pause (Space)")
    else:
        self.btn_play_pause.setIcon(make_wlpg_icon("play", 16))
        self.btn_play_pause.setToolTip("Play (Space)")
        if state == QMediaPlayer.StoppedState and getattr(self, "_is_playing_live_motion", False):
            self._is_playing_live_motion = False
            self.media_stack.setCurrentIndex(0)
            self._update_filmstrip_toggle()


def toggle_video_playback(self) -> None:
    toggle_viewer_video_playback(self)


def stop_video_playback(self) -> None:
    self.release_video_source()


def seek_video_relative(self, delta_ms: int) -> bool:
    """Skips video playback position backward or forward by delta_ms milliseconds."""
    if not getattr(self, "current_is_video", False):
        return False
    mp = self.media_player
    if mp is None:
        mp = self._ensure_media_player()
    if mp is None:
        return False
    cur = int(mp.position())
    dur = int(mp.duration())
    target = max(0, cur + int(delta_ms))
    if dur > 0:
        target = min(dur, target)
    mp.setPosition(target)
    self._on_video_position_changed(target)
    return True


def _adjust_video_volume_by_wheel(self, angle_y: int, pixel_y: int = 0) -> bool:
    from src.ui.video_playback_helper import adjust_video_volume_by_wheel
    return adjust_video_volume_by_wheel(self, angle_y, pixel_y)


def _on_volume_changed(self, val: int) -> None:
    vol = max(0.0, min(1.0, val / 100.0))
    if self.audio_output is not None:
        self.audio_output.setVolume(vol)
    is_muted = bool(self.audio_output.isMuted()) if self.audio_output is not None else False
    if val == 0 or is_muted:
        self.btn_volume.setIcon(make_wlpg_icon("volume_mute", 16))
    elif val < 50:
        self.btn_volume.setIcon(make_wlpg_icon("volume_low", 16))
    else:
        self.btn_volume.setIcon(make_wlpg_icon("volume", 16))


def _toggle_mute(self) -> None:
    self._ensure_media_player()
    is_muted = not self.audio_output.isMuted()
    self.audio_output.setMuted(is_muted)
    if is_muted:
        self.btn_volume.setIcon(make_wlpg_icon("volume_mute", 16))
    else:
        val = self.slider_volume.value()
        if val < 50:
            self.btn_volume.setIcon(make_wlpg_icon("volume_low", 16))
        else:
            self.btn_volume.setIcon(make_wlpg_icon("volume", 16))


def save_current_video_frame(self) -> Path | None:
    """Capture the current video playback frame as a JPEG photo in the same folder and index it."""
    if not self.current_file_path or not Path(self.current_file_path).is_file():
        return None
    from PIL import Image
    from src.imaging.video_frame_capture import capture_video_still_frame

    pos_ms = int(self.media_player.position()) if self.media_player is not None else 0

    # Optional fallback QImage from active Qt videoSink in case OpenCV cannot decode a codec
    fallback_pil = None
    try:
        sink = self.video_widget.videoSink() if hasattr(self, "video_widget") else None
        if sink is not None:
            vf = sink.videoFrame()
            if vf.isValid():
                qimg = vf.toImage().convertToFormat(QImage.Format_RGB888)
                if not qimg.isNull():
                    bpl = qimg.bytesPerLine()
                    raw = bytes(qimg.bits())
                    fallback_pil = Image.frombytes("RGB", (qimg.width(), qimg.height()), raw, "raw", "RGB", bpl, 1)
    except Exception:
        fallback_pil = None

    mw = getattr(self, "main_window", None) or self.window()
    repo = getattr(mw, "catalog_repo", None)
    det = None
    if repo is not None and self.current_media_id is not None:
        try:
            det = repo.get_media_detail(int(self.current_media_id))
        except Exception:
            det = None

    base_dt = det.get("date_taken") if det else None
    lat = det.get("lat") if det else None
    lon = det.get("lon") if det else None

    res = capture_video_still_frame(
        Path(self.current_file_path),
        pos_ms,
        fallback_rgb_image=fallback_pil,
        base_date_taken=base_dt,
        lat=lat,
        lon=lon,
    )
    if res is None:
        if hasattr(mw, "show_status_message"):
            mw.show_status_message("Could not capture still frame from this video", 3500)
        return None

    saved_path, w, h, eff_dt = res
    if repo is not None:
        try:
            st = saved_path.stat()
            folder_id = int(det["folder_id"]) if det and det.get("folder_id") is not None else repo.upsert_folder(
                str(saved_path.parent), saved_path.parent.name, None, int(st.st_mtime)
            )
            new_ids = repo.bulk_upsert_media(
                [
                    {
                        "folder_id": folder_id,
                        "filename": saved_path.name,
                        "ext": "jpg",
                        "size": int(st.st_size),
                        "mtime": int(st.st_mtime),
                        "date_taken": eff_dt,
                        "width": w,
                        "height": h,
                        "is_video": 0,
                        "lat": lat,
                        "lon": lon,
                        "location_name": det.get("location_name") if det else None,
                        "location_country": det.get("location_country") if det else None,
                        "location_state": det.get("location_state") if det else None,
                        "location_city": det.get("location_city") if det else None,
                    }
                ]
            )
            if new_ids and hasattr(mw, "rebuild_and_run_query"):
                mw.rebuild_and_run_query(preserve_selection=True)
            if hasattr(mw, "refresh_navigation_and_autocomplete"):
                mw.refresh_navigation_and_autocomplete({"dates", "places"} if (lat is not None and lon is not None) else {"dates"})
        except Exception as exc:
            logger.warning("Failed to catalog saved still frame %s: %s", saved_path, exc)

    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"✓ Saved still frame: {saved_path.name}", 4000)
    return saved_path


def _show_video_context_menu(self, pos: QPoint) -> QMenu:
    menu = QMenu(self)
    menu.setFont(QFont("Segoe UI", 9))

    is_playing = (
        self.media_player is not None
        and self.media_player.playbackState() == QMediaPlayer.PlayingState
    )
    act_toggle = menu.addAction(
        make_wlpg_icon("pause" if is_playing else "play", 16),
        "Pause" if is_playing else "Play",
    )
    bold_font = QFont(act_toggle.font())
    bold_font.setBold(True)
    act_toggle.setFont(bold_font)
    act_toggle.triggered.connect(self.toggle_video_playback)

    act_stop = menu.addAction(make_wlpg_icon("stop", 16), "Stop")
    act_stop.triggered.connect(self.stop_video_playback)

    is_muted = bool(self.audio_output.isMuted()) if self.audio_output is not None else False
    act_mute = menu.addAction(
        make_wlpg_icon("volume" if is_muted else "volume_mute", 16),
        "Unmute" if is_muted else "Mute",
    )
    act_mute.triggered.connect(self._toggle_mute)

    menu.addSeparator()

    main_win = self.window()
    is_immersive = bool(getattr(main_win, "_is_immersive_mode", False))
    act_immersive = menu.addAction(
        make_wlpg_icon("actual_size", 16),
        "Exit immersive mode\tF4" if is_immersive else "Immersive mode\tF4",
    )
    if hasattr(main_win, "toggle_immersive_viewer_mode"):
        act_immersive.triggered.connect(main_win.toggle_immersive_viewer_mode)

    act_filmstrip = menu.addAction(
        make_wlpg_icon("filmstrip", 16),
        "Show filmstrip\tCtrl+Shift+F",
    )
    act_filmstrip.setCheckable(True)
    act_filmstrip.setChecked(bool(getattr(main_win, "_filmstrip_viewer_enabled", False)))
    act_filmstrip.triggered.connect(self._on_filmstrip_toggle_clicked)

    act_save_frame = menu.addAction(make_wlpg_icon("camera", 16), "Save still frame as photo")
    act_save_frame.triggered.connect(self.save_current_video_frame)

    from src.ui.video_trim_controller import can_trim_current_video, toggle_video_trim_mode
    act_trim = menu.addAction(make_wlpg_icon("trim_video", 16), "Trim video…")
    act_trim.setEnabled(can_trim_current_video(self))
    act_trim.triggered.connect(lambda: toggle_video_trim_mode(self, True))

    menu.addSeparator()

    mid = self.current_media_id

    open_with_menu = menu.addMenu(make_wlpg_icon("open_with", 16), "Open with")
    open_with_menu.setFont(QFont("Segoe UI", 9))
    act_default = open_with_menu.addAction("System default player")
    act_choose = open_with_menu.addAction("Choose another app...")

    def _on_open_default() -> None:
        if hasattr(main_win, "open_with_app_for_media") and mid is not None:
            main_win.open_with_app_for_media(mid, "default")
        elif self.current_file_path:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current_file_path)))

    def _on_open_choose() -> None:
        if hasattr(main_win, "open_with_app_for_media") and mid is not None:
            main_win.open_with_app_for_media(mid, "choose")
        elif self.current_file_path:
            import sys
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.shell32.OpenAs_RunDLLW(0, 0, str(Path(self.current_file_path).resolve()), 1)

    act_default.triggered.connect(_on_open_default)
    act_choose.triggered.connect(_on_open_choose)

    from src.ui.gallery_navigation_helper import add_go_to_folder_action, open_file_location_or_fallback

    act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
    act_loc.triggered.connect(lambda: open_file_location_or_fallback(main_win, mid, self.current_file_path))
    add_go_to_folder_action(menu, main_win, mid, make_wlpg_icon)

    scan_menu = menu.addMenu(make_wlpg_icon("text_search", 16), "Scan")
    menu._ai_scan_menu = scan_menu
    scan_menu.setFont(QFont("Segoe UI", 9))
    act_reload_meta = scan_menu.addAction(make_wlpg_icon("refresh", 16), "Reload metadata from file")
    if hasattr(main_win, "reload_metadata_for_selection") and mid is not None:
        act_reload_meta.triggered.connect(
            lambda checked=False, m=mid: main_win.reload_metadata_for_selection([m])
        )

    menu.addSeparator()

    act_copy = menu.addAction(make_wlpg_icon("copy", 16), "Copy")
    act_copy.setShortcut("Ctrl+C")
    if hasattr(main_win, "copy_selection_to_clipboard"):
        act_copy.triggered.connect(main_win.copy_selection_to_clipboard)

    act_del = menu.addAction(make_wlpg_icon("delete", 16), "Delete")
    act_del.setShortcut("Del")
    if hasattr(main_win, "delete_selection_to_recycle_bin"):
        act_del.triggered.connect(main_win.delete_selection_to_recycle_bin)

    menu.addSeparator()

    act_prop = menu.addAction(make_wlpg_icon("options", 16), "Properties")
    act_prop.setShortcut("Alt+Enter")
    def _on_prop() -> None:
        if hasattr(main_win, "open_file_properties") and self.current_media_id is not None:
            main_win.open_file_properties(self.current_media_id)
        elif hasattr(main_win, "toggle_right_pane"):
            main_win.toggle_right_pane("info")
    act_prop.triggered.connect(_on_prop)

    _mw_ref = self.window()
    if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
        _mw_ref.ribbon._apply_menu_polish(menu)
    if not getattr(self, "_suppress_menu_exec", False):
        menu.exec(self.video_widget.mapToGlobal(pos))
    return menu


def _on_video_position_changed(self, pos_ms: int) -> None:
    self.slider_position.blockSignals(True)
    self.slider_position.setValue(pos_ms)
    self.slider_position.blockSignals(False)
    dur_ms = max(0, self.media_player.duration()) if self.media_player is not None else 0
    self.lbl_video_time.setText(
        f"{pos_ms // 60000:02d}:{(pos_ms // 1000) % 60:02d} / "
        f"{dur_ms // 60000:02d}:{(dur_ms // 1000) % 60:02d}"
    )
    from src.ui.video_trim_controller import handle_video_trim_position_changed
    handle_video_trim_position_changed(self, pos_ms)


def _on_video_duration_changed(self, dur_ms: int) -> None:
    self.slider_position.setRange(0, max(1, dur_ms))
    from src.ui.video_trim_controller import handle_video_trim_duration_changed
    handle_video_trim_duration_changed(self, dur_ms)
