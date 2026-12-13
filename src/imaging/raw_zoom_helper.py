"""
Zero-UI RAW pixel-peeping heuristic: when zooming past 100% on a RAW image whose
embedded camera preview is smaller than full sensor resolution (< 60% width),
automatically trigger background full demosaic so fine detail is never soft.
"""

from __future__ import annotations

from typing import Any


def should_upgrade_raw_on_zoom(
    zoom_pct: int | float,
    *,
    raw_needs_full_demosaic: bool,
    preview_shape: tuple[int, ...] | None,
    sensor_size: tuple[int, int] | None,
    min_zoom_pct: int = 100,
    width_ratio_threshold: float = 0.60,
) -> bool:
    """Return True if zoom >= 100% and embedded preview is noticeably smaller than sensor."""
    if not raw_needs_full_demosaic or float(zoom_pct or 0) < float(min_zoom_pct):
        return False
    if preview_shape is None or len(preview_shape) < 2 or sensor_size is None:
        return False
    ph, pw = int(preview_shape[0]), int(preview_shape[1])
    sw, sh = int(sensor_size[0]), int(sensor_size[1])
    prev_long = max(ph, pw)
    sensor_long = max(sw, sh)
    if prev_long <= 0 or sensor_long <= 0:
        return False
    return float(prev_long) < (float(width_ratio_threshold) * float(sensor_long))


def maybe_upgrade_raw_for_zoom(mv: Any, zoom_pct: int | float) -> bool:
    """Trigger background full RAW demosaic on *mv* when zooming into a small preview."""
    if getattr(mv, "_raw_upgrade_in_progress", False):
        return False
    master = getattr(mv, "master_np_rgb", None)
    preview_shape = tuple(master.shape) if master is not None else None
    if should_upgrade_raw_on_zoom(
        zoom_pct,
        raw_needs_full_demosaic=bool(getattr(mv, "_raw_needs_full_demosaic", False)),
        preview_shape=preview_shape,
        sensor_size=getattr(mv, "_raw_sensor_size", None),
    ):
        mv._upgrade_raw_to_full_demosaic_async()
        return True
    return False
