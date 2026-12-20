"""
Vectorized float32 NumPy/OpenCV Film Simulation & Curated Look Profiles.

Extracted from `src/imaging/opencv_engine.py` to keep the main adjustment
engine compact and well under architecture LOC ceilings. Imported lazily by
`opencv_engine._apply_effect_grade()` so cold boot stays free of `cv2`/`numpy`.
"""

from __future__ import annotations

from typing import Callable

import cv2
import numpy as np


def _s_curve(f: np.ndarray, slope: float, cubic: float) -> np.ndarray:
    """Centered filmic S-curve around 0.5 with soft shoulder/toe compression."""
    diff = f - 0.5
    return np.clip(0.5 + diff * slope - cubic * (diff ** 3), 0.0, 1.0)


def _luma_bt709(f: np.ndarray) -> np.ndarray:
    return 0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1] + 0.0722 * f[:, :, 2]


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _hue_weight(H: np.ndarray, center: float, half_width: float) -> np.ndarray:
    """Smooth circular distance weight for OpenCV HSV hue [0..180]."""
    dist = np.abs(H - center)
    dist = np.minimum(dist, 180.0 - dist)
    t = np.clip(1.0 - dist / max(half_width, 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _to_u8_rgb(f: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.clip(f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8))


def _skin_protection_mask(lab_a: np.ndarray, lab_b: np.ndarray) -> np.ndarray:
    """Soft [0..1] mask peaking inside the warm human skin tone locus in CIE Lab."""
    # Lab A/B centered at 0: skin typically sits in A in [4..28], B in [6..36].
    wa = np.exp(-(((lab_a - 14.0) / 14.0) ** 2))
    wb = np.exp(-(((lab_b - 20.0) / 16.0) ** 2))
    return np.clip(wa * wb, 0.0, 1.0)


def _apply_natural(rgb_img: np.ndarray) -> np.ndarray:
    f = rgb_img.astype(np.float32) / 255.0
    f = _s_curve(f, slope=1.10, cubic=0.15)
    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.06, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_classic_chrome(rgb_img: np.ndarray) -> np.ndarray:
    """Documentary muted greens, selective cyan skies, deeper shadow toe, warm-neutral highlights."""
    f = rgb_img.astype(np.float32) / 255.0
    # Deeper shadow toe without washing whites
    f = np.power(np.clip(f, 0.0, 1.0), 1.06)
    f = _s_curve(f, slope=1.18, cubic=0.26)

    lum = _luma_bt709(f)
    # Warm-neutral highlights, tapered off near pure white & black
    hi_w = _smoothstep(0.45, 0.85, lum) * (1.0 - 0.55 * _smoothstep(0.90, 1.0, lum))
    f[:, :, 0] += hi_w * 0.028
    f[:, :, 1] += hi_w * 0.012
    f[:, :, 2] -= hi_w * 0.018

    # Subtle shadow density (neutral-cool, anchored at pure black)
    sh_w = _smoothstep(0.03, 0.14, lum) * (1.0 - _smoothstep(0.20, 0.50, lum))
    f[:, :, 0] -= sh_w * 0.018
    f[:, :, 2] += sh_w * 0.010

    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    H = hsv[:, :, 0]
    S = hsv[:, :, 1]
    chroma_gate = np.clip(S / 32.0, 0.0, 1.0)

    # Selective cyan shift on blues (H ~ 105..125)
    blue_w = _hue_weight(H, 112.0, 22.0) * chroma_gate
    hsv[:, :, 0] = np.mod(H - blue_w * 7.5, 180.0)
    hsv[:, :, 1] = S * (1.0 - blue_w * 0.14)

    # Mute greens and yellows selectively
    gy_w = np.maximum(_hue_weight(H, 55.0, 24.0), _hue_weight(H, 30.0, 14.0)) * chroma_gate
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * (1.0 - gy_w * 0.30), 0.0, 255.0)
    # Slightly restrain overall saturation for documentary feel
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 0.90, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_warm_portrait(rgb_img: np.ndarray) -> np.ndarray:
    """Portra-style warm golden midtone/highlight curve with anchored deep blacks."""
    f = rgb_img.astype(np.float32) / 255.0
    lum = _luma_bt709(f)

    # Soft highlight roll-off while keeping black strictly anchored at 0
    lum3 = lum[:, :, None]
    f = np.clip(f * (1.0 + 0.04 * lum3 * (1.0 - lum3)) - 0.03 * (lum3 ** 3), 0.0, 1.0)

    # Golden warmth strongest in midtones and soft highlights, tapered to 0 at pure black
    black_anchor = _smoothstep(0.02, 0.18, lum)
    mid_hi_w = black_anchor * (1.0 - 0.35 * _smoothstep(0.92, 1.0, lum))
    f[:, :, 0] += mid_hi_w * 0.055
    f[:, :, 1] += mid_hi_w * 0.022
    f[:, :, 2] -= mid_hi_w * 0.052

    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 0.96, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_vivid_landscape(rgb_img: np.ndarray) -> np.ndarray:
    """Velvia-style punchy S-curve + skin-protected CIE Lab vibrance + highlight roll-off."""
    f = rgb_img.astype(np.float32) / 255.0
    f = _s_curve(f, slope=1.22, cubic=0.30)
    # Gentle highlight shoulder roll-off
    hi_excess = np.maximum(f - 0.82, 0.0)
    f = np.clip(f - hi_excess * 0.22, 0.0, 1.0)

    lab = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2LAB).astype(np.float32)
    a = lab[:, :, 1] - 128.0
    b = lab[:, :, 2] - 128.0
    chroma = np.sqrt(a * a + b * b)

    # Vibrance boosts less-saturated skies/foliage more and protects warm skin tones
    skin_w = _skin_protection_mask(a, b)
    sat_damp = 1.0 - np.clip(chroma / 75.0, 0.0, 0.65)
    boost = 1.0 + (0.42 * sat_damp) * (1.0 - 0.72 * skin_w)

    lab[:, :, 1] = np.clip(a * boost + 128.0, 0.0, 255.0)
    lab[:, :, 2] = np.clip(b * boost + 128.0, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2RGB))


def _apply_matte_vintage(rgb_img: np.ndarray) -> np.ndarray:
    """Smooth lifted toe curve (0 -> 0.055), gentle desaturation (0.90), restrained warm shadow split."""
    f = rgb_img.astype(np.float32) / 255.0
    # Smooth toe lift mapping 0 -> 0.055 and 1 -> 0.965
    f = 0.055 + 0.910 * f - 0.025 * f * (1.0 - f)
    f = np.clip(f, 0.0, 1.0)

    lum = _luma_bt709(f)
    sh_w = np.clip(1.0 - lum / 0.55, 0.0, 1.0)
    f[:, :, 0] += sh_w * 0.032
    f[:, :, 1] += sh_w * 0.012
    f[:, :, 2] -= sh_w * 0.024

    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 0.90, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_fine_art_bw(rgb_img: np.ndarray, *, high_contrast: bool = False) -> np.ndarray:
    """Panchromatic Acros channel mix (0.34*R + 0.54*G + 0.12*B) + crisp filmic S-curve."""
    f = rgb_img.astype(np.float32) / 255.0
    gray = 0.34 * f[:, :, 0] + 0.54 * f[:, :, 1] + 0.12 * f[:, :, 2]
    slope = 1.45 if high_contrast else 1.28
    gray = _s_curve(gray, slope=slope, cubic=0.28)
    u8_gray = np.clip(gray * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return np.ascontiguousarray(cv2.cvtColor(u8_gray, cv2.COLOR_GRAY2RGB))


def _apply_cool_cinema(rgb_img: np.ndarray) -> np.ndarray:
    """Teal shadows tapered cleanly to 0 near pure black (lum < 0.08) + warm golden highlights."""
    f = rgb_img.astype(np.float32) / 255.0
    lum = _luma_bt709(f)

    # Taper teal tint to 0 below lum ~ 0.08 so true blacks remain clean and deep
    black_fade = _smoothstep(0.06, 0.18, lum)
    shadow_mask = np.clip(1.0 - lum / 0.58, 0.0, 1.0) * black_fade
    high_mask = _smoothstep(0.42, 0.92, lum)

    f[:, :, 0] -= shadow_mask * 0.030
    f[:, :, 1] += shadow_mask * 0.035
    f[:, :, 2] += shadow_mask * 0.105

    f[:, :, 0] += high_mask * 0.072
    f[:, :, 1] += high_mask * 0.028
    f[:, :, 2] -= high_mask * 0.022
    return _to_u8_rgb(f)


def _apply_kodak_gold(rgb_img: np.ndarray) -> np.ndarray:
    """Golden-yellow midtones, warm red lift, nostalgic green-amber shadow tint, warm punchy S-curve."""
    f = rgb_img.astype(np.float32) / 255.0
    f = _s_curve(f, slope=1.15, cubic=0.20)
    lum = _luma_bt709(f)

    # Slight nostalgic green-amber shadow tint (black-anchored)
    sh_w = _smoothstep(0.03, 0.14, lum) * (1.0 - _smoothstep(0.18, 0.50, lum))
    f[:, :, 0] += sh_w * 0.018
    f[:, :, 1] += sh_w * 0.022
    f[:, :, 2] -= sh_w * 0.028

    lab = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2LAB).astype(np.float32)
    L_norm = lab[:, :, 0] / 255.0
    mid_hi = _smoothstep(0.15, 0.48, L_norm) * (1.0 - 0.30 * _smoothstep(0.88, 1.0, L_norm))
    lab[:, :, 1] = np.clip(lab[:, :, 1] + mid_hi * 3.0, 0.0, 255.0)   # gentle warm red lift
    lab[:, :, 2] = np.clip(lab[:, :, 2] + mid_hi * 11.5, 0.0, 255.0)  # golden-yellow midtones/highlights
    return np.ascontiguousarray(cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2RGB))


def _apply_classic_neg(rgb_img: np.ndarray) -> np.ndarray:
    """Steep shadow roll-off, cool cyan-green shadow tint, warm magenta-amber highlights, street contrast."""
    f = rgb_img.astype(np.float32) / 255.0
    f = _s_curve(f, slope=1.28, cubic=0.34)
    # Slightly steeper shadow toe
    f = np.power(np.clip(f, 0.0, 1.0), 1.05)

    lab = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2LAB).astype(np.float32)
    L_norm = lab[:, :, 0] / 255.0
    black_fade = _smoothstep(0.05, 0.16, L_norm)
    sh_w = np.clip(1.0 - L_norm / 0.50, 0.0, 1.0) * black_fade
    hi_w = _smoothstep(0.48, 0.88, L_norm)

    # Cool cyan-green shadows (-A*, -B*) and warm subtle magenta-amber highlights (+A*, +B*)
    lab[:, :, 1] = np.clip(lab[:, :, 1] - sh_w * 5.5 + hi_w * 4.5, 0.0, 255.0)
    lab[:, :, 2] = np.clip(lab[:, :, 2] - sh_w * 5.0 + hi_w * 5.5, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2RGB))


def _apply_ilford_hp5(
    rgb_img: np.ndarray,
    film_grain_fn: Callable[[np.ndarray, float, float], np.ndarray] | None = None,
) -> np.ndarray:
    """Classic journalistic panchromatic B&W with open shadow toe, smooth shoulder, and subtle grain."""
    f = rgb_img.astype(np.float32) / 255.0
    gray = 0.30 * f[:, :, 0] + 0.59 * f[:, :, 1] + 0.11 * f[:, :, 2]
    # Softer contrast than Acros with open shadow toe & smooth highlight shoulder
    gray = _s_curve(gray, slope=1.12, cubic=0.22)
    gray = np.clip(0.028 + 0.942 * gray, 0.0, 1.0)
    u8_gray = np.clip(gray * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    bw_rgb = cv2.cvtColor(u8_gray, cv2.COLOR_GRAY2RGB)
    if film_grain_fn is not None:
        bw_rgb = film_grain_fn(bw_rgb, amount=14.0, size=22.0)
    return np.ascontiguousarray(bw_rgb)


def _apply_soft_editorial(rgb_img: np.ndarray) -> np.ndarray:
    """Airy lifted midtones, muted warmer greens, clean cool-neutral shadows, gentle highlight compression."""
    f = rgb_img.astype(np.float32) / 255.0
    # Airy midtone lift + gentle highlight compression
    f = np.power(np.clip(f, 0.0, 1.0), 0.92)
    f = np.clip(f * 0.94 + 0.022, 0.0, 1.0)
    lum = _luma_bt709(f)

    # Clean cool-neutral shadows
    sh_w = _smoothstep(0.04, 0.16, lum) * (1.0 - _smoothstep(0.22, 0.52, lum))
    f[:, :, 0] -= sh_w * 0.015
    f[:, :, 2] += sh_w * 0.018

    # Gentle highlight compression
    hi_ex = np.maximum(f - 0.80, 0.0)
    f = np.clip(f - hi_ex * 0.25, 0.0, 1.0)

    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    H = hsv[:, :, 0]
    S = hsv[:, :, 1]
    chroma_gate = np.clip(S / 28.0, 0.0, 1.0)
    # Slightly desaturated and slightly warmer greens (hue shifted toward yellow)
    green_w = _hue_weight(H, 60.0, 24.0) * chroma_gate
    hsv[:, :, 0] = np.mod(H - green_w * 5.0, 180.0)
    hsv[:, :, 1] = np.clip(S * (1.0 - green_w * 0.28) * 0.92, 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_cinestill_800t(rgb_img: np.ndarray) -> np.ndarray:
    """Tungsten night look: cool cyan-blue shadows/midtones, warm amber-red highlight glow, crisp contrast."""
    f = rgb_img.astype(np.float32) / 255.0
    f = _s_curve(f, slope=1.20, cubic=0.26)
    lum = _luma_bt709(f)

    black_fade = _smoothstep(0.04, 0.14, lum)
    cool_w = np.clip(1.0 - lum / 0.68, 0.0, 1.0) * black_fade
    amber_w = _smoothstep(0.58, 0.92, lum)

    f[:, :, 0] -= cool_w * 0.045
    f[:, :, 1] += cool_w * 0.020
    f[:, :, 2] += cool_w * 0.095

    f[:, :, 0] += amber_w * 0.115
    f[:, :, 1] += amber_w * 0.036
    f[:, :, 2] -= amber_w * 0.055
    return _to_u8_rgb(f)


def _apply_grand_pastel(rgb_img: np.ndarray) -> np.ndarray:
    """Storybook pastel palette: airy lifted shadows, ivory highlights, selective pastel hue nudges."""
    f = rgb_img.astype(np.float32) / 255.0
    # Airy lifted shadows and gentle pastel contrast with highlight roll-off
    f = np.power(np.clip(f, 0.0, 1.0), 0.94)
    f = 0.042 + 0.915 * f
    f = _s_curve(f, slope=0.96, cubic=0.14)

    lum = _luma_bt709(f)
    # Warm ivory-cream highlights
    hi_w = _smoothstep(0.52, 0.92, lum)
    f[:, :, 0] += hi_w * 0.042
    f[:, :, 1] += hi_w * 0.028
    f[:, :, 2] -= hi_w * 0.018

    # Soft dusty-rose lift in light midtones
    mid_w = _smoothstep(0.18, 0.50, lum) * (1.0 - _smoothstep(0.68, 0.96, lum))
    f[:, :, 0] += mid_w * 0.024
    f[:, :, 2] += mid_w * 0.014

    hsv = cv2.cvtColor(_to_u8_rgb(f), cv2.COLOR_RGB2HSV).astype(np.float32)
    H = hsv[:, :, 0]
    S = hsv[:, :, 1]
    V = hsv[:, :, 2]
    chroma_gate = np.clip(S / 24.0, 0.0, 1.0)

    # Selective HSV hue nudges:
    # - Blues -> mint-turquoise (shift hue down from ~110 toward ~92)
    blue_w = _hue_weight(H, 110.0, 22.0) * chroma_gate
    # - Yellows -> warm marigold/mustard (shift hue slightly down toward ~22)
    yellow_w = _hue_weight(H, 30.0, 14.0) * chroma_gate
    # - Reds -> coral-blush pink (nudge slightly toward magenta/pink side ~174/0)
    red_w = _hue_weight(H, 2.0, 16.0) * chroma_gate
    # - Greens -> softened sage
    green_w = _hue_weight(H, 60.0, 20.0) * chroma_gate

    dh = -blue_w * 11.0 - yellow_w * 5.0 - red_w * 5.5 + green_w * 4.5
    hsv[:, :, 0] = np.mod(H + dh, 180.0)
    # Soft pastel saturation balance: keep pinks/blues charming, soften harsh greens
    ds = 1.0 - green_w * 0.34 - yellow_w * 0.08 + red_w * 0.06
    hsv[:, :, 1] = np.clip(S * ds * 0.94, 0.0, 255.0)
    # Slight pastel lightness lift
    hsv[:, :, 2] = np.clip(V * 1.02 + 4.0 * (1.0 - V / 255.0), 0.0, 255.0)
    return np.ascontiguousarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB))


def _apply_sepia(rgb_img: np.ndarray) -> np.ndarray:
    """Warm silver-bromide antique monochrome."""
    sepia_mat = np.array(
        [
            [0.393, 0.769, 0.189],
            [0.349, 0.686, 0.168],
            [0.272, 0.534, 0.131],
        ],
        dtype=np.float32,
    )
    transformed = cv2.transform(rgb_img, sepia_mat)
    return np.ascontiguousarray(np.clip(transformed, 0, 255).astype(np.uint8))


def apply_builtin_film_look(
    rgb_img: np.ndarray,
    effect_name: str,
    *,
    film_grain_fn: Callable[[np.ndarray, float, float], np.ndarray] | None = None,
) -> np.ndarray:
    """Apply a built-in photographic film look or legacy alias to a uint8 RGB image."""
    if effect_name == "natural":
        return _apply_natural(rgb_img)
    if effect_name == "classic_chrome":
        return _apply_classic_chrome(rgb_img)
    if effect_name == "classic_neg":
        return _apply_classic_neg(rgb_img)
    if effect_name == "kodak_gold":
        return _apply_kodak_gold(rgb_img)
    if effect_name in ("warm_portrait", "warm_print", "warm"):
        return _apply_warm_portrait(rgb_img)
    if effect_name in ("soft_editorial", "portrait"):
        return _apply_soft_editorial(rgb_img)
    if effect_name == "grand_pastel":
        return _apply_grand_pastel(rgb_img)
    if effect_name in ("vivid_landscape", "vivid"):
        return _apply_vivid_landscape(rgb_img)
    if effect_name == "matte_vintage":
        return _apply_matte_vintage(rgb_img)
    if effect_name in ("cool_cinema", "cool", "cyanotype"):
        return _apply_cool_cinema(rgb_img)
    if effect_name == "cinestill_800t":
        return _apply_cinestill_800t(rgb_img)
    if effect_name in ("bw_contrast", "high_contrast_bw"):
        return _apply_fine_art_bw(rgb_img, high_contrast=True)
    if effect_name in ("fine_art_bw", "monochrome", "bw"):
        return _apply_fine_art_bw(rgb_img, high_contrast=False)
    if effect_name == "ilford_hp5":
        return _apply_ilford_hp5(rgb_img, film_grain_fn=film_grain_fn)
    if effect_name == "sepia":
        return _apply_sepia(rgb_img)
    return np.ascontiguousarray(rgb_img)
