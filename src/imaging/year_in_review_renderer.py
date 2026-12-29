"""
Standalone Multi-Palette Year in Review Slide Image Renderer.

Renders all 16 Year in Review slides across 6 curated palettes (including
Vibrant Recap and Nocturne Aura) and 3 aspect ratios using pure Pillow + NumPy.
Strictly Qt-free (zero PySide6 imports) and cv2-free so background threads can
render and export slides safely.
"""

from __future__ import annotations

import datetime
import io
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from src.core.year_in_review import YearInReviewReport, build_slide_specs
from src.core.year_in_review_copy import (
    camera_narrative,
    camera_signoff_note,
    format_hour_12,
    photo_clock_narrative,
    rhythm_narrative,
    selfies_narrative,
)
from src.imaging.year_in_review_visuals import (
    apply_film_grain,
    contrast_ink_for_hex,
    draw_clover_date_badge,
    draw_streak_dots,
    draw_text_with_shadow,
    draw_vertical_gradient_bar,
    make_bottom_rounded_photo,
    make_rounded_card_with_scrim,
    make_tilted_photo_card,
    paint_nocturne_aurora_backdrop,
    paint_vibrant_backdrop,
    paste_bottom_scrim,
    paste_vertical_text,
    resolve_slide_palette,
    wrap_two_lines,
)
from src.utils.paths import is_cloud_only_stat

_PG64_MAGIC = b"PG64THMB"

REVIEW_PALETTES: dict[str, dict[str, Any]] = {
    "editorial_light": {
        "name": "Editorial Light",
        "bg": "#F7F5F0",
        "card": "#FFFFFF",
        "card_alt": "#EFECE4",
        "border": "#DED8CC",
        "ink": "#181A1F",
        "muted": "#5A6270",
        "accent": "#2563EB",
        "accent2": "#C2410C",
        "accent_text": "#FFFFFF",
        "heatmap": ("#E8E3D9", "#BFDBFE", "#60A5FA", "#2563EB", "#1E3A8A"),
    },
    "midnight_studio": {
        "name": "Midnight Studio",
        "bg": "#11141B",
        "card": "#1A1F29",
        "card_alt": "#222836",
        "border": "#2E3647",
        "ink": "#F3F5F8",
        "muted": "#9AA4B2",
        "accent": "#3B82F6",
        "accent2": "#F59E0B",
        "accent_text": "#FFFFFF",
        "heatmap": ("#1E2430", "#1E3A5F", "#2563EB", "#3B82F6", "#93C5FD"),
    },
    "warm_film": {
        "name": "Warm Film",
        "bg": "#F6EFE4",
        "card": "#FDF9F2",
        "card_alt": "#EDE3D2",
        "border": "#DFD1BC",
        "ink": "#231C16",
        "muted": "#6F6256",
        "accent": "#D97706",
        "accent2": "#9A3412",
        "accent_text": "#FFFFFF",
        "heatmap": ("#EAE0D0", "#FDE68A", "#F59E0B", "#D97706", "#92400E"),
    },
    "forest_gold": {
        "name": "Forest & Gold",
        "bg": "#11221D",
        "card": "#183029",
        "card_alt": "#1F3C33",
        "border": "#2C5246",
        "ink": "#F4F1E8",
        "muted": "#9AB0A6",
        "accent": "#D4A853",
        "accent2": "#5EEAD4",
        "accent_text": "#11221D",
        "heatmap": ("#19332B", "#365B4B", "#6F8B58", "#B69C54", "#D4A853"),
    },
    "vibrant_recap": {
        "name": "Vibrant Recap",
        "multi_mood": True,
        "bg": "#FFE3EC",
        "card": "#FFFFFF",
        "card_alt": "#FFF0F5",
        "border": "#F2B6CA",
        "ink": "#1A1025",
        "muted": "#5A3955",
        "accent": "#E11D64",
        "accent2": "#2563EB",
        "accent_text": "#FFFFFF",
        "heatmap": ("#ECE6FF", "#C4B5FD", "#8B5CF6", "#6D28D9", "#4C1D95"),
    },
    "nocturne_aura": {
        "name": "Nocturne Aura",
        "multi_mood": "nocturne",
        "bg": "#111114",
        "card": "#19191F",
        "card_alt": "#23232C",
        "border": "#30303C",
        "ink": "#F2EFE8",
        "muted": "#A6A3B2",
        "accent": "#CDEB6E",
        "accent2": "#FF75B5",
        "accent_text": "#111114",
        "heatmap": ("#1D1D24", "#364526", "#64802E", "#99BA47", "#CDEB6E"),
    },
}

REVIEW_ASPECTS: dict[str, dict[str, Any]] = {
    "widescreen": {
        "name": "Widescreen (16:9)",
        "export_size": (1920, 1080),
        "preview_size": (960, 540),
    },
    "portrait": {
        "name": "Portrait (4:5)",
        "export_size": (1440, 1800),
        "preview_size": (720, 900),
    },
    "story": {
        "name": "Story (9:16)",
        "export_size": (1080, 1920),
        "preview_size": (540, 960),
    },
}

_FONT_CACHE: dict[tuple[str, int], ImageFont.ImageFont | ImageFont.FreeTypeFont] = {}
_OUTFIT_WEIGHT_MAP: dict[str, int] = {
    "display": 900,
    "black": 900,
    "extrabold": 800,
    "bold": 700,
    "semibold": 600,
    "regular": 400,
}
_FONT_CANDIDATES: dict[str, tuple[str, ...]] = {
    "display": (
        r"C:\Windows\Fonts\seguibl.ttf",
        r"C:\Windows\Fonts\ariblk.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "black": (
        r"C:\Windows\Fonts\seguibl.ttf",
        r"C:\Windows\Fonts\ariblk.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "bold": (
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\seguib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "semibold": (
        r"C:\Windows\Fonts\seguisb.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "regular": (
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
}


def _resolve_bundled_display_font() -> str | None:
    """Locate bundled OFL Outfit variable font in dev or frozen PyInstaller layout."""
    candidates = [Path(__file__).resolve().parents[2] / "assets" / "fonts" / "Outfit.ttf"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "assets" / "fonts" / "Outfit.ttf")
    for p in candidates:
        if p.is_file():
            return str(p)
    return None


_BUNDLED_OUTFIT_PATH: str | None = _resolve_bundled_display_font()


def _get_font(weight: str, size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    sz = max(10, int(size))
    wkey = weight if weight in _OUTFIT_WEIGHT_MAP else "regular"
    key = (wkey, sz)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    if _BUNDLED_OUTFIT_PATH is not None:
        try:
            f = ImageFont.truetype(_BUNDLED_OUTFIT_PATH, sz)
            f.set_variation_by_axes([_OUTFIT_WEIGHT_MAP[wkey]])
            _FONT_CACHE[key] = f
            return f
        except Exception:
            pass
    for path in _FONT_CANDIDATES.get(wkey, _FONT_CANDIDATES["regular"]):
        if os.path.exists(path):
            try:
                f = ImageFont.truetype(path, sz)
                _FONT_CACHE[key] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _hex_rgba(hex_str: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)
    return (128, 128, 128, alpha)


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    max_width: int,
) -> str:
    if not text or max_width <= 20:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + ell, font=font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def fit_cover(
    img: Image.Image,
    target_w: int,
    target_h: int,
    *,
    face_boxes: list[tuple[float, float, float, float]] | None = None,
) -> Image.Image:
    """Cover-crop resize to exact (target_w, target_h), preserving faces and headroom when provided."""
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    src = img.convert("RGB")
    sw, sh = src.size
    if sw <= 0 or sh <= 0:
        return Image.new("RGB", (tw, th), (40, 40, 40))
    scale = max(tw / float(sw), th / float(sh))
    nw = max(tw, int(round(sw * scale)))
    nh = max(th, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    valid_boxes = [
        b for b in (face_boxes or [])
        if len(b) == 4 and float(b[2]) > 0.001 and float(b[3]) > 0.001
    ]
    if valid_boxes:
        # Weight toward dominant foreground faces so tiny distant bystanders cannot pull the crop away.
        areas = [max(1e-6, float(b[2]) * float(b[3])) for b in valid_boxes]
        max_area = max(areas)
        primary = [
            (b, a) for b, a in zip(valid_boxes, areas)
            if a >= max_area * 0.18
        ] or list(zip(valid_boxes, areas))

        total_w = sum(a for _b, a in primary)
        w_cx = sum((max(0.0, float(b[0])) + float(b[2]) * 0.5) * a for b, a in primary) / total_w * nw
        w_cy = sum((max(0.0, float(b[1])) + float(b[3]) * 0.5) * a for b, a in primary) / total_w * nh

        ux1 = min(max(0.0, float(b[0])) for b, _a in primary) * nw
        uy1 = min(max(0.0, float(b[1])) for b, _a in primary) * nh
        ux2 = max(min(1.0, float(b[0]) + float(b[2])) for b, _a in primary) * nw
        uy2 = max(min(1.0, float(b[1]) + float(b[3])) for b, _a in primary) * nh
        max_face_h = max(1.0, max(float(b[3]) * nh for b, _a in primary))
        union_w = max(1.0, ux2 - ux1)
        union_h = max(1.0, uy2 - uy1)

        if union_w <= tw * 0.92:
            left = int(round((ux1 + ux2) * 0.5 - tw * 0.5))
        else:
            left = int(round(w_cx - tw * 0.5))
        left = max(0, min(nw - tw, left))

        # Preserve hair/forehead headroom when faces fit; split margin cleanly for tight groups;
        # center on the area-weighted centroid when faces span more than the crop height.
        headroom = max(th * 0.14, max_face_h * 0.45)
        if union_h + headroom <= th:
            top = int(round(uy1 - headroom))
        elif union_h <= th * 0.94:
            slack = max(0.0, th - union_h)
            top = int(round(uy1 - slack * 0.60))
        else:
            top = int(round(w_cy - th * 0.44))
        top = max(0, min(nh - th, top))
    else:
        left = max(0, (nw - tw) // 2)
        top = max(0, (nh - th) // 2)
    return resized.crop((left, top, left + tw, top + th))


def make_rounded_card(
    img: Image.Image,
    target_w: int,
    target_h: int,
    radius: int = 20,
    *,
    face_boxes: list[tuple[float, float, float, float]] | None = None,
) -> Image.Image:
    """Return an RGBA cover-cropped image with antialiased rounded corners."""
    fitted = fit_cover(img, target_w, target_h, face_boxes=face_boxes).convert("RGBA")
    r = max(2, min(int(radius), min(target_w, target_h) // 2))
    mask = Image.new("L", (target_w, target_h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((0, 0, target_w - 1, target_h - 1), radius=r, fill=255)
    fitted.putalpha(mask)
    return fitted


def _paste_card_with_shadow(
    canvas: Image.Image,
    card_rgba: Image.Image,
    x: int,
    y: int,
    radius: int = 20,
) -> None:
    cw, ch = card_rgba.size
    shadow = Image.new("RGBA", (cw + 16, ch + 16), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle((8, 10, cw + 7, ch + 9), radius=radius, fill=(0, 0, 0, 55))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=6))
    canvas.paste(shadow, (x - 8, y - 4), shadow)
    canvas.paste(card_rgba, (x, y), card_rgba)


class SlideImageResolver:
    """
    Safely loads photo tiles (local disk with cloud-only guard -> thumbnails.db
    PG64THMB WebP fallback) and circular face avatars from face_thumbnails.
    """

    def __init__(self, repo: Any | None, report: YearInReviewReport) -> None:
        self.repo = repo
        self.report = report
        self._media_cache: dict[int, Image.Image | None] = {}
        self._face_cache: dict[int, Image.Image | None] = {}

    def _decode_thumb_blob(self, blob: bytes) -> Image.Image | None:
        if not blob:
            return None
        raw = blob[len(_PG64_MAGIC) :] if blob.startswith(_PG64_MAGIC) else blob
        try:
            with Image.open(io.BytesIO(raw)) as im:
                return im.convert("RGB")
        except Exception:
            return None

    def load_media_image(
        self,
        media_id: int | None,
        max_dim: int = 1280,
    ) -> Image.Image | None:
        if media_id is None:
            return None
        mid = int(media_id)
        if mid in self._media_cache:
            return self._media_cache[mid]

        img: Image.Image | None = None
        fpath = self.report.file_paths_by_id.get(mid)
        if fpath:
            try:
                st = os.stat(fpath)
                if not is_cloud_only_stat(st):
                    with Image.open(fpath) as raw_im:
                        transposed = ImageOps.exif_transpose(raw_im)
                        rgb = transposed.convert("RGB")
                        if max(rgb.size) > max_dim:
                            rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                        img = rgb
            except Exception:
                img = None

        if img is None and self.repo is not None:
            try:
                tconn = self.repo.engine.thumbnails_conn()
                row = tconn.execute(
                    "SELECT webp_blob FROM thumbnails WHERE media_id = ?;",
                    (mid,),
                ).fetchone()
                if row and row[0]:
                    img = self._decode_thumb_blob(bytes(row[0]))
            except Exception:
                img = None

        self._media_cache[mid] = img
        return img

    def load_face_avatar(
        self,
        face_id: int | None,
        initials: str,
        size: int,
        palette: dict[str, Any],
        *,
        privacy_mode: bool = False,
    ) -> Image.Image:
        sz = max(24, int(size))
        src: Image.Image | None = None
        if not privacy_mode and face_id is not None:
            fid = int(face_id)
            if fid in self._face_cache:
                src = self._face_cache[fid]
            elif self.repo is not None:
                try:
                    tconn = self.repo.engine.thumbnails_conn()
                    row = tconn.execute(
                        "SELECT crop_webp FROM face_thumbnails WHERE face_id = ?;",
                        (fid,),
                    ).fetchone()
                    if row and row[0]:
                        src = self._decode_thumb_blob(bytes(row[0]))
                except Exception:
                    src = None
                self._face_cache[fid] = src

        out = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        if src is not None:
            fitted = fit_cover(src, sz, sz).convert("RGBA")
        else:
            fitted = Image.new("RGBA", (sz, sz), _hex_rgba(palette["accent"], 255))
            d = ImageDraw.Draw(fitted)
            txt = (initials or "?")[:2].upper()
            fnt = _get_font("bold", max(12, int(sz * 0.38)))
            bbox = d.textbbox((0, 0), txt, font=fnt)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            d.text(
                ((sz - tw) / 2 - bbox[0], (sz - th) / 2 - bbox[1]),
                txt,
                font=fnt,
                fill=_hex_rgba(palette["accent_text"], 255),
            )

        mask = Image.new("L", (sz, sz), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, sz - 1, sz - 1), fill=255)
        fitted.putalpha(mask)
        out.paste(fitted, (0, 0), fitted)
        return out


def get_slide_text_payload(
    report: YearInReviewReport,
    slide_id: str,
    *,
    privacy_mode: bool = False,
) -> dict[str, Any]:
    """
    Build the exact text & label payload for ``slide_id``, applying privacy
    redaction uniformly when ``privacy_mode=True``.
    """
    if slide_id == "cover":
        recap_title = f"Your {report.year_label} Recap" if report.year is not None else "Your All Time Recap"
        return {
            "heading": f"{report.total_items:,} {'moment' if report.total_items == 1 else 'moments'}",
            "subheading": recap_title,
            "year_display": report.year_label if report.year is not None else "ALL",
            "pills": [
                f"{report.photo_count:,} {'Photo' if report.photo_count == 1 else 'Photos'}",
                f"{report.video_count:,} {'Video' if report.video_count == 1 else 'Videos'}",
                f"{report.active_days:,} {'Active Day' if report.active_days == 1 else 'Active Days'}",
                f"{report.countries_count:,} {'Country' if report.countries_count == 1 else 'Countries'}",
            ],
        }
    if slide_id == "core_memories":
        items = []
        for idx, mem in enumerate(report.core_memories, 1):
            items.append(
                {
                    "title": f"Memory #{idx}" if privacy_mode else mem.title,
                    "location": "" if privacy_mode else mem.location_label,
                    "badge_day": mem.badge_day,
                    "badge_month": mem.badge_month,
                    "count": mem.photo_count,
                    "hero_media_id": mem.hero_media_id,
                }
            )
        return {
            "heading": "Core Memories",
            "subheading": f"Standout moments from {report.year_label}",
            "memories": items,
        }
    if slide_id == "favourites":
        fcnt = max(int(report.favourites_count or 0), len(report.favourites_media_ids))
        pct = (fcnt * 100.0 / max(1, report.photo_count)) if report.photo_count > 0 else 0.0
        pct_lbl = f"Top {max(1, int(round(pct)))}% made the cut" if (0.0 < pct < 50.0) else f"{fcnt:,} starred & flagged in {report.year_label}"
        return {
            "heading": "Your Favourites",
            "subheading": pct_lbl,
            "count_pill": f"{fcnt:,} {'favourite' if fcnt == 1 else 'favourites'}",
            "media_ids": list(report.favourites_media_ids[:6]),
        }
    if slide_id == "person_spotlight":
        tp = report.top_people[0] if report.top_people else None
        p_name = "Person 1" if privacy_mode else (tp.name if tp else "")
        p_cnt = tp.photo_count if tp else len(report.top_person_spotlight_ids)
        return {
            "heading": p_name.upper(),
            "count_label": f"{p_cnt:,} {'PHOTO' if p_cnt == 1 else 'PHOTOS'}",
            "kicker": f"#1 IN {report.year_label.upper()}",
            "media_ids": list(report.top_person_spotlight_ids),
        }
    if slide_id == "person_spotlight_2":
        tp2 = report.top_people[1] if len(report.top_people) >= 2 else None
        p_name = "Person 2" if privacy_mode else (tp2.name if tp2 else "")
        p_cnt = tp2.photo_count if tp2 else len(report.second_person_spotlight_ids)
        return {
            "heading": p_name.upper(),
            "count_label": f"{p_cnt:,} {'PHOTO' if p_cnt == 1 else 'PHOTOS'}",
            "kicker": f"#2 IN {report.year_label.upper()}",
            "media_ids": list(report.second_person_spotlight_ids),
        }
    if slide_id == "subject_spotlight":
        ts = report.top_subjects[0] if report.top_subjects else None
        s_name = ts.label if ts else ""
        s_cnt = ts.count if ts else len(report.top_subject_spotlight_ids)
        return {
            "heading": s_name.upper(),
            "count_label": f"{s_cnt:,} {'PHOTO' if s_cnt == 1 else 'PHOTOS'}",
            "kicker": f"MOST CAPTURED IN {report.year_label.upper()}",
            "media_ids": list(report.top_subject_spotlight_ids),
        }
    if slide_id == "selfies":
        s_cnt = report.selfies.count if report.selfies else 0
        s_ids = list(report.selfies.sample_media_ids) if report.selfies else []
        return {
            "heading": f"{s_cnt:,}",
            "subheading": selfies_narrative(report),
            "media_ids": s_ids,
        }
    if slide_id == "top_subjects":
        return {
            "heading": "Favourite Things to Capture",
            "subjects": [
                {
                    "key": sub.subject_key,
                    "label": sub.label,
                    "count": sub.count,
                    "sample_media_id": sub.sample_media_id,
                }
                for sub in report.top_subjects
            ],
        }
    if slide_id == "first_last":
        first_loc = "" if privacy_mode else (report.first_photo.location_label if report.first_photo else "")
        last_loc = "" if privacy_mode else (report.last_photo.location_label if report.last_photo else "")
        return {
            "heading": "First & Latest",
            "first_label": "First Moment",
            "first_date": report.first_photo.date_label if report.first_photo else "",
            "first_loc": first_loc,
            "last_label": "Latest Moment",
            "last_date": report.last_photo.date_label if report.last_photo else "",
            "last_loc": last_loc,
        }
    if slide_id == "rhythm":
        m_names = (
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
        )
        bm = (
            f"{m_names[report.busiest_month[0] - 1]} ({report.busiest_month[1]:,})"
            if report.busiest_month
            else "—"
        )
        r_head, r_sub = rhythm_narrative(report)
        return {
            "heading": r_head,
            "subheading": r_sub,
            "busiest_month": bm,
            "active_days": f"{report.active_days:,} active days",
            "streak": f"{report.longest_streak_days}-day streak",
        }
    if slide_id == "biggest_day":
        bd = report.biggest_day
        loc = "" if privacy_mode else (bd.location_name if bd else "")
        return {
            "heading": "Biggest Day",
            "date": bd.display_date if bd else "",
            "count": f"{bd.count:,} moments" if bd else "0 moments",
            "location": loc,
        }
    if slide_id == "people":
        people_rows = []
        for idx, p in enumerate(report.top_people, 1):
            disp_name = f"Person {idx}" if privacy_mode else p.name
            people_rows.append(
                {
                    "name": disp_name,
                    "count": p.photo_count,
                    "face_id": p.face_id,
                    "sample_media_id": p.sample_media_id,
                }
            )
        pair_text = ""
        if report.top_pair is not None:
            na, nb, cnt = report.top_pair
            if privacy_mode:
                pair_text = f"Most photographed together: 2 people ({cnt:,} photos)"
            else:
                pair_text = f"Most photographed together: {na} & {nb} ({cnt:,} photos)"
        return {
            "heading": f"Your main cast of {report.year_label}",
            "people": people_rows,
            "pair_text": pair_text,
        }
    if slide_id == "places_trips":
        places_rows = []
        for idx, pl in enumerate(report.top_places, 1):
            pname = f"Place #{idx}" if privacy_mode else pl.name
            places_rows.append({"name": pname, "count": pl.photo_count, "sample_id": pl.sample_media_id})
        trips_rows = []
        for idx, tr in enumerate(report.trips, 1):
            t_title = f"Trip #{idx}" if privacy_mode else tr.title
            t_date = f"{tr.photo_count:,} moments" if privacy_mode else f"{tr.date_label} · {tr.photo_count:,} moments"
            trips_rows.append({"title": t_title, "subtitle": t_date, "sample_id": tr.sample_media_id})
        furthest = ""
        if report.furthest_place is not None:
            fn, dk = report.furthest_place
            furthest = f"Furthest trip: {dk:,.0f} km from home" if privacy_mode else f"Furthest: {fn} ({dk:,.0f} km)"
        return {
            "heading": "Places & Trips",
            "summary": f"{report.countries_count} Countries · {report.cities_count} Cities",
            "places": places_rows,
            "trips": trips_rows,
            "furthest": furthest,
        }
    if slide_id == "photo_clock":
        w_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        bw = (
            f"Busiest day: {w_names[report.busiest_weekday[0]]} ({report.busiest_weekday[1]:,})"
            if report.busiest_weekday
            else ""
        )
        pc_head, pc_sub = photo_clock_narrative(report)
        return {
            "heading": pc_head,
            "subheading": pc_sub,
            "busiest_weekday": bw,
        }
    if slide_id == "camera_dna":
        c_head, c_sub = camera_narrative(report)
        return {
            "heading": c_head,
            "subheading": c_sub,
            "cameras": [(c.name, c.count) for c in report.top_cameras],
            "lenses": [(l.name, l.count) for l in report.top_lenses],
            "films": [(f.name, f.count) for f in report.top_film_modes],
        }
    if slide_id == "colour_palette":
        return {
            "heading": "Colour Palette",
            "colours": [(c.name, c.hex_color, c.percentage) for c in report.top_colours],
        }
    if slide_id == "personality":
        return {
            "heading": "Photographer Archetype",
            "title": report.archetype.title,
            "tagline": report.archetype.tagline,
            "callouts": list(report.archetype.callouts),
        }
    if slide_id == "highlights":
        title = f"Best of {report.year_label}" if report.year is not None else "Best Highlights"
        return {"heading": title}

    # summary_card
    top_place = (
        f"{report.countries_count} countries · {report.cities_count} places"
        if privacy_mode
        else (report.top_places[0].name if report.top_places else "Local Library")
    )
    top_person = (
        "Person 1"
        if (privacy_mode and report.top_people)
        else (report.top_people[0].name if report.top_people else "")
    )
    signoff_note, signoff_sig = camera_signoff_note(report, privacy_mode=privacy_mode)
    return {
        "heading": f"{report.year_label} Wrap-Up",
        "archetype": report.archetype.title,
        "top_camera": report.top_cameras[0].name if report.top_cameras else "—",
        "top_place": top_place,
        "top_person": top_person,
        "signoff_note": signoff_note,
        "signoff_sig": signoff_sig,
        "footer": "Essentials Photo Gallery",
    }


def _draw_header(
    draw: ImageDraw.ImageDraw,
    w: int,
    pad: int,
    heading: str,
    subtitle: str,
    palette: dict[str, Any],
    s: float,
) -> int:
    f_sub = _get_font("semibold", int(22 * s))
    f_head = _get_font("bold", int(52 * s))
    y = pad
    draw.text((pad, y), subtitle.upper(), font=f_sub, fill=_hex_rgba(palette["accent"]))
    y += int(34 * s)
    h_text = _truncate_text(draw, heading, f_head, w - pad * 2)
    draw.text((pad, y), h_text, font=f_head, fill=_hex_rgba(palette["ink"]))
    return y + int(76 * s)


def _render_cover(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "cover", privacy_mode=privacy_mode)
    is_vert = h > w * 1.15
    pad = int(58 * s)

    # Oversized translucent year graphic behind fanned photo deck (classic palettes too)
    if not palette.get("multi_mood"):
        yr_txt = str(payload["year_display"])
        f_bg = _get_font("bold", int((360 if is_vert else 420) * s))
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        bbox = od.textbbox((0, 0), yr_txt, font=f_bg)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        od.text(
            ((w - tw) // 2 - bbox[0], int(h * 0.36 - th * 0.5) - bbox[1]),
            yr_txt,
            font=f_bg,
            fill=_hex_rgba(palette["accent"], 30),
        )
        comp = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
        canvas.paste(comp, (0, 0))

    # Top kicker pill
    f_kicker = _get_font("bold", int(21 * s))
    kicker_txt = f"YEAR IN REVIEW · {report.year_label.upper()}"
    kw = int(draw.textlength(kicker_txt, font=f_kicker) + 38 * s)
    kh = int(42 * s)
    kx = (w - kw) // 2
    ky = int(42 * s)
    draw.rounded_rectangle(
        (kx, ky, kx + kw, ky + kh),
        radius=kh // 2,
        fill=_hex_rgba(palette["card"], 235),
        outline=_hex_rgba(palette["border"], 220),
        width=max(1, int(2 * s)),
    )
    draw.text((kx + int(19 * s), ky + int(8 * s)), kicker_txt, font=f_kicker, fill=_hex_rgba(palette["accent"]))

    # Compute explicit non-overlapping bottom-up layout coordinates first
    f_title = _get_font("bold", int((70 if is_vert else 68) * s))
    f_sub = _get_font("semibold", int((30 if is_vert else 28) * s))
    f_pill = _get_font("semibold", int(21 * s))

    pills = payload["pills"]
    p_gap = max(8, int(12 * s))
    pill_ws = [int(draw.textlength(p, font=f_pill) + 32 * s) for p in pills]
    pill_text_h = max(
        (draw.textbbox((0, 0), p, font=f_pill)[3] - draw.textbbox((0, 0), p, font=f_pill)[1] for p in pills),
        default=int(18 * s),
    )
    pill_h = max(int(36 * s), int(pill_text_h + 18 * s))
    total_pw = sum(pill_ws) + p_gap * max(0, len(pills) - 1)
    single_row = total_pw <= w - pad * 2
    pill_row_gap = max(8, int(10 * s))
    pills_block_h = pill_h if single_row else (pill_h * 2 + pill_row_gap)

    title_t = _truncate_text(draw, payload["heading"], f_title, w - pad * 2)
    bbox_t = draw.textbbox((0, 0), title_t, font=f_title)
    title_h = max(1, bbox_t[3] - bbox_t[1])

    sub_t = _truncate_text(draw, payload["subheading"], f_sub, w - pad * 2)
    bbox_s = draw.textbbox((0, 0), sub_t, font=f_sub)
    sub_h = max(1, bbox_s[3] - bbox_s[1])

    bottom_margin = max(20, int(40 * s))
    gap_sub_to_pills = max(16, int(20 * s))
    gap_title_to_sub = max(10, int(14 * s))

    pills_top_y = h - bottom_margin - pills_block_h
    sub_y = pills_top_y - gap_sub_to_pills - sub_h
    title_y = sub_y - gap_title_to_sub - title_h

    # Gather up to 9 cover/highlight/memory/first/last photo IDs for the fanned deck
    deck_ids: list[int] = []
    seen_ids: set[int] = set()
    for mid in report.cover_media_ids:
        if len(deck_ids) >= 9:
            break
        if mid not in seen_ids:
            seen_ids.add(mid)
            deck_ids.append(mid)
    for hp in report.highlights:
        if len(deck_ids) >= 9:
            break
        if hp.media_id not in seen_ids:
            seen_ids.add(hp.media_id)
            deck_ids.append(hp.media_id)
    for cm in report.core_memories:
        if len(deck_ids) >= 9:
            break
        if cm.hero_media_id not in seen_ids:
            seen_ids.add(cm.hero_media_id)
            deck_ids.append(cm.hero_media_id)
    for extra in (report.first_photo, report.last_photo):
        if extra is not None and len(deck_ids) < 9 and extra.media_id not in seen_ids:
            seen_ids.add(extra.media_id)
            deck_ids.append(extra.media_id)
    deck_ids = deck_ids[:9]

    # Position fanned deck cleanly between kicker pill and bottom headline block
    deck_top = ky + kh + max(14, int(22 * s))
    deck_bottom = title_y - max(18, int(26 * s))
    deck_h = max(120, deck_bottom - deck_top)
    cx = w // 2
    cy = deck_top + int(deck_h * 0.48)

    if is_vert:
        base_ch = max(60, min(int(deck_h * 0.56), int(w * 0.44)))
        base_cw = max(48, int(base_ch * 0.80))
        slots = [
            (-0.27, -0.17, -18.0, 0.78),
            (0.28, -0.16, 17.0, 0.78),
            (-0.29, 0.11, -12.0, 0.76),
            (0.28, 0.13, 13.0, 0.76),
            (0.00, -0.21, 3.0, 0.80),
            (-0.18, 0.19, -7.0, 0.82),
            (0.18, 0.19, 8.0, 0.82),
            (-0.08, -0.02, -4.0, 0.90),
            (0.00, 0.00, 2.5, 1.00),
        ]
    else:
        base_ch = max(60, min(int(deck_h * 0.70), int(h * 0.36)))
        base_cw = max(48, int(base_ch * 0.80))
        slots = [
            (-0.34, -0.08, -19.0, 0.78),
            (0.34, -0.07, 18.0, 0.78),
            (-0.26, 0.13, -13.0, 0.80),
            (0.26, 0.13, 13.0, 0.80),
            (-0.16, -0.17, -7.0, 0.82),
            (0.16, -0.16, 7.0, 0.82),
            (-0.10, 0.08, -4.0, 0.88),
            (0.10, 0.08, 4.0, 0.88),
            (0.00, -0.02, -1.5, 1.00),
        ]

    # Render back-to-front so hero card lands prominently in the center
    used_slots = slots[-len(deck_ids) :] if deck_ids else []
    border_col = "#FFFFFF" if palette.get("multi_mood") else str(palette["card"])
    for (mid, (dx_f, dy_f, ang, sc_f)) in zip(reversed(deck_ids), used_slots):
        im = resolver.load_media_image(mid)
        if im is None:
            continue
        tw = max(48, int(base_cw * sc_f))
        th = max(60, int(base_ch * sc_f))
        fitted = fit_cover(im, tw, th, face_boxes=report.face_boxes_by_id.get(int(mid))).convert("RGBA")
        tilted = make_tilted_photo_card(
            fitted,
            ang,
            radius=int(20 * s),
            border_px=max(3, int(6 * s)),
            border_hex=border_col,
            shadow_alpha=92,
        )
        px = int(cx + dx_f * w - tilted.width / 2)
        py = int(cy + dy_f * deck_h - tilted.height / 2)
        py = max(deck_top - 4, min(deck_bottom - tilted.height + 4, py))
        canvas.paste(tilted, (px, py), tilted)

    # Bottom centered punchy headline, subtitle, and stat pills (guaranteed non-overlapping)
    tw_t = draw.textlength(title_t, font=f_title)
    draw.text(((w - tw_t) // 2, title_y - bbox_t[1]), title_t, font=f_title, fill=_hex_rgba(palette["ink"]))

    sw_t = draw.textlength(sub_t, font=f_sub)
    draw.text(((w - sw_t) // 2, sub_y - bbox_s[1]), sub_t, font=f_sub, fill=_hex_rgba(palette["muted"]))

    def _draw_pill_row(row_pills: list[str], row_y: int) -> None:
        r_ws = [int(draw.textlength(p, font=f_pill) + 30 * s) for p in row_pills]
        r_total = sum(r_ws) + p_gap * max(0, len(row_pills) - 1)
        px = (w - r_total) // 2
        for p, pw in zip(row_pills, r_ws):
            draw.rounded_rectangle(
                (px, row_y, px + pw, row_y + pill_h),
                radius=pill_h // 2,
                fill=_hex_rgba(palette["card"], 242),
                outline=_hex_rgba(palette["border"], 220),
                width=max(1, int(2 * s)),
            )
            bb = draw.textbbox((0, 0), p, font=f_pill)
            tx = px + (pw - (bb[2] - bb[0])) // 2 - bb[0]
            ty = row_y + (pill_h - (bb[3] - bb[1])) // 2 - bb[1]
            draw.text((tx, ty), p, font=f_pill, fill=_hex_rgba(palette["ink"]))
            px += pw + p_gap

    if single_row:
        _draw_pill_row(pills, pills_top_y)
    else:
        half = (len(pills) + 1) // 2
        _draw_pill_row(pills[:half], pills_top_y)
        _draw_pill_row(pills[half:], pills_top_y + pill_h + pill_row_gap)


def _render_first_last(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "first_last", privacy_mode=privacy_mode)
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)
    gap = int(32 * s)
    avail_h = h - top_y - pad
    cards_data = [
        (report.first_photo, payload["first_label"], payload["first_date"], payload["first_loc"]),
        (report.last_photo, payload["last_label"], payload["last_date"], payload["last_loc"]),
    ]

    is_vertical = h > w * 1.15
    for idx, (hp, lbl, dstr, lstr) in enumerate(cards_data):
        if is_vertical:
            cw = w - pad * 2
            ch = (avail_h - gap) // 2
            cx, cy = pad, top_y + idx * (ch + gap)
        else:
            cw = (w - pad * 2 - gap) // 2
            ch = avail_h
            cx, cy = pad + idx * (cw + gap), top_y

        draw.rounded_rectangle(
            (cx, cy, cx + cw, cy + ch),
            radius=int(24 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
            width=max(1, int(2 * s)),
        )
        img_pad = int(20 * s)
        footer_h = int(104 * s)
        iw = cw - img_pad * 2
        ih = max(60, ch - img_pad * 2 - footer_h)
        if hp is not None:
            im = resolver.load_media_image(hp.media_id)
            if im is not None:
                c = make_rounded_card(im, iw, ih, radius=int(16 * s), face_boxes=report.face_boxes_by_id.get(int(hp.media_id)))
                canvas.paste(c, (cx + img_pad, cy + img_pad), c)

        ty = cy + img_pad + ih + int(16 * s)
        f_lbl = _get_font("semibold", int(20 * s))
        f_dt = _get_font("bold", int(30 * s))
        f_loc = _get_font("regular", int(22 * s))
        draw.text((cx + img_pad, ty), lbl.upper(), font=f_lbl, fill=_hex_rgba(palette["accent"]))
        draw.text((cx + img_pad, ty + int(28 * s)), _truncate_text(draw, dstr, f_dt, iw), font=f_dt, fill=_hex_rgba(palette["ink"]))
        if lstr:
            draw.text((cx + img_pad, ty + int(66 * s)), _truncate_text(draw, lstr, f_loc, iw), font=f_loc, fill=_hex_rgba(palette["muted"]))


def _render_rhythm(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "rhythm")
    pad = int(60 * s)
    is_vert = h > w * 1.15
    box_w = w - pad * 2

    # Frameless editorial headline + narrative subline floating directly on canvas
    f_kick = _get_font("bold", int(19 * s))
    f_head = _get_font("display", int((48 if is_vert else 46) * s))
    f_sub = _get_font("semibold", int(23 * s))

    cur_y = pad
    k_txt = f"{report.year_label.upper()} · RHYTHM"
    draw.text((pad, cur_y), k_txt, font=f_kick, fill=_hex_rgba(palette["accent"]))
    cur_y += int(30 * s)

    head_lines = wrap_two_lines(draw, payload["heading"], f_head, box_w)
    for line in head_lines[:2]:
        draw.text((pad, cur_y), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        cur_y += int((52 if is_vert else 50) * s)
    draw.text((pad, cur_y + int(4 * s)), _truncate_text(draw, payload["subheading"], f_sub, box_w), font=f_sub, fill=_hex_rgba(palette["muted"]))
    cur_y += int(46 * s)

    # Frameless 12-Month Gradient Bar Chart
    chart_h = int((h - cur_y - pad) * (0.44 if (report.year is not None or report.longest_streak_days >= 3) else 0.90))
    chart_h = max(int(170 * s), chart_h)
    m_labels = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    m_short = ("J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D")
    max_m = max(report.monthly_counts) if any(report.monthly_counts) else 1
    best_m = report.busiest_month[0] - 1 if report.busiest_month else -1
    first_active_m = next((i for i, c in enumerate(report.monthly_counts) if c > 0), -1)

    bar_slot = box_w // 12
    bar_w = max(14, int(bar_slot * 0.68))
    f_mlbl = _get_font("semibold", int((17 if is_vert else 19) * s))
    f_bval = _get_font("display", int((18 if is_vert else 20) * s))
    val_h = int(26 * s)
    base_y = cur_y + chart_h - int(36 * s)
    max_bar_h = max(48, base_y - (cur_y + val_h + int(10 * s)))
    bar_top_col = str(palette.get("bar_top", palette["accent"]))
    bar_bot_col = str(palette.get("bar_bot", palette["accent2"]))

    # Subtle baseline rule
    draw.line((pad, base_y + 2, pad + box_w, base_y + 2), fill=_hex_rgba(palette["border"], 140), width=max(1, int(2 * s)))
    for i, cnt in enumerate(report.monthly_counts):
        bh = int((cnt / float(max_m)) * max_bar_h) if cnt > 0 else max(3, int(5 * s))
        bx_i = pad + i * bar_slot + (bar_slot - bar_w) // 2
        bar_cx = bx_i + bar_w / 2.0
        if cnt > 0:
            if i == best_m:
                draw_vertical_gradient_bar(
                    canvas,
                    (bx_i, base_y - bh, bx_i + bar_w, base_y),
                    str(palette["accent"]),
                    bar_bot_col,
                    int(10 * s),
                )
            else:
                draw_vertical_gradient_bar(
                    canvas,
                    (bx_i, base_y - bh, bx_i + bar_w, base_y),
                    bar_top_col,
                    bar_bot_col,
                    int(10 * s),
                )
        else:
            draw.rounded_rectangle(
                (bx_i, base_y - bh, bx_i + bar_w, base_y),
                radius=max(2, int(3 * s)),
                fill=_hex_rgba(palette["border"], 110),
            )
        # Only label peak month and first active month for clean poster restraint
        if cnt > 0 and (i == best_m or i == first_active_m):
            v_str = f"{cnt:,}"
            vw = draw.textlength(v_str, font=f_bval)
            draw.text(
                (int(round(bar_cx - vw / 2.0)), base_y - bh - val_h - int(4 * s)),
                v_str,
                font=f_bval,
                fill=_hex_rgba(palette["accent"] if i == best_m else palette["ink"]),
            )
        lbl = m_short[i] if is_vert else m_labels[i]
        lw = draw.textlength(lbl, font=f_mlbl)
        draw.text(
            (int(round(bar_cx - lw / 2.0)), base_y + int(10 * s)),
            lbl,
            font=f_mlbl,
            fill=_hex_rgba(palette["ink"] if i == best_m else palette["muted"]),
        )

    cur_y += chart_h + int(28 * s)

    # Compact frameless 52x7 activity heatmap when viewing a single year
    if report.year is not None and (h - cur_y - pad) > int(120 * s):
        hm_colors = palette["heatmap"]
        cell_area_w = box_w
        cell_area_h = max(36, int((h - cur_y - pad) * (0.48 if report.longest_streak_days >= 3 else 0.72)))
        cell = max(4, min(cell_area_w // 53, cell_area_h // 7) - 2)
        step = cell + max(2, int(2 * s))
        ox = pad + (box_w - 53 * step) // 2
        oy = cur_y + int(22 * s)
        f_hm = _get_font("semibold", int(14 * s))
        jan1 = datetime.date(report.year, 1, 1)
        start_offset = jan1.weekday()
        max_day = max(report.daily_counts.values()) if report.daily_counts else 1
        seen_months: set[int] = set()
        short_months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        for d_idx in range(366):
            d = jan1 + datetime.timedelta(days=d_idx)
            if d.year != report.year:
                break
            col = (d_idx + start_offset) // 7
            row = d.weekday()
            if d.month not in seen_months and d.day <= 7 and (not is_vert or d.month % 2 == 1):
                seen_months.add(d.month)
                draw.text((ox + col * step, cur_y), short_months[d.month - 1], font=f_hm, fill=_hex_rgba(palette["muted"]))
            cnt = report.daily_counts.get(d.isoformat(), 0)
            if cnt <= 0:
                lvl = 0
            else:
                ratio = cnt / float(max(1, max_day))
                lvl = 1 if ratio < 0.25 else (2 if ratio < 0.5 else (3 if ratio < 0.8 else 4))
            draw.rounded_rectangle(
                (ox + col * step, oy + row * step, ox + col * step + cell, oy + row * step + cell),
                radius=max(2, cell // 4),
                fill=_hex_rgba(hm_colors[lvl]),
            )
        cur_y = oy + 7 * step + int(28 * s)

    # Tactile streak dot chain when longest streak >= 3 days
    if report.longest_streak_days >= 3 and cur_y + int(68 * s) <= h - pad + int(10 * s):
        f_sk = _get_font("display", int(30 * s))
        s_txt = f"{report.longest_streak_days} days in a row"
        sw_t = draw.textlength(s_txt, font=f_sk)
        draw.text((pad + (box_w - sw_t) // 2, cur_y), s_txt, font=f_sk, fill=_hex_rgba(palette["accent"]))
        draw_streak_dots(
            canvas,
            pad,
            cur_y + int(42 * s),
            box_w,
            report.longest_streak_days,
            str(palette["accent"]),
            str(palette["muted"]),
            s,
        )


def _render_biggest_day(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "biggest_day", privacy_mode=privacy_mode)
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    f_date = _get_font("bold", int(42 * s))
    f_meta = _get_font("semibold", int(26 * s))
    meta_str = f"{payload['count']}" + (f" · {payload['location']}" if payload["location"] else "")
    draw.text((pad, top_y), payload["date"], font=f_date, fill=_hex_rgba(palette["ink"]))
    draw.text((pad, top_y + int(52 * s)), _truncate_text(draw, meta_str, f_meta, w - pad * 2), font=f_meta, fill=_hex_rgba(palette["accent"]))

    grid_y = top_y + int(106 * s)
    avail_h = h - grid_y - pad
    avail_w = w - pad * 2
    samples = report.biggest_day.sample_media_ids if report.biggest_day else []
    n = max(1, min(4, len(samples)))
    cols = 2 if n > 1 else 1
    rows = 2 if n > 2 else 1
    gap = int(20 * s)
    cw = (avail_w - gap * (cols - 1)) // cols
    ch = (avail_h - gap * (rows - 1)) // rows
    for idx, mid in enumerate(samples[:4]):
        r_i, c_i = divmod(idx, cols)
        cx = pad + c_i * (cw + gap)
        cy = grid_y + r_i * (ch + gap)
        im = resolver.load_media_image(mid)
        if im is not None:
            card = make_rounded_card(im, cw, ch, radius=int(20 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
            _paste_card_with_shadow(canvas, card, cx, cy, radius=int(20 * s))


def _render_core_memories(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "core_memories", privacy_mode=privacy_mode)
    memories = payload["memories"]
    if not memories:
        return
    is_vert = h > w * 1.15
    pad = int((56 if is_vert else 60) * s)

    # Frameless poster style: 1 full-scale hero on 4:5 & 9:16, up to 3 side-by-side on 16:9
    shown = memories[: (1 if is_vert else 3)]
    n = len(shown)

    f_kick = _get_font("bold", int(20 * s))
    f_title = _get_font("display", int((44 if is_vert else 30) * s))
    f_loc = _get_font("semibold", int(19 * s))
    f_day = _get_font("display", int((34 if is_vert else 28) * s))
    f_mon = _get_font("bold", int((16 if is_vert else 14) * s))

    if is_vert:
        # Airy centered hero photo directly on gradient backdrop + 4-lobe clover badge
        k_txt = f"CORE MEMORIES · {report.year_label.upper()}"
        kw = draw.textlength(k_txt, font=f_kick)
        draw.text(((w - kw) // 2, int(pad * 0.9)), k_txt, font=f_kick, fill=_hex_rgba(palette["accent"]))

        mem = shown[0]
        pw = int(w * 0.84)
        px = (w - pw) // 2
        badge_overhang = int(42 * s)
        title_block_h = int(126 * s)
        top_zone = int(pad * 0.9 + 40 * s + badge_overhang)
        ph = max(200, min(int(pw * 1.16), h - top_zone - title_block_h - pad))
        py = top_zone + max(0, (h - top_zone - title_block_h - pad - ph) // 2)

        mid = mem["hero_media_id"]
        im = resolver.load_media_image(mid)
        if im is not None:
            card = make_rounded_card(
                im,
                pw,
                ph,
                radius=int(28 * s),
                face_boxes=report.face_boxes_by_id.get(int(mid)),
            )
            _paste_card_with_shadow(canvas, card, px, py, radius=int(28 * s))

        # Optional subtle location pill inside bottom-left of photo
        loc_txt = mem["location"]
        if loc_txt:
            loc_t = _truncate_text(draw, loc_txt, f_loc, pw - int(56 * s))
            lp_w = int(draw.textlength(loc_t, font=f_loc) + 30 * s)
            lp_h = int(36 * s)
            lp_x = px + int(18 * s)
            lp_y = py + ph - lp_h - int(18 * s)
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            pd = ImageDraw.Draw(ov)
            pd.rounded_rectangle((lp_x, lp_y, lp_x + lp_w, lp_y + lp_h), radius=lp_h // 2, fill=(14, 18, 28, 170))
            pd.text((lp_x + int(15 * s), lp_y + int(7 * s)), loc_t, font=f_loc, fill=(255, 255, 255, 255))
            canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB"), (0, 0))

        # Playful pure-white 4-lobe clover badge straddling top edge
        badge_ink = "#181A20" if palette.get("multi_mood") == "nocturne" else str(palette["ink"])
        draw_clover_date_badge(
            canvas,
            w // 2,
            py + int(8 * s),
            str(mem["badge_day"]),
            str(mem["badge_month"]),
            s * 1.15,
            badge_ink,
            f_day,
            f_mon,
        )

        # Bold centered display title floating directly on gradient below photo
        lines = wrap_two_lines(draw, mem["title"], f_title, int(w * 0.88))
        ty = py + ph + int(34 * s)
        for li, line in enumerate(lines[:2]):
            lw = draw.textlength(line, font=f_title)
            draw.text(((w - lw) // 2, ty + li * int(50 * s)), line, font=f_title, fill=_hex_rgba(palette["ink"]))
        return

    # Widescreen: up to 3 frameless rounded hero photos with clover badges directly on gradient
    top_y = _draw_header(draw, w, pad, payload["heading"], payload["subheading"], palette, s)
    gap = int(32 * s)
    badge_overhang = int(36 * s)
    footer_h = int(96 * s)
    avail_w = w - pad * 2
    cw = (avail_w - gap * (n - 1)) // n
    ph = max(140, h - top_y - badge_overhang - footer_h - pad)
    py = top_y + badge_overhang
    badge_ink = "#181A20" if palette.get("multi_mood") == "nocturne" else str(palette["ink"])

    for idx, mem in enumerate(shown):
        cx = pad + idx * (cw + gap)
        mid = mem["hero_media_id"]
        im = resolver.load_media_image(mid)
        if im is not None:
            card = make_rounded_card(
                im,
                cw,
                ph,
                radius=int(24 * s),
                face_boxes=report.face_boxes_by_id.get(int(mid)),
            )
            _paste_card_with_shadow(canvas, card, cx, py, radius=int(24 * s))

        loc_txt = mem["location"]
        if loc_txt and ph >= int(120 * s):
            loc_t = _truncate_text(draw, loc_txt, f_loc, cw - int(48 * s))
            lp_w = int(draw.textlength(loc_t, font=f_loc) + 28 * s)
            lp_h = int(34 * s)
            lp_x = cx + int(14 * s)
            lp_y = py + ph - lp_h - int(14 * s)
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            pd = ImageDraw.Draw(ov)
            pd.rounded_rectangle((lp_x, lp_y, lp_x + lp_w, lp_y + lp_h), radius=lp_h // 2, fill=(14, 18, 28, 170))
            pd.text((lp_x + int(14 * s), lp_y + int(6 * s)), loc_t, font=f_loc, fill=(255, 255, 255, 255))
            canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB"), (0, 0))

        draw_clover_date_badge(
            canvas,
            cx + cw // 2,
            py + int(6 * s),
            str(mem["badge_day"]),
            str(mem["badge_month"]),
            s,
            badge_ink,
            f_day,
            f_mon,
        )

        lines = wrap_two_lines(draw, mem["title"], f_title, cw - int(12 * s))
        ty = py + ph + int(22 * s)
        for li, line in enumerate(lines[:2]):
            lw = draw.textlength(line, font=f_title)
            draw.text((cx + (cw - lw) // 2, ty + li * int(36 * s)), line, font=f_title, fill=_hex_rgba(palette["ink"]))


def _render_people(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "people", privacy_mode=privacy_mode)
    people = payload["people"][:3]
    if not people:
        return

    is_vert = h > w * 1.15
    pad = int(48 * s)

    # Centered heavy display headline (Google Photos poster style)
    f_head = _get_font("display", int((54 if is_vert else 52) * s))
    head_lines = wrap_two_lines(draw, payload["heading"], f_head, w - pad * 2)
    hy = int((64 if is_vert else 40) * s)
    for line in head_lines[:2]:
        lw = draw.textlength(line, font=f_head)
        draw.text(((w - lw) // 2, hy), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        hy += int((56 if is_vert else 54) * s)

    # Flush edge-to-edge zero-gap podium columns bleeding all the way to the bottom edge
    if len(people) == 3:
        ordered = [(3, people[2], 0.42), (2, people[1], 0.56), (1, people[0], 0.72)]
    elif len(people) == 2:
        ordered = [(2, people[1], 0.50), (1, people[0], 0.72)]
    else:
        ordered = [(1, people[0], 0.68)]

    mm = palette.get("multi_mood")
    if mm == "nocturne":
        podium_cols = tuple(palette.get("podium_colors", ("#8FF0A8", "#FFD36B", "#FF9AD5")))
    elif mm:
        podium_cols = tuple(palette.get("podium_colors", ("#A7F3C0", "#FFF59D", "#FFB5D0")))
    else:
        podium_cols = (str(palette["accent"]), str(palette["accent2"]), str(palette["card_alt"]))

    rank_labels = {1: "1ST", 2: "2ND", 3: "3RD"}
    n_cols = len(ordered)
    col_w = w // n_cols
    floor_y = h
    top_limit = hy + int(22 * s)
    avail_h = max(int(260 * s), floor_y - top_limit)

    f_rank = _get_font("display", int(24 * s))
    f_name = _get_font("bold", int((26 if is_vert else 30) * s))
    f_cnt_big = _get_font("display", int((104 if is_vert else 88) * s))
    f_cnt_lbl = _get_font("bold", int((24 if is_vert else 22) * s))

    for col_idx, (rank_num, p, bar_frac) in enumerate(ordered):
        cx = col_idx * col_w
        cur_cw = (w - cx) if col_idx == n_cols - 1 else col_w
        bar_h = int(avail_h * bar_frac)
        bar_y = floor_y - bar_h
        bar_hex = podium_cols[(rank_num - 1) % len(podium_cols)]
        ink_main, ink_muted = contrast_ink_for_hex(bar_hex)

        # Solid edge-to-edge podium bar flush to bottom
        draw.rectangle((cx, bar_y, cx + cur_cw, floor_y), fill=_hex_rgba(bar_hex, 255))

        # Borderless full-bleed square portrait sitting FLUSH on top of the bar
        port_w = cur_cw
        port_h = min(int(cur_cw * (1.02 if is_vert else 0.72)), max(64, bar_y - top_limit - int(44 * s)))
        port_y = bar_y - port_h

        sample_mid = p.get("sample_media_id")
        port_img = resolver.load_media_image(sample_mid) if (not privacy_mode and sample_mid) else None
        if port_img is not None:
            tile = fit_cover(
                port_img,
                port_w,
                port_h,
                face_boxes=report.face_boxes_by_id.get(int(sample_mid)),
            )
            canvas.paste(tile, (cx, port_y))
        else:
            av_sz = max(48, min(port_w, port_h) - int(24 * s))
            av = resolver.load_face_avatar(
                p["face_id"], p["name"], av_sz, palette, privacy_mode=privacy_mode
            )
            canvas.paste(av, (cx + (cur_cw - av_sz) // 2, port_y + (port_h - av_sz) // 2), av)

        # Bold rank label floating cleanly above portrait
        r_txt = rank_labels.get(rank_num, f"#{rank_num}")
        rw = draw.textlength(r_txt, font=f_rank)
        draw.text((cx + (cur_cw - rw) // 2, max(top_limit - int(6 * s), port_y - int(36 * s))), r_txt, font=f_rank, fill=_hex_rgba(palette["ink"]))

        # Horizontal bold name at the top of the bar (wrapped up to 2 lines)
        n_lines = wrap_two_lines(draw, str(p["name"]), f_name, cur_cw - int(24 * s))
        ny = bar_y + int(18 * s)
        for line in n_lines[:2]:
            lw = draw.textlength(line, font=f_name)
            draw.text((cx + (cur_cw - lw) // 2, ny), line, font=f_name, fill=ink_main[:3])
            ny += int(30 * s)

        # Giant 90-deg rotated count in lower bar on 4:5 / 9:16; bold horizontal on 16:9
        num_str = f"{p['count']:,}"
        unit_str = "photo" if p["count"] == 1 else "photos"
        pair_reserve = int(76 * s) if payload["pair_text"] else int(24 * s)
        unit_bb = draw.textbbox((0, 0), unit_str, font=f_cnt_lbl)
        unit_h = unit_bb[3] - unit_bb[1]
        unit_w = draw.textlength(unit_str, font=f_cnt_lbl)
        unit_y = floor_y - pair_reserve - unit_h

        if is_vert:
            num_rect = (cx + int(10 * s), ny + int(12 * s), cx + cur_cw - int(10 * s), unit_y - int(12 * s))
            paste_vertical_text(canvas, num_str, f_cnt_big, ink_main, num_rect)
        else:
            nw = draw.textlength(num_str, font=f_cnt_big)
            num_bb = draw.textbbox((0, 0), num_str, font=f_cnt_big)
            num_h = num_bb[3] - num_bb[1]
            mid_y = ny + max(int(12 * s), ((unit_y - int(10 * s) - ny) - num_h) // 2)
            draw.text((cx + (cur_cw - nw) // 2, mid_y - num_bb[1]), num_str, font=f_cnt_big, fill=ink_main[:3])

        draw.text((cx + (cur_cw - unit_w) // 2, unit_y - unit_bb[1]), unit_str, font=f_cnt_lbl, fill=ink_muted[:3])

    # Optional compact floating pair pill near bottom center
    if payload["pair_text"]:
        f_pair = _get_font("semibold", int(19 * s))
        pt = _truncate_text(draw, payload["pair_text"], f_pair, w - int(80 * s))
        pw = min(w - int(40 * s), int(draw.textlength(pt, font=f_pair) + 38 * s))
        ph = int(40 * s)
        px = (w - pw) // 2
        py = h - ph - int(18 * s)
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rounded_rectangle((px, py, px + pw, py + ph), radius=ph // 2, fill=(255, 255, 255, 232))
        bb_p = od.textbbox((0, 0), pt, font=f_pair)
        od.text((px + (pw - (bb_p[2] - bb_p[0])) // 2 - bb_p[0], py + (ph - (bb_p[3] - bb_p[1])) // 2 - bb_p[1]), pt, font=f_pair, fill=(18, 22, 32, 255))
        canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB"), (0, 0))


def _masonry_rects(n_photos: int, w: int, h: int, gap: int = 2) -> list[tuple[int, int, int, int]]:
    """Return balanced zero-hole full-bleed masonry tile rects for 4, 5, or 6 photos."""
    is_vert = h > w * 1.15
    if is_vert:
        r1_h = int(h * 0.42)
        r2_h = int(h * 0.30)
        r3_h = h - r1_h - r2_h - gap * 2
        if n_photos >= 6:
            hw2 = (w - gap) // 2
            hw3 = (w - gap * 2) // 3
            return [
                (0, 0, w, r1_h),
                (0, r1_h + gap, hw2, r2_h),
                (hw2 + gap, r1_h + gap, w - hw2 - gap, r2_h),
                (0, r1_h + r2_h + gap * 2, hw3, r3_h),
                (hw3 + gap, r1_h + r2_h + gap * 2, hw3, r3_h),
                (hw3 * 2 + gap * 2, r1_h + r2_h + gap * 2, w - hw3 * 2 - gap * 2, r3_h),
            ]
        if n_photos == 5:
            hw2 = (w - gap) // 2
            return [
                (0, 0, w, r1_h),
                (0, r1_h + gap, hw2, r2_h),
                (hw2 + gap, r1_h + gap, w - hw2 - gap, r2_h),
                (0, r1_h + r2_h + gap * 2, hw2, r3_h),
                (hw2 + gap, r1_h + r2_h + gap * 2, w - hw2 - gap, r3_h),
            ]
        hw2 = (w - gap) // 2
        hh2 = (h - gap) // 2
        return [
            (0, 0, hw2, hh2),
            (hw2 + gap, 0, w - hw2 - gap, hh2),
            (0, hh2 + gap, hw2, h - hh2 - gap),
            (hw2 + gap, hh2 + gap, w - hw2 - gap, h - hh2 - gap),
        ]

    left_w = int(w * 0.42)
    right_w = w - left_w - gap
    rh = (h - gap) // 2
    if n_photos >= 6:
        rw2 = (right_w - gap) // 2
        rw3 = (right_w - gap * 2) // 3
        return [
            (0, 0, left_w, h),
            (left_w + gap, 0, rw2, rh),
            (left_w + gap + rw2 + gap, 0, right_w - rw2 - gap, rh),
            (left_w + gap, rh + gap, rw3, h - rh - gap),
            (left_w + gap + rw3 + gap, rh + gap, rw3, h - rh - gap),
            (left_w + gap + rw3 * 2 + gap * 2, rh + gap, right_w - rw3 * 2 - gap * 2, h - rh - gap),
        ]
    if n_photos == 5:
        rw2 = (right_w - gap) // 2
        return [
            (0, 0, left_w, h),
            (left_w + gap, 0, rw2, rh),
            (left_w + gap + rw2 + gap, 0, right_w - rw2 - gap, rh),
            (left_w + gap, rh + gap, rw2, h - rh - gap),
            (left_w + gap + rw2 + gap, rh + gap, right_w - rw2 - gap, h - rh - gap),
        ]
    rw2 = (right_w - gap) // 2
    return [
        (0, 0, left_w, h),
        (left_w + gap, 0, right_w, rh),
        (left_w + gap, rh + gap, rw2, h - rh - gap),
        (left_w + gap + rw2 + gap, rh + gap, right_w - rw2 - gap, h - rh - gap),
    ]


def _render_spotlight_collage(
    canvas: Image.Image,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    payload: dict[str, Any],
) -> None:
    mids = payload["media_ids"][:6]
    if not mids:
        return
    is_vert = h > w * 1.15
    rects = _masonry_rects(len(mids), w, h, gap=2)
    for mid, (rx, ry, rw, rh) in zip(mids, rects):
        im = resolver.load_media_image(mid)
        if im is not None and rw > 0 and rh > 0:
            tile = fit_cover(im, rw, rh, face_boxes=report.face_boxes_by_id.get(int(mid)))
            canvas.paste(tile, (rx, ry))

    d2 = ImageDraw.Draw(canvas)
    f_big = _get_font("display", int((124 if is_vert else 138) * s))
    f_cnt = _get_font("display", int((66 if is_vert else 68) * s))
    accent_rgba = _hex_rgba(palette["accent"] if palette.get("multi_mood") else "#86EFAC", 255)

    name_txt = _truncate_text(d2, payload["heading"], f_big, w - int(36 * s))
    nw = d2.textlength(name_txt, font=f_big)
    name_y = int(h * (0.48 if is_vert else 0.44))
    draw_text_with_shadow(canvas, ((w - nw) // 2, name_y), name_txt, f_big, accent_rgba, shadow_alpha=155, blur_radius=10, offset=(0, 4))

    c_txt = payload["count_label"]
    cw_t = d2.textlength(c_txt, font=f_cnt)
    cnt_y = h - int((112 if is_vert else 104) * s)
    draw_text_with_shadow(canvas, ((w - cw_t) // 2, cnt_y), c_txt, f_cnt, accent_rgba, shadow_alpha=165, blur_radius=10, offset=(0, 4))


def _render_person_spotlight(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
    slide_id: str = "person_spotlight",
) -> None:
    payload = get_slide_text_payload(report, slide_id, privacy_mode=privacy_mode)
    _render_spotlight_collage(canvas, report, resolver, palette, w, h, s, payload)


def _render_favourites(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "favourites")
    mids = payload["media_ids"][:6]
    if not mids:
        return
    pad = int(58 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], payload["subheading"], palette, s)

    avail_w = w - pad * 2
    avail_h = max(140, h - top_y - pad)
    gap = int(18 * s)
    n = len(mids)
    is_vert = h > w * 1.15
    if n >= 6:
        cols, rows = (2, 3) if is_vert else (3, 2)
    elif n >= 4:
        cols, rows = 2, 2
    else:
        cols, rows = (1, n) if is_vert else (n, 1)

    cw = (avail_w - gap * (cols - 1)) // max(1, cols)
    ch = (avail_h - gap * (rows - 1)) // max(1, rows)
    shown = mids[: cols * rows]
    for idx, mid in enumerate(shown):
        r_i, c_i = divmod(idx, cols)
        cx = pad + c_i * (cw + gap)
        cy = top_y + r_i * (ch + gap)
        im = resolver.load_media_image(mid)
        if im is not None:
            card = make_rounded_card(
                im,
                cw,
                ch,
                radius=int(20 * s),
                face_boxes=report.face_boxes_by_id.get(int(mid)),
            )
            _paste_card_with_shadow(canvas, card, cx, cy, radius=int(20 * s))


def _render_selfies(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "selfies")
    mids = payload["media_ids"][:6]
    if not mids:
        return

    is_vert = h > w * 1.15
    cols, rows = (2, 3) if is_vert else (3, 2)
    # Single cohesive pastel gutter (Google Photos style) across the -6 deg tilted collage
    gutter_hex = str(palette.get("gutter_color", "#FBCFE8" if palette.get("multi_mood") else palette["card"]))
    pad_over = int(max(w, h) * 0.16)
    ow, oh = w + pad_over * 2, h + pad_over * 2
    grid = Image.new("RGB", (ow, oh), _hex_rgba(gutter_hex)[:3])

    gap = max(10, int(16 * s))
    cell_w = (ow - gap * (cols + 1)) // cols
    cell_h = (oh - gap * (rows + 1)) // rows

    for slot in range(cols * rows):
        mid = mids[slot % len(mids)]
        r_i, c_i = divmod(slot, cols)
        x0 = gap + c_i * (cell_w + gap)
        y0 = gap + r_i * (cell_h + gap)
        im = resolver.load_media_image(mid)
        if im is not None:
            tile = make_rounded_card(
                im,
                cell_w,
                cell_h,
                radius=int(18 * s),
                face_boxes=report.face_boxes_by_id.get(int(mid)),
            )
            grid.paste(tile, (x0, y0), tile)

    rot = grid.rotate(-6.0, resample=Image.Resampling.BICUBIC)
    left = (rot.width - w) // 2
    top = (rot.height - h) // 2
    canvas.paste(rot.crop((left, top, left + w, top + h)), (0, 0))

    # Very light bottom fade so faces stay bright + chunky shadowed pure-white display type
    paste_bottom_scrim(canvas, top_ratio=0.64, max_alpha=85)
    d2 = ImageDraw.Draw(canvas)
    f_num = _get_font("display", int((172 if is_vert else 156) * s))
    f_sub = _get_font("display", int((48 if is_vert else 46) * s))

    num_txt = payload["heading"]
    sub_txt = _truncate_text(d2, payload["subheading"], f_sub, w - int(80 * s))
    nw = d2.textlength(num_txt, font=f_num)
    sw_t = d2.textlength(sub_txt, font=f_sub)
    num_y = h - int((278 if is_vert else 258) * s)
    draw_text_with_shadow(canvas, ((w - nw) // 2, num_y), num_txt, f_num, (255, 255, 255, 255), shadow_alpha=145, blur_radius=12, offset=(0, 5))
    draw_text_with_shadow(canvas, ((w - sw_t) // 2, num_y + int((164 if is_vert else 152) * s)), sub_txt, f_sub, (255, 255, 255, 255), shadow_alpha=155, blur_radius=10, offset=(0, 4))


def _render_top_subjects(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "top_subjects")
    subjects = payload["subjects"][:4]
    if not subjects:
        return
    pad = int(60 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    avail_w = w - pad * 2
    avail_h = h - top_y - pad
    gap = int(20 * s)
    n = len(subjects)
    is_vert = h > w * 1.15

    if n == 1:
        cols, rows = 1, 1
    elif n == 2:
        cols, rows = (1, 2) if is_vert else (2, 1)
    elif n == 3:
        cols, rows = (1, 3) if is_vert else (3, 1)
    else:
        cols, rows = 2, 2

    cw = (avail_w - gap * (cols - 1)) // cols
    ch = (avail_h - gap * (rows - 1)) // rows
    f_pill = _get_font("bold", int(23 * s))

    for idx, sub in enumerate(subjects):
        r_i, c_i = divmod(idx, cols)
        cx = pad + c_i * (cw + gap)
        cy = top_y + r_i * (ch + gap)
        mid = sub["sample_media_id"]
        im = resolver.load_media_image(mid)
        if im is not None:
            card = make_rounded_card(
                im,
                cw,
                ch,
                radius=int(24 * s),
                face_boxes=report.face_boxes_by_id.get(int(mid)) if mid else None,
            )
            _paste_card_with_shadow(canvas, card, cx, cy, radius=int(24 * s))
        else:
            draw.rounded_rectangle(
                (cx, cy, cx + cw, cy + ch),
                radius=int(24 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
            )

        lbl = _truncate_text(draw, f"{sub['label']} · {sub['count']:,}", f_pill, cw - int(56 * s))
        pw = int(draw.textlength(lbl, font=f_pill) + 34 * s)
        ph = int(46 * s)
        px = cx + int(18 * s)
        py = cy + ch - ph - int(18 * s)
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rounded_rectangle((px, py, px + pw, py + ph), radius=ph // 2, fill=(255, 255, 255, 240))
        od.text((px + int(17 * s), py + int(10 * s)), lbl, font=f_pill, fill=(18, 22, 32, 255))
        comp = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
        canvas.paste(comp, (0, 0))


def _render_places_trips(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "places_trips", privacy_mode=privacy_mode)
    pad = int(60 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], payload["summary"], palette, s)
    f_sec = _get_font("bold", int(24 * s))
    f_row = _get_font("semibold", int(23 * s))
    f_trip_title = _get_font("bold", int(30 * s))
    f_trip_sub = _get_font("semibold", int(19 * s))

    is_vert = h > w * 1.15
    gap_col = int(32 * s)
    has_furthest = bool(payload["furthest"])
    foot_h = int(64 * s) if has_furthest else 0
    avail_w = w - pad * 2
    avail_h = max(160, h - top_y - pad - foot_h)

    places_list = payload["places"][:5]
    trips_list = payload["trips"][:4]
    has_places = bool(places_list)
    has_trips = bool(trips_list)

    if is_vert:
        places_w = avail_w
        trips_w = avail_w
    elif has_places and has_trips:
        places_w = int((avail_w - gap_col) * 0.41)
        trips_w = (avail_w - gap_col) - places_w
    else:
        places_w = avail_w
        trips_w = avail_w

    py = top_y
    if has_places:
        draw.text((pad, top_y), "TOP PLACES", font=f_sec, fill=_hex_rgba(palette["accent"]))
        p_frac = 0.36 if (is_vert and has_trips) else 1.0
        p_area_h = max(int(100 * s), int(avail_h * p_frac) - int(40 * s))
        p_cap = int(112 * s) if is_vert else int(110 * s)
        p_step = max(int(52 * s), min(p_cap, p_area_h // max(1, len(places_list))))
        p_card_h = max(int(44 * s), p_step - int(10 * s))
        py = top_y + int(38 * s)
        for p_idx, pl in enumerate(places_list):
            draw.rounded_rectangle(
                (pad, py, pad + places_w, py + p_card_h),
                radius=int(14 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
                width=max(1, int(1.5 * s)),
            )
            thumb_off = 0
            sample_pid = report.top_places[p_idx].sample_media_id if p_idx < len(report.top_places) else None
            if sample_pid and p_card_h >= int(48 * s):
                pth = max(32, min(int(48 * s), p_card_h - int(12 * s)))
                ptw = max(42, int(round(pth * 1.33)))
                pim = resolver.load_media_image(sample_pid)
                if pim is not None:
                    pc = make_rounded_card(
                        pim,
                        ptw,
                        pth,
                        radius=int(9 * s),
                        face_boxes=report.face_boxes_by_id.get(int(sample_pid)),
                    )
                    canvas.paste(pc, (pad + int(10 * s), py + (p_card_h - pth) // 2), pc)
                    thumb_off = ptw + int(14 * s)
            cnt_s = f"{pl['count']:,}"
            cw_txt = draw.textlength(cnt_s, font=f_row)
            name_max = max(60, places_w - thumb_off - int(cw_txt) - int(48 * s))
            bb_r = draw.textbbox((0, 0), pl["name"], font=f_row)
            ty_off = (p_card_h - (bb_r[3] - bb_r[1])) // 2 - bb_r[1]
            draw.text(
                (pad + int(16 * s) + thumb_off, py + ty_off),
                _truncate_text(draw, pl["name"], f_row, name_max),
                font=f_row,
                fill=_hex_rgba(palette["ink"]),
            )
            draw.text(
                (pad + places_w - int(16 * s) - cw_txt, py + ty_off),
                cnt_s,
                font=f_row,
                fill=_hex_rgba(palette["muted"]),
            )
            py += p_step

    # Photo-first Notable Trips hero cards
    tx = pad if is_vert else (pad + places_w + gap_col if has_places else pad)
    ty = (py + int(16 * s) if has_places else top_y) if is_vert else top_y
    if has_trips:
        draw.text((tx, ty), "NOTABLE TRIPS", font=f_sec, fill=_hex_rgba(palette["accent2"]))
        ty += int(38 * s)
        t_area_h = max(int(140 * s), (top_y + avail_h) - ty)
        t_gap = int(16 * s)
        n_t = len(trips_list)
        if n_t == 1:
            t_rects = [(tx, ty, trips_w, t_area_h)]
        elif n_t == 2:
            rh = max(60, (t_area_h - t_gap) // 2)
            t_rects = [(tx, ty, trips_w, rh), (tx, ty + rh + t_gap, trips_w, t_area_h - rh - t_gap)]
        elif n_t == 3:
            rh_top = max(60, int((t_area_h - t_gap) * 0.48))
            rh_bot = max(60, t_area_h - rh_top - t_gap)
            cw2 = max(60, (trips_w - t_gap) // 2)
            t_rects = [
                (tx, ty, trips_w, rh_top),
                (tx, ty + rh_top + t_gap, cw2, rh_bot),
                (tx + cw2 + t_gap, ty + rh_top + t_gap, trips_w - cw2 - t_gap, rh_bot),
            ]
        else:
            cw2 = max(60, (trips_w - t_gap) // 2)
            rh2 = max(60, (t_area_h - t_gap) // 2)
            t_rects = [
                (tx, ty, cw2, rh2),
                (tx + cw2 + t_gap, ty, trips_w - cw2 - t_gap, rh2),
                (tx, ty + rh2 + t_gap, cw2, t_area_h - rh2 - t_gap),
                (tx + cw2 + t_gap, ty + rh2 + t_gap, trips_w - cw2 - t_gap, t_area_h - rh2 - t_gap),
            ]

        for tr, (rx, ry, rw, rh) in zip(trips_list, t_rects):
            r_card = int(20 * s)
            im = resolver.load_media_image(tr["sample_id"])
            if im is not None:
                fitted = fit_cover(
                    im,
                    rw,
                    rh,
                    face_boxes=report.face_boxes_by_id.get(int(tr["sample_id"])) if tr["sample_id"] else None,
                )
                card_rgba = make_rounded_card_with_scrim(
                    fitted, r_card, scrim_top_ratio=0.38, max_alpha=220
                )
                _paste_card_with_shadow(canvas, card_rgba, rx, ry, radius=r_card)
            else:
                draw.rounded_rectangle(
                    (rx, ry, rx + rw, ry + rh),
                    radius=r_card,
                    fill=_hex_rgba(palette["accent2"]),
                )

            in_p = max(12, int(20 * s))
            sub_t = _truncate_text(draw, tr["subtitle"], f_trip_sub, max(40, rw - in_p * 2 - int(22 * s)))
            pill_h = max(24, int(32 * s))
            pill_w = min(max(40, rw - in_p * 2), int(draw.textlength(sub_t, font=f_trip_sub) + 22 * s))
            pill_y = ry + rh - in_p - pill_h
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            od.rounded_rectangle(
                (rx + in_p, pill_y, rx + in_p + pill_w, pill_y + pill_h),
                radius=pill_h // 2,
                fill=(255, 255, 255, 42),
                outline=(255, 255, 255, 110),
                width=1,
            )
            bb_sub = od.textbbox((0, 0), sub_t, font=f_trip_sub)
            od.text(
                (rx + in_p + int(11 * s), pill_y + (pill_h - (bb_sub[3] - bb_sub[1])) // 2 - bb_sub[1]),
                sub_t,
                font=f_trip_sub,
                fill=(255, 255, 255, 245),
            )
            comp = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
            canvas.paste(comp, (0, 0))

            t_fnt = f_trip_title if rw >= int(260 * s) else _get_font("bold", int(24 * s))
            t_txt = _truncate_text(draw, tr["title"], t_fnt, max(40, rw - in_p * 2))
            bb_t = draw.textbbox((0, 0), t_txt, font=t_fnt)
            title_y = pill_y - int(8 * s) - (bb_t[3] - bb_t[1])
            draw.text(
                (rx + in_p, title_y - bb_t[1]),
                t_txt,
                font=t_fnt,
                fill=(255, 255, 255, 255),
            )

    if has_furthest:
        pill_h = int(48 * s)
        fy = h - pad - pill_h
        f_txt = _truncate_text(draw, payload["furthest"], f_row, avail_w - int(68 * s))
        pw = min(avail_w, int(draw.textlength(f_txt, font=f_row) + 64 * s))
        draw.rounded_rectangle(
            (pad, fy, pad + pw, fy + pill_h),
            radius=pill_h // 2,
            fill=_hex_rgba(palette["card"], 242),
            outline=_hex_rgba(palette["border"], 230),
            width=max(1, int(2 * s)),
        )
        dot_r = max(5, int(7 * s))
        dcx = pad + int(22 * s)
        dcy = fy + pill_h // 2
        draw.ellipse((dcx - dot_r, dcy - dot_r, dcx + dot_r, dcy + dot_r), fill=_hex_rgba(palette["accent2"]))
        bb_f = draw.textbbox((0, 0), f_txt, font=f_row)
        draw.text(
            (dcx + dot_r + int(12 * s), fy + (pill_h - (bb_f[3] - bb_f[1])) // 2 - bb_f[1]),
            f_txt,
            font=f_row,
            fill=_hex_rgba(palette["ink"]),
        )


def _render_photo_clock(
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "photo_clock")
    pad = int(60 * s)
    is_vert = h > w * 1.15
    box_w = w - pad * 2

    # Frameless bold narrative headline floating directly on canvas
    f_kick = _get_font("bold", int(19 * s))
    f_head = _get_font("display", int((50 if is_vert else 48) * s))
    f_sub = _get_font("semibold", int(23 * s))

    cur_y = pad
    draw.text((pad, cur_y), f"{report.year_label.upper()} · PHOTO CLOCK", font=f_kick, fill=_hex_rgba(palette["accent"]))
    cur_y += int(30 * s)
    head_lines = wrap_two_lines(draw, payload["heading"], f_head, box_w)
    for line in head_lines[:2]:
        draw.text((pad, cur_y), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        cur_y += int((54 if is_vert else 52) * s)
    sub_lines = wrap_two_lines(draw, payload["subheading"], f_sub, box_w)
    for line in sub_lines[:2]:
        draw.text((pad, cur_y + int(4 * s)), line, font=f_sub, fill=_hex_rgba(palette["muted"]))
        cur_y += int(30 * s)

    # True 24-hour glowing peak silhouette directly on canvas (no enclosing card box)
    hourly = list(report.hourly_counts) if report.hourly_counts else [0] * 24
    if len(hourly) < 24:
        hourly.extend([0] * (24 - len(hourly)))
    max_hr = max(hourly) if any(hourly) else 1
    pk_hr = report.peak_hour[0] if report.peak_hour is not None else -1

    chart_top = cur_y + int((42 if is_vert else 28) * s)
    rem_h = max(int(200 * s), h - chart_top - pad)
    hr_chart_h = int(rem_h * (0.52 if is_vert else 0.56))
    base_y = chart_top + hr_chart_h - int(40 * s)
    max_bh = max(54, base_y - chart_top - int(18 * s))

    slot = box_w / 24.0
    bw = max(6, int(slot * 0.68))
    muted_bar = str(palette.get("bar_muted", palette["border"]))
    peak_bar = str(palette["accent"])

    for hr in range(24):
        cnt = int(hourly[hr])
        bh = int((cnt / float(max_hr)) * max_bh) if cnt > 0 else max(3, int(5 * s))
        bx = int(round(pad + hr * slot + (slot - bw) * 0.5))
        col_hex = peak_bar if hr == pk_hr else muted_bar
        alpha = 255 if hr == pk_hr else (210 if cnt > 0 else 110)
        draw.rounded_rectangle(
            (bx, base_y - bh, bx + bw, base_y),
            radius=max(2, bw // 3),
            fill=_hex_rgba(col_hex, alpha),
        )

    f_ax = _get_font("semibold", int(18 * s))
    for hr_lbl, lbl_txt in ((0, "12 am"), (6, "6 am"), (12, "12 pm"), (18, "6 pm"), (23, "11 pm")):
        ax_x = int(round(pad + (hr_lbl + 0.5) * slot))
        lw = draw.textlength(lbl_txt, font=f_ax)
        clamped_x = max(pad, min(pad + box_w - int(lw), int(round(ax_x - lw * 0.5))))
        draw.text((clamped_x, base_y + int(10 * s)), lbl_txt, font=f_ax, fill=_hex_rgba(palette["muted"]))

    # Crisp peak legend pill directly below axis
    leg_y = base_y + int(46 * s)
    if pk_hr >= 0:
        leg_txt = f"Your peak · {format_hour_12(pk_hr)} ({hourly[pk_hr]:,})"
        lw_leg = int(draw.textlength(leg_txt, font=f_sub) + 52 * s)
        lx0 = pad + max(0, (box_w - lw_leg) // 2)
        draw.rounded_rectangle((lx0, leg_y + int(10 * s), lx0 + int(28 * s), leg_y + int(18 * s)), radius=4, fill=_hex_rgba(peak_bar))
        draw.text((lx0 + int(38 * s), leg_y), leg_txt, font=f_sub, fill=_hex_rgba(palette["accent"]))
        leg_y += int(52 * s)

    # Frameless 7-day weekday spark-bars filling lower band cleanly
    wk_top = leg_y + int(16 * s)
    wk_h = h - pad - wk_top
    if wk_h >= int(96 * s):
        w_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        max_w = max(report.weekday_counts) if any(report.weekday_counts) else 1
        best_w = report.busiest_weekday[0] if report.busiest_weekday else -1
        w_slot = box_w // 7
        w_bw = max(18, int(w_slot * 0.52))
        w_base = h - pad - int(32 * s)
        w_max_bh = max(24, w_base - wk_top - int(18 * s))
        draw.line((pad, wk_top - int(6 * s), pad + box_w, wk_top - int(6 * s)), fill=_hex_rgba(palette["border"], 120), width=1)
        for i, cnt in enumerate(report.weekday_counts):
            bh = int((cnt / float(max_w)) * w_max_bh) if cnt > 0 else int(5 * s)
            bx_i = pad + i * w_slot + (w_slot - w_bw) // 2
            col_h = palette["accent2"] if i == best_w else palette["accent"]
            draw.rounded_rectangle((bx_i, w_base - bh, bx_i + w_bw, w_base), radius=int(8 * s), fill=_hex_rgba(col_h, 240 if i == best_w else 145))
            lw = draw.textlength(w_names[i], font=f_ax)
            draw.text((bx_i + (w_bw - int(lw)) // 2, w_base + int(8 * s)), w_names[i], font=f_ax, fill=_hex_rgba(palette["ink"] if i == best_w else palette["muted"]))


def _render_camera_dna(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "camera_dna")
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    sections: list[tuple[str, list[tuple[str, int]]]] = []
    if payload["cameras"]:
        sections.append(("TOP CAMERAS", payload["cameras"]))
    if payload["lenses"]:
        sections.append(("TOP LENSES", payload["lenses"]))
    if payload["films"]:
        sections.append(("FILM PROFILES", payload["films"]))

    f_sec = _get_font("bold", int(22 * s))
    f_item = _get_font("semibold", int(24 * s))
    is_vert = h > w * 1.15
    is_wide = w >= h * 1.25
    hl_ids = [hl.media_id for hl in report.highlights[: (3 if is_vert else 2)]]
    show_side = is_wide and bool(hl_ids)
    show_bottom_strip = is_vert and bool(hl_ids)

    total_box_w = w - pad * 2
    box_w = int(total_box_w * 0.64) if show_side else total_box_w
    avail_h = max(160, h - top_y - pad)
    strip_reserve = int(avail_h * 0.27) if show_bottom_strip else 0
    total_f = sum(report.focal_mix.values())
    focal_h = int((104 if is_vert else 84) * s) if total_f > 0 else 0
    gear_avail_h = max(140, avail_h - strip_reserve - focal_h)

    total_rows = sum(min(3, len(items)) for _, items in sections)
    sec_hdrs = len(sections)
    row_cap = int(112 * s) if is_vert else int(88 * s)
    row_step = max(int(52 * s), min(row_cap, (gear_avail_h - sec_hdrs * int(44 * s)) // max(1, total_rows)))
    row_h = row_step - int(8 * s)

    cur_y = top_y
    for sec_title, items in sections:
        draw.text((pad, cur_y), sec_title, font=f_sec, fill=_hex_rgba(palette["accent"]))
        cur_y += int(34 * s)
        max_c = max((c for _, c in items), default=1)
        for name, cnt in items[:3]:
            bar_w = max(int(24 * s), int((cnt / float(max(1, max_c))) * (box_w * 0.36)))
            draw.rounded_rectangle(
                (pad, cur_y, pad + box_w, cur_y + row_h),
                radius=int(14 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
            )
            ty_off = max(int(8 * s), (row_h - int(28 * s)) // 2)
            draw.text((pad + int(18 * s), cur_y + ty_off), _truncate_text(draw, name, f_item, int(box_w * 0.44)), font=f_item, fill=_hex_rgba(palette["ink"]))
            bx = pad + box_w - int(18 * s) - bar_w
            by_off = max(int(10 * s), (row_h - int(18 * s)) // 2)
            draw.rounded_rectangle((bx, cur_y + by_off, bx + bar_w, cur_y + by_off + int(18 * s)), radius=int(9 * s), fill=_hex_rgba(palette["accent"]))
            cnt_s = f"{cnt:,}"
            cw_txt = draw.textlength(cnt_s, font=f_item)
            draw.text((bx - int(14 * s) - cw_txt, cur_y + ty_off), cnt_s, font=f_item, fill=_hex_rgba(palette["muted"]))
            cur_y += row_step
        cur_y += int(14 * s)

    # 35mm-eq. Focal Mix Card
    if total_f > 0 and cur_y + int(68 * s) < h - pad - strip_reserve:
        fcard_h = int(76 * s)
        draw.rounded_rectangle(
            (pad, cur_y, pad + box_w, cur_y + fcard_h),
            radius=int(14 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        draw.text((pad + int(18 * s), cur_y + int(10 * s)), "35MM-EQ. FOCAL MIX", font=f_sec, fill=_hex_rgba(palette["accent2"]))
        mix_str = "  ·  ".join(f"{k}: {round(v * 100.0 / total_f)}%" for k, v in report.focal_mix.items())
        draw.text((pad + int(18 * s), cur_y + int(40 * s)), _truncate_text(draw, mix_str, f_item, box_w - int(36 * s)), font=f_item, fill=_hex_rgba(palette["ink"]))
        cur_y += fcard_h + int(16 * s)

    if show_side:
        sx = pad + box_w + int(28 * s)
        sw = w - pad - sx
        gap = int(14 * s)
        sh_each = (avail_h - gap * (len(hl_ids) - 1)) // len(hl_ids)
        for idx, mid in enumerate(hl_ids):
            im = resolver.load_media_image(mid)
            if im is not None and sw > int(100 * s):
                c = make_rounded_card(im, sw, sh_each, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
                _paste_card_with_shadow(canvas, c, sx, top_y + idx * (sh_each + gap), radius=int(18 * s))
    elif show_bottom_strip:
        strip_y = max(cur_y + int(8 * s), h - pad - strip_reserve)
        strip_h = h - pad - strip_y
        if strip_h >= int(110 * s):
            gap = int(14 * s)
            cw_each = (total_box_w - gap * (len(hl_ids) - 1)) // len(hl_ids)
            for idx, mid in enumerate(hl_ids):
                im = resolver.load_media_image(mid)
                if im is not None:
                    c = make_rounded_card(im, cw_each, strip_h, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
                    _paste_card_with_shadow(canvas, c, pad + idx * (cw_each + gap), strip_y, radius=int(18 * s))


def _render_colour_palette(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "colour_palette")
    colours = report.top_colours[:5]
    if not colours:
        return
    pad = int(60 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    avail_w = w - pad * 2
    avail_h = max(140, h - top_y - pad)
    is_vert = h > w * 1.15
    gap = int(20 * s)
    r_card = int(22 * s)

    def _draw_pantone_vertical(cx: int, cy: int, cw: int, ch: int, col: Any) -> None:
        cw_i, ch_i = max(40, int(cw)), max(80, int(ch))
        r = max(8, min(r_card, min(cw_i, ch_i) // 3))
        sw_h = max(56, int(ch_i * 0.42))
        ph_h = max(24, ch_i - sw_h)
        sw_rgb = _hex_rgba(col.hex_color)[:3]
        ink_main, ink_muted = contrast_ink_for_hex(col.hex_color)

        card_rgb = Image.new("RGB", (cw_i, ch_i), sw_rgb)
        cd = ImageDraw.Draw(card_rgb)

        # Dynamically fit big bold percentage inside swatch width
        pct_str = f"{col.percentage:.1f}%"
        pct_sz = int(min(64 * s, max(24 * s, cw_i * 0.24)))
        f_pct = _get_font("bold", pct_sz)
        while pct_sz > 18 and cd.textlength(pct_str, font=f_pct) > cw_i - int(28 * s):
            pct_sz -= 2
            f_pct = _get_font("bold", pct_sz)
        f_name = _get_font("bold", max(14, int(min(26 * s, max(16 * s, cw_i * 0.088)))))
        f_hex = _get_font("semibold", max(12, int(min(19 * s, max(13 * s, cw_i * 0.064)))))

        pad_in = max(12, int(20 * s))
        name_txt = _truncate_text(cd, col.name, f_name, max(20, cw_i - pad_in * 2))
        hex_txt = col.hex_color.upper()

        bb_p = cd.textbbox((0, 0), pct_str, font=f_pct)
        bb_n = cd.textbbox((0, 0), name_txt, font=f_name)
        bb_h = cd.textbbox((0, 0), hex_txt, font=f_hex)
        hp = bb_p[3] - bb_p[1]
        hn = bb_n[3] - bb_n[1]
        hh = bb_h[3] - bb_h[1]
        g1, g2 = max(6, int(10 * s)), max(4, int(6 * s))
        total_th = hp + g1 + hn + g2 + hh
        ty0 = max(pad_in // 2, (sw_h - total_th) // 2)

        cd.text((pad_in, ty0 - bb_p[1]), pct_str, font=f_pct, fill=ink_main[:3])
        cd.text((pad_in, ty0 + hp + g1 - bb_n[1]), name_txt, font=f_name, fill=ink_main[:3])
        cd.text((pad_in, ty0 + hp + g1 + hn + g2 - bb_h[1]), hex_txt, font=f_hex, fill=ink_muted[:3])

        im = resolver.load_media_image(col.sample_media_id)
        if im is not None:
            fitted = fit_cover(
                im,
                cw_i,
                ph_h,
                face_boxes=report.face_boxes_by_id.get(int(col.sample_media_id)) if col.sample_media_id else None,
            )
            photo_rgba = make_bottom_rounded_photo(fitted, r)
            card_rgba_tmp = card_rgb.convert("RGBA")
            card_rgba_tmp.paste(photo_rgba, (0, sw_h), photo_rgba)
            card_rgb = card_rgba_tmp.convert("RGB")
        else:
            tint = tuple(min(255, int(c * 0.85 + 25)) for c in sw_rgb)
            cd.rectangle((0, sw_h, cw_i, ch_i), fill=tint)

        mask = Image.new("L", (cw_i, ch_i), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw_i - 1, ch_i - 1), radius=r, fill=255)
        card_rgba = card_rgb.convert("RGBA")
        card_rgba.putalpha(mask)
        _paste_card_with_shadow(canvas, card_rgba, cx, cy, radius=r)
        draw.rounded_rectangle(
            (cx, cy, cx + cw_i, cy + ch_i),
            radius=r,
            outline=_hex_rgba(palette["border"], 190),
            width=max(1, int(1.5 * s)),
        )

    def _draw_pantone_horizontal(cx: int, cy: int, cw: int, ch: int, col: Any) -> None:
        cw_i, ch_i = max(80, int(cw)), max(60, int(ch))
        r = max(8, min(r_card, min(cw_i, ch_i) // 3))
        sw_w = max(80, int(cw_i * 0.44))
        ph_w = max(40, cw_i - sw_w)
        sw_rgb = _hex_rgba(col.hex_color)[:3]
        ink_main, ink_muted = contrast_ink_for_hex(col.hex_color)

        card_rgb = Image.new("RGB", (cw_i, ch_i), sw_rgb)
        cd = ImageDraw.Draw(card_rgb)

        pct_str = f"{col.percentage:.1f}%"
        pct_sz = int(min(68 * s, max(24 * s, ch_i * 0.24)))
        f_pct = _get_font("bold", pct_sz)
        pad_in = max(14, int(24 * s))
        while pct_sz > 18 and cd.textlength(pct_str, font=f_pct) > sw_w - pad_in * 2:
            pct_sz -= 2
            f_pct = _get_font("bold", pct_sz)
        f_name = _get_font("bold", max(16, int(min(30 * s, ch_i * 0.12))))
        f_hex = _get_font("semibold", max(13, int(min(21 * s, ch_i * 0.085))))

        name_txt = _truncate_text(cd, col.name, f_name, max(24, sw_w - pad_in * 2))
        hex_txt = col.hex_color.upper()

        bb_p = cd.textbbox((0, 0), pct_str, font=f_pct)
        bb_n = cd.textbbox((0, 0), name_txt, font=f_name)
        bb_h = cd.textbbox((0, 0), hex_txt, font=f_hex)
        hp = bb_p[3] - bb_p[1]
        hn = bb_n[3] - bb_n[1]
        hh = bb_h[3] - bb_h[1]
        g1, g2 = max(6, int(10 * s)), max(4, int(6 * s))
        total_th = hp + g1 + hn + g2 + hh
        ty0 = max(pad_in // 2, (ch_i - total_th) // 2)

        cd.text((pad_in, ty0 - bb_p[1]), pct_str, font=f_pct, fill=ink_main[:3])
        cd.text((pad_in, ty0 + hp + g1 - bb_n[1]), name_txt, font=f_name, fill=ink_main[:3])
        cd.text((pad_in, ty0 + hp + g1 + hn + g2 - bb_h[1]), hex_txt, font=f_hex, fill=ink_muted[:3])

        im = resolver.load_media_image(col.sample_media_id)
        if im is not None:
            fitted = fit_cover(
                im,
                ph_w,
                ch_i,
                face_boxes=report.face_boxes_by_id.get(int(col.sample_media_id)) if col.sample_media_id else None,
            )
            card_rgb.paste(fitted, (sw_w, 0))
        else:
            tint = tuple(min(255, int(c * 0.85 + 25)) for c in sw_rgb)
            cd.rectangle((sw_w, 0, cw_i, ch_i), fill=tint)

        mask = Image.new("L", (cw_i, ch_i), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw_i - 1, ch_i - 1), radius=r, fill=255)
        card_rgba = card_rgb.convert("RGBA")
        card_rgba.putalpha(mask)
        _paste_card_with_shadow(canvas, card_rgba, cx, cy, radius=r)
        draw.rounded_rectangle(
            (cx, cy, cx + cw_i, cy + ch_i),
            radius=r,
            outline=_hex_rgba(palette["border"], 190),
            width=max(1, int(1.5 * s)),
        )

    n = len(colours)
    if not is_vert:
        # Widescreen: Pantone-style vertical columns filling the full width
        cw = (avail_w - gap * (n - 1)) // n
        for idx, col in enumerate(colours):
            cx = pad + idx * (cw + gap)
            cur_w = (pad + avail_w - cx) if idx == n - 1 else cw
            _draw_pantone_vertical(cx, top_y, cur_w, avail_h, col)
    elif n <= 2:
        # 1-2 colours: large stacked horizontal split cards
        ch = (avail_h - gap * (n - 1)) // n
        for idx, col in enumerate(colours):
            cy = top_y + idx * (ch + gap)
            cur_h = (top_y + avail_h - cy) if idx == n - 1 else ch
            _draw_pantone_horizontal(pad, cy, avail_w, cur_h, col)
    elif n == 3:
        # 1 wide top horizontal split card + 2 Pantone vertical columns below
        h_top = int((avail_h - gap) * 0.38)
        h_bot = avail_h - h_top - gap
        cw2 = (avail_w - gap) // 2
        _draw_pantone_horizontal(pad, top_y, avail_w, h_top, colours[0])
        _draw_pantone_vertical(pad, top_y + h_top + gap, cw2, h_bot, colours[1])
        _draw_pantone_vertical(pad + cw2 + gap, top_y + h_top + gap, avail_w - cw2 - gap, h_bot, colours[2])
    elif n == 4:
        # 2x2 Pantone vertical cards
        cw2 = (avail_w - gap) // 2
        ch2 = (avail_h - gap) // 2
        for idx, col in enumerate(colours):
            r_i, c_i = divmod(idx, 2)
            cx = pad + c_i * (cw2 + gap)
            cy = top_y + r_i * (ch2 + gap)
            cur_w = (pad + avail_w - cx) if c_i == 1 else cw2
            cur_h = (top_y + avail_h - cy) if r_i == 1 else ch2
            _draw_pantone_vertical(cx, cy, cur_w, cur_h, col)
    else:
        # 5 colours: 1 wide hero horizontal split card + 2x2 Pantone vertical cards below
        h_top = int((avail_h - gap * 2) * 0.30)
        rem_h = avail_h - h_top - gap
        ch2 = (rem_h - gap) // 2
        cw2 = (avail_w - gap) // 2
        _draw_pantone_horizontal(pad, top_y, avail_w, h_top, colours[0])
        for idx, col in enumerate(colours[1:5]):
            r_i, c_i = divmod(idx, 2)
            cx = pad + c_i * (cw2 + gap)
            cy = top_y + h_top + gap + r_i * (ch2 + gap)
            cur_w = (pad + avail_w - cx) if c_i == 1 else cw2
            cur_h = (top_y + avail_h - cy) if r_i == 1 else ch2
            _draw_pantone_vertical(cx, cy, cur_w, cur_h, col)


def _render_personality(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "personality")
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    box_w = w - pad * 2
    avail_h = h - top_y - pad
    is_wide = w >= h * 1.25
    showcase_ids = [hp.media_id for hp in report.highlights[:3]]

    if is_wide and showcase_ids:
        left_w = int(box_w * 0.58)
        right_x = pad + left_w + int(28 * s)
        right_w = w - pad - right_x
    else:
        left_w = box_w
        right_x = pad
        right_w = box_w

    card_h = avail_h if (is_wide or not showcase_ids) else int(avail_h * 0.64)
    draw.rounded_rectangle(
        (pad, top_y, pad + left_w, top_y + card_h),
        radius=int(26 * s),
        fill=_hex_rgba(palette["card"]),
        outline=_hex_rgba(palette["border"]),
        width=max(1, int(2 * s)),
    )
    # Subtle accent bar at top of archetype card
    draw.rounded_rectangle(
        (pad, top_y, pad + left_w, top_y + int(10 * s)),
        radius=int(5 * s),
        fill=_hex_rgba(palette["accent"]),
    )

    inner_p = int(38 * s)
    cy = top_y + int(34 * s)
    f_badge = _get_font("semibold", int(18 * s))
    badge_txt = "PHOTOGRAPHER ARCHETYPE"
    bw = int(draw.textlength(badge_txt, font=f_badge) + 28 * s)
    draw.rounded_rectangle(
        (pad + inner_p, cy, pad + inner_p + bw, cy + int(34 * s)),
        radius=int(17 * s),
        fill=_hex_rgba(palette["accent"]),
    )
    draw.text((pad + inner_p + int(14 * s), cy + int(6 * s)), badge_txt, font=f_badge, fill=_hex_rgba(palette["accent_text"]))
    cy += int(52 * s)

    f_arch = _get_font("bold", int(48 * s))
    f_tag = _get_font("regular", int(26 * s))
    f_call = _get_font("semibold", int(24 * s))

    draw.text((pad + inner_p, cy), _truncate_text(draw, payload["title"], f_arch, left_w - inner_p * 2), font=f_arch, fill=_hex_rgba(palette["ink"]))
    cy += int(66 * s)
    draw.text((pad + inner_p, cy), _truncate_text(draw, payload["tagline"], f_tag, left_w - inner_p * 2), font=f_tag, fill=_hex_rgba(palette["muted"]))
    cy += int(58 * s)

    rem_h = max(120, (top_y + card_h - inner_p) - cy)
    c_list = payload["callouts"][:3]
    c_step = max(int(58 * s), rem_h // max(1, len(c_list)))
    c_h = c_step - int(12 * s)
    for callout in c_list:
        draw.rounded_rectangle(
            (pad + inner_p, cy, pad + left_w - inner_p, cy + c_h),
            radius=int(14 * s),
            fill=_hex_rgba(palette["card_alt"]),
        )
        draw.text((pad + inner_p + int(20 * s), cy + max(int(10 * s), (c_h - int(26 * s)) // 2)), _truncate_text(draw, callout, f_call, left_w - inner_p * 2 - int(40 * s)), font=f_call, fill=_hex_rgba(palette["ink"]))
        cy += c_step

    # Curated highlight photo showcase
    if showcase_ids:
        gap = int(14 * s)
        if is_wide:
            n_sh = len(showcase_ids)
            if n_sh == 1:
                im = resolver.load_media_image(showcase_ids[0])
                if im is not None:
                    _paste_card_with_shadow(canvas, make_rounded_card(im, right_w, avail_h, radius=int(22 * s), face_boxes=report.face_boxes_by_id.get(int(showcase_ids[0]))), right_x, top_y, radius=int(22 * s))
            else:
                top_h = int((avail_h - gap) * 0.54)
                bot_h = avail_h - gap - top_h
                im0 = resolver.load_media_image(showcase_ids[0])
                if im0 is not None:
                    _paste_card_with_shadow(canvas, make_rounded_card(im0, right_w, top_h, radius=int(20 * s), face_boxes=report.face_boxes_by_id.get(int(showcase_ids[0]))), right_x, top_y, radius=int(20 * s))
                bot_ids = showcase_ids[1:3]
                bw_each = (right_w - gap * (len(bot_ids) - 1)) // len(bot_ids)
                for bi, bmid in enumerate(bot_ids):
                    bim = resolver.load_media_image(bmid)
                    if bim is not None:
                        _paste_card_with_shadow(canvas, make_rounded_card(bim, bw_each, bot_h, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(bmid))), right_x + bi * (bw_each + gap), top_y + top_h + gap, radius=int(18 * s))
        else:
            strip_y = top_y + card_h + int(20 * s)
            strip_h = max(80, h - pad - strip_y)
            cw_each = (box_w - gap * (len(showcase_ids) - 1)) // len(showcase_ids)
            for si, smid in enumerate(showcase_ids):
                sim = resolver.load_media_image(smid)
                if sim is not None:
                    _paste_card_with_shadow(canvas, make_rounded_card(sim, cw_each, strip_h, radius=int(16 * s), face_boxes=report.face_boxes_by_id.get(int(smid))), pad + si * (cw_each + gap), strip_y, radius=int(16 * s))


def _render_highlights(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "highlights")
    pad = int(56 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    all_items = report.highlights[:9]
    if not all_items:
        return
    gap = int(16 * s)
    avail_w = w - pad * 2
    avail_h = h - top_y - pad

    # Choose balanced grid counts per aspect ratio with ZERO orphan tiles:
    # - widescreen (16:9): 4x2 (8) or 3x2 (6) or 4x1 / 2x2
    # - portrait (4:5): 3x3 (9) or 1 hero + 3x2 (7) or 3x2 (6) or 2x2 (4)
    # - story (9:16): 2x4 (8) or 1 hero + 2x3 (7) or 2x3 (6) or 2x2 (4) (NEVER 9 in 2 cols)
    n = len(all_items)
    if w >= h * 1.2:
        if n >= 8:
            items, cols, rows, hero_top = all_items[:8], 4, 2, False
        elif n >= 6:
            items, cols, rows, hero_top = all_items[:6], 3, 2, False
        elif n >= 4:
            items, cols, rows, hero_top = all_items[:4], 2, 2, False
        else:
            items, cols, rows, hero_top = all_items, n, 1, False
    elif h > w * 1.45:
        if n >= 8:
            items, cols, rows, hero_top = all_items[:8], 2, 4, False
        elif n == 7:
            items, cols, rows, hero_top = all_items[:7], 2, 3, True
        elif n >= 6:
            items, cols, rows, hero_top = all_items[:6], 2, 3, False
        elif n >= 4:
            items, cols, rows, hero_top = all_items[:4], 2, 2, False
        else:
            items, cols, rows, hero_top = all_items, 1, n, False
    else:
        if n >= 9:
            items, cols, rows, hero_top = all_items[:9], 3, 3, False
        elif n >= 7:
            items, cols, rows, hero_top = all_items[:7], 3, 2, True
        elif n >= 6:
            items, cols, rows, hero_top = all_items[:6], 3, 2, False
        elif n >= 4:
            items, cols, rows, hero_top = all_items[:4], 2, 2, False
        else:
            items, cols, rows, hero_top = all_items, 1, n, False

    grid_top = top_y
    grid_h = avail_h
    if hero_top and items:
        hero_hp = items[0]
        hero_h = int(avail_h * 0.34)
        im_h = resolver.load_media_image(hero_hp.media_id)
        if im_h is not None:
            _paste_card_with_shadow(canvas, make_rounded_card(im_h, avail_w, hero_h, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(hero_hp.media_id))), pad, top_y, radius=int(18 * s))
        grid_top = top_y + hero_h + gap
        grid_h = avail_h - hero_h - gap
        items = items[1:]

    cw = (avail_w - gap * (cols - 1)) // max(1, cols)
    ch = (grid_h - gap * (rows - 1)) // max(1, rows)
    for idx, hp in enumerate(items):
        r_i, c_i = divmod(idx, cols)
        cx = pad + c_i * (cw + gap)
        cy = grid_top + r_i * (ch + gap)
        im = resolver.load_media_image(hp.media_id)
        if im is not None:
            card = make_rounded_card(im, cw, ch, radius=int(16 * s), face_boxes=report.face_boxes_by_id.get(int(hp.media_id)))
            _paste_card_with_shadow(canvas, card, cx, cy, radius=int(16 * s))


def _render_summary_card(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> None:
    payload = get_slide_text_payload(report, "summary_card", privacy_mode=privacy_mode)
    is_vert = h > w * 1.15

    # Compact floating Wrapped-style share poster with generous outer breathing room
    card_w = int(w * (0.86 if is_vert else 0.78))
    card_h = int(h * (0.68 if is_vert else 0.72))
    cx = (w - card_w) // 2
    cy = (h - card_h) // 2 - int(18 * s)
    in_p = int(38 * s)

    # Floating card with soft shadow
    card_layer = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card_layer)
    card_bg = _hex_rgba(palette["card"], 235)
    cd.rounded_rectangle(
        (0, 0, card_w - 1, card_h - 1),
        radius=int(28 * s),
        fill=card_bg,
        outline=_hex_rgba(palette["border"], 220),
        width=max(1, int(2 * s)),
    )
    canvas.paste(card_layer, (cx, cy), card_layer)

    f_kick = _get_font("bold", int(18 * s))
    f_head = _get_font("display", int((46 if is_vert else 50) * s))
    f_lbl = _get_font("bold", int(15 * s))
    f_big = _get_font("display", int((44 if is_vert else 46) * s))
    f_sub = _get_font("semibold", int(19 * s))

    # Top header row inside card: kicker + title + hero photo thumbnail
    hero_id = report.highlights[0].media_id if report.highlights else (
        report.first_photo.media_id if report.first_photo else None
    )
    hero_img = resolver.load_media_image(hero_id)
    hero_sz = int((132 if is_vert else 156) * s)
    hx = cx + card_w - in_p - hero_sz
    hy = cy + in_p
    if hero_img is not None:
        h_card = make_rounded_card(
            hero_img,
            hero_sz,
            hero_sz,
            radius=int(20 * s),
            face_boxes=report.face_boxes_by_id.get(int(hero_id)) if hero_id is not None else None,
        )
        canvas.paste(h_card, (hx, hy), h_card)

    text_max_w = max(120, card_w - in_p * 2 - hero_sz - int(22 * s))
    ty = cy + in_p + int(6 * s)
    draw.text((cx + in_p, ty), f"YEAR IN REVIEW · {report.year_label.upper()}", font=f_kick, fill=_hex_rgba(palette["muted"]))
    ty += int(28 * s)
    draw.text((cx + in_p, ty), _truncate_text(draw, payload["heading"], f_head, text_max_w), font=f_head, fill=_hex_rgba(palette["ink"]))
    ty += int((56 if is_vert else 60) * s)
    sub_chip = payload["top_person"] if payload["top_person"] else payload["top_place"]
    draw.text((cx + in_p, ty), _truncate_text(draw, sub_chip, f_sub, text_max_w), font=f_sub, fill=_hex_rgba(palette["accent"]))

    # Subtle hairline divider
    div_y = hy + hero_sz + int(30 * s)
    draw.line((cx + in_p, div_y, cx + card_w - in_p, div_y), fill=_hex_rgba(palette["border"], 190), width=max(1, int(2 * s)))

    # Clean 2x2 bold coloured stat grid
    grid_y = div_y + int(30 * s)
    grid_w = card_w - in_p * 2
    grid_h = max(120, (cy + card_h - in_p) - grid_y)
    col_w = grid_w // 2
    row_h = grid_h // 2

    stats = [
        ("MOMENTS", f"{report.total_items:,}", f"{report.photo_count:,} photos · {report.video_count:,} video{'s' if report.video_count != 1 else ''}", palette["accent"]),
        ("ACTIVE DAYS", f"{report.active_days:,}", f"{report.longest_streak_days}-day best streak", palette["accent2"]),
        ("ARCHETYPE", payload["archetype"], payload["top_camera"], palette["ink"]),
        ("TOP PLACE", payload["top_place"], f"{report.countries_count:,} {'country' if report.countries_count == 1 else 'countries'}", palette["accent"]),
    ]
    for idx, (k, v, sub_s, col_hex) in enumerate(stats):
        r_i, c_i = divmod(idx, 2)
        sx = cx + in_p + c_i * col_w
        sy = grid_y + r_i * row_h
        draw.text((sx, sy), k, font=f_lbl, fill=_hex_rgba(palette["muted"]))
        val_fnt = f_big if idx < 2 else _get_font("display", int((28 if is_vert else 30) * s))
        v_txt = _truncate_text(draw, v, val_fnt, col_w - int(22 * s))
        draw.text((sx, sy + int(22 * s)), v_txt, font=val_fnt, fill=_hex_rgba(col_hex))
        s_off = int((72 if idx < 2 else 60) * s)
        draw.text((sx, sy + s_off), _truncate_text(draw, sub_s, f_sub, col_w - int(22 * s)), font=f_sub, fill=_hex_rgba(palette["muted"]))

    # Warm camera sign-off line & credit cleanly below floating card
    note_y = cy + card_h + int(22 * s)
    f_note = _get_font("semibold", int(20 * s))
    note_txt = _truncate_text(draw, f"{payload['signoff_note']}  {payload['signoff_sig']}", f_note, w - int(80 * s))
    nw = draw.textlength(note_txt, font=f_note)
    draw.text(((w - nw) // 2, note_y), note_txt, font=f_note, fill=_hex_rgba(palette["ink"], 220))
    f_foot = _get_font("bold", int(16 * s))
    ft = payload["footer"].upper()
    fw = draw.textlength(ft, font=f_foot)
    draw.text(((w - fw) // 2, note_y + int(28 * s)), ft, font=f_foot, fill=_hex_rgba(palette["muted"]))


def render_review_slide_backdrop(
    report: YearInReviewReport,
    slide_id: str,
    *,
    palette_id: str = "editorial_light",
    aspect_id: str = "widescreen",
    preview: bool = False,
    include_watermark: bool = True,
) -> Image.Image:
    """Render only the palette backdrop (gradient/aurora/grain) for a Year in Review slide."""
    base_palette = REVIEW_PALETTES.get(palette_id, REVIEW_PALETTES["editorial_light"])
    palette = resolve_slide_palette(base_palette, slide_id)
    aspect = REVIEW_ASPECTS.get(aspect_id, REVIEW_ASPECTS["widescreen"])
    w, h = aspect["preview_size"] if preview else aspect["export_size"]
    s = min(w / 1080.0, h / 1080.0)
    if w > h:
        s = min(w / 1920.0, h / 1080.0)

    _full_bleed = ("person_spotlight", "person_spotlight_2", "subject_spotlight", "selfies")
    canvas = Image.new("RGB", (w, h), _hex_rgba(palette["bg"])[:3])
    mm = palette.get("multi_mood")
    if mm == "nocturne" and slide_id not in _full_bleed:
        paint_nocturne_aurora_backdrop(canvas, palette, w, h, s, seed=hash(slide_id) & 0xFFFF)
    elif mm and slide_id not in _full_bleed:
        wm_text = ""
        wm_font = None
        if include_watermark:
            if slide_id == "cover":
                wm_text = report.year_label if report.year is not None else "ALL"
                wm_font = _get_font("display", int((360 if h > w * 1.15 else 420) * s))
            elif slide_id == "summary_card":
                wm_text = report.year_label if report.year is not None else ""
                wm_font = _get_font("display", int(300 * s))
        paint_vibrant_backdrop(canvas, palette, w, h, s, watermark_text=wm_text, watermark_font=wm_font)
        apply_film_grain(canvas, strength=2.6, seed=hash(slide_id) & 0xFFFF)
    return canvas


def render_review_slide(
    report: YearInReviewReport,
    slide_id: str,
    *,
    resolver: SlideImageResolver | None = None,
    repo: Any | None = None,
    palette_id: str = "editorial_light",
    aspect_id: str = "widescreen",
    preview: bool = False,
    privacy_mode: bool = False,
) -> Image.Image:
    """Render a single Year in Review slide into an RGB Pillow Image."""
    base_palette = REVIEW_PALETTES.get(palette_id, REVIEW_PALETTES["editorial_light"])
    palette = resolve_slide_palette(base_palette, slide_id)
    aspect = REVIEW_ASPECTS.get(aspect_id, REVIEW_ASPECTS["widescreen"])
    w, h = aspect["preview_size"] if preview else aspect["export_size"]
    s = min(w / 1080.0, h / 1080.0)
    if w > h:
        s = min(w / 1920.0, h / 1080.0)

    res = resolver if resolver is not None else SlideImageResolver(repo, report)
    canvas = render_review_slide_backdrop(
        report,
        slide_id,
        palette_id=palette_id,
        aspect_id=aspect_id,
        preview=preview,
        include_watermark=True,
    )
    draw = ImageDraw.Draw(canvas)

    if slide_id == "cover":
        _render_cover(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "core_memories":
        _render_core_memories(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "favourites":
        _render_favourites(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "people":
        _render_people(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id in ("person_spotlight", "person_spotlight_2", "subject_spotlight"):
        _render_person_spotlight(canvas, draw, report, res, palette, w, h, s, privacy_mode, slide_id=slide_id)
    elif slide_id == "selfies":
        _render_selfies(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "top_subjects":
        _render_top_subjects(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "first_last":
        _render_first_last(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "rhythm":
        _render_rhythm(canvas, draw, report, palette, w, h, s)
    elif slide_id == "biggest_day":
        _render_biggest_day(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "places_trips":
        _render_places_trips(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "photo_clock":
        _render_photo_clock(draw, report, palette, w, h, s)
    elif slide_id == "camera_dna":
        _render_camera_dna(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "colour_palette":
        _render_colour_palette(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "personality":
        _render_personality(canvas, draw, report, res, palette, w, h, s)
    elif slide_id == "highlights":
        _render_highlights(canvas, draw, report, res, palette, w, h, s)
    else:
        _render_summary_card(canvas, draw, report, res, palette, w, h, s, privacy_mode)

    return canvas


def export_review_slides(
    report: YearInReviewReport,
    output_dir: str | Path,
    *,
    repo: Any | None = None,
    aspect: str = "widescreen",
    palette: str = "editorial_light",
    privacy_mode: bool = False,
    slide_ids: list[str] | None = None,
    file_format: str = "png",
    quality: int = 92,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> list[str]:
    """
    Export active Year in Review slides atomically as numbered PNG or JPEG files.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    active_ids = (
        list(slide_ids)
        if slide_ids is not None
        else [sp.slide_id for sp in build_slide_specs(report, privacy_mode=privacy_mode)]
    )
    fmt_lower = file_format.strip().lower().lstrip(".")
    ext = "jpg" if fmt_lower in ("jpg", "jpeg") else "png"
    pil_fmt = "JPEG" if ext == "jpg" else "PNG"

    resolver = SlideImageResolver(repo, report)
    written: list[str] = []
    total = len(active_ids)

    for idx, sid in enumerate(active_ids, 1):
        if cancel_cb is not None and cancel_cb():
            break
        img = render_review_slide(
            report,
            sid,
            resolver=resolver,
            repo=repo,
            palette_id=palette,
            aspect_id=aspect,
            preview=False,
            privacy_mode=privacy_mode,
        )
        dest = out_dir / f"{idx:02d}_{sid}.{ext}"
        fd, tmp_name = tempfile.mkstemp(prefix=f".tmp_{sid}_", suffix=f".{ext}", dir=str(out_dir))
        os.close(fd)
        try:
            save_kwargs: dict[str, Any] = {"quality": int(quality)} if pil_fmt == "JPEG" else {}
            img.save(tmp_name, format=pil_fmt, **save_kwargs)
            os.replace(tmp_name, dest)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        written.append(str(dest))
        if progress_cb is not None:
            progress_cb(idx, total, sid)

    return written
