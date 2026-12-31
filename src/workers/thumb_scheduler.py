"""
Two-tier thumbnail & face-crop scheduler for Essentials Photo Gallery:
1. BatchThumbCacheWorker: Single batched SQLite lookup from `thumbnails.db` on a dedicated
   fast-read pool so already-cached thumbnails populate in <5 ms without waiting behind slow
   RAW / video disk decodes.
2. BatchFaceCropWorker: Off-thread batched face-crop prefetch eliminating synchronous SQLite
   reads inside `MediaCardDelegate.paint()`.
3. ThumbnailWriteCoalescer: Coalesces decoded WebP blobs into batched SQLite transactions
   (`put_webp_blobs_batch`) instead of 1-by-1 single-row commits.
"""
from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QTimer, Signal, Slot
from PySide6.QtGui import QImage

from src.db.connection import DualDatabaseEngine
from src.db.repository import ThumbnailRepository


class _BatchThumbCacheSignals(QObject):
    # token, decoded_items: list[(media_id, QImage)], missing_ids: list[int]
    batch_ready = Signal(int, list, list)


class BatchThumbCacheWorker(QRunnable):
    """
    Reads a viewport batch of WebP thumbnails from `thumbnails.db` in ONE SQLite query,
    decodes them to QImages on the fast-read worker thread, and reports cache misses
    for the priority disk-decode pool.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        token: int,
        media_ids: Sequence[int],
        expected_mtimes: dict[int, int] | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.token = int(token)
        self.media_ids = [int(m) for m in media_ids]
        self.expected_mtimes = dict(expected_mtimes) if expected_mtimes else None
        self.signals = _BatchThumbCacheSignals()

    @Slot()
    def run(self) -> None:
        decoded: list[tuple[int, QImage]] = []
        missing: list[int] = []
        try:
            thumb_repo = ThumbnailRepository(self.engine)
            blobs = thumb_repo.get_webp_blobs_batch(
                self.media_ids, expected_mtimes=self.expected_mtimes
            )
            for mid in self.media_ids:
                blob = blobs.get(mid)
                if blob:
                    qimg = QImage.fromData(blob, "WEBP")
                    if not qimg.isNull():
                        decoded.append((mid, qimg))
                        continue
                missing.append(mid)
        except Exception:
            missing = list(self.media_ids)
        finally:
            try:
                if threading.current_thread() is not threading.main_thread():
                    self.engine.close_thread_connections()
            except Exception:
                pass
        try:
            self.signals.batch_ready.emit(self.token, decoded, missing)
        except RuntimeError:
            pass


def compute_centered_face_crop_rect(
    img_w: int,
    img_h: int,
    rx: float,
    ry: float,
    rw: float,
    rh: float,
    pad_factor: float = 1.38,
) -> tuple[int, int, int, int]:
    """
    Computes a pixel-space square crop (x, y, side, side) centered on the face box
    (rx + rw/2, ry + rh/2) in upright display dimensions (img_w, img_h), clamped cleanly
    inside image bounds with zero aspect distortion or down-right drift.
    """
    if img_w <= 0 or img_h <= 0:
        return (0, 0, 0, 0)
    cx_px = (float(rx) + float(rw) * 0.5) * float(img_w)
    cy_px = (float(ry) + float(rh) * 0.5) * float(img_h)
    side_px = max(float(rw) * float(img_w), float(rh) * float(img_h)) * float(pad_factor)
    side_px = max(1.0, min(side_px, float(min(img_w, img_h))))
    half = side_px * 0.5
    x0 = max(0.0, min(float(img_w) - side_px, cx_px - half))
    y0 = max(0.0, min(float(img_h) - side_px, cy_px - half))
    ix = max(0, int(round(x0)))
    iy = max(0, int(round(y0)))
    iside = max(1, min(int(round(side_px)), img_w - ix, img_h - iy))
    return (ix, iy, iside, iside)


def _apply_exif_orientation_pil(img: Any, orientation: int) -> Any:
    """Applies EXIF orientation (1..8) to a PIL Image if not already transposed."""
    from PIL import Image as _PILImage, ImageOps as _PILImageOps

    # Read disk EXIF Orientation (tag 274) BEFORE exif_transpose, because
    # ImageOps.exif_transpose strips tag 274 from the returned image.
    disk_orient = 1
    try:
        exif = img.getexif()
        if exif:
            disk_orient = int(exif.get(274) or 1)
    except Exception:
        disk_orient = 1

    try:
        img = _PILImageOps.exif_transpose(img)
    except Exception:
        pass

    target_orient = int(orientation or 1)
    if target_orient != 1 and target_orient != disk_orient:
        if disk_orient == 1:
            t = _PILImage.Transpose
            ops = {
                2: t.FLIP_LEFT_RIGHT,
                3: t.ROTATE_180,
                4: t.FLIP_TOP_BOTTOM,
                5: t.TRANSPOSE,
                6: t.ROTATE_270,
                7: t.TRANSVERSE,
                8: t.ROTATE_90,
            }
            op = ops.get(target_orient)
            if op is not None:
                img = img.transpose(op)
        else:
            orient_to_angle = {1: 0, 6: 90, 3: 180, 8: 270}
            delta_angle = (
                orient_to_angle.get(target_orient, 0)
                - orient_to_angle.get(disk_orient, 0)
            ) % 360
            if delta_angle == 90:
                img = img.rotate(-90, expand=True)
            elif delta_angle == 180:
                img = img.rotate(180, expand=True)
            elif delta_angle == 270:
                img = img.rotate(90, expand=True)
    return img


def decode_crisp_face_crop_qimage(
    fpath: str | None,
    orientation: int,
    rx: float,
    ry: float,
    rw: float,
    rh: float,
    target_size: int = 256,
    *,
    fallback_thumb_blob: bytes | None = None,
    fallback_face_blob: bytes | None = None,
    pad_factor: float = 1.38,
    return_webp: bool = False,
) -> tuple[QImage | None, bytes | None]:
    """
    Decodes a crisp, centered face crop QImage (and optional WebP bytes) at `target_size`.
    Prefers the full-resolution local file when available and online (never hydrates OneDrive
    cloud-only placeholders), falling back to cached 384px gallery thumbnail or 96px face blob.
    """
    import io
    from pathlib import Path
    from PIL import Image as _PILImage
    from src.utils.paths import is_cloud_only_file

    target = max(96, min(420, int(target_size)))

    def _pil_to_qimg_and_webp(cropped_rgb: Any) -> tuple[QImage | None, bytes | None]:
        if cropped_rgb.width > target or cropped_rgb.height > target:
            cropped_rgb = cropped_rgb.resize((target, target), _PILImage.Resampling.LANCZOS)
        elif cropped_rgb.width != cropped_rgb.height:
            s = max(1, min(cropped_rgb.width, cropped_rgb.height))
            cropped_rgb = cropped_rgb.resize((s, s), _PILImage.Resampling.LANCZOS)
        raw = cropped_rgb.tobytes("raw", "RGB")
        qimg = QImage(raw, cropped_rgb.width, cropped_rgb.height, cropped_rgb.width * 3, QImage.Format_RGB888).copy()
        webp_out: bytes | None = None
        if return_webp:
            buf = io.BytesIO()
            webp_img = cropped_rgb if cropped_rgb.width <= 96 else cropped_rgb.resize((96, 96), _PILImage.Resampling.LANCZOS)
            webp_img.save(buf, format="WEBP", quality=85)
            webp_out = buf.getvalue()
        return (qimg if not qimg.isNull() else None), webp_out

    # 1. Try full-resolution local file (only when local/online, never cloud-only placeholder)
    if fpath and rw > 0.005 and rh > 0.005:
        p = Path(fpath)
        try:
            if p.is_file() and not is_cloud_only_file(p):
                with _PILImage.open(p) as im:
                    im = _apply_exif_orientation_pil(im, orientation)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    x, y, w, h = compute_centered_face_crop_rect(im.width, im.height, rx, ry, rw, rh, pad_factor=pad_factor)
                    if w > 8 and h > 8:
                        cropped = im.crop((x, y, x + w, y + h))
                        qimg, webp_bytes = _pil_to_qimg_and_webp(cropped)
                        if qimg is not None:
                            return qimg, webp_bytes
        except Exception:
            pass

    # 2. Fallback: cached 384px gallery thumbnail
    if fallback_thumb_blob and rw > 0.005 and rh > 0.005:
        try:
            with _PILImage.open(io.BytesIO(fallback_thumb_blob)) as im:
                if im.mode != "RGB":
                    im = im.convert("RGB")
                x, y, w, h = compute_centered_face_crop_rect(im.width, im.height, rx, ry, rw, rh, pad_factor=pad_factor)
                if w > 8 and h > 8:
                    cropped = im.crop((x, y, x + w, y + h))
                    qimg, webp_bytes = _pil_to_qimg_and_webp(cropped)
                    if qimg is not None:
                        return qimg, webp_bytes
        except Exception:
            pass

    # 3. Last resort: cached 96x96 face_thumbnails blob
    if fallback_face_blob:
        qimg = QImage.fromData(fallback_face_blob, "WEBP")
        if not qimg.isNull():
            return qimg, (fallback_face_blob if return_webp else None)
    return None, None


class _BatchFaceCropSignals(QObject):
    # token, person_id, decoded_items: list[(media_id, QImage)]
    crops_ready = Signal(int, int, list)


class BatchFaceCropWorker(QRunnable):
    """Prefetches crisp confirmed face crops off the GUI thread (full-res local file when zoomed, cached fallback otherwise)."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        token: int,
        person_id: int,
        media_ids: Sequence[int],
        *,
        target_size: int = 256,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.token = int(token)
        self.person_id = int(person_id)
        self.media_ids = [int(m) for m in media_ids]
        self.target_size = max(96, min(420, int(target_size)))
        self.signals = _BatchFaceCropSignals()

    @Slot()
    def run(self) -> None:
        import os

        decoded: list[tuple[int, QImage]] = []
        try:
            thumb_repo = ThumbnailRepository(self.engine)
            face_blobs = thumb_repo.get_face_thumbnails_for_media_person_batch(
                self.media_ids, self.person_id
            )
            if self.target_size <= 112:
                for mid, blob in face_blobs.items():
                    if not blob:
                        continue
                    qimg = QImage.fromData(blob, "WEBP")
                    if not qimg.isNull():
                        decoded.append((int(mid), qimg))
            else:
                conn = self.engine.catalog_conn()
                meta_by_mid: dict[int, tuple[str, int, float, float, float, float]] = {}
                for i in range(0, len(self.media_ids), 400):
                    chunk = self.media_ids[i : i + 400]
                    ph = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"""
                        SELECT mp.media_id, f.path AS folder_path, m.filename, COALESCE(m.orientation, 1) AS orientation,
                               mp.rect_x, mp.rect_y, mp.rect_w, mp.rect_h
                        FROM media_people mp
                        JOIN media m ON m.id = mp.media_id
                        JOIN folders f ON f.id = m.folder_id
                        WHERE mp.person_id = ? AND mp.state = 1 AND mp.media_id IN ({ph})
                        ORDER BY mp.is_manual ASC, mp.id ASC;
                        """,
                        [self.person_id, *chunk],
                    ).fetchall()
                    for r in rows:
                        mid = int(r["media_id"])
                        rw = float(r["rect_w"] or 0.0)
                        rh = float(r["rect_h"] or 0.0)
                        if rw > 0.005 and rh > 0.005:
                            fpath = os.path.join(str(r["folder_path"]), str(r["filename"]))
                            meta_by_mid[mid] = (
                                fpath,
                                int(r["orientation"] or 1),
                                float(r["rect_x"] or 0.0),
                                float(r["rect_y"] or 0.0),
                                rw,
                                rh,
                            )

                thumb_blobs = thumb_repo.get_webp_blobs_batch(self.media_ids)
                for mid in self.media_ids:
                    info = meta_by_mid.get(mid)
                    fb_face = face_blobs.get(mid)
                    if info is not None:
                        fpath, orient, rx, ry, rw, rh = info
                        qimg, _ = decode_crisp_face_crop_qimage(
                            fpath,
                            orient,
                            rx,
                            ry,
                            rw,
                            rh,
                            target_size=self.target_size,
                            fallback_thumb_blob=thumb_blobs.get(mid),
                            fallback_face_blob=fb_face,
                        )
                        if qimg is not None and not qimg.isNull():
                            decoded.append((int(mid), qimg))
                            continue
                    if fb_face:
                        qimg = QImage.fromData(fb_face, "WEBP")
                        if not qimg.isNull():
                            decoded.append((int(mid), qimg))
        except Exception:
            pass
        finally:
            try:
                if threading.current_thread() is not threading.main_thread():
                    self.engine.close_thread_connections()
            except Exception:
                pass
        try:
            self.signals.crops_ready.emit(self.token, self.person_id, decoded)
        except RuntimeError:
            pass


class ThumbnailWriteCoalescer(QObject):
    """
    Thread-safe write buffer coalescing newly generated WebP thumbnails into batched
    `thumbnails.db` commits (`put_webp_blobs_batch`) every `batch_size` items or `flush_ms`.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        *,
        batch_size: int = 16,
        flush_ms: int = 150,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.batch_size = max(1, int(batch_size))
        self._lock = threading.Lock()
        self._pending: dict[int, tuple[int, bytes, int, int, int]] = {}
        self._pending_sigs: dict[int, tuple[int, int, int, int, float, bytes]] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(20, int(flush_ms)))
        self._timer.timeout.connect(self.flush)

    def enqueue(
        self,
        media_id: int,
        webp_bytes: bytes,
        mtime: int,
        width: int = 256,
        height: int = 256,
    ) -> None:
        """Queues a WebP blob from any worker thread; flushes automatically when full."""
        should_flush_now = False
        with self._lock:
            self._pending[int(media_id)] = (
                int(media_id),
                webp_bytes,
                int(mtime),
                int(width),
                int(height),
            )
            if len(self._pending) >= self.batch_size:
                should_flush_now = True
        if should_flush_now:
            self.flush()
        else:
            # Arm single-shot flush timer safely from any thread
            QTimer.singleShot(0, self._arm_timer)

    def enqueue_signature(
        self,
        media_id: int,
        mtime: int,
        phash64: int,
        dhash64: int,
        sharpness: float,
        lab_haar: bytes,
        color_mask: int = 0,
        doc_screen_score: float = -1.0,
    ) -> None:
        """Queues precomputed visual signatures alongside thumbnails for batched SQLite commit."""
        should_flush_now = False
        with self._lock:
            self._pending_sigs[int(media_id)] = (
                int(media_id),
                int(mtime),
                int(phash64),
                int(dhash64),
                float(sharpness),
                bytes(lab_haar) if lab_haar else b"",
                int(color_mask),
                float(doc_screen_score),
            )
            if len(self._pending_sigs) >= self.batch_size:
                should_flush_now = True
        if should_flush_now:
            self.flush()
        else:
            QTimer.singleShot(0, self._arm_timer)

    @Slot()
    def _arm_timer(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    @Slot()
    def flush(self) -> int:
        """Commits all buffered WebP thumbnails and visual signatures in batched SQLite transactions."""
        with self._lock:
            if not self._pending and not self._pending_sigs:
                return 0
            batch = list(self._pending.values())
            sig_batch = list(self._pending_sigs.values())
            self._pending.clear()
            self._pending_sigs.clear()
        committed = 0
        try:
            thumb_repo = ThumbnailRepository(self.engine)
            if batch:
                thumb_repo.put_webp_blobs_batch(batch)
                committed += len(batch)
            if sig_batch:
                thumb_repo.upsert_signatures_batch(sig_batch)
                if not batch:
                    committed += len(sig_batch)
            return committed
        except Exception:
            return 0


def order_ids_by_viewport_center(media_ids: Sequence[int]) -> list[int]:
    """
    Orders visible + buffer media IDs starting from the center of the viewport outward
    so tiles directly in front of the user decode before off-screen prefetch buffer items.
    """
    n = len(media_ids)
    if n <= 2:
        return list(media_ids)
    mid = n // 2
    ordered: list[int] = [media_ids[mid]]
    offset = 1
    while mid - offset >= 0 or mid + offset < n:
        if mid - offset >= 0:
            ordered.append(media_ids[mid - offset])
        if mid + offset < n:
            ordered.append(media_ids[mid + offset])
        offset += 1
    return ordered
