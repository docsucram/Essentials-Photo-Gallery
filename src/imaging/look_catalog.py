"""
Pure-Python, Qt-free, cv2-free Unified Look Profile & Effects Catalog.

Shared single source of truth for Ribbon Effects Gallery, Fine Tune Look
Profile selector, and the rendering engine. Imports only stdlib modules so
cold-boot `sys.modules` guards remain completely unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LookSpec:
    """Metadata describing a built-in photographic look / film simulation."""

    id: str
    name: str
    short_label: str
    description: str
    category: str


LOOK_ALIASES: dict[str, str] = {
    "as_shot": "none",
    "warm_print": "warm_portrait",
    "warm": "warm_portrait",
    "vivid": "vivid_landscape",
    "monochrome": "fine_art_bw",
    "bw": "fine_art_bw",
    "cool": "cool_cinema",
    "cyanotype": "cool_cinema",
    "portrait": "soft_editorial",
}


BUILTIN_LOOKS: tuple[LookSpec, ...] = (
    LookSpec("none", "As Shot", "None", "Original photo with no look applied", "basic"),
    LookSpec("natural", "Natural", "Natural", "Subtle contrast & balanced everyday colour", "basic"),
    LookSpec(
        "classic_chrome",
        "Classic Chrome",
        "Chrome",
        "Documentary muted greens, cyan skies & rich contrast",
        "film",
    ),
    LookSpec(
        "classic_neg",
        "Classic Neg",
        "Classic Neg",
        "Punchy street film with cool shadows & warm highlights",
        "film",
    ),
    LookSpec(
        "kodak_gold",
        "Kodak Gold 200",
        "Gold 200",
        "Sunlit golden midtones, warm reds & nostalgic contrast",
        "film",
    ),
    LookSpec(
        "warm_portrait",
        "Warm Portrait",
        "Portrait",
        "Portra-style warm golden skin tones & soft highlights",
        "portrait",
    ),
    LookSpec(
        "soft_editorial",
        "Soft Editorial",
        "Editorial",
        "Airy lifted midtones, muted greens & clean skin",
        "portrait",
    ),
    LookSpec(
        "grand_pastel",
        "Grand Pastel",
        "Pastel",
        "Storybook pastel pinks, turquoise skies & sunlit warmth",
        "creative",
    ),
    LookSpec(
        "vivid_landscape",
        "Vivid Landscape",
        "Vivid",
        "Velvia-style punchy skies & foliage with skin protection",
        "landscape",
    ),
    LookSpec(
        "matte_vintage",
        "Matte Vintage",
        "Matte",
        "Soft lifted film blacks & subtle warm shadow fade",
        "vintage",
    ),
    LookSpec(
        "cool_cinema",
        "Cool Cinema",
        "Cinema",
        "Deep teal shadows & warm golden highlights",
        "cinema",
    ),
    LookSpec(
        "cinestill_800t",
        "CineStill 800T",
        "800T",
        "Tungsten night look with cool cyan shadows & amber highlights",
        "cinema",
    ),
    LookSpec(
        "fine_art_bw",
        "Acros B&W",
        "Acros B&W",
        "Panchromatic fine-art monochrome with deep blacks",
        "bw",
    ),
    LookSpec(
        "ilford_hp5",
        "Ilford HP5 B&W",
        "HP5 B&W",
        "Classic journalistic B&W with open shadows & subtle grain",
        "bw",
    ),
    LookSpec("sepia", "Sepia", "Sepia", "Warm silver-bromide antique monochrome", "bw"),
)

BUILTIN_LOOK_BY_ID: dict[str, LookSpec] = {spec.id: spec for spec in BUILTIN_LOOKS}


def canonical_look_id(effect_id: str | None) -> str:
    """Resolve legacy look/effect aliases to their canonical catalog ID.

    Passes ``"cube:..."`` and ``"preset:..."`` identifiers through unchanged.
    """
    if effect_id is None:
        return "none"
    raw = str(effect_id).strip()
    if not raw:
        return "none"
    if raw.startswith(("cube:", "preset:", "lut:")):
        return raw
    key = raw.lower()
    return LOOK_ALIASES.get(key, key)
