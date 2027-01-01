"""
Bounded, generation-guarded off-thread neighbor prefetch cache and fluidity helpers
for SingleMediaViewer (v0.31.0 Part 2).

- Prefetches ±2 neighboring still photos (+1, -1, +2, -2) on a dedicated 2-thread QThreadPool.
- Strictly bounded LRU cache (max 7 entries, <= 128 MB estimated byte budget).
- Zero QPixmap off the GUI thread (decodes plain NumPy RGB/alpha arrays).
- Skips videos, missing files, offline volumes, and OneDrive cloud-only stubs (is_cloud_only_stat).
- Also hosts sticky Lock-Zoom framing and neutral-mode double-click 1:1 <-> Fit helpers.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QPixmap

from src.imaging.image_loader import (
    JXR_EXT_SET,
    RAW_EXT_SET,
    decode_jxr_pil,
    decode_pil_to_srgb_and_alpha,
    decode_raw_embedded_preview_with_sensor_size,
    decode_raw_to_srgb,
    is_animated_image_file,
)
from src.utils.paths import is_cloud_only_stat, is_volume_offline

logger = logging.getLogger(__name__)

_VIDEO_DOT_EXTS: frozenset[str] = frozenset(
    {
        ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".wmv",
        ".flv", ".webm", ".3gp", ".3g2", ".ts", ".mts", ".m2ts",
        ".mpg", ".mpeg", ".asf", ".mod",
    }
)
CacheKey = tuple[str, int, int, int, int]  # (norm_path, mtime_ns, size, orientation, metadata_dirty)


@dataclass(slots=True)
class DecodedViewerFrame:
    """Plain-data decoded image frame safe to produce on a worker thread."""

    rgb: np.ndarray
    alpha: np.ndarray | None
    disk_orient: int
    effective_orient: int
    is_anim: bool
    delta_angle: int
    raw_needs_full_demosaic: bool
    raw_sensor_size: tuple[int, int] | None
    byte_size: int
    display_proxy_rgb: np.ndarray | None = None
    display_proxy_alpha: np.ndarray | None = None
    proxy_scale: float = 1.0
    scrub_proxy_rgb: np.ndarray | None = None
    scrub_proxy_alpha: np.ndarray | None = None
    scrub_proxy_scale: float = 1.0


def _build_proxies(
    rgb: np.ndarray, alpha: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray | None, float, np.ndarray, np.ndarray | None, float]:
    import cv2

    h, w = rgb.shape[:2]
    max_dim = 1280
    if max(h, w) > max_dim:
        p_scale = max_dim / float(max(h, w))
        pw, ph = max(1, int(round(w * p_scale))), max(1, int(round(h * p_scale)))
        d_rgb = cv2.resize(rgb, (pw, ph), interpolation=cv2.INTER_AREA)
        d_alpha = cv2.resize(alpha, (pw, ph), interpolation=cv2.INTER_AREA) if alpha is not None else None
    else:
        d_rgb, d_alpha, p_scale = rgb, alpha, 1.0

    scrub_dim = 960
    if max(h, w) > scrub_dim:
        s_scale = scrub_dim / float(max(h, w))
        sw, sh = max(1, int(round(w * s_scale))), max(1, int(round(h * s_scale)))
        s_rgb = cv2.resize(d_rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        s_alpha = cv2.resize(d_alpha, (sw, sh), interpolation=cv2.INTER_AREA) if d_alpha is not None else None
    else:
        s_rgb, s_alpha, s_scale = d_rgb, d_alpha, 1.0
    return d_rgb, d_alpha, p_scale, s_rgb, s_alpha, s_scale


def decode_still_image_frame(
    file_path: Path,
    orientation: int = 1,
    metadata_dirty: int = 0,
) -> DecodedViewerFrame | None:
    """Decode a still photo into a DecodedViewerFrame off-thread (never uses QPixmap)."""
    ext = file_path.suffix.lstrip(".").lower()
    if ext in JXR_EXT_SET:
        pil_jxr = decode_jxr_pil(file_path)
        if pil_jxr is not None:
            rgb_arr, alpha_arr = decode_pil_to_srgb_and_alpha(pil_jxr)
            bsize = int(rgb_arr.nbytes) + (int(alpha_arr.nbytes) if alpha_arr is not None else 0)
            return DecodedViewerFrame(
                rgb=rgb_arr,
                alpha=alpha_arr,
                disk_orient=1,
                effective_orient=int(orientation or 1),
                is_anim=False,
                delta_angle=0,
                raw_needs_full_demosaic=False,
                raw_sensor_size=None,
                byte_size=bsize,
            )
        return None
    if ext in RAW_EXT_SET:
        rgb_raw, is_preview, sensor_size = decode_raw_embedded_preview_with_sensor_size(file_path)
        if rgb_raw is not None:
            return DecodedViewerFrame(
                rgb=rgb_raw,
                alpha=None,
                disk_orient=1,
                effective_orient=int(orientation or 1),
                is_anim=False,
                delta_angle=0,
                raw_needs_full_demosaic=bool(is_preview),
                raw_sensor_size=sensor_size,
                byte_size=int(rgb_raw.nbytes),
            )

    try:
        is_anim = is_animated_image_file(file_path)
        with Image.open(file_path) as img:
            disk_orient = 1
            if not is_anim:
                try:
                    disk_exif = img.getexif()
                    disk_orient = int(disk_exif.get(0x0112) or 1)
                except Exception:
                    disk_orient = 1
            rgb_arr, alpha_arr = decode_pil_to_srgb_and_alpha(img)
            target_orient = int(orientation or 1)
            eff_orient = target_orient
            delta_angle = 0
            if disk_orient != 1 and target_orient == 1 and int(metadata_dirty or 0) == 0:
                eff_orient = disk_orient
            elif target_orient != disk_orient and (
                int(metadata_dirty or 0) == 1 or target_orient in (3, 6, 8)
            ):
                orient_to_angle = {1: 0, 6: 90, 3: 180, 8: 270}
                delta_angle = (
                    orient_to_angle.get(target_orient, 0)
                    - orient_to_angle.get(disk_orient, 0)
                ) % 360
                if delta_angle != 0:
                    k = {90: -1, 180: 2, 270: 1}[delta_angle]
                    rgb_arr = np.ascontiguousarray(np.rot90(rgb_arr, k))
                    if alpha_arr is not None:
                        alpha_arr = np.ascontiguousarray(np.rot90(alpha_arr, k))
            bsize = int(rgb_arr.nbytes) + (int(alpha_arr.nbytes) if alpha_arr is not None else 0)
            return DecodedViewerFrame(
                rgb=rgb_arr,
                alpha=alpha_arr,
                disk_orient=disk_orient,
                effective_orient=eff_orient,
                is_anim=bool(is_anim),
                delta_angle=delta_angle,
                raw_needs_full_demosaic=False,
                raw_sensor_size=None,
                byte_size=bsize,
            )
    except Exception:
        if file_path.suffix.lower() in RAW_EXT_SET:
            rgb_raw = decode_raw_to_srgb(file_path)
            if rgb_raw is not None:
                return DecodedViewerFrame(
                    rgb=rgb_raw,
                    alpha=None,
                    disk_orient=1,
                    effective_orient=int(orientation or 1),
                    is_anim=False,
                    delta_angle=0,
                    raw_needs_full_demosaic=False,
                    raw_sensor_size=None,
                    byte_size=int(rgb_raw.nbytes),
                )
    return None


class _PrefetchSignals(QObject):
    decoded = Signal(int, object, object)   # (generation, cache_key, DecodedViewerFrame)
    finished = Signal(int, object)          # (generation, cache_key)


class _PrefetchWorker(QRunnable):
    """Module-level QRunnable (setAutoDelete=False) that decodes one neighbor still image."""

    def __init__(
        self,
        generation: int,
        cache_key: CacheKey,
        file_path: Path,
        orientation: int,
        metadata_dirty: int,
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.cache_key = cache_key
        self.file_path = Path(file_path)
        self.orientation = int(orientation or 1)
        self.metadata_dirty = int(metadata_dirty or 0)
        self.cancel_flag = cancel_flag
        self.signals = _PrefetchSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set():
                return
            if is_volume_offline(self.file_path):
                return
            try:
                st = os.stat(self.file_path)
            except OSError:
                return
            if is_cloud_only_stat(st):
                return
            if self.cancel_flag.is_set():
                return
            frame = decode_still_image_frame(
                self.file_path,
                orientation=self.orientation,
                metadata_dirty=self.metadata_dirty,
            )
            if frame is not None and not self.cancel_flag.is_set():
                # Pre-compute 1280px/960px display proxies off-thread so GUI cache hits skip cv2.resize.
                if frame.display_proxy_rgb is None:
                    (
                        frame.display_proxy_rgb,
                        frame.display_proxy_alpha,
                        frame.proxy_scale,
                        frame.scrub_proxy_rgb,
                        frame.scrub_proxy_alpha,
                        frame.scrub_proxy_scale,
                    ) = _build_proxies(frame.rgb, frame.alpha)
                try:
                    self.signals.decoded.emit(self.generation, self.cache_key, frame)
                except RuntimeError:
                    pass
        except Exception as exc:
            logger.debug("Viewer prefetch decode failed for %s: %s", self.file_path, exc)
        finally:
            try:
                self.signals.finished.emit(self.generation, self.cache_key)
            except RuntimeError:
                pass


class ViewerPrefetchCache(QObject):
    """Bounded LRU cache & 2-thread background prefetcher for SingleMediaViewer."""

    DEFAULT_MAX_ENTRIES = 7
    DEFAULT_MAX_BYTES = 192 * 1024 * 1024  # 192 MB (fits ±2 24 MP neighbors without thrashing)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        super().__init__(parent)
        self.max_entries = max(1, int(max_entries))
        self.max_bytes = max(1024 * 1024, int(max_bytes))
        self._cache: OrderedDict[CacheKey, DecodedViewerFrame] = OrderedDict()
        self._total_bytes: int = 0
        self._generation: int = 0
        self._priority_rank: dict[CacheKey, int] = {}
        self._active_workers: dict[CacheKey, tuple[_PrefetchWorker, threading.Event]] = {}
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._pending_neighbors: list[tuple[Path, bool, int, int]] | None = None
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._flush_debounced_neighbors)

    @staticmethod
    def _norm_path(file_path: str | Path) -> str:
        return os.path.normcase(os.path.normpath(str(file_path)))

    @classmethod
    def make_cache_key(
        cls,
        file_path: str | Path,
        orientation: int = 1,
        metadata_dirty: int = 0,
    ) -> CacheKey | None:
        p = Path(file_path)
        try:
            st = os.stat(p)
        except OSError:
            return None
        if is_cloud_only_stat(st):
            return None
        return (
            cls._norm_path(p),
            int(st.st_mtime_ns),
            int(st.st_size),
            int(orientation or 1),
            int(metadata_dirty or 0),
        )

    def get(
        self,
        file_path: str | Path,
        orientation: int = 1,
        metadata_dirty: int = 0,
    ) -> DecodedViewerFrame | None:
        key = self.make_cache_key(file_path, orientation, metadata_dirty)
        if key is None:
            return None
        frame = self._cache.get(key)
        if frame is not None:
            self._cache.move_to_end(key)
        return frame

    def put(self, key: CacheKey, frame: DecodedViewerFrame) -> None:
        if frame.byte_size > self.max_bytes:
            return
        # Never let a lower-priority neighbor (e.g. -1) evict a higher-priority active neighbor (e.g. +1).
        new_rank = self._priority_rank.get(key)
        if new_rank is not None and key not in self._cache:
            protected_bytes = sum(
                f.byte_size
                for k, f in self._cache.items()
                if self._priority_rank.get(k, 999) < new_rank
            )
            if protected_bytes + frame.byte_size > self.max_bytes:
                return
        old = self._cache.pop(key, None)
        if old is not None:
            self._total_bytes = max(0, self._total_bytes - old.byte_size)
        self._cache[key] = frame
        self._total_bytes += frame.byte_size
        while len(self._cache) > self.max_entries or self._total_bytes > self.max_bytes:
            # Prefer evicting non-priority / lowest-priority LRU entry first.
            evict_key = next(
                (k for k in self._cache if k != key and self._priority_rank.get(k, 999) > (new_rank if new_rank is not None else -1)),
                next(iter(self._cache)),
            )
            evicted = self._cache.pop(evict_key)
            self._total_bytes = max(0, self._total_bytes - evicted.byte_size)

    def invalidate(self, file_path: str | Path | None) -> None:
        if file_path is None:
            return
        norm = self._norm_path(file_path)
        for k in [key for key in self._cache if key[0] == norm]:
            evicted = self._cache.pop(k, None)
            if evicted is not None:
                self._total_bytes = max(0, self._total_bytes - evicted.byte_size)

    def clear(self) -> None:
        self._cancel_active()
        self._cache.clear()
        self._total_bytes = 0

    def shutdown(self, wait_ms: int = 2000) -> None:
        self._cancel_active()
        self._pool.waitForDone(wait_ms)
        self._cache.clear()
        self._total_bytes = 0

    def _cancel_active(self) -> None:
        self._debounce_timer.stop()
        self._pending_neighbors = None
        self._generation += 1
        for _worker, flag in list(self._active_workers.values()):
            flag.set()

    def _flush_debounced_neighbors(self) -> None:
        pending = self._pending_neighbors
        self._pending_neighbors = None
        if pending is not None:
            self.schedule_neighbors(pending, debounce_ms=0)

    def schedule_neighbors(
        self,
        neighbors: list[tuple[Path, bool, int, int]],
        *,
        debounce_ms: int = 0,
    ) -> None:
        """Queue up to 4 neighboring still photos for background decode.

        Preserves already in-flight decodes whose key is still in the desired neighbor set
        (e.g. +2 becoming +1 while holding ->) so rapid stepping never wastes decode work.
        """
        if debounce_ms > 0:
            self._pending_neighbors = list(neighbors)
            self._debounce_timer.start(int(debounce_ms))
            return
        self._debounce_timer.stop()
        self._pending_neighbors = None
        desired: list[tuple[CacheKey, Path, int, int]] = []
        seen_keys: set[CacheKey] = set()
        for fpath, is_video, orient, dirty in neighbors:
            if is_video or is_volume_offline(fpath):
                continue
            key = self.make_cache_key(fpath, orient, dirty)
            if key is None or key in seen_keys:
                continue
            seen_keys.add(key)
            desired.append((key, fpath, orient, dirty))

        self._priority_rank = {key: rank for rank, (key, _, _, _) in enumerate(desired)}
        self._generation += 1
        gen = self._generation

        # Cancel ONLY stale workers that are no longer in the desired neighbor set.
        for active_key, (_w, flag) in list(self._active_workers.items()):
            if active_key not in seen_keys:
                flag.set()

        for key, fpath, orient, dirty in desired:
            if key in self._cache or key in self._active_workers:
                continue
            cancel_flag = threading.Event()
            worker = _PrefetchWorker(gen, key, fpath, orient, dirty, cancel_flag)
            worker.signals.decoded.connect(self._on_decoded, Qt.ConnectionType.QueuedConnection)
            worker.signals.finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
            self._active_workers[key] = (worker, cancel_flag)
            self._pool.start(worker)

    @Slot(int, object, object)
    def _on_decoded(self, generation: int, key: CacheKey, frame: DecodedViewerFrame) -> None:
        # Accept frames from the current generation OR still-desired keys from an earlier step.
        if generation != self._generation and key not in self._priority_rank:
            return
        self.put(key, frame)

    @Slot(int, object)
    def _on_finished(self, generation: int, key: CacheKey) -> None:
        cur = self._active_workers.get(key)
        if cur is not None and cur[0].generation == generation:
            self._active_workers.pop(key, None)

    def wait_for_done(self, msecs: int = 3000) -> bool:
        return bool(self._pool.waitForDone(msecs))

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def __len__(self) -> int:
        return len(self._cache)


def try_apply_prefetched_frame(
    viewer: Any,
    file_path: Path,
    orientation: int,
    metadata_dirty: int,
) -> tuple[bool, bool, int]:
    """If `file_path` is in viewer._prefetch_cache, hydrate viewer buffers immediately."""
    cache: ViewerPrefetchCache | None = getattr(viewer, "_prefetch_cache", None)
    if cache is None:
        return False, False, 0
    frame = cache.get(file_path, orientation=orientation, metadata_dirty=metadata_dirty)
    if frame is None:
        return False, False, 0
    viewer.master_np_rgb = frame.rgb
    viewer.master_alpha = frame.alpha
    viewer.master_pil_image = Image.fromarray(viewer.master_np_rgb)
    viewer._raw_needs_full_demosaic = bool(frame.raw_needs_full_demosaic)
    viewer._raw_sensor_size = frame.raw_sensor_size
    viewer.current_orientation = int(frame.effective_orient or 1)
    if frame.display_proxy_rgb is not None:
        from src.imaging.opencv_engine import invalidate_stage_cache

        invalidate_stage_cache(getattr(viewer, "current_media_id", None))
        viewer._master_render_gen = int(getattr(viewer, "_master_render_gen", 0)) + 1
        viewer._master_render_dirty = False
        viewer.display_proxy_rgb = frame.display_proxy_rgb
        viewer.display_proxy_alpha = frame.display_proxy_alpha
        viewer._proxy_scale = float(frame.proxy_scale)
        viewer.scrub_proxy_rgb = frame.scrub_proxy_rgb
        viewer.scrub_proxy_alpha = frame.scrub_proxy_alpha
        viewer._scrub_proxy_scale = float(frame.scrub_proxy_scale)
    return True, bool(frame.is_anim), int(frame.delta_angle)


def schedule_viewer_neighbor_prefetch(mw: Any) -> None:
    """Resolve ±2 neighbors (+1, -1, +2, -2) for the active viewer sequence and prefetch them."""
    mv = getattr(mw, "_media_viewer", None)
    cache: ViewerPrefetchCache | None = getattr(mv, "_prefetch_cache", None) if mv is not None else None
    if cache is None:
        return

    neighbors: list[tuple[Path, bool, int, int]] = []
    offsets = (1, 2, -1, -2)

    # 1. External standalone sibling sequence
    ext_files: list[Path] | None = getattr(mw, "_external_standalone_files", None)
    if ext_files:
        idx = int(getattr(mw, "_external_standalone_index", -1))
        if 0 <= idx < len(ext_files) and len(ext_files) > 1:
            seen: set[int] = {idx}
            for d in offsets:
                ni = (idx + d) % len(ext_files)
                if ni in seen:
                    continue
                seen.add(ni)
                p = ext_files[ni]
                is_vid = p.suffix.lower() in _VIDEO_DOT_EXTS
                neighbors.append((p, is_vid, 1, 0))
        cache.schedule_neighbors(neighbors, debounce_ms=100)
        return

    curr_id = getattr(mv, "current_media_id", None)
    if curr_id is None:
        return

    # 2. Override navigation sequence (e.g. Batch People) or Grid catalog_model sequence
    nav_ids: list[int] | None = getattr(mw, "viewer_nav_media_ids", None)
    target_ids: list[int] = []
    if nav_ids and int(curr_id) in nav_ids and len(nav_ids) > 1:
        pos = nav_ids.index(int(curr_id))
        seen_idx: set[int] = {pos}
        for d in offsets:
            ni = (pos + d) % len(nav_ids)
            if ni not in seen_idx:
                seen_idx.add(ni)
                target_ids.append(int(nav_ids[ni]))
    else:
        model = getattr(mw, "catalog_model", None)
        records = getattr(model, "_records", None) if model is not None else None
        if records and len(records) > 1:
            pos = model.record_index_for_id(int(curr_id))
            if pos is not None:
                seen_idx = {pos}
                for d in offsets:
                    ni = (pos + d) % len(records)
                    if ni not in seen_idx:
                        seen_idx.add(ni)
                        target_ids.append(int(records[ni].id))

    if not target_ids:
        return

    try:
        conn = mw.catalog_repo.engine.catalog_conn()
        ph = ",".join("?" for _ in target_ids)
        rows = conn.execute(
            f"""
            SELECT m.id, f.path AS folder_path, m.filename,
                   COALESCE(m.is_video, 0) AS is_video,
                   COALESCE(m.orientation, 1) AS orientation,
                   COALESCE(m.metadata_dirty, 0) AS metadata_dirty,
                   m.width,
                   COALESCE(f.volume_offline, 0) AS volume_offline
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.id IN ({ph}) AND COALESCE(m.is_missing, 0) = 0;
            """,
            target_ids,
        ).fetchall()
        by_id = {int(r["id"]): r for r in rows}
        for mid in target_ids:
            r = by_id.get(mid)
            if r is None or bool(r["volume_offline"]):
                continue
            eff_orient = int(r["orientation"] or 1)
            eff_dirty = 0 if (r["width"] is None and eff_orient == 1) else int(r["metadata_dirty"] or 0)
            neighbors.append(
                (Path(str(r["folder_path"])) / str(r["filename"]), bool(r["is_video"]), eff_orient, eff_dirty)
            )
    except Exception as exc:
        logger.debug("Failed to resolve prefetch neighbors: %s", exc)
        return

    cache.schedule_neighbors(neighbors, debounce_ms=100)


def capture_locked_zoom_state(viewer: Any) -> tuple[float, float, float] | None:
    """Capture outgoing (zoom_factor, norm_center_x, norm_center_y) when Lock zoom is enabled."""
    if not getattr(viewer, "_zoom_locked", False) or getattr(viewer, "current_is_video", False):
        return None
    gv = getattr(viewer, "graphics_view", None)
    scene = getattr(viewer, "scene", None)
    if gv is None or scene is None:
        return None
    sr = scene.sceneRect()
    if sr.isEmpty() or sr.width() <= 0 or sr.height() <= 0:
        return None
    zoom_val = float(getattr(gv, "zoom_level", 1.0) or 1.0)
    vp_center = gv.viewport().rect().center()
    scene_center = gv.mapToScene(vp_center)
    nx = max(0.0, min(1.0, (scene_center.x() - sr.left()) / sr.width()))
    ny = max(0.0, min(1.0, (scene_center.y() - sr.top()) / sr.height()))
    return (zoom_val, nx, ny)


def apply_locked_zoom_state(
    viewer: Any,
    state: tuple[float, float, float] | None,
) -> bool:
    """Apply captured (zoom_factor, norm_center_x, norm_center_y) to the incoming still photo."""
    if not getattr(viewer, "_zoom_locked", False) or state is None or getattr(viewer, "current_is_video", False):
        return False
    gv = getattr(viewer, "graphics_view", None)
    scene = getattr(viewer, "scene", None)
    if gv is None or scene is None:
        return False
    sr = scene.sceneRect()
    if sr.isEmpty() or sr.width() <= 0 or sr.height() <= 0:
        return False
    zoom_val, nx, ny = state
    viewer.current_zoom_mode = "custom"
    gv.set_zoom(float(zoom_val))
    target_x = sr.left() + max(0.0, min(1.0, float(nx))) * sr.width()
    target_y = sr.top() + max(0.0, min(1.0, float(ny))) * sr.height()
    gv.centerOn(target_x, target_y)
    return True


def handle_viewer_double_click_zoom(viewer: Any, event: Any) -> bool:
    """Toggle 1:1 Actual Size (centered on click) <-> Fit to Window in neutral viewing mode."""
    if getattr(viewer, "current_is_video", False):
        return False
    if hasattr(viewer, "is_in_edit_mode") and viewer.is_in_edit_mode():
        return False
    if getattr(viewer, "is_face_tag_mode", False):
        return False
    if getattr(viewer, "master_np_rgb", None) is None:
        return False

    gv = getattr(viewer, "graphics_view", None)
    if gv is None:
        return False
    vp_pt = event.position().toPoint() if hasattr(event, "position") else event.pos()
    # Do not hijack double-clicks on interactive scene overlays (face badges/boxes/light gizmos).
    for item in gv.items(vp_pt):
        cls_name = type(item).__name__
        if cls_name in ("_FaceNameBadgeItem", "_FaceTagTargetBoxItem", "_VirtualLightGizmoItem"):
            return False

    curr_zoom = float(getattr(gv, "zoom_level", 1.0) or 1.0)
    curr_mode = str(getattr(viewer, "current_zoom_mode", "fit"))
    is_at_actual = curr_mode == "100" or (curr_mode == "custom" and abs(curr_zoom - 1.0) < 0.03)
    if is_at_actual:
        viewer.set_zoom_mode("fit")
    else:
        scene_pt = gv.mapToScene(vp_pt)
        viewer.set_zoom_mode("100")
        gv.centerOn(scene_pt)
    return True


def render_display_proxy_fast(viewer: Any) -> bool:
    """Render pre-scaled display_proxy_rgb in Fit-to-Window mode without a full-res QPixmap upload."""
    if (
        getattr(viewer, "_zoom_locked", False)
        or (hasattr(viewer, "is_in_edit_mode") and viewer.is_in_edit_mode())
        or getattr(viewer, "master_np_rgb", None) is None
        or getattr(viewer, "display_proxy_rgb", None) is None
        or float(getattr(viewer, "_proxy_scale", 1.0)) >= 0.99
    ):
        return False
    rec = getattr(viewer, "current_recipe", None)
    if rec is not None and hasattr(rec, "is_default") and not rec.is_default():
        return False

    proxy_rgb = viewer.display_proxy_rgb
    proxy_alpha = getattr(viewer, "display_proxy_alpha", None)
    pix = viewer._build_pixmap_from_rgb_and_alpha(proxy_rgb, proxy_alpha)
    master_h, master_w = viewer.master_np_rgb.shape[:2]
    scale_factor = master_w / float(max(1, pix.width()))

    viewer._using_display_proxy_pixmap = True
    viewer._is_thumbnail_preview_only = False
    viewer._logical_image_size = (int(master_w), int(master_h))
    viewer._adjusted_pixmap = None
    viewer._original_pixmap = None
    viewer.current_pil_image = Image.fromarray(proxy_rgb)
    viewer.pixmap_item.setPixmap(pix)
    viewer.pixmap_item.setScale(scale_factor)
    viewer._update_alpha_backdrop(master_w, master_h, proxy_alpha is not None)
    rect = QRectF(0, 0, master_w, master_h)
    viewer.scene.setSceneRect(rect)
    if hasattr(viewer.scene, "crop_rect_item"):
        viewer.scene.crop_rect_item.set_image_rect(rect)
    viewer.image_changed.emit(viewer.current_pil_image)
    if hasattr(viewer, "_current_people_regions") and not viewer.current_is_video:
        viewer.render_face_regions(viewer._current_people_regions)
    viewer._sync_virtual_light_gizmos()
    return True


def ensure_full_res_pixmap(viewer: Any) -> bool:
    """Promote viewer from display-proxy pixmap to full-resolution master pixmap if needed."""
    if not getattr(viewer, "_using_display_proxy_pixmap", False):
        return False
    viewer._using_display_proxy_pixmap = False
    if getattr(viewer, "master_np_rgb", None) is not None and not getattr(viewer, "current_is_video", False):
        viewer._render_current_recipe()
        return True
    return False


def maybe_promote_display_proxy_for_zoom(viewer: Any, zoom_pct: int) -> None:
    """Automatically promote display-proxy pixmap to full-res when zooming past proxy scale."""
    if not getattr(viewer, "_using_display_proxy_pixmap", False):
        return
    proxy_scale = float(getattr(viewer, "_proxy_scale", 1.0) or 1.0)
    if (zoom_pct / 100.0) > proxy_scale * 1.05 or zoom_pct >= 98:
        ensure_full_res_pixmap(viewer)


def resolve_logical_image_size(
    pix_w: int,
    pix_h: int,
    rec_w: int | None = None,
    rec_h: int | None = None,
    orientation: int = 1,
) -> tuple[int, int]:
    """Return true EXIF-oriented (w, h) from catalog record dims, falling back to pixmap dims."""
    w, h = int(rec_w or 0), int(rec_h or 0)
    if w > 0 and h > 0:
        if int(orientation or 1) in (5, 6, 7, 8) and (pix_w == pix_h or (w > h) != (pix_w > pix_h)):
            w, h = h, w
        return (w, h)
    return (max(1, int(pix_w)), max(1, int(pix_h)))


def load_media_thumbnail_preview(
    viewer: Any,
    media_id: int | None,
    file_path: str | Path,
    thumb_blob: bytes,
    *,
    true_width: int | None = None,
    true_height: int | None = None,
    orientation: int = 1,
) -> bool:
    """Display an already-cached thumbnails.db WebP blob immediately (< 3 ms) during rapid key-hold.

    Scales pixmap_item into the photo's true EXIF-oriented logical scene size (true_w, true_h)
    so Fit-to-Window fills the viewport with zero size jump when the sharp proxy/master swaps in,
    while genuinely small images (true_w <= vw and true_h <= vh) remain capped at 1:1.
    """
    pm = QPixmap()
    if not thumb_blob or not pm.loadFromData(thumb_blob) or pm.isNull():
        return False
    true_w, true_h = resolve_logical_image_size(
        pm.width(), pm.height(), true_width, true_height, orientation
    )
    scale_factor = true_w / float(max(1, pm.width()))
    viewer.current_media_id = int(media_id) if media_id is not None else None
    viewer.current_file_path = Path(file_path)
    viewer.current_is_video = False
    viewer._stop_animated_image()
    viewer.release_video_source()
    viewer.media_stack.setCurrentIndex(0)
    viewer._clear_face_overlays()
    viewer._purge_all_transient_scene_items()
    viewer._using_display_proxy_pixmap = False
    viewer._is_thumbnail_preview_only = True
    viewer._logical_image_size = (true_w, true_h)
    viewer.pixmap_item.setPixmap(pm)
    viewer.pixmap_item.setScale(scale_factor)
    viewer._update_alpha_backdrop(true_w, true_h, False)
    rect = QRectF(0, 0, true_w, true_h)
    viewer.scene.setSceneRect(rect)
    if hasattr(viewer.scene, "crop_rect_item"):
        viewer.scene.crop_rect_item.set_image_rect(rect)
    viewer.set_zoom_mode("fit")
    return True


def _ensure_glide_state(mw: Any) -> dict[str, Any]:
    st = getattr(mw, "_viewer_glide_state", None)
    if st is None:
        timer = QTimer(mw)
        timer.setSingleShot(True)
        timer.setInterval(120)
        st = {
            "timer": timer,
            "last_step_ts": 0.0,
            "pending_media_id": None,
            "pending_needs_full_load": False,
        }
        timer.timeout.connect(lambda: _on_glide_settle(mw))
        mw._viewer_glide_state = st
    return st


def _on_glide_settle(mw: Any) -> None:
    st = _ensure_glide_state(mw)
    mid = st.get("pending_media_id")
    needs_full = bool(st.get("pending_needs_full_load", False))
    st["pending_media_id"] = None
    st["pending_needs_full_load"] = False
    if mid is None or getattr(mw, "central_stack", None) is None:
        return
    if mw.central_stack.currentWidget() != getattr(mw, "_media_viewer", None):
        return
    if needs_full:
        mw.open_single_viewer(int(mid))
        return
    is_vid = bool(getattr(mw.media_viewer, "current_is_video", False))
    if hasattr(mw.ribbon, "set_video_viewer_mode"):
        mw.ribbon.set_video_viewer_mode(is_vid)
    if hasattr(mw.right_tag_dock, "set_video_mode"):
        mw.right_tag_dock.set_video_mode(is_vid)
    summary = mw.catalog_repo.get_selection_summary([int(mid)])
    mw.right_tag_dock.bind_selection([int(mid)], summary)
    from src.ui.exiftool_enrichment_helper import schedule_exiftool_enrichment
    schedule_exiftool_enrichment(mw, int(mid), summary)
    mw._refresh_effects_gallery_thumbnails()
    schedule_viewer_neighbor_prefetch(mw)


def cancel_viewer_glide_settle(mw: Any) -> None:
    st = getattr(mw, "_viewer_glide_state", None)
    if st is not None:
        st["timer"].stop()
        st["pending_media_id"] = None
        st["pending_needs_full_load"] = False


def navigate_single_viewer_fast(mw: Any, delta: int, *, is_repeat: bool = False) -> bool:
    """Fast viewer stepping with rapid key-hold preview glide and 120 ms debounced side panels."""
    curr_id = mw.media_viewer.current_media_id
    if curr_id is None:
        return False
    if mw.central_stack.currentWidget() == mw.media_viewer and mw.media_viewer.has_unsaved_adjustments():
        if not mw.media_viewer.prompt_save_changes_if_needed("navigate"):
            return False
        curr_id = mw.media_viewer.current_media_id
        if (
            mw._sort_by in ("date_modified", "mtime")
            or (curr_id is not None and mw.catalog_model.record_index_for_id(curr_id) is None)
        ):
            mw.rebuild_and_run_query()
    from src.ui.gallery_navigation_helper import resolve_viewer_step_target

    next_id = resolve_viewer_step_target(mw, curr_id, delta)
    if next_id is None:
        return False

    st = _ensure_glide_state(mw)
    now_mono = time.monotonic()
    rapid = bool(is_repeat) or ((now_mono - float(st["last_step_ts"])) < 0.140)
    st["last_step_ts"] = now_mono

    if not rapid:
        cancel_viewer_glide_settle(mw)
        mw._selected_ids = [next_id]
        mw._lead_selected_id = next_id
        ok = mw.open_single_viewer(next_id)
        if (
            ok
            and mw.right_tag_dock.isVisible()
            and mw.right_tag_dock.current_mode() == "fine_tune"
            and hasattr(mw.right_tag_dock, "histogram_widget")
        ):
            mw.right_tag_dock.histogram_widget.set_histogram_data(
                mw.media_viewer.current_pil_image
            )
        return ok

    # Rapid key-hold glide path: update lightweight chrome immediately, debounce heavy side panels.
    try:
        detail = mw.catalog_repo.get_media_detail(next_id)
    except KeyError:
        return False
    full_path = Path(detail["folder_path"]) / str(detail["filename"])
    is_vid = bool(detail["is_video"])
    eff_orient = int(detail.get("orientation") or 1)
    eff_dirty = 0 if (detail.get("width") is None and eff_orient == 1) else int(detail.get("metadata_dirty") or 0)
    mv = mw.media_viewer
    cache: ViewerPrefetchCache | None = getattr(mv, "_prefetch_cache", None)
    has_prefetch = (not is_vid) and (cache is not None) and (cache.get(full_path, eff_orient, eff_dirty) is not None)

    needs_full_load = False
    if has_prefetch:
        ok = mv.load_media(
            media_id=next_id,
            file_path=full_path,
            is_video=False,
            people_regions=detail.get("people", []),
            orientation=eff_orient,
            metadata_dirty=eff_dirty,
        )
    elif not is_vid:
        blob = mw.thumb_repo.get_webp_blob(int(next_id)) if hasattr(mw, "thumb_repo") else None
        if blob and load_media_thumbnail_preview(
            mv,
            next_id,
            full_path,
            blob,
            true_width=detail.get("width"),
            true_height=detail.get("height"),
            orientation=eff_orient,
        ):
            ok = True
            needs_full_load = True
        else:
            ok = mv.load_media(
                media_id=next_id,
                file_path=full_path,
                is_video=False,
                people_regions=detail.get("people", []),
                orientation=eff_orient,
                metadata_dirty=eff_dirty,
            )
    else:
        ok = mv.load_media(
            media_id=next_id,
            file_path=full_path,
            is_video=True,
            people_regions=[],
            orientation=eff_orient,
            metadata_dirty=eff_dirty,
        )
    if not ok:
        return False

    mw._selected_ids = [next_id]
    mw._lead_selected_id = next_id
    fname = str(detail["filename"])
    mw.setWindowTitle(f"{fname} - Essentials Photo Gallery")
    if hasattr(mw.ribbon, "lbl_app_title"):
        mw.ribbon.lbl_app_title.setText(f"{fname} - Essentials Photo Gallery")
    nav_ids = getattr(mw, "viewer_nav_media_ids", None)
    if nav_ids and int(next_id) in nav_ids:
        mw.lbl_status_counts.setText(f"{nav_ids.index(int(next_id)) + 1} of {len(nav_ids)}")
    else:
        records = mw.catalog_model._records
        pos = mw.catalog_model.record_index_for_id(next_id)
        if pos is not None and records:
            mw.lbl_status_counts.setText(f"{pos + 1} of {len(records)}")
    if hasattr(mw, "bottom_dock") and mw.bottom_dock is not None and mw.bottom_dock.isVisible():
        mw.bottom_dock.set_active_media_id(next_id)
    if getattr(mw, "_viewer_effects_preview_timer", None) is not None:
        mw._viewer_effects_preview_timer.stop()

    st["pending_media_id"] = int(next_id)
    st["pending_needs_full_load"] = needs_full_load
    st["timer"].start(120)
    return True
