"""
Single-Controller Hover Preview for ThumbnailGridView (v0.21.0).

Animates GIF, animated WebP, and Video cards smoothly on hover using a single
shared controller (zero per-card widgets, zero memory bloat, zero main-thread
decoding stalls):
- Debounces hover entry (220ms) so fast mouse sweeps trigger zero disk I/O.
- Never hydrates OneDrive/cloud-only placeholder files on hover.
- Animated GIF / WebP: uses a single QMovie when the file has >1 frame.
- Video: extracts up to 12 lightweight (<=320px) preview frames in a cancellable
  background QThread, caches recent strips in a tiny 16-item LRU, and cycles
  smoothly via a single QTimer.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader, QMovie, QPixmap

from src.utils.paths import is_cloud_only_file

ANIMATED_IMAGE_EXTS: frozenset[str] = frozenset({".gif", ".webp"})


def is_animated_image_file(file_path: Path) -> bool:
    """Return True if *file_path* is a multi-frame GIF or animated WebP."""
    ext = file_path.suffix.lower()
    if ext not in ANIMATED_IMAGE_EXTS:
        return False
    try:
        reader = QImageReader(str(file_path))
        if not reader.supportsAnimation():
            return False
        count = reader.imageCount()
        # QImageReader returns >1 for multi-frame GIF/WebP, or 0/-1 when unknown on GIF
        return count > 1 or (count <= 0 and ext == ".gif")
    except Exception:
        return False


def _extract_video_preview_frames(
    file_path: Path,
    *,
    max_frames: int = 10,
    max_edge: int = 320,
    cancel_check: Any = None,
) -> list[QImage]:
    """Extract evenly spaced filmstrip-bordered RGB QImages from a video file using OpenCV."""
    import cv2
    from src.workers.scanner_thumb_worker import create_filmstrip_for_qimage

    frames: list[QImage] = []
    cap = cv2.VideoCapture(str(file_path))
    if not cap.isOpened():
        return frames
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total <= 1:
            ok, bgr = cap.read()
            if ok and bgr is not None:
                qimg = _bgr_to_scaled_qimage(bgr, max_edge)
                frames.append(create_filmstrip_for_qimage(qimg, target_size=max_edge))
            return frames

        # Skip initial 5% fade-in and trailing 5% fade-out when possible
        start_f = max(0, int(total * 0.05))
        end_f = max(start_f + 1, int(total * 0.95))
        span = max(1, end_f - start_f)
        count = min(max_frames, span)
        step = span / max(1, count)

        for i in range(count):
            if cancel_check is not None and cancel_check():
                break
            target_idx = int(start_f + i * step)
            cap.set(cv2.CAP_PROP_POS_FRAMES, float(target_idx))
            ok, bgr = cap.read()
            if not ok or bgr is None:
                continue
            qimg = _bgr_to_scaled_qimage(bgr, max_edge)
            frames.append(create_filmstrip_for_qimage(qimg, target_size=max_edge))
    finally:
        cap.release()
    return frames


def _bgr_to_scaled_qimage(bgr: Any, max_edge: int) -> QImage:
    import cv2

    h, w = bgr.shape[:2]
    if max(h, w) > max_edge and max(h, w) > 0:
        scale = max_edge / float(max(h, w))
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        bgr = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    rh, rw = rgb.shape[:2]
    return QImage(rgb.data, rw, rh, rw * 3, QImage.Format.Format_RGB888).copy()


class _VideoStripWorker(QThread):
    """Background worker extracting lightweight preview frames for one hovered video."""

    frames_ready = Signal(int, int, list)  # generation, media_id, list[QImage]

    def __init__(
        self,
        generation: int,
        media_id: int,
        file_path: Path,
        *,
        max_frames: int = 10,
        max_edge: int = 320,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._generation = generation
        self._media_id = media_id
        self._file_path = file_path
        self._max_frames = max_frames
        self._max_edge = max_edge
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        if self._cancelled:
            return
        try:
            imgs = _extract_video_preview_frames(
                self._file_path,
                max_frames=self._max_frames,
                max_edge=self._max_edge,
                cancel_check=lambda: self._cancelled,
            )
            if not self._cancelled and imgs:
                self.frames_ready.emit(self._generation, self._media_id, imgs)
        except Exception:
            pass


class HoverPreviewController(QObject):
    """
    Single shared controller managing hover animation for at most one grid card
    at a time (animated GIF, animated WebP, or Video scrub strip).
    """

    frame_ready = Signal(int, int, object, float)  # row, media_id, QPixmap | None, progress (0..1 or -1)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        debounce_ms: int = 220,
        video_frame_interval_ms: int = 450,
        max_cached_strips: int = 16,
    ) -> None:
        super().__init__(parent)
        self._enabled: bool = True
        self._debounce_ms = max(0, int(debounce_ms))
        self._video_interval_ms = max(80, int(video_frame_interval_ms))
        self._max_cached_strips = max(1, int(max_cached_strips))

        self._generation: int = 0
        self._active_row: int = -1
        self._active_media_id: int | None = None
        self._active_path: Path | None = None
        self._active_is_video: bool = False

        self._current_pixmap: QPixmap | None = None
        self._current_progress: float = -1.0

        self._movie: QMovie | None = None
        self._video_frames: list[QPixmap] = []
        self._video_frame_idx: int = 0
        self._strip_cache: OrderedDict[int, list[QPixmap]] = OrderedDict()
        self._worker: _VideoStripWorker | None = None
        self._retired_workers: set[_VideoStripWorker] = set()

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._start_active_preview)

        self._video_timer = QTimer(self)
        self._video_timer.timeout.connect(self._advance_video_frame)

    @property
    def active_media_id(self) -> int | None:
        return self._active_media_id

    @property
    def current_pixmap(self) -> QPixmap | None:
        return self._current_pixmap

    @property
    def current_progress(self) -> float:
        return self._current_progress

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self.clear()

    def set_hover_target(
        self,
        row: int,
        media_id: int | None,
        file_path: Path | str | None,
        is_video: bool = False,
    ) -> None:
        """Update the hovered grid card. Debounces before decoding/animating."""
        if not self._enabled or row < 0 or media_id is None or not file_path:
            self.clear()
            return

        if media_id == self._active_media_id and row == self._active_row:
            return

        p = Path(file_path)
        ext = p.suffix.lower()
        if not is_video and ext not in ANIMATED_IMAGE_EXTS:
            self.clear()
            return

        self._stop_playback(emit_clear=self._active_media_id is not None)
        self._generation += 1
        self._active_row = int(row)
        self._active_media_id = int(media_id)
        self._active_path = p
        self._active_is_video = bool(is_video)
        if self._debounce_ms == 0:
            self._start_active_preview()
        else:
            self._debounce_timer.start(self._debounce_ms)

    def clear(self) -> None:
        """Immediately stop any running animation or pending decode."""
        had_active = self._active_media_id is not None or self._current_pixmap is not None
        self._generation += 1
        self._stop_playback(emit_clear=had_active)

    def release_handles(
        self,
        target_paths: Sequence[Path | str] | None = None,
        *,
        wait_ms: int = 600,
    ) -> bool:
        """Cancel and wait for active/retired hover decoders holding *target_paths*."""
        norm_targets: set[str] | None = None
        if target_paths is not None:
            norm_targets = {
                os.path.normcase(os.path.abspath(str(p)))
                for p in target_paths
                if p
            }

        def _matches(p: Path | str | None) -> bool:
            if norm_targets is None:
                return True
            if not p:
                return False
            return os.path.normcase(os.path.abspath(str(p))) in norm_targets

        released = False
        movie_file = ""
        if self._movie is not None:
            try:
                movie_file = self._movie.fileName()
            except Exception:
                movie_file = ""

        worker_file = getattr(self._worker, "_file_path", None) if self._worker is not None else None
        if _matches(self._active_path) or (movie_file and _matches(movie_file)) or _matches(worker_file):
            if self._active_media_id is not None or self._movie is not None or self._worker is not None:
                released = True
            self.clear()

        for w in list(self._retired_workers):
            if _matches(getattr(w, "_file_path", None)):
                released = True
                w.cancel()
                if w.isRunning():
                    w.wait(max(0, int(wait_ms)))
                if not w.isRunning():
                    self._retired_workers.discard(w)
                    try:
                        w.deleteLater()
                    except RuntimeError:
                        pass

        return released

    def _stop_playback(self, *, emit_clear: bool = False) -> None:
        prev_row = self._active_row
        prev_mid = self._active_media_id
        self._debounce_timer.stop()
        self._video_timer.stop()

        if self._movie is not None:
            try:
                self._movie.stop()
                self._movie.frameChanged.disconnect(self._on_movie_frame)
            except Exception:
                pass
            try:
                self._movie.setFileName("")
            except Exception:
                pass
            self._movie.deleteLater()
            self._movie = None

        if self._worker is not None:
            w = self._worker
            self._worker = None
            w.cancel()
            if w.isRunning():
                self._retired_workers.add(w)
            else:
                w.deleteLater()

        self._video_frames = []
        self._video_frame_idx = 0
        self._active_row = -1
        self._active_media_id = None
        self._active_path = None
        self._active_is_video = False
        self._current_pixmap = None
        self._current_progress = -1.0

        if emit_clear and prev_mid is not None:
            self.frame_ready.emit(prev_row, prev_mid, None, -1.0)

    def _start_active_preview(self) -> None:
        if self._active_media_id is None or self._active_path is None:
            return
        p = self._active_path
        if not p.is_file():
            return
        try:
            if is_cloud_only_file(p):
                return
        except Exception:
            pass

        if self._active_is_video:
            cached = self._strip_cache.get(self._active_media_id)
            if cached:
                self._strip_cache.move_to_end(self._active_media_id)
                self._begin_video_loop(cached)
                return
            worker = _VideoStripWorker(
                self._generation,
                self._active_media_id,
                p,
                parent=None,
            )
            worker.frames_ready.connect(self._on_video_frames_ready)

            def _cleanup_worker(w: _VideoStripWorker = worker) -> None:
                self._retired_workers.discard(w)
                if self._worker is w:
                    self._worker = None
                w.deleteLater()

            worker.finished.connect(_cleanup_worker)
            self._worker = worker
            worker.start()
            return

        if not is_animated_image_file(p):
            return

        movie = QMovie(str(p), parent=self)
        if not movie.isValid():
            movie.deleteLater()
            return
        movie.setCacheMode(QMovie.CacheMode.CacheAll)
        # Bound decoded frame size to keep animation crisp and lightweight
        reader = QImageReader(str(p))
        sz = reader.size()
        if sz.isValid() and max(sz.width(), sz.height()) > 384:
            movie.setScaledSize(sz.scaled(QSize(384, 384), Qt.AspectRatioMode.KeepAspectRatio))
        movie.frameChanged.connect(self._on_movie_frame)
        self._movie = movie
        movie.start()
        self._on_movie_frame()

    def _on_movie_frame(self, _frame_no: int = 0) -> None:
        if self._movie is None or self._active_media_id is None:
            return
        pm = self._movie.currentPixmap()
        if pm.isNull():
            return
        self._current_pixmap = pm
        self._current_progress = -1.0
        self.frame_ready.emit(self._active_row, self._active_media_id, pm, -1.0)

    def _on_video_frames_ready(self, generation: int, media_id: int, images: list[QImage]) -> None:
        if generation != self._generation or media_id != self._active_media_id:
            return
        pixmaps = [QPixmap.fromImage(im) for im in images if not im.isNull()]
        if not pixmaps:
            return
        self._strip_cache[media_id] = pixmaps
        self._strip_cache.move_to_end(media_id)
        while len(self._strip_cache) > self._max_cached_strips:
            self._strip_cache.popitem(last=False)
        self._begin_video_loop(pixmaps)

    def _begin_video_loop(self, pixmaps: list[QPixmap]) -> None:
        self._video_frames = pixmaps
        self._video_frame_idx = 0
        self._emit_video_frame()
        if len(pixmaps) > 1:
            self._video_timer.start(self._video_interval_ms)

    def _advance_video_frame(self) -> None:
        if not self._video_frames or self._active_media_id is None:
            self._video_timer.stop()
            return
        self._video_frame_idx = (self._video_frame_idx + 1) % len(self._video_frames)
        self._emit_video_frame()

    def _emit_video_frame(self) -> None:
        if not self._video_frames or self._active_media_id is None:
            return
        pm = self._video_frames[self._video_frame_idx]
        n = len(self._video_frames)
        prog = (self._video_frame_idx + 1) / float(n) if n > 1 else -1.0
        self._current_pixmap = pm
        self._current_progress = prog
        self.frame_ready.emit(self._active_row, self._active_media_id, pm, prog)
