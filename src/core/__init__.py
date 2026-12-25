"""
Core algorithmic and image intelligence engines for Essentials Photo Gallery:
- FaceVectorMatcher (in-memory zero-latency vectorized cosine matcher)
- FaceEngine (InsightFace ArcFace / OpenCV Haar face detector & embedder)
"""

from __future__ import annotations

from typing import Any

_FACE_MATCHER_EXPORTS = frozenset({
    "FaceMatchSuggestion",
    "FaceVectorMatcher",
    "cosine_similarity",
    "deserialize_embedding",
    "normalize_vector",
    "serialize_embedding",
})

__all__ = [
    "FaceMatchSuggestion",
    "FaceVectorMatcher",
    "DetectedFace",
    "FaceEngine",
    "normalize_vector",
    "serialize_embedding",
    "deserialize_embedding",
    "cosine_similarity",
]


def __getattr__(name: str) -> Any:
    """Defer importing heavy NumPy/OpenCV/skimage-backed engines until accessed."""
    if name in _FACE_MATCHER_EXPORTS:
        from src.core import face_matcher

        return getattr(face_matcher, name)
    if name in ("DetectedFace", "FaceEngine"):
        from src.core import face_engine

        return getattr(face_engine, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
