"""Async face-crop and face_thumbnails persistence helpers for TagAndCaptionDock."""
from __future__ import annotations

import os
import threading
from typing import Any, Callable

from PySide6.QtCore import QBuffer, QIODevice, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader


_FACE_CROP_POOL: QThreadPool | None = None
_ACTIVE_FACE_CROP_GEN: dict[int, int] = {}


def get_face_crop_pool() -> QThreadPool:
    """Returns a dedicated bounded QThreadPool (maxThreadCount=2) for async face crops."""
    global _FACE_CROP_POOL
    if _FACE_CROP_POOL is None:
        pool = QThreadPool()
        pool.setMaxThreadCount(2)
        _FACE_CROP_POOL = pool
    return _FACE_CROP_POOL


class _FaceCropSignals(QObject):
    ready = Signal(int, int, QImage)  # (gen, face_id, cropped_qimage)


class _FaceCropRunnable(QRunnable):
    """Decodes full-res photo off the GUI thread, crops face, caches WebP, and emits QImage."""

    def __init__(
        self,
        gen: int,
        face_id: int,
        full_path: str,
        rect: tuple[float, float, float, float],
        size: int,
        engine: Any,
        signals: _FaceCropSignals,
        is_stale_cb: Callable[[int], bool] | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = int(gen)
        self._face_id = int(face_id)
        self._full_path = str(full_path)
        self._rect = rect
        self._size = int(size)
        self._engine = engine
        self._signals = signals
        self._is_stale_cb = is_stale_cb

    def run(self) -> None:
        from src.workers.thumb_scheduler import compute_centered_face_crop_rect

        out_img = QImage()
        if self._is_stale_cb is not None and self._is_stale_cb(self._gen):
            try:
                self._signals.ready.emit(self._gen, self._face_id, out_img)
            except RuntimeError:
                pass
            return
        try:
            if self._full_path and os.path.isfile(self._full_path):
                reader = QImageReader(self._full_path)
                reader.setAutoTransform(True)
                src_img = reader.read()
                if not src_img.isNull() and (self._is_stale_cb is None or not self._is_stale_cb(self._gen)):
                    rx, ry, rw, rh = self._rect
                    ix, iy, side, side_h = compute_centered_face_crop_rect(
                        src_img.width(), src_img.height(), rx, ry, rw, rh
                    )
                    if side > 0 and side_h > 0:
                        cropped = src_img.copy(ix, iy, side, side_h)
                        if not cropped.isNull():
                            if self._engine is not None and self._face_id > 0:
                                crop_96 = cropped.scaled(
                                    96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                                )
                                buf = QBuffer()
                                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                                if crop_96.save(buf, "WEBP", 85):
                                    from src.db.repository import ThumbnailRepository

                                    ThumbnailRepository(self._engine).put_face_thumbnail(
                                        self._face_id, bytes(buf.data())
                                    )
                            out_img = cropped.scaled(
                                self._size,
                                self._size,
                                Qt.KeepAspectRatioByExpanding,
                                Qt.SmoothTransformation,
                            )
        except Exception:
            out_img = QImage()
        finally:
            if self._engine is not None and threading.current_thread() is not threading.main_thread():
                try:
                    self._engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._signals.ready.emit(self._gen, self._face_id, out_img)
        except RuntimeError:
            pass


class _SaveFaceThumbSignals(QObject):
    done = Signal()


class _SaveFaceThumbRunnable(QRunnable):
    """Persists a 96x96 WebP face crop to thumbnails.db without holding widget/pixmap refs."""

    def __init__(self, engine: Any, face_id: int, webp_bytes: bytes, signals: _SaveFaceThumbSignals) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._engine = engine
        self._face_id = int(face_id)
        self._webp_bytes = webp_bytes
        self._signals = signals

    def run(self) -> None:
        try:
            from src.db.repository import ThumbnailRepository

            ThumbnailRepository(self._engine).put_face_thumbnail(self._face_id, self._webp_bytes)
        except Exception:
            pass
        finally:
            if self._engine is not None and threading.current_thread() is not threading.main_thread():
                try:
                    self._engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._signals.done.emit()
        except RuntimeError:
            pass


def start_save_face_thumb_task(
    parent_obj: QObject,
    inflight_set: set[QRunnable],
    engine: Any,
    face_id: int,
    webp_bytes: bytes,
) -> None:
    sig = _SaveFaceThumbSignals(parent_obj)
    task = _SaveFaceThumbRunnable(engine, face_id, webp_bytes, sig)
    inflight_set.add(task)

    def _on_done(t: QRunnable = task, s: QObject = sig) -> None:
        inflight_set.discard(t)
        try:
            s.deleteLater()
        except RuntimeError:
            pass

    sig.done.connect(_on_done)
    get_face_crop_pool().start(task)


def start_async_face_crop_task(
    parent_obj: QObject,
    inflight_set: set[QRunnable],
    gen: int,
    face_id: int,
    full_path: str,
    rect: tuple[float, float, float, float],
    size: int,
    engine: Any,
    on_ready: Callable[[int, int, QImage], None],
) -> None:
    owner_key = id(parent_obj)
    gen_int = int(gen)
    prev_gen = _ACTIVE_FACE_CROP_GEN.get(owner_key, -1)
    if gen_int > prev_gen:
        _ACTIVE_FACE_CROP_GEN[owner_key] = gen_int

    sig = _FaceCropSignals(parent_obj)
    task = _FaceCropRunnable(
        gen_int,
        face_id,
        full_path,
        rect,
        size,
        engine,
        sig,
        is_stale_cb=lambda g, k=owner_key: g < _ACTIVE_FACE_CROP_GEN.get(k, -1),
    )
    inflight_set.add(task)

    def _on_done(g: int, fid: int, img: QImage, t: QRunnable = task, s: QObject = sig) -> None:
        inflight_set.discard(t)
        try:
            s.deleteLater()
        except RuntimeError:
            pass
        on_ready(g, fid, img)

    sig.ready.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    get_face_crop_pool().start(task)
