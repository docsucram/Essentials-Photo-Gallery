"""
Pure-Python Recipe Constants & Region/Curve Predicates.

Shared lightweight definitions imported by Ribbon/Dock widgets at startup so UI
initialization never pulls heavy `cv2` or `src.imaging.opencv_engine` pipelines.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

HSL_COLOR_BANDS: tuple[tuple[str, str, int, str], ...] = (
    # (key, display_name, opencv_hue_center_0_180, swatch_hex)
    ("red", "Red", 0, "#E04848"),
    ("orange", "Orange", 14, "#E88B38"),
    ("yellow", "Yellow", 28, "#DFC438"),
    ("green", "Green", 58, "#52B856"),
    ("aqua", "Aqua", 88, "#38B6B6"),
    ("blue", "Blue", 112, "#4680E0"),
    ("purple", "Purple", 136, "#9658DC"),
    ("magenta", "Magenta", 160, "#DC50A8"),
)

DEFAULT_AUTO_ADJUST_OPTIONS: dict[str, bool] = {
    "exposure_contrast": True,
    "colour_wb": True,
    "detail_clarity": True,
    "denoise": False,
    "dehaze": False,
    "straighten": False,
    "perspective": False,
}


def _is_identity_curve(pts: Sequence[tuple[float, float]] | None) -> bool:
    if not pts or len(pts) < 2:
        return True
    if len(pts) == 2:
        (x0, y0), (x1, y1) = pts[0], pts[1]
        return abs(x0) < 1e-4 and abs(y0) < 1e-4 and abs(x1 - 1.0) < 1e-4 and abs(y1 - 1.0) < 1e-4
    return all(abs(float(x) - float(y)) < 1e-3 for x, y in pts)


def _region_dict_has_edits(reg_dict: dict[str, Any] | None) -> bool:
    if not reg_dict:
        return False
    for key in (
        "brightness",
        "contrast",
        "shadows",
        "highlights",
        "whites",
        "blacks",
        "clarity",
        "structure",
        "temperature",
        "tint",
        "saturation",
        "dehaze",
    ):
        if abs(float(reg_dict.get(key, 0.0))) >= 0.1:
            return True
    for c_key in ("curve_rgb", "curve_r", "curve_g", "curve_b"):
        if not _is_identity_curve(reg_dict.get(c_key)):
            return True
    if reg_dict.get("mask_strokes"):
        return True
    return False
