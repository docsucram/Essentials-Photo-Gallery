"""
Editorial Visual Primitives & Multi-Mood Backdrop Helpers for Year in Review.

Provides vectorized Pillow + NumPy gradient backdrops, translucent geometric arcs,
faint watermark typography, tilted photo-stack cards, scalloped cloud date badges,
rotated editorial labels, and bottom contrast scrims. Strictly Qt-free (zero PySide6
imports) and leaf-only to preserve architectural boundaries.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps


def hex_to_rgba(hex_str: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """Convert a #RRGGBB hex colour string to an RGBA tuple."""
    h = (hex_str or "").lstrip("#")
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(alpha))
    return (128, 128, 128, int(alpha))


VIBRANT_SLIDE_MOODS: dict[str, dict[str, Any]] = {
    "cover": {
        "grad_top": "#FFE3EC",
        "grad_bot": "#FFBCD1",
        "bg": "#FFD2E0",
        "card": "#FFFFFF",
        "card_alt": "#FFF0F5",
        "border": "#F2B6CA",
        "ink": "#1A1025",
        "muted": "#5A3955",
        "accent": "#E11D64",
        "accent2": "#7C3AED",
        "accent_text": "#FFFFFF",
        "arc": "#FFFFFF",
        "watermark": "#E11D64",
        "heatmap": ("#FFE8F0", "#F9A8D4", "#F472B6", "#E11D64", "#9D174D"),
    },
    "core_memories": {
        "grad_top": "#FFF3BD",
        "grad_bot": "#FFFDF2",
        "bg": "#FFF8D8",
        "card": "#FFFFFF",
        "card_alt": "#FFF8DC",
        "border": "#ECDCAA",
        "ink": "#231B0E",
        "muted": "#6E5D40",
        "accent": "#D95F02",
        "accent2": "#2563EB",
        "accent_text": "#FFFFFF",
        "arc": "#FFE07D",
        "watermark": "#D95F02",
        "heatmap": ("#FFF3CD", "#FCD34D", "#F59E0B", "#D95F02", "#9A3412"),
    },
    "people": {
        "grad_top": "#CBE8FF",
        "grad_bot": "#F3F9FF",
        "bg": "#DFF1FF",
        "card": "#FFFFFF",
        "card_alt": "#E6F3FF",
        "border": "#BBDDFB",
        "ink": "#0E1F38",
        "muted": "#466284",
        "accent": "#2563EB",
        "accent2": "#E11D64",
        "accent_text": "#FFFFFF",
        "arc": "#FFFFFF",
        "watermark": "#2563EB",
        "podium_colors": ("#A7F3C0", "#FFF59D", "#FFB5D0"),
        "heatmap": ("#E0F2FE", "#7DD3FC", "#38BDF8", "#0284C7", "#0C4A6E"),
    },
    "favourites": {
        "grad_top": "#FFF1C9",
        "grad_bot": "#FFE09E",
        "bg": "#FFEAB8",
        "card": "#FFFFFF",
        "card_alt": "#FFF5DB",
        "border": "#E9CE8B",
        "ink": "#291A06",
        "muted": "#6E5225",
        "accent": "#C26D00",
        "accent2": "#E11D64",
        "accent_text": "#FFFFFF",
        "arc": "#FFFFFF",
        "watermark": "#C26D00",
        "heatmap": ("#FFF3D1", "#FCD34D", "#F59E0B", "#C26D00", "#78350F"),
    },
    "person_spotlight_2": {
        "grad_top": "#FFD6E7",
        "grad_bot": "#FFF2F7",
        "bg": "#FFE4EF",
        "card": "#FFFFFF",
        "card_alt": "#FFF0F6",
        "border": "#F5B8D0",
        "ink": "#2B0D1D",
        "muted": "#6E3A54",
        "accent": "#EC4899",
        "accent2": "#7C3AED",
        "accent_text": "#FFFFFF",
        "arc": "#F9A8D4",
        "watermark": "#EC4899",
        "heatmap": ("#FCE7F3", "#F9A8D4", "#F472B6", "#DB2777", "#831843"),
    },
    "person_spotlight": {
        "grad_top": "#CFF7E3",
        "grad_bot": "#F4FFF9",
        "bg": "#E1FBEF",
        "card": "#FFFFFF",
        "card_alt": "#E7FCF1",
        "border": "#AEEBD0",
        "ink": "#0B2620",
        "muted": "#3A665C",
        "accent": "#059669",
        "accent2": "#EC4899",
        "accent_text": "#FFFFFF",
        "arc": "#86EFAC",
        "watermark": "#059669",
        "heatmap": ("#D1FAE5", "#6EE7B7", "#34D399", "#059669", "#065F46"),
    },
    "selfies": {
        "grad_top": "#161622",
        "grad_bot": "#2A1B33",
        "bg": "#1B1726",
        "card": "#262436",
        "card_alt": "#322E45",
        "border": "#4B4363",
        "ink": "#FFF7FA",
        "muted": "#D6C3D0",
        "accent": "#FF5E7E",
        "accent2": "#FBBF24",
        "accent_text": "#1A1025",
        "arc": "#FF5E7E",
        "watermark": "#FF5E7E",
        "gutter_color": "#FBCFE8",
        "frame_colors": ("#FBCFE8", "#FBCFE8", "#FBCFE8", "#FBCFE8", "#FBCFE8", "#FBCFE8"),
        "heatmap": ("#2A2438", "#9D174D", "#DB2777", "#F472B6", "#FBCFE8"),
    },
    "subject_spotlight": {
        "grad_top": "#CCF4F4",
        "grad_bot": "#F2FEFE",
        "bg": "#DCF8F8",
        "card": "#FFFFFF",
        "card_alt": "#E7FBFB",
        "border": "#A8DFDF",
        "ink": "#0A252B",
        "muted": "#34646D",
        "accent": "#FF6B57",
        "accent2": "#0891B2",
        "accent_text": "#FFFFFF",
        "arc": "#67E8F9",
        "watermark": "#0891B2",
        "heatmap": ("#CFFAFE", "#67E8F9", "#22D3EE", "#0891B2", "#155E75"),
    },
    "top_subjects": {
        "grad_top": "#D4F7EB",
        "grad_bot": "#F5FFFB",
        "bg": "#E6FBF4",
        "card": "#FFFFFF",
        "card_alt": "#E9FBF4",
        "border": "#B7EAD8",
        "ink": "#102821",
        "muted": "#3E675A",
        "accent": "#0D9488",
        "accent2": "#F97316",
        "accent_text": "#FFFFFF",
        "arc": "#99F6E4",
        "watermark": "#0D9488",
        "heatmap": ("#CCFBF1", "#5EEAD4", "#2DD4BF", "#0D9488", "#115E59"),
    },
    "places_trips": {
        "grad_top": "#D6EEFF",
        "grad_bot": "#F2FBFF",
        "bg": "#E4F5FF",
        "card": "#FFFFFF",
        "card_alt": "#E8F5FF",
        "border": "#B7DDF5",
        "ink": "#0D2235",
        "muted": "#42627D",
        "accent": "#0284C7",
        "accent2": "#F59E0B",
        "accent_text": "#FFFFFF",
        "arc": "#BAE6FD",
        "watermark": "#0284C7",
        "heatmap": ("#E0F2FE", "#7DD3FC", "#38BDF8", "#0284C7", "#075985"),
    },
    "rhythm": {
        "grad_top": "#ECE6FF",
        "grad_bot": "#FAF8FF",
        "bg": "#F2EEFF",
        "card": "#FFFFFF",
        "card_alt": "#F2EEFF",
        "border": "#D7CCF5",
        "ink": "#1B1438",
        "muted": "#594D80",
        "accent": "#7C3AED",
        "accent2": "#F43F5E",
        "accent_text": "#FFFFFF",
        "arc": "#DDD6FE",
        "watermark": "#7C3AED",
        "heatmap": ("#ECE6FF", "#C4B5FD", "#8B5CF6", "#6D28D9", "#4C1D95"),
    },
    "biggest_day": {
        "grad_top": "#FFE7D6",
        "grad_bot": "#FFF8F2",
        "bg": "#FFF0E6",
        "card": "#FFFFFF",
        "card_alt": "#FFF0E6",
        "border": "#F8CFB5",
        "ink": "#2B170D",
        "muted": "#78513E",
        "accent": "#EA580C",
        "accent2": "#E11D64",
        "accent_text": "#FFFFFF",
        "arc": "#FED7AA",
        "watermark": "#EA580C",
        "heatmap": ("#FFEDD5", "#FDBA74", "#FB923C", "#EA580C", "#9A3412"),
    },
    "photo_clock": {
        "grad_top": "#1D1B38",
        "grad_bot": "#2F204D",
        "bg": "#241D40",
        "card": "#2C2750",
        "card_alt": "#383261",
        "border": "#4F4680",
        "ink": "#F5F3FF",
        "muted": "#BEB4DE",
        "accent": "#F59E0B",
        "accent2": "#38BDF8",
        "accent_text": "#1A1430",
        "arc": "#6366F1",
        "watermark": "#818CF8",
        "heatmap": ("#2C2750", "#4338CA", "#6366F1", "#818CF8", "#C7D2FE"),
    },
    "camera_dna": {
        "grad_top": "#F5EFE8",
        "grad_bot": "#FFE9DC",
        "bg": "#FAEEE6",
        "card": "#FFFFFF",
        "card_alt": "#FCF3EE",
        "border": "#E8D4C7",
        "ink": "#241914",
        "muted": "#6E5649",
        "accent": "#DC2626",
        "accent2": "#0F766E",
        "accent_text": "#FFFFFF",
        "arc": "#FECACA",
        "watermark": "#DC2626",
        "heatmap": ("#FEE2E2", "#FCA5A5", "#F87171", "#DC2626", "#991B1B"),
    },
    "colour_palette": {
        "grad_top": "#F6F7FB",
        "grad_bot": "#EAEBFF",
        "bg": "#F1F2FD",
        "card": "#FFFFFF",
        "card_alt": "#F0F2FA",
        "border": "#D6D9EA",
        "ink": "#141625",
        "muted": "#555B75",
        "accent": "#4F46E5",
        "accent2": "#EC4899",
        "accent_text": "#FFFFFF",
        "arc": "#C7D2FE",
        "watermark": "#4F46E5",
        "heatmap": ("#E0E7FF", "#A5B4FC", "#818CF8", "#4F46E5", "#312E81"),
    },
    "first_last": {
        "grad_top": "#DFF2FF",
        "grad_bot": "#FFF0F5",
        "bg": "#EFF1FA",
        "card": "#FFFFFF",
        "card_alt": "#F2F7FD",
        "border": "#C9DCEF",
        "ink": "#161B2E",
        "muted": "#515A75",
        "accent": "#2563EB",
        "accent2": "#DB2777",
        "accent_text": "#FFFFFF",
        "arc": "#FFFFFF",
        "watermark": "#2563EB",
        "heatmap": ("#DBEAFE", "#93C5FD", "#60A5FA", "#2563EB", "#1E3A8A"),
    },
    "personality": {
        "grad_top": "#2A1458",
        "grad_bot": "#4A1748",
        "bg": "#351652",
        "card": "#3A1E6D",
        "card_alt": "#4B2885",
        "border": "#6A42A8",
        "ink": "#FFF9FF",
        "muted": "#DCC8EC",
        "accent": "#FACC15",
        "accent2": "#38BDF8",
        "accent_text": "#1E1038",
        "arc": "#F472B6",
        "watermark": "#A855F7",
        "heatmap": ("#3A1E6D", "#7E22CE", "#A855F7", "#D946EF", "#F5D0FE"),
    },
    "highlights": {
        "grad_top": "#14161F",
        "grad_bot": "#261A29",
        "bg": "#191722",
        "card": "#222533",
        "card_alt": "#2E3245",
        "border": "#42465C",
        "ink": "#FFF8F6",
        "muted": "#C8BDC4",
        "accent": "#FF6B6B",
        "accent2": "#FFD166",
        "accent_text": "#1A1016",
        "arc": "#FF6B6B",
        "watermark": "#FF6B6B",
        "heatmap": ("#2A2433", "#9F1239", "#E11D48", "#FB7185", "#FECDD3"),
    },
    "summary_card": {
        "grad_top": "#FFE5EF",
        "grad_bot": "#FFF8D6",
        "bg": "#FFEEE2",
        "card": "#FFFFFF",
        "card_alt": "#FFF2F7",
        "border": "#F2C6D8",
        "ink": "#1F1426",
        "muted": "#604B66",
        "accent": "#E11D64",
        "accent2": "#2563EB",
        "accent_text": "#FFFFFF",
        "arc": "#FFFFFF",
        "watermark": "#E11D64",
        "heatmap": ("#FFE4E6", "#FDA4AF", "#FB7185", "#E11D64", "#9F1239"),
    },
}


NOCTURNE_SLIDE_MOODS: dict[str, dict[str, Any]] = {
    "cover": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#CDEB6E",
        "accent2": "#FF75B5",
        "accent_text": "#111114",
        "aurora_top": "#5A3DF2",
        "aurora_bot": "#EC4899",
        "aurora_mid": "#F97316",
        "watermark": "#FF75B5",
        "heatmap": ("#1D1D24", "#364526", "#64802E", "#99BA47", "#CDEB6E"),
    },
    "core_memories": {
        "bg": "#111114",
        "card": "#1A1920",
        "card_alt": "#24222D",
        "border": "#322F3D",
        "ink": "#F2EFE8",
        "muted": "#A9A5B5",
        "accent": "#7FA6FF",
        "accent2": "#FFD36B",
        "accent_text": "#111114",
        "aurora_top": "#3A5FD9",
        "aurora_bot": "#0EA5E9",
        "aurora_mid": "#7FA6FF",
        "watermark": "#7FA6FF",
        "heatmap": ("#1D1D24", "#24355E", "#3A5FD9", "#608EFF", "#9BB9FF"),
    },
    "people": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#8FF0A8",
        "accent2": "#FF75B5",
        "accent_text": "#111114",
        "aurora_top": "#3A5FD9",
        "aurora_bot": "#2FB36A",
        "aurora_mid": "#A99BFF",
        "podium_colors": ("#8FF0A8", "#FFD36B", "#FF9AD5"),
        "watermark": "#8FF0A8",
        "heatmap": ("#1D1D24", "#1F4B36", "#2FB36A", "#68D892", "#8FF0A8"),
    },
    "favourites": {
        "bg": "#111114",
        "card": "#1A191F",
        "card_alt": "#24222B",
        "border": "#33303B",
        "ink": "#F2EFE8",
        "muted": "#ABA6B5",
        "accent": "#FFD36B",
        "accent2": "#FF75B5",
        "accent_text": "#111114",
        "aurora_top": "#B45309",
        "aurora_bot": "#E11D64",
        "aurora_mid": "#FFD36B",
        "watermark": "#FFD36B",
        "heatmap": ("#1D1D24", "#5C3A08", "#B45309", "#F59E0B", "#FFD36B"),
    },
    "person_spotlight_2": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#FF9AD5",
        "accent2": "#A99BFF",
        "accent_text": "#111114",
        "aurora_top": "#C2457E",
        "aurora_bot": "#5A3DF2",
        "aurora_mid": "#FF9AD5",
        "watermark": "#FF9AD5",
        "heatmap": ("#1D1D24", "#6B214A", "#C2457E", "#F472B6", "#FF9AD5"),
    },
    "person_spotlight": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#8FF0A8",
        "accent2": "#FF9AD5",
        "accent_text": "#111114",
        "aurora_top": "#2FB36A",
        "aurora_bot": "#5B5BF0",
        "aurora_mid": "#8FF0A8",
        "watermark": "#8FF0A8",
        "heatmap": ("#1D1D24", "#1F4B36", "#2FB36A", "#68D892", "#8FF0A8"),
    },
    "selfies": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#FFFFFF",
        "muted": "#E3D6E0",
        "accent": "#FF75B5",
        "accent2": "#CDEB6E",
        "accent_text": "#111114",
        "gutter_color": "#261B29",
        "aurora_top": "#C2457E",
        "aurora_bot": "#5B5BF0",
        "aurora_mid": "#FF75B5",
        "watermark": "#FF75B5",
        "heatmap": ("#1D1D24", "#6B214A", "#C2457E", "#F472B6", "#FBCFE8"),
    },
    "subject_spotlight": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#FF8A65",
        "accent2": "#4AD6E0",
        "accent_text": "#111114",
        "aurora_top": "#0E7490",
        "aurora_bot": "#EA580C",
        "aurora_mid": "#4AD6E0",
        "watermark": "#FF8A65",
        "heatmap": ("#1D1D24", "#155E75", "#0E7490", "#22D3EE", "#FF8A65"),
    },
    "top_subjects": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#CDEB6E",
        "accent2": "#4AD6E0",
        "accent_text": "#111114",
        "aurora_top": "#1C8E99",
        "aurora_bot": "#86A821",
        "aurora_mid": "#CDEB6E",
        "watermark": "#CDEB6E",
        "heatmap": ("#1D1D24", "#1D4A52", "#1C8E99", "#4AD6E0", "#B4F1F5"),
    },
    "places_trips": {
        "bg": "#111114",
        "card": "#191920",
        "card_alt": "#232430",
        "border": "#2F3242",
        "ink": "#F2EFE8",
        "muted": "#A3A8B8",
        "accent": "#7FA6FF",
        "accent2": "#FFD36B",
        "accent_text": "#111114",
        "aurora_top": "#2563EB",
        "aurora_bot": "#0D9488",
        "aurora_mid": "#7FA6FF",
        "watermark": "#7FA6FF",
        "heatmap": ("#1D1D24", "#1E3A5F", "#2563EB", "#60A5FA", "#BFDBFE"),
    },
    "rhythm": {
        "bg": "#111114",
        "card": "#18181F",
        "card_alt": "#22222C",
        "border": "#2E2E3B",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#CDEB6E",
        "accent2": "#7FA6FF",
        "accent_text": "#111114",
        "aurora_top": "#5B5BF0",
        "aurora_bot": "#86A821",
        "aurora_mid": "#7FA6FF",
        "bar_top": "#C2D4FF",
        "bar_bot": "#3A5FD9",
        "heatmap": ("#1C1C23", "#2D3C5C", "#3A5FD9", "#7FA6FF", "#CDEB6E"),
    },
    "biggest_day": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A8A2A8",
        "accent": "#FF8A50",
        "accent2": "#FFD36B",
        "accent_text": "#111114",
        "aurora_top": "#D9480F",
        "aurora_bot": "#F59E0B",
        "aurora_mid": "#FF8A50",
        "watermark": "#FF8A50",
        "heatmap": ("#1D1D24", "#662C14", "#C2410C", "#FF8A50", "#FFD36B"),
    },
    "photo_clock": {
        "bg": "#111114",
        "card": "#191820",
        "card_alt": "#24222D",
        "border": "#322F3D",
        "ink": "#F2EFE8",
        "muted": "#A7A2B5",
        "accent": "#FF75B5",
        "accent2": "#A99BFF",
        "accent_text": "#111114",
        "aurora_top": "#5B21B6",
        "aurora_bot": "#9D174D",
        "aurora_mid": "#A99BFF",
        "bar_muted": "#4A3142",
        "watermark": "#FF75B5",
        "heatmap": ("#1D1D24", "#4A275A", "#7E22CE", "#D946EF", "#FF75B5"),
    },
    "camera_dna": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#FFD36B",
        "accent2": "#7FA6FF",
        "accent_text": "#111114",
        "aurora_top": "#C8902A",
        "aurora_bot": "#3A5FD9",
        "aurora_mid": "#FFD36B",
        "watermark": "#FFD36B",
        "heatmap": ("#1D1D24", "#5A4219", "#C8902A", "#F5B841", "#FFD36B"),
    },
    "colour_palette": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#A99BFF",
        "accent2": "#CDEB6E",
        "accent_text": "#111114",
        "aurora_top": "#4D2FD6",
        "aurora_bot": "#1C8E99",
        "aurora_mid": "#A99BFF",
        "watermark": "#A99BFF",
        "heatmap": ("#1D1D24", "#3730A3", "#6366F1", "#A99BFF", "#E0E7FF"),
    },
    "first_last": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#7FA6FF",
        "accent2": "#FF8A50",
        "accent_text": "#111114",
        "aurora_top": "#FF6A2C",
        "aurora_bot": "#3A5FD9",
        "aurora_mid": "#A99BFF",
        "watermark": "#7FA6FF",
        "heatmap": ("#1D1D24", "#24355E", "#3A5FD9", "#7FA6FF", "#C2D4FF"),
    },
    "personality": {
        "bg": "#111114",
        "card": "#191820",
        "card_alt": "#23212D",
        "border": "#312E3F",
        "ink": "#F2EFE8",
        "muted": "#ABA6B8",
        "accent": "#CDEB6E",
        "accent2": "#A99BFF",
        "accent_text": "#111114",
        "aurora_top": "#5B21B6",
        "aurora_bot": "#4D2FD6",
        "aurora_mid": "#CDEB6E",
        "watermark": "#CDEB6E",
        "heatmap": ("#1D1D24", "#3B2667", "#6D28D9", "#A99BFF", "#CDEB6E"),
    },
    "highlights": {
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#FF8A7A",
        "accent2": "#CDEB6E",
        "accent_text": "#111114",
        "aurora_top": "#C2262E",
        "aurora_bot": "#5B5BF0",
        "aurora_mid": "#FF8A7A",
        "watermark": "#FF8A7A",
        "heatmap": ("#1D1D24", "#6B1D24", "#C2262E", "#FF8A7A", "#FFC9C0"),
    },
    "summary_card": {
        "bg": "#111114",
        "card": "#18181E",
        "card_alt": "#22222B",
        "border": "#2F2F3C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#CDEB6E",
        "accent2": "#FF75B5",
        "accent_text": "#111114",
        "aurora_top": "#5A3DF2",
        "aurora_bot": "#C2457E",
        "aurora_mid": "#7FA6FF",
        "watermark": "#CDEB6E",
        "heatmap": ("#1D1D24", "#364526", "#64802E", "#99BA47", "#CDEB6E"),
    },
}


def resolve_slide_palette(base_palette: dict[str, Any], slide_id: str) -> dict[str, Any]:
    """Return effective palette dict for ``slide_id``, supporting Vibrant Recap & Nocturne Aura."""
    mm = base_palette.get("multi_mood")
    if not mm:
        return base_palette
    if mm == "nocturne":
        mood = NOCTURNE_SLIDE_MOODS.get(slide_id, NOCTURNE_SLIDE_MOODS["cover"])
        merged = dict(base_palette)
        merged.update(mood)
        merged["multi_mood"] = "nocturne"
        return merged
    mood = VIBRANT_SLIDE_MOODS.get(slide_id, VIBRANT_SLIDE_MOODS["cover"])
    merged = dict(base_palette)
    merged.update(mood)
    merged["multi_mood"] = True
    return merged


def paint_vertical_gradient(w: int, h: int, top_hex: str, bot_hex: str) -> Image.Image:
    """Create a smooth RGB vertical linear gradient using vectorized NumPy."""
    tw = max(1, int(w))
    th = max(1, int(h))
    c0 = np.array(hex_to_rgba(top_hex)[:3], dtype=np.float32)
    c1 = np.array(hex_to_rgba(bot_hex)[:3], dtype=np.float32)
    t = np.linspace(0.0, 1.0, th, dtype=np.float32)[:, None]
    col = (c0[None, :] * (1.0 - t) + c1[None, :] * t).clip(0, 255).astype(np.uint8)
    arr = np.broadcast_to(col[:, None, :], (th, tw, 3)).copy()
    return Image.fromarray(arr, mode="RGB")


def paint_vibrant_backdrop(
    canvas: Image.Image,
    slide_pal: dict[str, Any],
    w: int,
    h: int,
    s: float,
    *,
    watermark_text: str = "",
    watermark_font: ImageFont.ImageFont | ImageFont.FreeTypeFont | None = None,
) -> None:
    """Paint gradient backdrop, translucent oversized curves, and faint watermark numerals."""
    grad = paint_vertical_gradient(
        w,
        h,
        str(slide_pal.get("grad_top", slide_pal.get("bg", "#FFE3EC"))),
        str(slide_pal.get("grad_bot", slide_pal.get("bg", "#FFBCD1"))),
    )
    canvas.paste(grad, (0, 0))

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    arc_rgb = hex_to_rgba(str(slide_pal.get("arc", "#FFFFFF")), 72)
    arc_soft = hex_to_rgba(str(slide_pal.get("arc", "#FFFFFF")), 38)

    # Oversized translucent geometric discs & ring curves for poster depth
    r_big = int(max(w, h) * 0.44)
    od.ellipse((w - r_big, -int(r_big * 0.55), w + int(r_big * 0.35), int(r_big * 0.80)), fill=arc_soft)
    r_low = int(max(w, h) * 0.34)
    od.ellipse((-int(r_low * 0.45), h - int(r_low * 0.72), int(r_low * 0.75), h + int(r_low * 0.48)), outline=arc_rgb, width=max(4, int(26 * s)))

    if watermark_text and watermark_font is not None:
        wm_rgba = hex_to_rgba(str(slide_pal.get("watermark", slide_pal.get("accent", "#E11D64"))), 34)
        bbox = od.textbbox((0, 0), watermark_text, font=watermark_font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        wx = (w - tw) // 2 - bbox[0]
        wy = int(h * 0.42 - th * 0.5) - bbox[1]
        od.text((wx, wy), watermark_text, font=watermark_font, fill=wm_rgba)

    comp = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    canvas.paste(comp, (0, 0))


def make_tilted_photo_card(
    fitted_rgba: Image.Image,
    angle_deg: float,
    radius: int,
    *,
    border_px: int = 0,
    border_hex: str | None = None,
    shadow_alpha: int = 80,
) -> Image.Image:
    """Apply rounded corners, optional crisp frame border, soft shadow, and rotation."""
    cw, ch = fitted_rgba.size
    bp = max(0, int(border_px))
    r = max(2, min(int(radius), min(cw, ch) // 2))

    # Build framed card
    if bp > 0 and border_hex:
        outer_w, outer_h = cw + bp * 2, ch + bp * 2
        outer_r = r + bp
        framed = Image.new("RGBA", (outer_w, outer_h), (0, 0, 0, 0))
        mask_o = Image.new("L", (outer_w, outer_h), 0)
        ImageDraw.Draw(mask_o).rounded_rectangle((0, 0, outer_w - 1, outer_h - 1), radius=outer_r, fill=255)
        solid = Image.new("RGBA", (outer_w, outer_h), hex_to_rgba(border_hex, 255))
        solid.putalpha(mask_o)
        framed.paste(solid, (0, 0), solid)
        inner_mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(inner_mask).rounded_rectangle((0, 0, cw - 1, ch - 1), radius=r, fill=255)
        inner = fitted_rgba.copy()
        inner.putalpha(inner_mask)
        framed.paste(inner, (bp, bp), inner)
    else:
        outer_w, outer_h = cw, ch
        outer_r = r
        framed = fitted_rgba.copy()
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), radius=r, fill=255)
        framed.putalpha(mask)

    pad = 18
    sh_canvas = Image.new("RGBA", (outer_w + pad * 2, outer_h + pad * 2), (0, 0, 0, 0))
    if shadow_alpha > 0:
        sh = Image.new("RGBA", sh_canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(
            (pad, pad + 5, pad + outer_w - 1, pad + outer_h + 4),
            radius=outer_r,
            fill=(0, 0, 0, int(shadow_alpha)),
        )
        sh = sh.filter(ImageFilter.GaussianBlur(radius=7))
        sh_canvas.paste(sh, (0, 0), sh)
    sh_canvas.paste(framed, (pad, pad), framed)

    if abs(angle_deg) > 0.1:
        return sh_canvas.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
    return sh_canvas


def draw_scalloped_date_badge(
    canvas: Image.Image,
    cx: int,
    cy: int,
    day_str: str,
    month_str: str,
    s: float,
    ink_hex: str,
    accent_hex: str,
    font_day: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    font_month: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> None:
    """Draw a crisp white scalloped/cloud-pill date badge centered at (cx, cy)."""
    r_main = max(24, int(44 * s))
    lobe_r = max(10, int(16 * s))
    ring_r = max(16, int(r_main * 0.78))
    pad = int(20 * s) + lobe_r
    dim = (r_main + lobe_r + pad) * 2
    mid = dim // 2

    badge = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    import math

    lobes = 10
    pts = [
        (
            mid + int(round(math.cos(2.0 * math.pi * i / lobes) * ring_r)),
            mid + int(round(math.sin(2.0 * math.pi * i / lobes) * ring_r)),
        )
        for i in range(lobes)
    ]
    sd = ImageDraw.Draw(shadow)
    sd.ellipse((mid - r_main, mid - r_main + 4, mid + r_main, mid + r_main + 4), fill=(0, 0, 0, 62))
    for lx, ly in pts:
        sd.ellipse((lx - lobe_r, ly - lobe_r + 4, lx + lobe_r, ly + lobe_r + 4), fill=(0, 0, 0, 62))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(3, int(6 * s))))
    badge.paste(shadow, (0, 0), shadow)

    bd = ImageDraw.Draw(badge)
    bd.ellipse((mid - r_main, mid - r_main, mid + r_main, mid + r_main), fill=(255, 255, 255, 255))
    for lx, ly in pts:
        bd.ellipse((lx - lobe_r, ly - lobe_r, lx + lobe_r, ly + lobe_r), fill=(255, 255, 255, 255))

    d_bbox = bd.textbbox((0, 0), day_str, font=font_day)
    m_bbox = bd.textbbox((0, 0), month_str, font=font_month)
    dh = d_bbox[3] - d_bbox[1]
    mh = m_bbox[3] - m_bbox[1]
    dw = d_bbox[2] - d_bbox[0]
    mw = m_bbox[2] - m_bbox[0]
    gap = max(2, int(4 * s))
    total_h = dh + gap + mh
    top_y = mid - total_h // 2

    bd.text((mid - dw // 2 - d_bbox[0], top_y - d_bbox[1]), day_str, font=font_day, fill=hex_to_rgba(ink_hex, 255))
    bd.text((mid - mw // 2 - m_bbox[0], top_y + dh + gap - m_bbox[1]), month_str, font=font_month, fill=hex_to_rgba(accent_hex, 255))

    canvas.paste(badge, (cx - mid, cy - mid), badge)


def paste_vertical_text(
    canvas: Image.Image,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    fill_rgba: tuple[int, int, int, int],
    box_rect: tuple[int, int, int, int],
) -> None:
    """Render text rotated 90 degrees CCW centered neatly inside ``box_rect``."""
    x0, y0, x1, y1 = box_rect
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    if not text or bw < 12 or bh < 24:
        return
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dummy)
    bbox = dd.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0] + 6)
    th = max(1, bbox[3] - bbox[1] + 6)
    strip = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    ImageDraw.Draw(strip).text((-bbox[0] + 3, -bbox[1] + 3), text, font=font, fill=fill_rgba)
    rot = strip.rotate(90, resample=Image.Resampling.BICUBIC, expand=True)
    if rot.height > bh or rot.width > bw:
        rot.thumbnail((bw, bh), Image.Resampling.LANCZOS)
    px = x0 + (bw - rot.width) // 2
    py = y0 + (bh - rot.height) // 2
    canvas.paste(rot, (px, py), rot)


def paste_bottom_scrim(
    canvas: Image.Image,
    top_ratio: float = 0.45,
    max_alpha: int = 215,
    rgb: tuple[int, int, int] = (10, 12, 20),
) -> None:
    """Composite a smooth bottom-weighted dark scrim onto ``canvas`` for text legibility."""
    w, h = canvas.size
    y_start = max(0, min(h - 1, int(h * top_ratio)))
    span = max(1, h - y_start)
    t = np.linspace(0.0, 1.0, span, dtype=np.float32)
    alpha_col = (np.power(t, 1.35) * float(max_alpha)).clip(0, 255).astype(np.uint8)
    alpha_arr = np.zeros((h, w), dtype=np.uint8)
    alpha_arr[y_start:, :] = alpha_col[:, None]
    scrim = Image.new("RGBA", (w, h), (rgb[0], rgb[1], rgb[2], 255))
    scrim.putalpha(Image.fromarray(alpha_arr, mode="L"))
    comp = Image.alpha_composite(canvas.convert("RGBA"), scrim).convert("RGB")
    canvas.paste(comp, (0, 0))


def paste_center_scrim(
    canvas: Image.Image,
    alpha: int = 120,
    rgb: tuple[int, int, int] = (12, 14, 22),
) -> None:
    """Composite a soft radial-feel dark scrim band across the canvas for bold headline overlays."""
    w, h = canvas.size
    y = np.linspace(-1.0, 1.0, h, dtype=np.float32)
    band = np.exp(-3.2 * (y * y))
    alpha_col = (band * float(alpha) + float(alpha) * 0.25).clip(0, 230).astype(np.uint8)
    alpha_arr = np.broadcast_to(alpha_col[:, None], (h, w)).copy()
    scrim = Image.new("RGBA", (w, h), (rgb[0], rgb[1], rgb[2], 255))
    scrim.putalpha(Image.fromarray(alpha_arr, mode="L"))
    comp = Image.alpha_composite(canvas.convert("RGBA"), scrim).convert("RGB")
    canvas.paste(comp, (0, 0))


def wrap_two_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    """Wrap ``text`` into at most two clean lines truncated with an ellipsis."""
    words = (text or "").strip().split()
    if not words or max_width <= 20:
        return []
    full = " ".join(words)
    if draw.textlength(full, font=font) <= max_width:
        return [full]

    line1 = words[0]
    idx = 1
    while idx < len(words):
        cand = f"{line1} {words[idx]}"
        if draw.textlength(cand, font=font) <= max_width:
            line1 = cand
            idx += 1
        else:
            break
    if idx >= len(words):
        return [line1]

    rest = " ".join(words[idx:])
    if draw.textlength(rest, font=font) <= max_width:
        return [line1, rest]
    ell = "…"
    lo, hi = 0, len(rest)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(rest[:mid] + ell, font=font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return [line1, rest[:lo] + ell]


def contrast_ink_for_hex(
    hex_str: str,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Return high-contrast (primary_rgba, muted_rgba) ink for a solid swatch hex colour."""
    r, g, b, _ = hex_to_rgba(hex_str, 255)

    def _lin(ch: int) -> float:
        c = ch / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    if lum < 0.36:
        return (255, 255, 255, 255), (255, 255, 255, 215)
    return (18, 22, 32, 255), (42, 48, 62, 225)


def make_rounded_card_with_scrim(
    fitted_rgb: Image.Image,
    radius: int,
    *,
    scrim_top_ratio: float = 0.42,
    max_alpha: int = 215,
) -> Image.Image:
    """Apply a smooth bottom dark scrim to ``fitted_rgb`` and mask with rounded corners."""
    card = fitted_rgb.convert("RGB").copy()
    paste_bottom_scrim(card, top_ratio=scrim_top_ratio, max_alpha=max_alpha)
    cw, ch = card.size
    r = max(2, min(int(radius), min(cw, ch) // 2))
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), radius=r, fill=255)
    rgba = card.convert("RGBA")
    rgba.putalpha(mask)
    return rgba


def make_bottom_rounded_photo(fitted_rgb: Image.Image, radius: int) -> Image.Image:
    """Mask only bottom-left and bottom-right corners so photo joins a top swatch cleanly."""
    rgba = fitted_rgb.convert("RGBA")
    cw, ch = rgba.size
    r = max(2, min(int(radius), min(cw, ch) // 2))
    mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=r, fill=255)
    md.rectangle((0, 0, cw - 1, r), fill=255)
    rgba.putalpha(mask)
    return rgba


def apply_film_grain(
    canvas: Image.Image,
    *,
    strength: float = 4.5,
    seed: int = 0,
) -> None:
    """Apply subtle deterministic monochrome film grain to ``canvas`` in-place."""
    if strength <= 0.0:
        return
    arr = np.asarray(canvas.convert("RGB"), dtype=np.int16)
    h, w = arr.shape[:2]
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    # Generate noise at half resolution for soft organic grain and fast throughput
    gh = max(1, (h + 1) // 2)
    gw = max(1, (w + 1) // 2)
    noise = rng.normal(0.0, float(strength), size=(gh, gw)).astype(np.int16)
    noise_full = np.repeat(np.repeat(noise, 2, axis=0), 2, axis=1)[:h, :w]
    grained = np.clip(arr + noise_full[:, :, None], 0, 255).astype(np.uint8)
    canvas.paste(Image.fromarray(grained, mode="RGB"), (0, 0))


def paint_nocturne_aurora_backdrop(
    canvas: Image.Image,
    slide_pal: dict[str, Any],
    w: int,
    h: int,
    s: float,
    *,
    seed: int = 0,
) -> None:
    """Paint obsidian core with glowing peripheral aurora waves and subtle organic grain."""
    base_rgb = np.array(hex_to_rgba(str(slide_pal.get("bg", "#111114")))[:3], dtype=np.float32)
    top_rgb = np.array(hex_to_rgba(str(slide_pal.get("aurora_top", "#5A3DF2")))[:3], dtype=np.float32)
    bot_rgb = np.array(hex_to_rgba(str(slide_pal.get("aurora_bot", "#EC4899")))[:3], dtype=np.float32)
    mid_rgb = np.array(hex_to_rgba(str(slide_pal.get("aurora_mid", "#7FA6FF")))[:3], dtype=np.float32)

    # Compute smoothly at reduced resolution for silky blurs and speed
    rw = max(64, w // 4)
    rh = max(64, h // 4)
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    nx = xx / float(max(1, rw - 1))
    ny = yy / float(max(1, rh - 1))

    phase = (int(seed) % 7) * 0.7
    # Soft peripheral aurora waves at top and bottom keeping center calm & dark
    top_wave = 0.08 + 0.05 * np.sin(nx * 4.5 + phase)
    top_band = np.exp(-((ny - top_wave) ** 2) / 0.016) * (0.65 + 0.35 * np.cos(nx * 3.1 + phase))
    top_ring = np.exp(-((ny - (top_wave + 0.14)) ** 2) / 0.004) * 0.35

    bot_wave = 0.93 + 0.05 * np.cos(nx * 4.2 + phase + 1.1)
    bot_band = np.exp(-((ny - bot_wave) ** 2) / 0.020) * (0.65 + 0.35 * np.sin(nx * 2.9 + phase))
    bot_ring = np.exp(-((ny - (bot_wave - 0.15)) ** 2) / 0.0045) * 0.30

    img_f = np.broadcast_to(base_rgb[None, None, :], (rh, rw, 3)).copy()
    img_f += top_band[:, :, None] * (top_rgb - base_rgb)[None, None, :] * 0.72
    img_f += top_ring[:, :, None] * (mid_rgb - base_rgb)[None, None, :] * 0.55
    img_f += bot_band[:, :, None] * (bot_rgb - base_rgb)[None, None, :] * 0.74
    img_f += bot_ring[:, :, None] * (mid_rgb - base_rgb)[None, None, :] * 0.50

    low = Image.fromarray(np.clip(img_f, 0, 255).astype(np.uint8), mode="RGB")
    up = low.resize((w, h), Image.Resampling.BICUBIC)
    canvas.paste(up, (0, 0))
    apply_film_grain(canvas, strength=4.8, seed=seed + 17)


def draw_clover_date_badge(
    canvas: Image.Image,
    cx: int,
    cy: int,
    day_str: str,
    month_str: str,
    s: float,
    ink_hex: str,
    font_day: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    font_month: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> None:
    """Draw a playful pure-white 4-lobe clover date badge centered at (cx, cy)."""
    lobe_r = max(18, int(33 * s))
    off_x = int(lobe_r * 0.74)
    off_y = int(lobe_r * 0.66)
    pad = int(18 * s)
    dim = (lobe_r + max(off_x, off_y) + pad) * 2
    mid = dim // 2

    badge = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    centers = [
        (mid - off_x, mid - off_y),
        (mid + off_x, mid - off_y),
        (mid - off_x, mid + off_y),
        (mid + off_x, mid + off_y),
    ]
    sd = ImageDraw.Draw(shadow)
    for lx, ly in centers:
        sd.ellipse((lx - lobe_r, ly - lobe_r + 5, lx + lobe_r, ly + lobe_r + 5), fill=(0, 0, 0, 52))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(3, int(6 * s))))
    badge.paste(shadow, (0, 0), shadow)

    bd = ImageDraw.Draw(badge)
    for lx, ly in centers:
        bd.ellipse((lx - lobe_r, ly - lobe_r, lx + lobe_r, ly + lobe_r), fill=(255, 255, 255, 255))
    # Fill tiny diamond center seamlessly
    bd.rectangle((mid - off_x, mid - off_y, mid + off_x, mid + off_y), fill=(255, 255, 255, 255))

    d_bb = bd.textbbox((0, 0), day_str, font=font_day)
    m_bb = bd.textbbox((0, 0), month_str, font=font_month)
    dw, dh = d_bb[2] - d_bb[0], d_bb[3] - d_bb[1]
    mw, mh = m_bb[2] - m_bb[0], m_bb[3] - m_bb[1]
    gap = max(2, int(4 * s))
    top_y = mid - (dh + gap + mh) // 2
    ink = hex_to_rgba(ink_hex, 255)
    bd.text((mid - dw // 2 - d_bb[0], top_y - d_bb[1]), day_str, font=font_day, fill=ink)
    bd.text((mid - mw // 2 - m_bb[0], top_y + dh + gap - m_bb[1]), month_str, font=font_month, fill=ink)
    canvas.paste(badge, (cx - mid, cy - mid), badge)


def draw_text_with_shadow(
    canvas: Image.Image,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    fill_rgba: tuple[int, int, int, int],
    *,
    shadow_alpha: int = 130,
    blur_radius: int = 8,
    offset: tuple[int, int] = (0, 3),
) -> None:
    """Draw crisp display text directly over vivid photos with a localized soft shadow."""
    if not text:
        return
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dummy)
    bb = dd.textbbox((0, 0), text, font=font)
    tw = max(1, bb[2] - bb[0])
    th = max(1, bb[3] - bb[1])
    pad = max(12, int(blur_radius * 2 + max(abs(offset[0]), abs(offset[1])) + 4))

    layer = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    if shadow_alpha > 0:
        sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text(
            (pad - bb[0] + offset[0], pad - bb[1] + offset[1]),
            text,
            font=font,
            fill=(0, 0, 0, int(shadow_alpha)),
        )
        sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1, int(blur_radius))))
        layer.paste(sh, (0, 0), sh)
    ImageDraw.Draw(layer).text((pad - bb[0], pad - bb[1]), text, font=font, fill=fill_rgba)
    px = int(pos[0]) - pad + bb[0]
    py = int(pos[1]) - pad + bb[1]
    canvas.paste(layer, (px, py), layer)


def draw_vertical_gradient_bar(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    top_hex: str,
    bot_hex: str,
    radius: int,
) -> None:
    """Composite a smooth rounded vertical gradient bar onto ``canvas``."""
    x0, y0, x1, y1 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    grad = paint_vertical_gradient(bw, bh, top_hex, bot_hex).convert("RGBA")
    r = max(1, min(int(radius), min(bw, bh) // 2))
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=r, fill=255)
    grad.putalpha(mask)
    canvas.paste(grad, (x0, y0), grad)


def draw_streak_dots(
    canvas: Image.Image,
    x: int,
    y: int,
    max_w: int,
    streak_days: int,
    accent_hex: str,
    muted_hex: str,
    s: float,
) -> int:
    """Draw a tactile grid of circular dots representing a shooting streak; returns bottom y."""
    draw = ImageDraw.Draw(canvas)
    n_dots = max(0, min(28, int(streak_days)))
    if n_dots <= 0:
        return y
    cols = min(14, max(7, n_dots))
    gap = max(4, int(10 * s))
    dia = max(10, min(int(26 * s), (max_w - gap * (cols - 1)) // cols))
    rows = (n_dots + cols - 1) // cols
    total_w = cols * dia + (cols - 1) * gap
    ox = x + max(0, (max_w - total_w) // 2)
    acc_rgba = hex_to_rgba(accent_hex, 255)
    dim_rgba = hex_to_rgba(muted_hex, 150)

    for i in range(n_dots):
        r_i, c_i = divmod(i, cols)
        dx = ox + c_i * (dia + gap)
        dy = y + r_i * (dia + gap)
        col = dim_rgba if (i == n_dots - 1 and streak_days > 28) else acc_rgba
        draw.ellipse((dx, dy, dx + dia, dy + dia), fill=col)
    return y + rows * dia + max(0, rows - 1) * gap
