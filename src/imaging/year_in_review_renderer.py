"""
Standalone Multi-Palette Year in Review Slide Image Renderer.

Renders all 12 Year in Review slides across 4 curated palettes and 3 aspect
ratios using pure Pillow + NumPy. Strictly Qt-free (zero PySide6 imports) so
background threads can render and export slides safely.
"""

from __future__ import annotations

import datetime
import io
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from src.core.year_in_review import YearInReviewReport, build_slide_specs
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
_FONT_CANDIDATES: dict[str, tuple[str, ...]] = {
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


def _get_font(weight: str, size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    sz = max(10, int(size))
    key = (weight, sz)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for path in _FONT_CANDIDATES.get(weight, _FONT_CANDIDATES["regular"]):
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
        ux1 = min(max(0.0, float(b[0])) for b in valid_boxes) * nw
        uy1 = min(max(0.0, float(b[1])) for b in valid_boxes) * nh
        ux2 = max(min(1.0, float(b[0]) + float(b[2])) for b in valid_boxes) * nw
        uy2 = max(min(1.0, float(b[1]) + float(b[3])) for b in valid_boxes) * nh
        face_cx = (ux1 + ux2) * 0.5
        face_h = max(1.0, uy2 - uy1)
        left = int(round(face_cx - tw * 0.5))
        left = max(0, min(nw - tw, left))
        # Bias upward so foreheads and hair headroom above top-most face are preserved.
        headroom = max(th * 0.18, face_h * 0.55)
        top = int(round(uy1 - headroom))
        if top + th < uy2:
            top = int(round((uy1 + uy2) * 0.5 - th * 0.42))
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
        title = f"{report.year_label} in Photos" if report.year is not None else "All Time in Photos"
        return {
            "heading": title,
            "subheading": "Your offline visual story",
            "pills": [
                f"{report.photo_count:,} Photos",
                f"{report.video_count:,} Videos",
                f"{report.active_days:,} Active Days",
                f"{report.countries_count} Countries" if not privacy_mode else f"{report.countries_count} Countries",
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
        return {
            "heading": "Calendar Rhythm",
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
            people_rows.append({"name": disp_name, "count": p.photo_count, "face_id": p.face_id})
        pair_text = ""
        if report.top_pair is not None:
            na, nb, cnt = report.top_pair
            if privacy_mode:
                pair_text = f"Most photographed together: 2 people ({cnt:,} photos)"
            else:
                pair_text = f"Most photographed together: {na} & {nb} ({cnt:,} photos)"
        return {
            "heading": "People of the Year",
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
        return {
            "heading": "Photo Clock",
            "busiest_weekday": bw,
        }
    if slide_id == "camera_dna":
        return {
            "heading": "Camera Bag & Film DNA",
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
    return {
        "heading": f"{report.year_label} Wrap-Up",
        "archetype": report.archetype.title,
        "top_camera": report.top_cameras[0].name if report.top_cameras else "—",
        "top_place": top_place,
        "top_person": top_person,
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
    hero_id = report.highlights[0].media_id if report.highlights else (
        report.first_photo.media_id if report.first_photo else None
    )
    hero_img = resolver.load_media_image(hero_id)
    if hero_img is not None:
        bg_blur = fit_cover(hero_img, w, h).filter(ImageFilter.GaussianBlur(radius=max(12, int(24 * s))))
        # Blend softly toward palette bg for guaranteed text contrast
        bg_tint = Image.new("RGB", (w, h), _hex_rgba(palette["bg"])[:3])
        blended = Image.blend(bg_blur, bg_tint, 0.72)
        canvas.paste(blended, (0, 0))

    pad = int(72 * s)
    f_kicker = _get_font("semibold", int(24 * s))
    f_title = _get_font("bold", int(88 * s))
    f_sub = _get_font("regular", int(30 * s))
    f_pill = _get_font("semibold", int(24 * s))

    cy = int(h * 0.28)
    draw.text((pad, cy), "YEAR IN REVIEW", font=f_kicker, fill=_hex_rgba(palette["accent"]))
    cy += int(42 * s)
    title_t = _truncate_text(draw, payload["heading"], f_title, w - pad * 2)
    draw.text((pad, cy), title_t, font=f_title, fill=_hex_rgba(palette["ink"]))
    cy += int(108 * s)
    draw.text((pad, cy), payload["subheading"], font=f_sub, fill=_hex_rgba(palette["muted"]))
    cy += int(72 * s)

    px = pad
    py = cy
    pill_h = int(52 * s)
    for pill in payload["pills"]:
        pw = int(draw.textlength(pill, font=f_pill) + 38 * s)
        if px + pw > w - pad:
            px = pad
            py += pill_h + int(14 * s)
        draw.rounded_rectangle(
            (px, py, px + pw, py + pill_h),
            radius=int(26 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
            width=max(1, int(2 * s)),
        )
        draw.text((px + int(19 * s), py + int(12 * s)), pill, font=f_pill, fill=_hex_rgba(palette["ink"]))
        px += pw + int(16 * s)

    # Preview mosaic strip on right for widescreen or bottom for tall layouts
    thumbs = [hp.media_id for hp in report.highlights[:3]]
    if thumbs and w > h:
        card_w = int(200 * s)
        card_h = int(240 * s)
        rx = w - pad - card_w
        ry = int(h * 0.18)
        for i, mid in enumerate(thumbs):
            im = resolver.load_media_image(mid)
            if im is not None:
                c = make_rounded_card(im, card_w, card_h, radius=int(20 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
                _paste_card_with_shadow(canvas, c, rx - i * int(34 * s), ry + i * int(140 * s), radius=int(20 * s))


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
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    # Stat badges row
    f_stat = _get_font("semibold", int(24 * s))
    badges = [payload["active_days"], f"Peak: {payload['busiest_month']}", payload["streak"]]
    bx = pad
    for b in badges:
        bw = int(draw.textlength(b, font=f_stat) + 34 * s)
        draw.rounded_rectangle(
            (bx, top_y, bx + bw, top_y + int(46 * s)),
            radius=int(14 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        draw.text((bx + int(17 * s), top_y + int(10 * s)), b, font=f_stat, fill=_hex_rgba(palette["ink"]))
        bx += bw + int(14 * s)

    cur_y = top_y + int(72 * s)
    box_w = w - pad * 2

    # 52x7 Heatmap when single year is active
    if report.year is not None:
        hm_h = int(min(296 * s, (h - cur_y - pad) * 0.46))
        draw.rounded_rectangle(
            (pad, cur_y, pad + box_w, cur_y + hm_h),
            radius=int(20 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        hm_colors = palette["heatmap"]
        f_hm = _get_font("semibold", int(15 * s))

        top_hdr_h = int(34 * s)
        bot_leg_h = int(32 * s)
        cell_area_w = box_w - int(48 * s)
        cell_area_h = max(35, hm_h - top_hdr_h - bot_leg_h - int(8 * s))
        cell = max(4, min(cell_area_w // 53, cell_area_h // 7) - 2)
        step = cell + max(2, int(2 * s))
        ox = pad + (box_w - 53 * step) // 2
        oy = cur_y + top_hdr_h + max(0, (cell_area_h - 7 * step) // 2)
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
            if d.month not in seen_months and d.day <= 7:
                seen_months.add(d.month)
                draw.text((ox + col * step, cur_y + int(10 * s)), short_months[d.month - 1], font=f_hm, fill=_hex_rgba(palette["muted"]))
            cnt = report.daily_counts.get(d.isoformat(), 0)
            if cnt <= 0:
                lvl = 0
            else:
                ratio = cnt / float(max(1, max_day))
                lvl = 1 if ratio < 0.25 else (2 if ratio < 0.5 else (3 if ratio < 0.8 else 4))
            cx = ox + col * step
            cy = oy + row * step
            draw.rounded_rectangle(
                (cx, cy, cx + cell, cy + cell),
                radius=max(2, cell // 4),
                fill=_hex_rgba(hm_colors[lvl]),
            )

        # Bottom-right Less [][][][] More legend neatly below the 7 heatmap rows
        leg_cell = max(8, int(13 * s))
        leg_gap = max(2, int(4 * s))
        more_w = int(draw.textlength("More", font=f_hm))
        less_w = int(draw.textlength("Less", font=f_hm))
        leg_total_w = less_w + 5 * (leg_cell + leg_gap) + more_w + int(16 * s)
        lx = pad + box_w - int(24 * s) - leg_total_w
        ly = cur_y + hm_h - leg_cell - int(10 * s)
        draw.text((lx, ly - int(2 * s)), "Less", font=f_hm, fill=_hex_rgba(palette["muted"]))
        lx += less_w + int(8 * s)
        for lvl_i in range(5):
            draw.rounded_rectangle((lx, ly, lx + leg_cell, ly + leg_cell), radius=max(2, leg_cell // 4), fill=_hex_rgba(hm_colors[lvl_i]))
            lx += leg_cell + leg_gap
        draw.text((lx + int(4 * s), ly - int(2 * s)), "More", font=f_hm, fill=_hex_rgba(palette["muted"]))
        cur_y += hm_h + int(22 * s)

    # 12-Month Bar Chart
    chart_h = max(140, h - cur_y - pad)
    draw.rounded_rectangle(
        (pad, cur_y, pad + box_w, cur_y + chart_h),
        radius=int(20 * s),
        fill=_hex_rgba(palette["card"]),
        outline=_hex_rgba(palette["border"]),
    )
    m_labels = ("J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D")
    max_m = max(report.monthly_counts) if any(report.monthly_counts) else 1
    best_m = report.busiest_month[0] - 1 if report.busiest_month else -1
    inner_w = box_w - int(64 * s)
    bar_slot = inner_w // 12
    bar_w = max(12, int(bar_slot * 0.62))
    f_mlbl = _get_font("semibold", int(20 * s))
    f_bval = _get_font("semibold", int(15 * s))
    val_bbox = draw.textbbox((0, 0), "9,999", font=f_bval)
    val_h = max(12, val_bbox[3] - val_bbox[1])
    top_pad = int(16 * s)
    gap_above_bar = max(8, int(9 * s))
    bar_area_top = cur_y + top_pad + val_h + gap_above_bar + int(12 * s)
    base_y = cur_y + chart_h - int(46 * s)
    max_bar_h = max(40, base_y - bar_area_top)
    show_all_vals = w >= h and bar_slot >= int(54 * s)
    for i, cnt in enumerate(report.monthly_counts):
        bh = int((cnt / float(max_m)) * max_bar_h) if cnt > 0 else int(6 * s)
        bx_i = pad + int(32 * s) + i * bar_slot + (bar_slot - bar_w) // 2
        bar_cx = bx_i + bar_w / 2.0
        col_hex = palette["accent2"] if i == best_m else palette["accent"]
        draw.rounded_rectangle(
            (bx_i, base_y - bh, bx_i + bar_w, base_y),
            radius=int(6 * s),
            fill=_hex_rgba(col_hex),
        )
        if cnt > 0 and (i == best_m or show_all_vals):
            v_str = f"{cnt:,}"
            vw = draw.textlength(v_str, font=f_bval)
            draw.text((int(round(bar_cx - vw / 2.0)), base_y - bh - val_h - gap_above_bar), v_str, font=f_bval, fill=_hex_rgba(palette["ink"] if i == best_m else palette["muted"]))
        lw = draw.textlength(m_labels[i], font=f_mlbl)
        draw.text((int(round(bar_cx - lw / 2.0)), base_y + int(10 * s)), m_labels[i], font=f_mlbl, fill=_hex_rgba(palette["ink"] if i == best_m else palette["muted"]))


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
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    people = payload["people"]
    max_cnt = max((p["count"] for p in people), default=1)
    pair_h = int(72 * s) if payload["pair_text"] else 0
    avail_h = h - top_y - pad - pair_h
    is_vert = h > w * 1.15
    show_side_card = (w >= h * 1.35) and bool(report.highlights) and not privacy_mode
    show_vert_strip = is_vert and bool(report.highlights) and not privacy_mode
    strip_reserve = int(avail_h * 0.26) if show_vert_strip else 0
    people_avail_h = max(int(180 * s), avail_h - strip_reserve)

    list_w = int((w - pad * 2) * 0.60) if show_side_card else (w - pad * 2)
    row_cap = int(200 * s) if is_vert else int(155 * s)
    row_h = max(int(72 * s), min(row_cap, people_avail_h // max(1, len(people))))
    av_sz = max(36, min(int(row_h * 0.72), int(124 * s)))

    f_name = _get_font("bold", int((30 if is_vert else 28) * s))
    f_cnt = _get_font("semibold", int((26 if is_vert else 24) * s))
    bar_left = pad + av_sz + int(22 * s)
    bar_max_w = max(100, list_w - (av_sz + int(22 * s)) - int(104 * s))

    for idx, p in enumerate(people):
        ry = top_y + idx * row_h
        if is_vert:
            card_h = row_h - int(12 * s)
            draw.rounded_rectangle(
                (pad, ry, pad + list_w, ry + card_h),
                radius=int(18 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
            )
            av_x = pad + int(14 * s)
            av_y = ry + (card_h - av_sz) // 2
            bl = av_x + av_sz + int(18 * s)
            bmw = max(80, list_w - int(28 * s) - av_sz - int(112 * s))
            name_y = ry + int(card_h * 0.18)
            bar_y = ry + int(card_h * 0.58)
        else:
            av_x = pad
            av_y = ry + (row_h - av_sz) // 2
            bl = bar_left
            bmw = bar_max_w
            name_y = ry + int(row_h * 0.14)
            bar_y = ry + int(row_h * 0.56)

        av = resolver.load_face_avatar(
            p["face_id"], p["name"], av_sz, palette, privacy_mode=privacy_mode
        )
        canvas.paste(av, (av_x, av_y), av)
        draw.text(
            (bl, name_y),
            _truncate_text(draw, p["name"], f_name, bmw),
            font=f_name,
            fill=_hex_rgba(palette["ink"]),
        )
        bw = max(int(18 * s), int((p["count"] / float(max(1, max_cnt))) * bmw))
        draw.rounded_rectangle(
            (bl, bar_y, bl + bw, bar_y + int(18 * s)),
            radius=int(9 * s),
            fill=_hex_rgba(palette["accent"]),
        )
        draw.text((bl + bw + int(14 * s), bar_y - int(6 * s)), f"{p['count']:,}", font=f_cnt, fill=_hex_rgba(palette["muted"]))

    if show_side_card:
        sx = pad + list_w + int(32 * s)
        sw = w - pad - sx
        im = resolver.load_media_image(report.highlights[0].media_id)
        if im is not None and sw > int(120 * s):
            c = make_rounded_card(im, sw, avail_h - int(10 * s), radius=int(22 * s), face_boxes=report.face_boxes_by_id.get(int(report.highlights[0].media_id)))
            _paste_card_with_shadow(canvas, c, sx, top_y, radius=int(22 * s))
    elif show_vert_strip:
        strip_y = top_y + len(people) * row_h + int(12 * s)
        strip_h = top_y + avail_h - strip_y
        if strip_h >= int(110 * s):
            hl_ids = [hl.media_id for hl in report.highlights[:3]]
            gap = int(14 * s)
            cw_each = ((w - pad * 2) - gap * (len(hl_ids) - 1)) // len(hl_ids)
            for si, smid in enumerate(hl_ids):
                sim = resolver.load_media_image(smid)
                if sim is not None:
                    sc = make_rounded_card(sim, cw_each, strip_h, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(smid)))
                    _paste_card_with_shadow(canvas, sc, pad + si * (cw_each + gap), strip_y, radius=int(18 * s))

    if payload["pair_text"]:
        py = h - pad - int(54 * s)
        draw.rounded_rectangle(
            (pad, py, w - pad, py + int(54 * s)),
            radius=int(16 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        f_pair = _get_font("semibold", int(24 * s))
        draw.text(
            (pad + int(22 * s), py + int(13 * s)),
            _truncate_text(draw, payload["pair_text"], f_pair, w - pad * 2 - int(44 * s)),
            font=f_pair,
            fill=_hex_rgba(palette["accent2"]),
        )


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
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], payload["summary"], palette, s)
    f_sec = _get_font("bold", int(26 * s))
    f_row = _get_font("semibold", int(24 * s))
    f_sub = _get_font("regular", int(20 * s))

    is_vert = h > w * 1.15
    col_w = w - pad * 2 if is_vert else (w - pad * 2 - int(32 * s)) // 2
    foot_h = int(46 * s) if payload["furthest"] else 0
    avail_h = h - top_y - pad - foot_h

    places_list = payload["places"][:5]
    trips_list = payload["trips"][:3]
    has_places = bool(places_list)
    has_trips = bool(trips_list)

    py = top_y
    if has_places:
        draw.text((pad, top_y), "TOP PLACES", font=f_sec, fill=_hex_rgba(palette["accent"]))
        p_frac = 0.44 if (is_vert and has_trips) else 0.96
        p_area_h = max(int(120 * s), int(avail_h * p_frac) - int(44 * s))
        p_cap = int(160 * s) if is_vert else int(115 * s)
        p_step = max(int(58 * s), min(p_cap, p_area_h // max(1, len(places_list))))
        p_card_h = p_step - int(10 * s)
        py = top_y + int(42 * s)
        for p_idx, pl in enumerate(places_list):
            draw.rounded_rectangle(
                (pad, py, pad + col_w, py + p_card_h),
                radius=int(14 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
            )
            thumb_off = 0
            sample_pid = report.top_places[p_idx].sample_media_id if p_idx < len(report.top_places) else None
            if sample_pid and p_card_h >= int(60 * s):
                psz = max(32, p_card_h - int(16 * s))
                pim = resolver.load_media_image(sample_pid)
                if pim is not None:
                    pc = make_rounded_card(pim, psz, psz, radius=int(10 * s), face_boxes=report.face_boxes_by_id.get(int(sample_pid)))
                    canvas.paste(pc, (pad + int(10 * s), py + int(8 * s)), pc)
                    thumb_off = psz + int(14 * s)
            ty_off = max(int(10 * s), (p_card_h - int(28 * s)) // 2)
            draw.text((pad + int(18 * s) + thumb_off, py + ty_off), _truncate_text(draw, pl["name"], f_row, col_w - int(124 * s) - thumb_off), font=f_row, fill=_hex_rgba(palette["ink"]))
            cnt_s = f"{pl['count']:,}"
            cw_txt = draw.textlength(cnt_s, font=f_row)
            draw.text((pad + col_w - int(18 * s) - cw_txt, py + ty_off), cnt_s, font=f_row, fill=_hex_rgba(palette["muted"]))
            py += p_step

    # Trips panel
    tx = pad if is_vert else pad + col_w + int(32 * s)
    ty = (py + int(18 * s) if has_places else top_y) if is_vert else top_y
    if has_trips:
        draw.text((tx, ty), "NOTABLE TRIPS", font=f_sec, fill=_hex_rgba(palette["accent2"]))
        ty += int(42 * s)
        t_area_h = max(int(140 * s), h - pad - foot_h - ty)
        t_cap = int(240 * s) if is_vert else int(180 * s)
        t_step = max(int(96 * s), min(t_cap, t_area_h // max(1, len(trips_list))))
        card_h = t_step - int(14 * s)
        for tr in trips_list:
            draw.rounded_rectangle(
                (tx, ty, tx + col_w, ty + card_h),
                radius=int(16 * s),
                fill=_hex_rgba(palette["card"]),
                outline=_hex_rgba(palette["border"]),
            )
            thumb_sz = max(int(56 * s), card_h - int(20 * s))
            im = resolver.load_media_image(tr["sample_id"])
            if im is not None:
                c = make_rounded_card(im, thumb_sz, thumb_sz, radius=int(12 * s), face_boxes=report.face_boxes_by_id.get(int(tr["sample_id"])) if tr["sample_id"] else None)
                canvas.paste(c, (tx + int(10 * s), ty + int(10 * s)), c)
            text_x = tx + thumb_sz + int(26 * s)
            draw.text((text_x, ty + int(card_h * 0.22)), _truncate_text(draw, tr["title"], f_row, col_w - thumb_sz - int(40 * s)), font=f_row, fill=_hex_rgba(palette["ink"]))
            draw.text((text_x, ty + int(card_h * 0.56)), _truncate_text(draw, tr["subtitle"], f_sub, col_w - thumb_sz - int(40 * s)), font=f_sub, fill=_hex_rgba(palette["muted"]))
            ty += t_step

    if payload["furthest"]:
        draw.text((pad, h - pad - int(32 * s)), payload["furthest"], font=f_row, fill=_hex_rgba(palette["muted"]))


def _render_photo_clock(
    draw: ImageDraw.ImageDraw,
    report: YearInReviewReport,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> None:
    payload = get_slide_text_payload(report, "photo_clock")
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    box_w = w - pad * 2
    tod_items = list(report.time_of_day_counts.items())
    total_tod = max(1, sum(v for _, v in tod_items))
    f_lbl = _get_font("semibold", int(24 * s))
    f_val = _get_font("bold", int(30 * s))

    # 2x2 Time-of-Day cards
    gap = int(18 * s)
    cw = (box_w - gap) // 2
    ch = int(120 * s)
    for idx, (k, v) in enumerate(tod_items[:4]):
        r_i, c_i = divmod(idx, 2)
        cx = pad + c_i * (cw + gap)
        cy = top_y + r_i * (ch + gap)
        draw.rounded_rectangle(
            (cx, cy, cx + cw, cy + ch),
            radius=int(18 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        pct = round((v * 100.0) / total_tod, 1)
        draw.text((cx + int(22 * s), cy + int(20 * s)), _truncate_text(draw, k, f_lbl, cw - int(44 * s)), font=f_lbl, fill=_hex_rgba(palette["muted"]))
        draw.text((cx + int(22 * s), cy + int(60 * s)), f"{v:,} ({pct}%)", font=f_val, fill=_hex_rgba(palette["ink"]))

    # 7-Weekday bar chart
    wk_y = top_y + ch * 2 + gap * 2 + int(20 * s)
    wk_h = max(140, h - wk_y - pad)
    draw.rounded_rectangle(
        (pad, wk_y, pad + box_w, wk_y + wk_h),
        radius=int(20 * s),
        fill=_hex_rgba(palette["card"]),
        outline=_hex_rgba(palette["border"]),
    )
    w_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    max_w = max(report.weekday_counts) if any(report.weekday_counts) else 1
    best_w = report.busiest_weekday[0] if report.busiest_weekday else -1
    slot = (box_w - int(64 * s)) // 7
    bw = max(18, int(slot * 0.55))
    base_y = wk_y + wk_h - int(46 * s)
    max_bh = max(40, wk_h - int(96 * s))
    for i, cnt in enumerate(report.weekday_counts):
        bh = int((cnt / float(max_w)) * max_bh) if cnt > 0 else int(6 * s)
        bx_i = pad + int(32 * s) + i * slot + (slot - bw) // 2
        col_h = palette["accent2"] if i == best_w else palette["accent"]
        draw.rounded_rectangle((bx_i, base_y - bh, bx_i + bw, base_y), radius=int(8 * s), fill=_hex_rgba(col_h))
        draw.text((bx_i + bw // 5, base_y + int(10 * s)), w_names[i], font=f_lbl, fill=_hex_rgba(palette["muted"]))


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
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], report.year_label, palette, s)

    colours = report.top_colours[:5]
    avail_h = h - top_y - pad
    row_h = max(int(84 * s), avail_h // max(1, len(colours)))
    f_name = _get_font("bold", int(28 * s))
    f_hex = _get_font("semibold", int(22 * s))
    box_w = w - pad * 2

    for idx, col in enumerate(colours):
        ry = top_y + idx * row_h
        ch = row_h - int(14 * s)
        draw.rounded_rectangle(
            (pad, ry, pad + box_w, ry + ch),
            radius=int(18 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        sw_sz = max(24, ch - int(24 * s))
        draw.rounded_rectangle(
            (pad + int(12 * s), ry + int(12 * s), pad + int(12 * s) + sw_sz, ry + int(12 * s) + sw_sz),
            radius=int(14 * s),
            fill=_hex_rgba(col.hex_color),
        )
        tx = pad + sw_sz + int(32 * s)
        draw.text((tx, ry + int(ch * 0.20)), col.name, font=f_name, fill=_hex_rgba(palette["ink"]))
        draw.text((tx, ry + int(ch * 0.56)), f"{col.hex_color} · {col.percentage:.1f}%", font=f_hex, fill=_hex_rgba(palette["muted"]))

        im = resolver.load_media_image(col.sample_media_id)
        if im is not None:
            tw = int(sw_sz * 1.45)
            c = make_rounded_card(im, tw, sw_sz, radius=int(12 * s), face_boxes=report.face_boxes_by_id.get(int(col.sample_media_id)) if col.sample_media_id else None)
            canvas.paste(c, (w - pad - int(14 * s) - tw, ry + int(12 * s)), c)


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
    pad = int(64 * s)
    top_y = _draw_header(draw, w, pad, payload["heading"], payload["archetype"], palette, s)

    is_vert = h > w * 1.15
    avail_h = h - top_y - pad - int(40 * s)
    hero_id = report.highlights[0].media_id if report.highlights else (
        report.first_photo.media_id if report.first_photo else None
    )
    hero_img = resolver.load_media_image(hero_id)

    hero_fboxes = report.face_boxes_by_id.get(int(hero_id)) if hero_id is not None else None
    if is_vert:
        hw = w - pad * 2
        hh = int(avail_h * 0.45)
        if hero_img is not None:
            _paste_card_with_shadow(canvas, make_rounded_card(hero_img, hw, hh, radius=int(24 * s), face_boxes=hero_fboxes), pad, top_y, radius=int(24 * s))
        sx, sy, sw = pad, top_y + hh + int(28 * s), hw
        rem_h = avail_h - hh - int(28 * s)
    else:
        hw = int((w - pad * 2) * 0.44)
        hh = avail_h
        if hero_img is not None:
            _paste_card_with_shadow(canvas, make_rounded_card(hero_img, hw, hh, radius=int(24 * s), face_boxes=hero_fboxes), pad, top_y, radius=int(24 * s))
        sx, sy, sw = pad + hw + int(32 * s), top_y, w - pad - (pad + hw + int(32 * s))
        rem_h = avail_h

    rows = [
        ("Photos & Videos", f"{report.photo_count:,} photos · {report.video_count:,} videos"),
        ("Active Days", f"{report.active_days:,} days ({report.longest_streak_days}-day streak)"),
        ("Top Camera", payload["top_camera"]),
        ("Top Place", payload["top_place"]),
    ]
    if payload["top_person"]:
        rows.append(("Top Person", payload["top_person"]))

    f_lbl = _get_font("semibold", int(18 * s))
    f_val = _get_font("bold", int(26 * s))
    rh = max(54, rem_h // max(1, len(rows)))
    for k, v in rows:
        draw.rounded_rectangle(
            (sx, sy, sx + sw, sy + rh - int(10 * s)),
            radius=int(14 * s),
            fill=_hex_rgba(palette["card"]),
            outline=_hex_rgba(palette["border"]),
        )
        draw.text((sx + int(18 * s), sy + int(10 * s)), k.upper(), font=f_lbl, fill=_hex_rgba(palette["accent"]))
        draw.text((sx + int(18 * s), sy + int(34 * s)), _truncate_text(draw, v, f_val, sw - int(36 * s)), font=f_val, fill=_hex_rgba(palette["ink"]))
        sy += rh

    f_foot = _get_font("semibold", int(18 * s))
    draw.text((pad, h - pad + int(6 * s)), payload["footer"], font=f_foot, fill=_hex_rgba(palette["muted"]))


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
    palette = REVIEW_PALETTES.get(palette_id, REVIEW_PALETTES["editorial_light"])
    aspect = REVIEW_ASPECTS.get(aspect_id, REVIEW_ASPECTS["widescreen"])
    w, h = aspect["preview_size"] if preview else aspect["export_size"]
    s = min(w / 1080.0, h / 1080.0)
    if w > h:
        s = min(w / 1920.0, h / 1080.0)

    res = resolver if resolver is not None else SlideImageResolver(repo, report)
    canvas = Image.new("RGB", (w, h), _hex_rgba(palette["bg"])[:3])
    draw = ImageDraw.Draw(canvas)

    if slide_id == "cover":
        _render_cover(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "first_last":
        _render_first_last(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "rhythm":
        _render_rhythm(canvas, draw, report, palette, w, h, s)
    elif slide_id == "biggest_day":
        _render_biggest_day(canvas, draw, report, res, palette, w, h, s, privacy_mode)
    elif slide_id == "people":
        _render_people(canvas, draw, report, res, palette, w, h, s, privacy_mode)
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
