"""Pure-Python Qt-free runtime helpers extracted from legacy_reference."""

from __future__ import annotations

import collections
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

EPOCH_UTC: datetime = datetime(1970, 1, 1, tzinfo=timezone.utc)


def safe_fromtimestamp(
    ts: int | float | None,
    *,
    utc: bool = False,
    allow_ms: bool = False,
) -> datetime | None:
    """Convert Unix epoch seconds (including negative pre-1970 values on Windows) to datetime.

    Returns ``None`` when *ts* is ``None`` or ``0`` (preserving the unset sentinel).
    """
    if ts is None or ts == 0 or isinstance(ts, bool):
        return None
    try:
        sec = float(ts)
    except (TypeError, ValueError):
        return None
    if allow_ms and abs(sec) > 1e11:
        sec /= 1000.0
    if utc:
        try:
            return EPOCH_UTC + timedelta(seconds=sec)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return datetime.fromtimestamp(sec)
    except (OSError, OverflowError, ValueError):
        try:
            return (EPOCH_UTC + timedelta(seconds=sec)).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None


def safe_to_timestamp(dt: datetime) -> float:
    """Convert a datetime (including pre-1970 dates on Windows) to Unix epoch seconds."""
    try:
        return dt.timestamp()
    except (OSError, OverflowError, ValueError):
        if dt.tzinfo is not None:
            return (dt.astimezone(timezone.utc) - EPOCH_UTC).total_seconds()
        return (dt.replace(tzinfo=timezone.utc) - EPOCH_UTC).total_seconds()


@dataclass
class CancellationFlag:
    """A simple mutable flag to signal cancellation to a worker thread."""

    is_set: bool = False

    def set(self) -> None:
        self.is_set = True

    def clear(self) -> None:
        self.is_set = False


class LruCache:
    """Thread-safe LRU cache implementation for thumbnails and metadata."""

    def __init__(self, max_size: int = 2500):
        if max_size <= 0:
            raise ValueError("LruCache max_size must be positive")
        self._max_size = max_size
        self._cache: collections.OrderedDict[Any, Any] = collections.OrderedDict()
        self._lock = threading.Lock()

    @property
    def max_size(self) -> int:
        return self._max_size

    @max_size.setter
    def max_size(self, value: int) -> None:
        if value <= 0:
            raise ValueError("LruCache max_size must be positive")
        with self._lock:
            self._max_size = value
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)

    def get(self, key: Any) -> Any:
        with self._lock:
            try:
                value = self._cache.pop(key)
                self._cache[key] = value
                return value
            except KeyError:
                return None

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            if key in self._cache:
                self._cache.pop(key)
            elif len(self._cache) >= self._max_size:
                self._cache.popitem(last=False)
            self._cache[key] = value

    def __getitem__(self, key: Any) -> Any:
        with self._lock:
            try:
                value = self._cache.pop(key)
                self._cache[key] = value
                return value
            except KeyError:
                raise KeyError(key)

    def __setitem__(self, key: Any, value: Any) -> None:
        self.put(key, value)

    def __contains__(self, key: Any) -> bool:
        with self._lock:
            return key in self._cache

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)

    def __delitem__(self, key: Any) -> None:
        with self._lock:
            if key in self._cache:
                del self._cache[key]
            else:
                raise KeyError(key)

    def remove(self, key: Any) -> None:
        """Safely removes key if present without raising KeyError."""
        with self._lock:
            self._cache.pop(key, None)


def is_frame_too_dark(frame: Any, threshold: float = 10.0) -> bool:
    """Checks if a video BGR frame is predominantly black/dark."""
    if frame is None:
        return True
    import cv2

    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    average_brightness = cv2.mean(gray_frame)[0]
    return average_brightness < threshold


def format_file_size(num_bytes: float) -> str:
    """Converts bytes to a human-readable string (KB, MB, GB)."""
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.0f} {unit}" if unit == "B" else f"{num_bytes:3.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} EB"


def _format_exif_orientation(value: int) -> str:
    orientations = {
        1: "Normal (top-left)",
        2: "Mirrored horizontal",
        3: "Rotated 180°",
        4: "Mirrored vertical",
        5: "Mirrored horizontal, rotated 90° CW",
        6: "Rotated 90° CW",
        7: "Mirrored horizontal, rotated 270° CW",
        8: "Rotated 270° CW",
    }
    return orientations.get(value, f"Unknown ({value})")


def _to_degrees_from_exif_gps(value_tuple: Any) -> float:
    d, m, s = value_tuple[0], value_tuple[1], value_tuple[2]
    return float(d) + (float(m) / 60.0) + (float(s) / 3600.0)


DOMINANT_COLOR_SWATCHES: tuple[tuple[str, str, str, int], ...] = (
    ("red", "Red", "#DC2626", 1 << 0),
    ("orange", "Orange", "#EA580C", 1 << 1),
    ("yellow", "Yellow", "#EAB308", 1 << 2),
    ("green", "Green", "#16A34A", 1 << 3),
    ("teal", "Teal / Cyan", "#0891B2", 1 << 4),
    ("blue", "Blue", "#2563EB", 1 << 5),
    ("purple", "Purple", "#7C3AED", 1 << 6),
    ("pink", "Pink", "#DB2777", 1 << 7),
    ("brown", "Brown / Warm", "#92400E", 1 << 8),
    ("neutral", "B&W / Neutral", "#64748B", 1 << 9),
)

DOMINANT_COLOR_BY_ID: dict[str, tuple[str, str, str, int]] = {
    row[0]: row for row in DOMINANT_COLOR_SWATCHES
}
