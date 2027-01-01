"""Async preview decode helpers for QuickPreviewDialog in Essentials Photo Gallery."""
from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QImage, QImageReader

from src.utils.paths import is_cloud_only_stat

_RAW_EXTS = frozenset({
    "nef", "nrw", "arw", "sr2", "srf", "cr2", "cr3", "crw", "dng",
    "orf", "ori", "rw2", "rwl", "pef", "srw", "gpr", "mrw", "x3f", "3fr",
})
_WIC_EXTS = frozenset({"jxr", "wdp", "hdp"})

_PREVIEW_POOL: QThreadPool | None = None


def get_quick_preview_pool() -> QThreadPool:
    """Returns a dedicated bounded QThreadPool (maxThreadCount=2) for Quick Preview decodes."""
    global _PREVIEW_POOL
    if _PREVIEW_POOL is None:
        pool = QThreadPool()
        pool.setMaxThreadCount(2)
        _PREVIEW_POOL = pool
    return _PREVIEW_POOL


def _is_local_readable_file(path: Path) -> bool:
    try:
        st = os.stat(path)
    except OSError:
        return False
    if is_cloud_only_stat(st):
        return False
    return os.path.isfile(path)


def _extract_video_frame_qimage(path: Path) -> tuple[QImage, float]:
    """Extract a representative preview frame and optional duration (sec) from a video file."""
    try:
        import cv2
    except Exception:
        return QImage(), -1.0

    cap = None
    dur_sec = -1.0
    try:
        cap = cv2.VideoCapture(str(path))
        if not cap or not cap.isOpened():
            return QImage(), -1.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        target_idx = min(30, max(0, frame_count // 10)) if frame_count > 10 else 0
        if target_idx > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, float(target_idx))
        ok, frame = cap.read()
        if (not ok or frame is None) and target_idx > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0.0)
            ok, frame = cap.read()
        if not ok or frame is None:
            return QImage(), -1.0
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if fps > 0.1 and frame_count > 0:
            dur_sec = float(frame_count / fps)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, _ch = rgb.shape
        qimg = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
        if not qimg.isNull() and max(qimg.width(), qimg.height()) > 1920:
            qimg = qimg.scaled(
                1920,
                1920,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return qimg, dur_sec
    except Exception:
        return QImage(), -1.0
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass


def decode_preview_qimage(
    path: Path,
    *,
    is_video: bool = False,
    max_dim: int = 2048,
) -> tuple[QImage, float]:
    """Decodes a Quick Preview QImage off the GUI thread; guards cloud-only placeholders."""
    if not _is_local_readable_file(path):
        return QImage(), -1.0

    if is_video:
        return _extract_video_frame_qimage(path)

    ext = path.suffix.lstrip(".").lower()
    if ext in _WIC_EXTS:
        try:
            from src.imaging.image_loader import extract_wic_thumbnail

            qimg = extract_wic_thumbnail(path, max_dim=max(2048, int(max_dim)))
            if qimg is not None and not qimg.isNull():
                return qimg, -1.0
        except Exception:
            pass
        return QImage(), -1.0

    if ext in _RAW_EXTS:
        try:
            from src.imaging.raw_fast_thumb import extract_tiff_embedded_jpeg

            res = extract_tiff_embedded_jpeg(path, target_size=1920)
            if res is not None:
                ba = QByteArray(res[0])
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.ReadOnly)
                reader = QImageReader(buf)
                reader.setAutoTransform(True)
                qimg = reader.read()
                buf.close()
                if not qimg.isNull():
                    return qimg, -1.0
        except Exception:
            pass

    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        sz = reader.size()
        target = max(2048, int(max_dim))
        if sz.isValid() and max(sz.width(), sz.height()) > target:
            reader.setScaledSize(
                sz.scaled(target, target, Qt.AspectRatioMode.KeepAspectRatio)
            )
        qimg = reader.read()
        if not qimg.isNull():
            return qimg, -1.0
    except Exception:
        pass
    return QImage(), -1.0


class QuickPreviewDecodeSignals(QObject):
    ready = Signal(int, int, QImage, float)  # (gen, media_id, qimage, duration_sec_or_neg1)


class QuickPreviewDecodeRunnable(QRunnable):
    """Bounded off-thread preview decoder with generation cancellation."""

    def __init__(
        self,
        gen: int,
        media_id: int,
        path: Path,
        *,
        is_video: bool,
        max_dim: int,
        is_stale_cb: Callable[[int], bool],
        signals: QuickPreviewDecodeSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = int(gen)
        self._media_id = int(media_id)
        self._path = Path(path)
        self._is_video = bool(is_video)
        self._max_dim = int(max_dim)
        self._is_stale_cb = is_stale_cb
        self._signals = signals

    def run(self) -> None:
        qimg = QImage()
        dur_sec = -1.0
        try:
            if not self._is_stale_cb(self._gen):
                qimg, dur_sec = decode_preview_qimage(
                    self._path,
                    is_video=self._is_video,
                    max_dim=self._max_dim,
                )
        except Exception:
            qimg = QImage()
            dur_sec = -1.0
        try:
            self._signals.ready.emit(self._gen, self._media_id, qimg, float(dur_sec))
        except RuntimeError:
            pass


def start_quick_preview_decode(
    parent_obj: QObject,
    inflight_set: set[QRunnable],
    gen: int,
    media_id: int,
    path: Path,
    *,
    is_video: bool,
    max_dim: int,
    is_stale_cb: Callable[[int], bool],
    on_ready: Callable[[int, int, QImage, float], None],
    priority: int = 0,
) -> QRunnable:
    sig = QuickPreviewDecodeSignals(parent_obj)
    task = QuickPreviewDecodeRunnable(
        gen,
        media_id,
        path,
        is_video=is_video,
        max_dim=max_dim,
        is_stale_cb=is_stale_cb,
        signals=sig,
    )
    inflight_set.add(task)

    def _on_done(
        g: int,
        mid: int,
        img: QImage,
        dur: float,
        t: QRunnable = task,
        s: QObject = sig,
    ) -> None:
        inflight_set.discard(t)
        try:
            s.deleteLater()
        except RuntimeError:
            pass
        on_ready(g, mid, img, dur)

    sig.ready.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    get_quick_preview_pool().start(task, int(priority))
    return task
