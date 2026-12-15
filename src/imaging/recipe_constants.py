"""
Pure-Python Recipe Constants & Region/Curve Predicates.

Shared lightweight definitions imported by Ribbon/Dock widgets at startup so UI
initialization never pulls heavy `cv2` or `src.imaging.opencv_engine` pipelines.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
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


def _default_curve_points() -> list[tuple[float, float]]:
    return [(0.0, 0.0), (1.0, 1.0)]


@dataclass
class PhotoAdjustmentRecipe:
    """Non-destructive adjustment parameter stack applied to the master image."""

    brightness: float = 0.0
    smart_enhance: float = 0.0
    contrast: float = 0.0
    shadows: float = 0.0
    highlights: float = 0.0
    whites: float = 0.0
    blacks: float = 0.0
    clarity: float = 0.0
    structure: float = 0.0
    temperature: float = 0.0
    tint: float = 0.0
    saturation: float = 0.0
    dehaze: float = 0.0
    vignette: float = 0.0
    straighten_deg: float = 0.0
    straighten_ai_fill: bool = False
    perspective_v: float = 0.0
    perspective_h: float = 0.0
    flip_h: bool = False
    flip_v: bool = False
    sharpen: float = 0.0
    sharpen_radius: float = 25.0
    sharpen_masking: float = 0.0
    denoise: float = 0.0
    denoise_detail: float = 50.0
    defringe: float = 0.0
    denoise_chroma: float = 0.0
    grain_amount: float = 0.0
    grain_size: float = 25.0
    orton_glow: float = 0.0
    golden_hour: float = 0.0
    black_point: float = 0.0
    white_point: float = 255.0
    curve_rgb: list[tuple[float, float]] = field(default_factory=_default_curve_points)
    curve_r: list[tuple[float, float]] = field(default_factory=_default_curve_points)
    curve_g: list[tuple[float, float]] = field(default_factory=_default_curve_points)
    curve_b: list[tuple[float, float]] = field(default_factory=_default_curve_points)
    hsl_hue: dict[str, float] = field(default_factory=dict)
    hsl_sat: dict[str, float] = field(default_factory=dict)
    hsl_lum: dict[str, float] = field(default_factory=dict)
    vignette_feather: float = 50.0
    region_edits: dict[str, dict[str, Any]] = field(default_factory=dict)
    crop_rect: tuple[int, int, int, int] | None = None
    effect: str = "none"
    effect_intensity: float = 100.0
    selective_points: list[dict[str, Any]] = field(default_factory=list)

    # 3D Depth & Light Adjustments
    depth_blur: float = 0.0
    focal_plane: float = 0.0
    bokeh_glow: float = 0.0
    boundary_shift: float = 0.0
    boundary_feather: float = 0.0
    relight_near: float = 0.0
    relight_far: float = 0.0
    warmth_near: float = 0.0
    warmth_far: float = 0.0
    relight_ambient_dim: float = 0.0
    virtual_lights: list[dict[str, Any]] = field(default_factory=list)
    depth_haze: float = 0.0
    depth_haze_warmth: float = 0.0

    def is_default(self) -> bool:
        """Returns True if no visual adjustments are active."""
        return (
            abs(self.brightness) < 0.1
            and abs(self.smart_enhance) < 0.1
            and abs(self.contrast) < 0.1
            and abs(self.shadows) < 0.1
            and abs(self.highlights) < 0.1
            and abs(self.whites) < 0.1
            and abs(self.blacks) < 0.1
            and abs(self.clarity) < 0.1
            and abs(self.structure) < 0.1
            and abs(self.temperature) < 0.1
            and abs(self.tint) < 0.1
            and abs(self.saturation) < 0.1
            and abs(self.dehaze) < 0.1
            and abs(self.vignette) < 0.1
            and abs(self.orton_glow) < 0.1
            and abs(self.golden_hour) < 0.1
            and abs(self.straighten_deg) < 0.01
            and abs(self.perspective_v) < 0.1
            and abs(self.perspective_h) < 0.1
            and not self.flip_h
            and not self.flip_v
            and abs(self.sharpen) < 0.1
            and abs(self.sharpen_radius - 25.0) < 0.1
            and abs(self.sharpen_masking) < 0.1
            and abs(self.denoise) < 0.1
            and abs(self.denoise_detail - 50.0) < 0.1
            and abs(self.defringe) < 0.1
            and abs(self.denoise_chroma) < 0.1
            and abs(self.grain_amount) < 0.1
            and abs(self.black_point) < 0.1
            and abs(self.white_point - 255.0) < 0.1
            and _is_identity_curve(self.curve_rgb)
            and _is_identity_curve(self.curve_r)
            and _is_identity_curve(self.curve_g)
            and _is_identity_curve(self.curve_b)
            and all(abs(v) < 0.1 for v in self.hsl_hue.values())
            and all(abs(v) < 0.1 for v in self.hsl_sat.values())
            and all(abs(v) < 0.1 for v in self.hsl_lum.values())
            and not any(_region_dict_has_edits(d) for d in self.region_edits.values())
            and self.crop_rect is None
            and self.effect in ("none", "as_shot", "")
            and len(self.selective_points) == 0
            and abs(self.depth_blur) < 0.1
            and abs(self.focal_plane) < 0.1
            and abs(self.bokeh_glow) < 0.1
            and abs(self.boundary_shift) < 0.1
            and abs(self.boundary_feather) < 0.1
            and abs(self.relight_near) < 0.1
            and abs(self.relight_far) < 0.1
            and abs(self.warmth_near) < 0.1
            and abs(self.warmth_far) < 0.1
            and abs(self.relight_ambient_dim) < 0.1
            and not any(
                bool(lt.get("enabled", True)) and float(lt.get("intensity", 0.0)) >= 0.1
                for lt in self.virtual_lights
            )
            and abs(self.depth_haze) < 0.1
            and abs(self.depth_haze_warmth) < 0.1
        )

    def copy(self) -> PhotoAdjustmentRecipe:
        return PhotoAdjustmentRecipe(
            brightness=self.brightness,
            smart_enhance=self.smart_enhance,
            contrast=self.contrast,
            shadows=self.shadows,
            highlights=self.highlights,
            whites=self.whites,
            blacks=self.blacks,
            clarity=self.clarity,
            structure=self.structure,
            temperature=self.temperature,
            tint=self.tint,
            saturation=self.saturation,
            dehaze=self.dehaze,
            vignette=self.vignette,
            orton_glow=self.orton_glow,
            golden_hour=self.golden_hour,
            straighten_deg=self.straighten_deg,
            straighten_ai_fill=self.straighten_ai_fill,
            perspective_v=self.perspective_v,
            perspective_h=self.perspective_h,
            flip_h=self.flip_h,
            flip_v=self.flip_v,
            sharpen=self.sharpen,
            sharpen_radius=self.sharpen_radius,
            sharpen_masking=self.sharpen_masking,
            denoise=self.denoise,
            denoise_detail=self.denoise_detail,
            defringe=self.defringe,
            denoise_chroma=self.denoise_chroma,
            grain_amount=self.grain_amount,
            grain_size=self.grain_size,
            black_point=self.black_point,
            white_point=self.white_point,
            curve_rgb=[tuple(p) for p in self.curve_rgb],
            curve_r=[tuple(p) for p in self.curve_r],
            curve_g=[tuple(p) for p in self.curve_g],
            curve_b=[tuple(p) for p in self.curve_b],
            hsl_hue=dict(self.hsl_hue),
            hsl_sat=dict(self.hsl_sat),
            hsl_lum=dict(self.hsl_lum),
            vignette_feather=self.vignette_feather,
            region_edits={
                k: {
                    fk: ([tuple(pt) for pt in fv] if fk in ("curve_rgb", "curve_r", "curve_g", "curve_b") else fv)
                    for fk, fv in d.items()
                }
                for k, d in self.region_edits.items()
            },
            crop_rect=self.crop_rect,
            effect=self.effect,
            effect_intensity=self.effect_intensity,
            selective_points=[dict(p) for p in self.selective_points],
            depth_blur=self.depth_blur,
            focal_plane=self.focal_plane,
            bokeh_glow=self.bokeh_glow,
            boundary_shift=self.boundary_shift,
            boundary_feather=self.boundary_feather,
            relight_near=self.relight_near,
            relight_far=self.relight_far,
            warmth_near=self.warmth_near,
            warmth_far=self.warmth_far,
            relight_ambient_dim=self.relight_ambient_dim,
            virtual_lights=[dict(lt) for lt in self.virtual_lights],
            depth_haze=self.depth_haze,
            depth_haze_warmth=self.depth_haze_warmth,
        )
