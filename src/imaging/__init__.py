"""
OpenCV & NumPy high-fidelity imaging pipeline for PhotoGallery64.
Uses lazy attribute forwarding so importing codecs/metadata/raw fast-paths
never drags `opencv_engine.py` into cold startup.
"""
from __future__ import annotations

__all__ = [
    "PhotoAdjustmentRecipe",
    "analyze_auto_adjust",
    "detect_auto_straighten_angle",
    "render_adjusted_image",
    "compute_histogram_data",
]


def __getattr__(name: str):
    if name in __all__:
        from src.imaging import opencv_engine

        return getattr(opencv_engine, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
