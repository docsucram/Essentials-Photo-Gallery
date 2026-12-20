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

import datetime
import os
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QApplication, QSizePolicy

from src.utils.paths import get_app_data_dir

_T = TypeVar("_T")

_VIDEO_LOG_LOCK = threading.Lock()
_MAX_VIDEO_LOG_BYTES = 512 * 1024
_TRIM_KEEP_BYTES = 256 * 1024


class BoundedVideoWidget(QVideoWidget):
    """Click/scroll-capable QVideoWidget whose sizeHint never expands to 4K video dimensions."""

    clicked = Signal()
    volumeWheelChanged = Signal(int)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def sizeHint(self) -> QSize:
        return QSize(320, 240)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 120)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta_y = event.angleDelta().y()
        if delta_y > 0:
            self.volumeWheelChanged.emit(1)
        elif delta_y < 0:
            self.volumeWheelChanged.emit(-1)
        event.accept()


def get_video_playback_log_path(base_dir: Path | str | None = None) -> Path:
    """Return path to `%LOCALAPPDATA%/EssentialsPhotoGallery/logs/video_playback.log`."""
    root = Path(base_dir) if base_dir is not None else get_app_data_dir()
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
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
    if hasattr(viewer, "fix_pane"):
        viewer.fix_pane.setVisible(False)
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
