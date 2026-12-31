"""
Essentials Photo Gallery — Compare View helper widgets, painters, and async workers.
Extracted from compare_view.py to keep hub files compact and modular:
- Async decode, sharpness, and overlay/histogram QRunnable workers
- EVF corner-bracket AF painter (with rotation support)
- Compact translucent mini RGB histogram painter
- Virtualized Candidate Filmstrip (CompareFilmstripBar) with drag-to-pane support
"""

from __future__ import annotations

import logging
import math
import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
from PySide6.QtCore import (
    QAbstractListModel,
    QMimeData,
    QModelIndex,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QImage,
    QImageReader,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QListView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from src.ui.theme_tokens import get_theme_tokens
from src.utils.paths import is_cloud_only_stat

logger = logging.getLogger(__name__)

COMPARE_MIME_MEDIA_ID = "application/x-epg-compare-media-id"
COMPARE_MIME_SLOT_SWAP = "application/x-epg-compare-slot-swap"

try:
    from src.imaging.image_loader import JXR_EXT_SET, RAW_EXT_SET, decode_wic_to_srgb, register_nextgen_codecs

    register_nextgen_codecs()
    _RAW_EXTS = set(RAW_EXT_SET) | {
        "arw", "cr2", "cr3", "crw", "nef", "dng", "raf", "rw2", "orf", "ori", "pef",
        "srw", "sr2", "srf", "mrw", "kdc", "dcr", "erf", "mef", "mos",
        "nrw", "raw", "rwl", "x3f", "3fr", "fff", "iiq", "gpr",
    }
except Exception:
    JXR_EXT_SET = frozenset({"jxr", "wdp", "hdp"})
    decode_wic_to_srgb = None  # type: ignore[assignment]
    _RAW_EXTS = {
        "arw", "cr2", "cr3", "crw", "nef", "dng", "raf", "rw2", "orf", "ori", "pef",
        "srw", "sr2", "srf", "mrw", "kdc", "dcr", "erf", "mef", "mos",
        "nrw", "raw", "rwl", "x3f", "3fr", "fff", "iiq", "gpr",
    }


def _is_cloud_only_file(path_str: str) -> bool:
    """Return True if path_str is an OneDrive/cloud placeholder that shouldn't be downloaded."""
    if not path_str:
        return False
    try:
        st = os.stat(path_str)
        return is_cloud_only_stat(st)
    except OSError:
        return False


def _decode_media_image(file_path: Path | str, max_dim: int = 0) -> QImage:
    """Decode an image (including camera RAW, raw-in-TIFF, next-gen, and WIC formats) with EXIF auto-orientation."""
    path_str = str(file_path)
    if not path_str or not os.path.exists(path_str) or _is_cloud_only_file(path_str):
        return QImage()

    def _scale_if_needed(img: QImage) -> QImage:
        if not img.isNull() and max_dim > 0 and max(img.width(), img.height()) > max_dim:
            return img.scaled(
                max_dim,
                max_dim,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return img

    ext = Path(path_str).suffix.lstrip(".").lower()

    if ext in JXR_EXT_SET and decode_wic_to_srgb is not None:
        try:
            rgb_wic = decode_wic_to_srgb(path_str)
            if rgb_wic is not None:
                rh, rw, ch = rgb_wic.shape
                qimg = QImage(rgb_wic.data, rw, rh, ch * rw, QImage.Format.Format_RGB888).copy()
                if not qimg.isNull():
                    return _scale_if_needed(qimg)
        except Exception:
            pass
        return QImage()

    if ext in _RAW_EXTS:
        try:
            import rawpy
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice

            with rawpy.imread(path_str) as raw:
                qimg: QImage | None = None
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        ba = QByteArray(thumb.data)
                        buf = QBuffer(ba)
                        buf.open(QIODevice.OpenModeFlag.ReadOnly)
                        t_reader = QImageReader(buf)
                        t_reader.setAutoTransform(True)
                        qimg = t_reader.read()
                        buf.close()
                    elif thumb.format == rawpy.ThumbFormat.BITMAP:
                        th, tw, ch = thumb.data.shape
                        qimg = QImage(thumb.data.data, tw, th, ch * tw, QImage.Format.Format_RGB888).copy()
                except Exception:
                    qimg = None

                if qimg is None or qimg.isNull():
                    try:
                        rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                    except Exception:
                        rgb = raw.postprocess(half_size=True, use_auto_wb=True)
                    rh, rw, ch = rgb.shape
                    qimg = QImage(rgb.data, rw, rh, ch * rw, QImage.Format.Format_RGB888).copy()

                if qimg is not None and not qimg.isNull():
                    return _scale_if_needed(qimg)
        except Exception as exc:
            logger.debug("rawpy direct decode failed for %s: %s", path_str, exc)

    try:
        reader = QImageReader(path_str)
        reader.setAutoTransform(True)
        orig_size = reader.size()
        if orig_size.isValid() and max_dim > 0:
            max_side = max(orig_size.width(), orig_size.height())
            if max_side > max_dim:
                scale = max_dim / float(max_side)
                reader.setScaledSize(
                    QSize(max(1, int(orig_size.width() * scale)), max(1, int(orig_size.height() * scale)))
                )
        img = reader.read()
        if not img.isNull():
            return img
    except Exception:
        pass

    try:
        from PIL import Image, ImageOps

        with Image.open(path_str) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img).convert("RGBA")
            if max(pil_img.width, pil_img.height) > max_dim > 0:
                pil_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            data = pil_img.tobytes("raw", "RGBA")
            qimg = QImage(data, pil_img.width, pil_img.height, QImage.Format.Format_RGBA8888).copy()
            if not qimg.isNull():
                return qimg
    except Exception:
        pass

    try:
        import rawpy

        with rawpy.imread(path_str) as raw:
            try:
                rgb = raw.postprocess(half_size=True, use_camera_wb=True)
            except Exception:
                rgb = raw.postprocess(half_size=True, use_auto_wb=True)
            rh, rw, ch = rgb.shape
            qimg = QImage(rgb.data, rw, rh, ch * rw, QImage.Format.Format_RGB888).copy()
            if not qimg.isNull():
                return _scale_if_needed(qimg)
    except Exception:
        pass

    if decode_wic_to_srgb is not None:
        try:
            rgb_wic = decode_wic_to_srgb(path_str)
            if rgb_wic is not None:
                rh, rw, ch = rgb_wic.shape
                qimg = QImage(rgb_wic.data, rw, rh, ch * rw, QImage.Format.Format_RGB888).copy()
                if not qimg.isNull():
                    return _scale_if_needed(qimg)
        except Exception:
            pass

    return QImage()


def _qimage_to_rgb_array(qimg: QImage) -> np.ndarray | None:
    if qimg.isNull():
        return None
    conv = qimg.convertToFormat(QImage.Format.Format_RGB888)
    w, h = conv.width(), conv.height()
    if w <= 0 or h <= 0:
        return None
    bpl = conv.bytesPerLine()
    ptr = conv.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=bpl * h).reshape((h, bpl))
    return np.array(arr[:, : w * 3].reshape((h, w, 3)), copy=True, order="C")


def compute_laplacian_sharpness(
    qimg: QImage,
    face_boxes: Sequence[tuple[float, float, float, float]] | None = None,
) -> float:
    """Compute Laplacian variance sharpness score on the primary face region or central 50% crop."""
    rgb = _qimage_to_rgb_array(qimg)
    if rgb is None or rgb.size == 0:
        return 0.0

    h, w, _ = rgb.shape
    if h < 4 or w < 4:
        return 0.0

    if face_boxes:
        rx, ry, rw, rh = face_boxes[0]
        x0 = max(0, min(w - 2, int(rx * w)))
        y0 = max(0, min(h - 2, int(ry * h)))
        x1 = max(x0 + 2, min(w, int((rx + rw) * w)))
        y1 = max(y0 + 2, min(h, int((ry + rh) * h)))
        crop = rgb[y0:y1, x0:x1]
    else:
        x0, x1 = w // 4, max(w // 4 + 2, (3 * w) // 4)
        y0, y1 = h // 4, max(h // 4 + 2, (3 * h) // 4)
        crop = rgb[y0:y1, x0:x1]

    if crop.size == 0 or crop.ndim != 3 or crop.shape[0] < 2 or crop.shape[1] < 2:
        return 0.0

    try:
        crop = np.ascontiguousarray(crop)
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        if max(gray.shape) > 512:
            scale = 512.0 / float(max(gray.shape))
            gray = cv2.resize(
                gray,
                (max(2, int(gray.shape[1] * scale)), max(2, int(gray.shape[0] * scale))),
                interpolation=cv2.INTER_AREA,
            )
        score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        return round(score, 1)
    except Exception:
        return 0.0


def compute_focus_peaking_overlay(qimg: QImage) -> QImage:
    """Generate a transparent RGBA overlay highlighting high-frequency in-focus edges in neon cyan-green."""
    rgb = _qimage_to_rgb_array(qimg)
    if rgb is None or rgb.size == 0:
        return QImage()

    try:
        h, w, _ = rgb.shape
        max_side = max(h, w)
        work = rgb
        if max_side > 1200:
            scale = 1200.0 / float(max_side)
            work = cv2.resize(
                rgb,
                (max(4, int(w * scale)), max(4, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )

        gray = cv2.cvtColor(np.ascontiguousarray(work), cv2.COLOR_RGB2GRAY)
        lap = np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3))
        p95 = float(np.percentile(lap, 96.5))
        thresh = max(18.0, p95)
        mask = lap >= thresh

        overlay = np.zeros((work.shape[0], work.shape[1], 4), dtype=np.uint8)
        overlay[mask] = (0, 255, 170, 225)
        out = QImage(
            overlay.data,
            overlay.shape[1],
            overlay.shape[0],
            overlay.shape[1] * 4,
            QImage.Format.Format_RGBA8888,
        )
        return out.copy()
    except Exception:
        return QImage()


def compute_clipping_overlay(qimg: QImage, high_thresh: int = 250, low_thresh: int = 5) -> QImage:
    """Return an RGBA overlay highlighting clipped highlights (red) and crushed shadows (blue)."""
    rgb = _qimage_to_rgb_array(qimg)
    if rgb is None or rgb.size == 0:
        return QImage()
    try:
        h, w, _ = rgb.shape
        work = rgb
        if max(w, h) > 1024:
            scale = 1024.0 / float(max(w, h))
            work = cv2.resize(
                rgb,
                (max(16, int(w * scale)), max(16, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
        overlay = np.zeros((work.shape[0], work.shape[1], 4), dtype=np.uint8)
        hi_mask = np.max(work, axis=2) >= int(high_thresh)
        lo_mask = np.all(work <= int(low_thresh), axis=2)
        overlay[lo_mask] = (40, 125, 255, 195)
        overlay[hi_mask] = (255, 45, 45, 200)
        out = QImage(
            overlay.data,
            overlay.shape[1],
            overlay.shape[0],
            overlay.shape[1] * 4,
            QImage.Format.Format_RGBA8888,
        )
        return out.copy()
    except Exception:
        return QImage()


def compute_rgb_histogram(qimg: QImage) -> tuple[list[float], list[float], list[float]] | None:
    """Compute compact 256-bin normalized RGB histogram curves (0.0..1.0) off the GUI thread."""
    rgb = _qimage_to_rgb_array(qimg)
    if rgb is None or rgb.size == 0:
        return None
    try:
        h, w, _ = rgb.shape
        work = rgb
        if max(w, h) > 360:
            scale = 360.0 / float(max(w, h))
            work = cv2.resize(
                rgb,
                (max(16, int(w * scale)), max(16, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
        bins_out: list[list[float]] = []
        peak = 1.0
        raw_hists: list[np.ndarray] = []
        for ch in range(3):
            hist = np.bincount(work[:, :, ch].ravel(), minlength=256).astype(np.float32)
            # Light 3-tap smoothing for clean studio curves
            hist = np.convolve(hist, np.array([0.2, 0.6, 0.2], dtype=np.float32), mode="same")
            raw_hists.append(hist)
            # Use 99th percentile cap so extreme solid-black/white spikes don't flatten midtones
            p99 = float(np.percentile(hist, 99.0))
            if p99 > peak:
                peak = p99
        for hist in raw_hists:
            norm = np.clip(hist / peak, 0.0, 1.0)
            bins_out.append([round(float(v), 4) for v in norm])
        return (bins_out[0], bins_out[1], bins_out[2])
    except Exception:
        return None


def detect_faces_fallback(qimg: QImage) -> list[tuple[float, float, float, float]]:
    """Fast OpenCV Haar cascade fallback returning normalized (rx, ry, rw, rh) boxes."""
    rgb = _qimage_to_rgb_array(qimg)
    if rgb is None or rgb.size == 0:
        return []
    try:
        cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        if not os.path.exists(cascade_path):
            return []
        clf = cv2.CascadeClassifier(cascade_path)
        if clf.empty():
            return []
        h, w, _ = rgb.shape
        work = rgb
        if max(w, h) > 640:
            scale = 640.0 / float(max(w, h))
            work = cv2.resize(rgb, (max(16, int(w * scale)), max(16, int(h * scale))))
        gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
        rects = clf.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(24, 24))
        wh, ww = gray.shape
        boxes = [
            (float(x) / ww, float(y) / wh, float(bw) / ww, float(bh) / wh)
            for (x, y, bw, bh) in rects
        ]
        boxes.sort(key=lambda b: b[0])
        return boxes
    except Exception:
        return []


def _format_exif_summary(detail: dict[str, Any]) -> dict[str, str]:
    """Return structured EXIF parts for difference highlighting and bottom info strip."""
    make = str(detail.get("camera_make") or "").strip()
    model = str(detail.get("camera_model") or "").strip()
    if make and model:
        camera = model if model.lower().startswith(make.lower()) else f"{make} {model}"
    else:
        camera = model or make
    exp = str(detail.get("exposure_time") or "").strip()
    if exp and not exp.endswith("s"):
        exp = f"{exp}s"
    fnum = detail.get("f_number")
    ap = f"f/{float(fnum):g}" if fnum not in (None, "", 0, 0.0) else ""
    iso_val = detail.get("iso")
    iso = f"ISO {int(iso_val)}" if iso_val not in (None, "", 0) else ""
    fl = detail.get("focal_length")
    focal = f"{float(fl):g}mm" if fl not in (None, "", 0, 0.0) else ""
    lens = str(detail.get("lens_model") or "").strip()
    film_mode = str(detail.get("film_mode") or "").strip()
    return {
        "camera": camera,
        "lens": lens,
        "film_mode": film_mode,
        "exposure": exp,
        "aperture": ap,
        "iso": iso,
        "focal": focal,
    }


# ---------------------------------------------------------------------------
# Async Decode, Sharpness & Overlay Workers
# ---------------------------------------------------------------------------

class _CompareLoadSignals(QObject):
    """Signals emitted by _CompareLoadWorker on completion."""

    # gen, media_id, qimg, face_boxes, sharpness, cloud_only
    finished = Signal(int, int, object, object, float, bool)


class _CompareLoadWorker(QRunnable):
    """Offloads image decode, OpenCV face fallback, and Laplacian sharpness off the GUI thread."""

    def __init__(
        self,
        gen: int,
        media_id: int,
        file_path: str,
        existing_faces: Sequence[tuple[float, float, float, float]],
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = int(gen)
        self._media_id = int(media_id)
        self._file_path = str(file_path or "")
        self._existing_faces = list(existing_faces)
        self.signals = _CompareLoadSignals()

    def run(self) -> None:
        if _is_cloud_only_file(self._file_path):
            try:
                self.signals.finished.emit(self._gen, self._media_id, QImage(), self._existing_faces, 0.0, True)
            except RuntimeError:
                pass
            return

        qimg = _decode_media_image(self._file_path)
        faces = self._existing_faces
        if not faces and not qimg.isNull():
            faces = detect_faces_fallback(qimg)
        sharp = compute_laplacian_sharpness(qimg, face_boxes=faces) if not qimg.isNull() else 0.0
        try:
            self.signals.finished.emit(self._gen, self._media_id, qimg, faces, float(sharp), False)
        except RuntimeError:
            pass


class _CompareOverlaySignals(QObject):
    """Signals emitted by _CompareOverlayWorker on completion."""

    # gen, media_id, rot_deg, peaking_qimg, clipping_qimg, hist_rgb
    finished = Signal(int, int, int, object, object, object)


class _CompareOverlayWorker(QRunnable):
    """Offloads focus-peaking, clipping-warning, and 256-bin RGB histogram computation."""

    def __init__(
        self,
        gen: int,
        media_id: int,
        rot_deg: int,
        qimg: QImage,
        *,
        want_peaking: bool,
        want_clipping: bool,
        want_histogram: bool,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = int(gen)
        self._media_id = int(media_id)
        self._rot_deg = int(rot_deg)
        self._qimg = qimg
        self._want_peaking = bool(want_peaking)
        self._want_clipping = bool(want_clipping)
        self._want_histogram = bool(want_histogram)
        self.signals = _CompareOverlaySignals()

    def run(self) -> None:
        peaking = compute_focus_peaking_overlay(self._qimg) if self._want_peaking and not self._qimg.isNull() else QImage()
        clipping = compute_clipping_overlay(self._qimg) if self._want_clipping and not self._qimg.isNull() else QImage()
        hist = compute_rgb_histogram(self._qimg) if self._want_histogram and not self._qimg.isNull() else None
        try:
            self.signals.finished.emit(self._gen, self._media_id, self._rot_deg, peaking, clipping, hist)
        except RuntimeError:
            pass


# ---------------------------------------------------------------------------
# EVF Corner-Bracket AF Painter & Mini RGB Histogram Painter
# ---------------------------------------------------------------------------

def _rotate_norm_box(
    x: float, y: float, w: float, h: float, rotation_deg: int
) -> tuple[float, float, float, float]:
    """Transform normalized [0..1] box coordinates for 90° / 180° / 270° clockwise view rotation."""
    rot = rotation_deg % 360
    if rot == 90:
        return (1.0 - y - h, x, h, w)
    if rot == 180:
        return (1.0 - x - w, 1.0 - y - h, w, h)
    if rot == 270:
        return (y, 1.0 - x - w, h, w)
    return (x, y, w, h)


def paint_af_brackets(
    painter: QPainter,
    target_rect: QRectF,
    af_areas: Sequence[Any],
    *,
    rotation_deg: int = 0,
) -> None:
    """
    Paint camera-EVF L-shaped corner brackets (`⌜ ⌝ ⌞ ⌟`, ~24% of box span, no interior fill)
    with a subtle 1 px dark outer halo so green/amber brackets stay legible on any background.
    """
    if not af_areas or target_rect.width() <= 2.0 or target_rect.height() <= 2.0:
        return

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    for area in af_areas:
        rx, ry, rw, rh = _rotate_norm_box(
            float(getattr(area, "x", 0.0)),
            float(getattr(area, "y", 0.0)),
            max(0.018, float(getattr(area, "width", 0.02))),
            max(0.018, float(getattr(area, "height", 0.02))),
            rotation_deg,
        )
        bw = max(10.0, rw * target_rect.width())
        bh = max(10.0, rh * target_rect.height())
        ax = target_rect.left() + rx * target_rect.width()
        ay = target_rect.top() + ry * target_rect.height()
        x2 = ax + bw
        y2 = ay + bh

        leg_x = max(4.0, bw * 0.24)
        leg_y = max(4.0, bh * 0.24)

        is_focused = bool(getattr(area, "focused", False))
        fg_col = QColor("#22C55E" if is_focused else "#F59E0B")
        halo_col = QColor(0, 0, 0, 185)

        for pen_col, pen_w in ((halo_col, 3.4), (fg_col, 1.7)):
            pen = QPen(pen_col, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            # Top-left ⌜
            painter.drawLine(QPointF(ax, ay + leg_y), QPointF(ax, ay))
            painter.drawLine(QPointF(ax, ay), QPointF(ax + leg_x, ay))
            # Top-right ⌝
            painter.drawLine(QPointF(x2 - leg_x, ay), QPointF(x2, ay))
            painter.drawLine(QPointF(x2, ay), QPointF(x2, ay + leg_y))
            # Bottom-left ⌞
            painter.drawLine(QPointF(ax, y2 - leg_y), QPointF(ax, y2))
            painter.drawLine(QPointF(ax, y2), QPointF(ax + leg_x, y2))
            # Bottom-right ⌟
            painter.drawLine(QPointF(x2 - leg_x, y2), QPointF(x2, y2))
            painter.drawLine(QPointF(x2, y2), QPointF(x2, y2 - leg_y))

    painter.restore()


def paint_mini_histogram(
    painter: QPainter,
    canvas_rect: QRectF,
    hist_rgb: tuple[Sequence[float], Sequence[float], Sequence[float]] | None,
) -> None:
    """Draw a compact (~128x52 px) dark translucent RGB histogram in the bottom-left of a canvas."""
    if not hist_rgb or canvas_rect.width() < 160 or canvas_rect.height() < 90:
        return

    box_w = 128.0
    box_h = 52.0
    margin = 10.0
    box = QRectF(
        canvas_rect.left() + margin,
        canvas_rect.bottom() - box_h - margin,
        box_w,
        box_h,
    )

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor(15, 18, 24, 198))
    painter.setPen(QPen(QColor(255, 255, 255, 38), 1.0))
    painter.drawRoundedRect(box, 6.0, 6.0)

    plot = box.adjusted(5.0, 5.0, -5.0, -13.0)
    pw = max(1.0, plot.width())
    ph = max(1.0, plot.height())

    colors = (
        (QColor(239, 68, 68, 210), QColor(239, 68, 68, 48)),
        (QColor(34, 197, 94, 210), QColor(34, 197, 94, 48)),
        (QColor(59, 130, 246, 210), QColor(59, 130, 246, 48)),
    )

    # Sample every 4th bin (64 points) for crisp smooth curves at 118px width
    step = 4
    for ch_idx in range(3):
        bins = hist_rgb[ch_idx] if ch_idx < len(hist_rgb) else ()
        if not bins:
            continue
        stroke_col, fill_col = colors[ch_idx]
        line_path = QPainterPath()
        fill_path = QPainterPath()
        n_bins = len(bins)
        pts: list[QPointF] = []
        for i in range(0, n_bins, step):
            x = plot.left() + (float(i) / max(1, n_bins - 1)) * pw
            val = max(0.0, min(1.0, float(bins[i])))
            y = plot.bottom() - val * ph
            pts.append(QPointF(x, y))
        if n_bins > 1 and (n_bins - 1) % step != 0:
            val = max(0.0, min(1.0, float(bins[-1])))
            pts.append(QPointF(plot.right(), plot.bottom() - val * ph))

        if pts:
            line_path.moveTo(pts[0])
            fill_path.moveTo(plot.left(), plot.bottom())
            fill_path.lineTo(pts[0])
            for pt in pts[1:]:
                line_path.lineTo(pt)
                fill_path.lineTo(pt)
            fill_path.lineTo(pts[-1].x(), plot.bottom())
            fill_path.closeSubpath()

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill_col)
            painter.drawPath(fill_path)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(stroke_col, 1.1))
            painter.drawPath(line_path)

    painter.setPen(QColor(180, 190, 204, 205))
    painter.setFont(QFont("Segoe UI", 6))
    painter.drawText(
        QRectF(box.left() + 4.0, box.bottom() - 12.0, box.width() - 8.0, 10.0),
        Qt.AlignmentFlag.AlignCenter,
        "SHADOWS · MIDTONES · HIGHLIGHTS",
    )
    painter.restore()


# ---------------------------------------------------------------------------
# Virtualized Candidate Filmstrip (CompareFilmstripBar)
# ---------------------------------------------------------------------------

_ROLE_MEDIA_ID = Qt.ItemDataRole.UserRole + 1
_ROLE_SLOT_BADGE = Qt.ItemDataRole.UserRole + 2
_ROLE_IS_PINNED = Qt.ItemDataRole.UserRole + 3
_ROLE_RATING = Qt.ItemDataRole.UserRole + 4
_ROLE_FLAG = Qt.ItemDataRole.UserRole + 5
_ROLE_IS_FAV = Qt.ItemDataRole.UserRole + 6
_ROLE_FILENAME = Qt.ItemDataRole.UserRole + 7


class _CompareThumbSignals(QObject):
    decoded = Signal(int, bytes)


class _CompareThumbWorker(QRunnable):
    """Background WebP/file thumbnail loader for CompareFilmstripBar."""

    def __init__(self, media_id: int, thumb_repo: Any, file_path: str) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.setAutoDelete(True)
        self._media_id = int(media_id)
        self._thumb_repo = thumb_repo
        self._file_path = str(file_path or "")
        self.signals = _CompareThumbSignals()

    def run(self) -> None:
        blob = b""
        if self._thumb_repo is not None:
            try:
                raw = self._thumb_repo.get_webp_blob(self._media_id)
                if raw:
                    blob = bytes(raw)
            except Exception:
                blob = b""
            finally:
                if threading.current_thread() is not threading.main_thread():
                    eng = getattr(self._thumb_repo, "engine", None)
                    if eng is not None and hasattr(eng, "close_thread_connections"):
                        try:
                            eng.close_thread_connections()
                        except Exception:
                            pass
        if not blob and self._file_path and not _is_cloud_only_file(self._file_path):
            qimg = _decode_media_image(self._file_path, max_dim=240)
            if not qimg.isNull():
                from PySide6.QtCore import QBuffer, QByteArray, QIODevice

                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                qimg.save(buf, "PNG")
                buf.close()
                blob = bytes(ba)
        if blob:
            try:
                self.signals.decoded.emit(self._media_id, blob)
            except RuntimeError:
                pass


class _CompareFilmstripModel(QAbstractListModel):
    """Lightweight virtualized list model for Compare candidate cards."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._candidate_ids: list[int] = []
        self._active_ids: list[int] = []
        self._pinned_slot: int | None = None
        self._details: dict[int, dict[str, Any]] = {}

    def set_data_snapshot(
        self,
        candidate_ids: Sequence[int],
        active_ids: Sequence[int],
        pinned_slot: int | None,
        details: dict[int, dict[str, Any]],
    ) -> None:
        self.beginResetModel()
        self._candidate_ids = [int(m) for m in candidate_ids]
        self._active_ids = [int(m) for m in active_ids]
        self._pinned_slot = pinned_slot
        self._details = details
        self.endResetModel()

    def update_active_state(self, active_ids: Sequence[int], pinned_slot: int | None) -> None:
        self._active_ids = [int(m) for m in active_ids]
        self._pinned_slot = pinned_slot
        if self._candidate_ids:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._candidate_ids) - 1, 0))

    def update_detail(self, media_id: int, detail: dict[str, Any]) -> None:
        mid = int(media_id)
        self._details[mid] = detail
        if mid in self._candidate_ids:
            idx = self._candidate_ids.index(mid)
            qidx = self.index(idx, 0)
            self.dataChanged.emit(qidx, qidx)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._candidate_ids)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        base = super().flags(index)
        if index.isValid():
            return base | Qt.ItemFlag.ItemIsDragEnabled
        return base

    def mimeTypes(self) -> list[str]:
        return [COMPARE_MIME_MEDIA_ID]

    def mimeData(self, indexes: Sequence[QModelIndex]) -> QMimeData:
        mime = QMimeData()
        for idx in indexes:
            mid = idx.data(_ROLE_MEDIA_ID)
            if mid is not None:
                mime.setData(COMPARE_MIME_MEDIA_ID, str(int(mid)).encode("utf-8"))
                break
        return mime

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._candidate_ids)):
            return None
        mid = self._candidate_ids[index.row()]
        det = self._details.get(mid) or {}

        if role == _ROLE_MEDIA_ID:
            return mid
        if role == _ROLE_SLOT_BADGE:
            if mid in self._active_ids:
                slot = self._active_ids.index(mid)
                return ("A", "B", "C", "D")[slot] if slot < 4 else str(slot + 1)
            return ""
        if role == _ROLE_IS_PINNED:
            if self._pinned_slot is not None and 0 <= self._pinned_slot < len(self._active_ids):
                return self._active_ids[self._pinned_slot] == mid
            return False
        if role == _ROLE_RATING:
            return int(det.get("rating") or 0)
        if role == _ROLE_FLAG:
            if int(det.get("is_rejected") or 0) == 1:
                return -1
            return int(det.get("flag") or 0)
        if role == _ROLE_IS_FAV:
            return bool(det.get("is_favourite") or 0)
        if role in (_ROLE_FILENAME, Qt.ItemDataRole.ToolTipRole):
            return str(det.get("filename") or f"Media #{mid}")
        return None


class _CompareFilmstripDelegate(QStyledItemDelegate):
    """Crisp 4:3 card delegate matching BottomFilmstripDock with A/B/C/D slot badges."""

    ITEM_W = 96
    ITEM_H = 72

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._thumb_repo: Any = None
        self._details: dict[int, dict[str, Any]] = {}
        self._thumbs: OrderedDict[int, QPixmap] = OrderedDict()
        self._scaled_cache: OrderedDict[tuple[int, int, int], QPixmap] = OrderedDict()
        self._inflight: set[int] = set()
        self._theme_name: str = "wlpg_aero"
        self._dark_override: bool = False
        self._pool = QThreadPool.globalInstance()

    def set_sources(self, thumb_repo: Any, details: dict[int, dict[str, Any]]) -> None:
        self._thumb_repo = thumb_repo
        self._details = details

    def set_theme(self, theme_name: str, dark_override: bool = False) -> None:
        self._theme_name = theme_name or "wlpg_aero"
        self._dark_override = bool(dark_override)

    def clear_cache(self) -> None:
        self._thumbs.clear()
        self._scaled_cache.clear()
        self._inflight.clear()

    def sizeHint(self, _option: QStyleOptionViewItem, _index: QModelIndex) -> QSize:
        return QSize(self.ITEM_W, self.ITEM_H)

    def _on_worker_decoded(self, media_id: int, blob: bytes) -> None:
        mid = int(media_id)
        self._inflight.discard(mid)
        if not blob:
            return
        qimg = QImage.fromData(blob)
        if qimg.isNull():
            return
        pm = QPixmap.fromImage(qimg)
        if pm.isNull():
            return
        self._thumbs[mid] = pm
        self._thumbs.move_to_end(mid)
        if len(self._thumbs) > 256:
            self._thumbs.popitem(last=False)
        for sk in [k for k in self._scaled_cache if k[0] == mid]:
            self._scaled_cache.pop(sk, None)
        p = self.parent()
        if isinstance(p, QListView) and p.viewport() is not None:
            p.viewport().update()

    def _resolve_pixmap(self, media_id: int) -> QPixmap | None:
        if media_id in self._thumbs:
            self._thumbs.move_to_end(media_id)
            return self._thumbs[media_id]
        if self._thumb_repo is not None:
            try:
                blob = self._thumb_repo.get_webp_blob(media_id)
                if blob:
                    qimg = QImage.fromData(blob)
                    if not qimg.isNull():
                        pm = QPixmap.fromImage(qimg)
                        self._thumbs[media_id] = pm
                        if len(self._thumbs) > 256:
                            self._thumbs.popitem(last=False)
                        return pm
            except Exception:
                pass
        if media_id not in self._inflight:
            self._inflight.add(media_id)
            det = self._details.get(media_id) or {}
            fpath = str(det.get("file_path") or "")
            if not fpath and det.get("folder_path") and det.get("filename"):
                fpath = str(Path(str(det["folder_path"])) / str(det["filename"]))
            worker = _CompareThumbWorker(media_id, self._thumb_repo, fpath)
            worker.signals.decoded.connect(self._on_worker_decoded, Qt.ConnectionType.QueuedConnection)
            self._pool.start(worker)
        return None

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        mid = index.data(_ROLE_MEDIA_ID)
        if mid is None:
            return
        slot_badge = str(index.data(_ROLE_SLOT_BADGE) or "")
        is_pinned = bool(index.data(_ROLE_IS_PINNED))
        is_fav = bool(index.data(_ROLE_IS_FAV))
        flag_val = int(index.data(_ROLE_FLAG) or 0)
        rating_val = int(index.data(_ROLE_RATING) or 0)
        is_active = bool(slot_badge)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        tok = get_theme_tokens("dark" if self._dark_override else self._theme_name)
        card_bg = "#1B1D21" if self._dark_override else tok.bg_card
        input_bg = "#121212" if self._dark_override else tok.bg_input
        hover_bg = "#2A2E36" if self._dark_override else tok.bg_hover
        border_sub = "#32363F" if self._dark_override else tok.border_subtle

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        outer = option.rect.adjusted(2, 3, -2, -3)
        thumb_rect = outer.adjusted(2, 2, -2, -2)

        if is_active:
            painter.setBrush(QColor(tok.selection_bg if not self._dark_override else "#23334A"))
            painter.setPen(QPen(QColor("#2563EB"), 2.2))
            painter.drawRoundedRect(outer, 6, 6)
        elif is_hover:
            painter.setBrush(QColor(hover_bg))
            painter.setPen(QPen(QColor(border_sub), 1.0))
            painter.drawRoundedRect(outer, 6, 6)
        else:
            painter.setBrush(QColor(card_bg))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(outer, 6, 6)

        pm = self._resolve_pixmap(int(mid))
        clip_path = QPainterPath()
        clip_path.addRoundedRect(thumb_rect.x(), thumb_rect.y(), thumb_rect.width(), thumb_rect.height(), 4, 4)
        painter.setClipPath(clip_path)

        if pm is not None and not pm.isNull():
            tw, th = thumb_rect.width(), thumb_rect.height()
            skey = (int(mid), tw, th)
            scaled = self._scaled_cache.get(skey)
            if scaled is None:
                scaled = pm.scaled(
                    thumb_rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._scaled_cache[skey] = scaled
                if len(self._scaled_cache) > 160:
                    self._scaled_cache.popitem(last=False)
            else:
                self._scaled_cache.move_to_end(skey)
            sx = max(0, (scaled.width() - tw) // 2)
            sy = max(0, (scaled.height() - th) // 2)
            painter.drawPixmap(thumb_rect.topLeft(), scaled, QRect(sx, sy, tw, th))
        else:
            painter.fillRect(thumb_rect, QColor(input_bg))

        # Subtle dimming on inactive or rejected cards
        if flag_val == -1:
            painter.fillRect(thumb_rect, QColor(15, 23, 42, 130))
        elif not is_active and not is_hover:
            painter.fillRect(thumb_rect, QColor(0, 0, 0, 42))

        painter.setClipping(False)

        # Top-left: active slot badge (A, B, C, D) in accent blue + pin dot when pinned
        if slot_badge:
            badge_w = 24 if is_pinned else 16
            br = QRectF(thumb_rect.left() + 3, thumb_rect.top() + 3, badge_w, 15)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2563EB"))
            painter.drawRoundedRect(br, 4.0, 4.0)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            text_rect = QRectF(br.left(), br.top(), 15.0, br.height()) if is_pinned else br
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, slot_badge)
            if is_pinned:
                painter.setBrush(QColor("#FBBF24"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(br.right() - 5.5, br.center().y()), 2.6, 2.6)

        # Top-right: Picked / Rejected Flag badge
        if flag_val in (1, -1):
            fr = QRect(thumb_rect.right() - 17, thumb_rect.top() + 3, 14, 14)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 195))
            painter.drawRoundedRect(fr, 4, 4)
            px = fr.left() + 4
            painter.setPen(QPen(QColor("#E81123" if flag_val == 1 else "#CBD5E1"), 1.2))
            painter.drawLine(px, fr.top() + 2, px, fr.bottom() - 2)
            poly = QPolygonF([QPointF(px, fr.top() + 2), QPointF(fr.right() - 2, fr.top() + 5), QPointF(px, fr.top() + 8)])
            painter.setBrush(QColor("#E81123") if flag_val == 1 else Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)
            if flag_val == -1:
                painter.setPen(QPen(QColor("#EF4444"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(fr.left() + 2, fr.bottom() - 2, fr.right() - 2, fr.top() + 2)

        # Bottom-right squircle pill: Heart (when favourited) or Star + rating digit
        if is_fav or rating_val > 0:
            has_num = rating_val > 0
            pill_w = 28 if has_num else 18
            pill_h = 18
            pr = QRectF(thumb_rect.right() - pill_w - 4, thumb_rect.bottom() - pill_h - 4, pill_w, pill_h)
            painter.setPen(QPen(QColor(255, 255, 255, 55), 0.9))
            painter.setBrush(QColor(15, 23, 42, 195))
            painter.drawRoundedRect(pr, 5.0, 5.0)
            icx = (pr.left() + 8.5) if has_num else pr.center().x()
            icy = pr.center().y()
            if is_fav:
                r_h = 4.3
                hp = QPainterPath()
                hp.moveTo(icx, icy + 1.0 * r_h)
                hp.cubicTo(icx - 1.15 * r_h, icy + 0.30 * r_h, icx - 1.20 * r_h, icy - 0.72 * r_h, icx - 0.64 * r_h, icy - 0.96 * r_h)
                hp.cubicTo(icx - 0.28 * r_h, icy - 1.12 * r_h, icx - 0.06 * r_h, icy - 0.76 * r_h, icx, icy - 0.46 * r_h)
                hp.cubicTo(icx + 0.06 * r_h, icy - 0.76 * r_h, icx + 0.28 * r_h, icy - 1.12 * r_h, icx + 0.64 * r_h, icy - 0.96 * r_h)
                hp.cubicTo(icx + 1.20 * r_h, icy - 0.72 * r_h, icx + 1.15 * r_h, icy + 0.30 * r_h, icx, icy + 1.0 * r_h)
                hgrad = QLinearGradient(icx, icy - r_h, icx, icy + r_h)
                hgrad.setColorAt(0.0, QColor("#FB7185"))
                hgrad.setColorAt(1.0, QColor("#E11D48"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hgrad)
                painter.drawPath(hp)
            else:
                pts: list[QPointF] = []
                for k in range(10):
                    ang = -math.pi / 2.0 + k * (math.pi / 5.0)
                    rad = 4.6 if (k % 2 == 0) else 2.0
                    pts.append(QPointF(icx + math.cos(ang) * rad, icy + math.sin(ang) * rad))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#FBBF24"))
                painter.drawPolygon(QPolygonF(pts))
            if has_num:
                painter.setPen(QColor("#F8FAFC"))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                painter.drawText(
                    QRectF(pr.left() + 14.0, pr.top(), pr.width() - 16.0, pr.height()),
                    Qt.AlignmentFlag.AlignCenter,
                    str(rating_val),
                )

        painter.restore()


class _CompareFilmstripListView(QListView):
    """Horizontal QListView supporting wheel-to-horizontal scroll and card drag-to-pane."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._press_pos = QPointF()
        self._drag_started = False

    def wheelEvent(self, event: QWheelEvent) -> None:
        dy = event.angleDelta().y()
        dx = event.angleDelta().x()
        delta = dy if abs(dy) >= abs(dx) else dx
        if delta != 0:
            sb = self.horizontalScrollBar()
            if sb is not None:
                sb.setValue(sb.value() - int(delta * 0.7))
                event.accept()
                return
        super().wheelEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position()
            self._drag_started = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        if (
            not self._drag_started
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position() - self._press_pos).manhattanLength() >= 10
        ):
            idx = self.indexAt(self._press_pos.toPoint())
            mid = idx.data(_ROLE_MEDIA_ID)
            if mid is not None:
                self._drag_started = True
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(COMPARE_MIME_MEDIA_ID, str(int(mid)).encode("utf-8"))
                drag.setMimeData(mime)
                drag.exec(Qt.DropAction.CopyAction)
                return
        super().mouseMoveEvent(event)


class CompareFilmstripBar(QFrame):
    """Virtualized horizontal candidate filmstrip matching BottomFilmstripDock's visual language."""

    media_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CompareFilmstripBar")
        self.setFixedHeight(84)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(0)

        self.list_view = _CompareFilmstripListView(self)
        self.list_view.setFlow(QListView.Flow.LeftToRight)
        self.list_view.setWrapping(False)
        self.list_view.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_view.setMovement(QListView.Movement.Static)
        self.list_view.setViewMode(QListView.ViewMode.IconMode)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setSpacing(4)
        self.list_view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.list_view.setFrameShape(QFrame.Shape.NoFrame)
        self.list_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_view.setDragEnabled(True)
        self.list_view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list_view.setMouseTracking(True)

        self.model = _CompareFilmstripModel(self.list_view)
        self.delegate = _CompareFilmstripDelegate(self.list_view)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.clicked.connect(self._on_index_clicked)
        lay.addWidget(self.list_view, 1)

        # Edge-overlay ‹ / › scroll buttons
        self.btn_left = QPushButton("‹", self)
        self.btn_right = QPushButton("›", self)
        for btn, tip, delta in (
            (self.btn_left, "Scroll filmstrip left", -3),
            (self.btn_right, "Scroll filmstrip right", 3),
        ):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setFixedSize(28, 36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
            btn.clicked.connect(lambda _chk=False, d=delta: self._scroll_by(d))

        sb = self.list_view.horizontalScrollBar()
        if sb is not None:
            sb.rangeChanged.connect(lambda _mn, _mx: self._update_overlay_buttons())
            sb.valueChanged.connect(lambda _v: self._update_overlay_buttons())

        self.apply_theme("wlpg_aero", dark_override=False)

    def _on_index_clicked(self, index: QModelIndex) -> None:
        mid = index.data(_ROLE_MEDIA_ID)
        if mid is not None:
            self.media_clicked.emit(int(mid))

    def _scroll_by(self, cards: int) -> None:
        sb = self.list_view.horizontalScrollBar()
        if sb is not None:
            sb.setValue(sb.value() + cards * (_CompareFilmstripDelegate.ITEM_W + 4))

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_overlay_buttons()

    def _update_overlay_buttons(self) -> None:
        sb = self.list_view.horizontalScrollBar()
        can_scroll = sb is not None and sb.maximum() > 0
        h = self.height()
        w = self.width()
        cy = max(4, (h - self.btn_left.height()) // 2)
        self.btn_left.move(8, cy)
        self.btn_right.move(max(8, w - self.btn_right.width() - 8), cy)
        self.btn_left.setVisible(can_scroll and sb.value() > sb.minimum())
        self.btn_right.setVisible(can_scroll and sb.value() < sb.maximum())
        self.btn_left.raise_()
        self.btn_right.raise_()

    def set_items(
        self,
        candidate_ids: Sequence[int],
        active_ids: Sequence[int],
        pinned_slot: int | None,
        details: dict[int, dict[str, Any]],
        thumb_repo: Any,
    ) -> None:
        self.delegate.set_sources(thumb_repo, details)
        self.model.set_data_snapshot(candidate_ids, active_ids, pinned_slot, details)
        self._update_overlay_buttons()

    def update_active_state(self, active_ids: Sequence[int], pinned_slot: int | None) -> None:
        self.model.update_active_state(active_ids, pinned_slot)

    def update_media_detail(self, media_id: int, detail: dict[str, Any]) -> None:
        self.model.update_detail(media_id, detail)

    def clear_cache(self) -> None:
        self.delegate.clear_cache()

    def apply_theme(self, theme_name: str, *, dark_override: bool = False) -> None:
        self.delegate.set_theme(theme_name, dark_override=dark_override)
        tok = get_theme_tokens("dark" if dark_override else theme_name)
        bg = "#1B1D21" if dark_override else tok.bg_surface
        bd = "#2B2F36" if dark_override else tok.border_subtle
        btn_bg = "rgba(20, 22, 27, 200)" if (dark_override or tok.is_dark) else "rgba(255, 255, 255, 215)"
        btn_fg = "#F8FAFC" if (dark_override or tok.is_dark) else tok.text_primary
        btn_bd = "rgba(255, 255, 255, 45)" if (dark_override or tok.is_dark) else tok.border_subtle
        self.setStyleSheet(
            f"#CompareFilmstripBar {{ background-color: {bg}; border-top: 1px solid {bd}; }}"
        )
        self.list_view.setStyleSheet(
            f"QListView {{ background: {bg}; border: none; outline: none; }}"
        )
        btn_qss = (
            f"QPushButton {{ background: {btn_bg}; color: {btn_fg}; border: 1px solid {btn_bd}; border-radius: 6px; }}"
            f"QPushButton:hover {{ border-color: {tok.accent}; }}"
        )
        self.btn_left.setStyleSheet(btn_qss)
        self.btn_right.setStyleSheet(btn_qss)
        if self.list_view.viewport() is not None:
            self.list_view.viewport().update()
