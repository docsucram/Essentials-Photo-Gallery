"""
Qt-Free, cv2-Free Year in Review Motion Scene Builder.

Constructs declarative, beat-synced per-element RGBA animation layers shared by
both the MP4 motion compositor (``year_in_review_video.py``) and the self-contained
interactive HTML5 story exporter (``year_in_review_html.py``).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw

from src.core.year_in_review import YearInReviewReport, build_slide_specs
from src.core.year_in_review_copy import format_hour_12
from src.imaging.year_in_review_renderer import (
    REVIEW_ASPECTS,
    REVIEW_PALETTES,
    SlideImageResolver,
    _draw_header,
    _get_font,
    _hex_rgba,
    _masonry_rects,
    _paste_card_with_shadow,
    _truncate_text,
    fit_cover,
    get_slide_text_payload,
    make_rounded_card,
    render_review_slide,
    render_review_slide_backdrop,
)
from src.imaging.year_in_review_visuals import (
    contrast_ink_for_hex,
    draw_clover_date_badge,
    draw_streak_dots,
    draw_text_with_shadow,
    draw_vertical_gradient_bar,
    make_tilted_photo_card,
    paste_bottom_scrim,
    paste_vertical_text,
    resolve_slide_palette,
    wrap_two_lines,
)

# Beat-synced slide lengths (120 BPM = 0.5 s/beat; multiples feel rhythmic and purposeful)
SLIDE_DURATION_DEFAULTS: dict[str, float] = {
    "cover": 4.2,
    "core_memories": 4.6,
    "favourites": 4.4,
    "person_spotlight_2": 4.2,
    "person_spotlight": 4.4,
    "people": 4.4,
    "selfies": 3.8,
    "subject_spotlight": 4.2,
    "top_subjects": 3.8,
    "places_trips": 4.0,
    "rhythm": 4.4,
    "biggest_day": 3.6,
    "photo_clock": 4.0,
    "camera_dna": 3.6,
    "colour_palette": 3.8,
    "first_last": 3.6,
    "personality": 3.8,
    "highlights": 4.4,
    "summary_card": 4.8,
}


@dataclass
class MotionLayer:
    """One cropped RGBA sprite with deterministic entrance choreography."""

    image: Image.Image
    x: int
    y: int
    enter_at_s: float
    enter_dur_s: float
    motion_kind: str
    origin_x: int | None = None
    origin_y: int | None = None
    start_angle: float = 0.0


@dataclass
class SlideScene:
    """Complete motion-graphics scene for one Year in Review slide."""

    slide_id: str
    title: str
    width: int
    height: int
    duration_s: float
    bg_rgb: Image.Image
    final_rgb: Image.Image
    layers: list[MotionLayer] = field(default_factory=list)
    shake_at_s: float | None = None


def _scale_val(w: int, h: int) -> float:
    if w > h:
        return min(w / 1920.0, h / 1080.0)
    return min(w / 1080.0, h / 1080.0)


def _crop_rgba_layer(
    canvas_rgba: Image.Image,
    enter_at_s: float,
    enter_dur_s: float,
    motion_kind: str,
    *,
    origin_x: int | None = None,
    origin_y: int | None = None,
    start_angle: float = 0.0,
) -> MotionLayer | None:
    """Tightly crop an RGBA full-canvas layer to its non-empty bounding box."""
    bbox = canvas_rgba.getbbox()
    if bbox is None:
        return None
    sprite = canvas_rgba.crop(bbox)
    return MotionLayer(
        image=sprite,
        x=int(bbox[0]),
        y=int(bbox[1]),
        enter_at_s=float(enter_at_s),
        enter_dur_s=max(0.08, float(enter_dur_s)),
        motion_kind=motion_kind,
        origin_x=origin_x,
        origin_y=origin_y,
        start_angle=float(start_angle),
    )


def _slice_region_layer(
    full_rgb: Image.Image,
    rect: tuple[int, int, int, int],
    enter_at_s: float,
    enter_dur_s: float,
    motion_kind: str,
) -> MotionLayer | None:
    """Slice a rectangular region from the approved final RGB frame as an RGBA sprite."""
    w, h = full_rgb.size
    x0 = max(0, min(w, int(rect[0])))
    y0 = max(0, min(h, int(rect[1])))
    x1 = max(x0, min(w, int(rect[2])))
    y1 = max(y0, min(h, int(rect[3])))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    crop = full_rgb.crop((x0, y0, x1, y1)).convert("RGBA")
    return MotionLayer(
        image=crop,
        x=x0,
        y=y0,
        enter_at_s=float(enter_at_s),
        enter_dur_s=max(0.08, float(enter_dur_s)),
        motion_kind=motion_kind,
    )


def _paste_rgb_onto_rgba(dst: Image.Image, src_rgb: Image.Image, x: int, y: int) -> None:
    """Paste an RGB crop cleanly onto a transparent RGBA canvas with full alpha."""
    dst.paste(src_rgb.convert("RGBA"), (x, y))


def _paste_shadow_card_rgba(dst_rgba: Image.Image, card_rgba: Image.Image, x: int, y: int, radius: int) -> None:
    """Stamp a rounded photo card with a soft shadow onto an RGBA layer."""
    tmp_rgb = Image.new("RGBA", dst_rgba.size, (0, 0, 0, 0))
    from PIL import ImageFilter

    sw, sh = card_rgba.size
    pad = max(16, int(radius * 1.1))
    sh_img = Image.new("RGBA", (sw + pad * 2, sh + pad * 2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_img)
    sd.rounded_rectangle((pad, pad, pad + sw, pad + sh), radius=radius, fill=(10, 14, 24, 90))
    sh_img = sh_img.filter(ImageFilter.GaussianBlur(radius=max(6, radius // 2)))
    tmp_rgb.alpha_composite(sh_img, (x - pad, y - pad + max(4, radius // 4)))
    tmp_rgb.alpha_composite(card_rgba.convert("RGBA"), (x, y))
    dst_rgba.alpha_composite(tmp_rgb)


# ---------------------------------------------------------------------------
# Flagship Per-Element Layered Scenes
# ---------------------------------------------------------------------------

def _build_cover_layers(
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> list[MotionLayer]:
    payload = get_slide_text_payload(report, "cover", privacy_mode=privacy_mode)
    is_vert = h > w * 1.15
    pad = int(58 * s)
    layers: list[MotionLayer] = []

    # 1. Giant translucent year watermark
    yr_txt = str(payload["year_display"])
    f_bg = _get_font("display" if palette.get("multi_mood") else "bold", int((360 if is_vert else 420) * s))
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    bb = od.textbbox((0, 0), yr_txt, font=f_bg)
    tw_w, th_w = bb[2] - bb[0], bb[3] - bb[1]
    wm_alpha = 52 if palette.get("multi_mood") else 30
    od.text(
        ((w - tw_w) // 2 - bb[0], int(h * 0.36 - th_w * 0.5) - bb[1]),
        yr_txt,
        font=f_bg,
        fill=_hex_rgba(palette["accent"], wm_alpha),
    )
    ml = _crop_rgba_layer(ov, 0.0, 0.70, "pop_spring")
    if ml:
        layers.append(ml)

    # 2. Top kicker pill
    f_kicker = _get_font("bold", int(21 * s))
    kicker_txt = f"YEAR IN REVIEW · {report.year_label.upper()}"
    tmp_d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    kw = int(tmp_d.textlength(kicker_txt, font=f_kicker) + 38 * s)
    kh = int(42 * s)
    kx = (w - kw) // 2
    ky = int(42 * s)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle(
        (kx, ky, kx + kw, ky + kh),
        radius=kh // 2,
        fill=_hex_rgba(palette["card"], 235),
        outline=_hex_rgba(palette["border"], 220),
        width=max(1, int(2 * s)),
    )
    od.text((kx + int(19 * s), ky + int(8 * s)), kicker_txt, font=f_kicker, fill=_hex_rgba(palette["accent"]))
    ml = _crop_rgba_layer(ov, 0.10, 0.45, "slide_up")
    if ml:
        layers.append(ml)

    # Compute exact non-overlapping bottom-up layout coordinates matching _render_cover
    f_title = _get_font("bold", int((70 if is_vert else 68) * s))
    f_sub = _get_font("semibold", int((30 if is_vert else 28) * s))
    f_pill = _get_font("semibold", int(21 * s))

    pills = payload["pills"]
    p_gap = max(8, int(12 * s))
    pill_ws = [int(tmp_d.textlength(p, font=f_pill) + 32 * s) for p in pills]
    pill_text_h = max(
        (tmp_d.textbbox((0, 0), p, font=f_pill)[3] - tmp_d.textbbox((0, 0), p, font=f_pill)[1] for p in pills),
        default=int(18 * s),
    )
    pill_h = max(int(36 * s), int(pill_text_h + 18 * s))
    total_pw = sum(pill_ws) + p_gap * max(0, len(pills) - 1)
    single_row = total_pw <= w - pad * 2
    pill_row_gap = max(8, int(10 * s))
    pills_block_h = pill_h if single_row else (pill_h * 2 + pill_row_gap)

    title_t = _truncate_text(tmp_d, payload["heading"], f_title, w - pad * 2)
    bbox_t = tmp_d.textbbox((0, 0), title_t, font=f_title)
    title_h = max(1, bbox_t[3] - bbox_t[1])

    sub_t = _truncate_text(tmp_d, payload["subheading"], f_sub, w - pad * 2)
    bbox_s = tmp_d.textbbox((0, 0), sub_t, font=f_sub)
    sub_h = max(1, bbox_s[3] - bbox_s[1])

    bottom_margin = max(20, int(40 * s))
    pills_top_y = h - bottom_margin - pills_block_h
    sub_y = pills_top_y - max(16, int(20 * s)) - sub_h
    title_y = sub_y - max(10, int(14 * s)) - title_h

    # 3. Fanned photo deck cards (each card animates out from center!)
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

    used_slots = slots[-len(deck_ids) :] if deck_ids else []
    border_col = "#FFFFFF" if palette.get("multi_mood") else str(palette["card"])
    for idx, (mid, (dx_f, dy_f, ang, sc_f)) in enumerate(zip(reversed(deck_ids), used_slots)):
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
        layers.append(
            MotionLayer(
                image=tilted,
                x=px,
                y=py,
                enter_at_s=0.22 + idx * 0.085,
                enter_dur_s=0.58,
                motion_kind="fan_card",
                origin_x=cx - tilted.width // 2,
                origin_y=cy - tilted.height // 2,
                start_angle=-ang * 0.7,
            )
        )

    # 4. Headline & subtitle
    ov_t = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od_t = ImageDraw.Draw(ov_t)
    tw_t = od_t.textlength(title_t, font=f_title)
    od_t.text(((w - tw_t) // 2, title_y - bbox_t[1]), title_t, font=f_title, fill=_hex_rgba(palette["ink"]))
    ml = _crop_rgba_layer(ov_t, 1.15, 0.55, "rise_mask")
    if ml:
        layers.append(ml)

    ov_s = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od_s = ImageDraw.Draw(ov_s)
    sw_t = od_s.textlength(sub_t, font=f_sub)
    od_s.text(((w - sw_t) // 2, sub_y - bbox_s[1]), sub_t, font=f_sub, fill=_hex_rgba(palette["muted"]))
    ml = _crop_rgba_layer(ov_s, 1.45, 0.45, "slide_up")
    if ml:
        layers.append(ml)

    # 5. Individual stat pills popping in sequence
    def _add_pill_row(row_pills: list[str], row_y: int, base_idx: int) -> None:
        r_ws = [int(tmp_d.textlength(p, font=f_pill) + 30 * s) for p in row_pills]
        r_total = sum(r_ws) + p_gap * max(0, len(row_pills) - 1)
        px = (w - r_total) // 2
        for j, (p, pw) in enumerate(zip(row_pills, r_ws)):
            ov_p = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            od_p = ImageDraw.Draw(ov_p)
            od_p.rounded_rectangle(
                (px, row_y, px + pw, row_y + pill_h),
                radius=pill_h // 2,
                fill=_hex_rgba(palette["card"], 242),
                outline=_hex_rgba(palette["border"], 220),
                width=max(1, int(2 * s)),
            )
            bb_p = od_p.textbbox((0, 0), p, font=f_pill)
            tx = px + (pw - (bb_p[2] - bb_p[0])) // 2 - bb_p[0]
            ty = row_y + (pill_h - (bb_p[3] - bb_p[1])) // 2 - bb_p[1]
            od_p.text((tx, ty), p, font=f_pill, fill=_hex_rgba(palette["ink"]))
            ml_p = _crop_rgba_layer(ov_p, 1.68 + (base_idx + j) * 0.08, 0.38, "pop_spring")
            if ml_p:
                layers.append(ml_p)
            px += pw + p_gap

    if single_row:
        _add_pill_row(pills, pills_top_y, 0)
    else:
        half = (len(pills) + 1) // 2
        _add_pill_row(pills[:half], pills_top_y, 0)
        _add_pill_row(pills[half:], pills_top_y + pill_h + pill_row_gap, half)

    return layers


def _build_people_layers(
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> list[MotionLayer]:
    payload = get_slide_text_payload(report, "people", privacy_mode=privacy_mode)
    people = payload["people"][:3]
    if not people:
        return []

    is_vert = h > w * 1.15
    pad = int(48 * s)
    layers: list[MotionLayer] = []

    ov_h = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od_h = ImageDraw.Draw(ov_h)
    f_head = _get_font("display", int((54 if is_vert else 52) * s))
    head_lines = wrap_two_lines(od_h, payload["heading"], f_head, w - pad * 2)
    hy = int((64 if is_vert else 40) * s)
    for line in head_lines[:2]:
        lw = od_h.textlength(line, font=f_head)
        od_h.text(((w - lw) // 2, hy), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        hy += int((56 if is_vert else 54) * s)
    ml = _crop_rgba_layer(ov_h, 0.0, 0.50, "rise_mask")
    if ml:
        layers.append(ml)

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
        t_col = 0.30 + col_idx * 0.38

        # Column bar + text growing upward from floor
        ov_bar = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(ov_bar)
        bd.rectangle((cx, bar_y, cx + cur_cw, floor_y), fill=_hex_rgba(bar_hex, 255))

        n_lines = wrap_two_lines(bd, str(p["name"]), f_name, cur_cw - int(24 * s))
        ny = bar_y + int(18 * s)
        for line in n_lines[:2]:
            lw = bd.textlength(line, font=f_name)
            bd.text((cx + (cur_cw - lw) // 2, ny), line, font=f_name, fill=ink_main[:3] + (255,))
            ny += int(30 * s)

        num_str = f"{p['count']:,}"
        unit_str = "photo" if p["count"] == 1 else "photos"
        pair_reserve = int(76 * s) if payload["pair_text"] else int(24 * s)
        unit_bb = bd.textbbox((0, 0), unit_str, font=f_cnt_lbl)
        unit_h = unit_bb[3] - unit_bb[1]
        unit_w = bd.textlength(unit_str, font=f_cnt_lbl)
        unit_y = floor_y - pair_reserve - unit_h

        if is_vert:
            num_rect = (cx + int(10 * s), ny + int(12 * s), cx + cur_cw - int(10 * s), unit_y - int(12 * s))
            tmp_bar_rgb = ov_bar.crop((cx, bar_y, cx + cur_cw, floor_y)).convert("RGB")
            local_rect = (
                num_rect[0] - cx,
                num_rect[1] - bar_y,
                num_rect[2] - cx,
                num_rect[3] - bar_y,
            )
            paste_vertical_text(tmp_bar_rgb, num_str, f_cnt_big, ink_main, local_rect)
            ov_bar.paste(tmp_bar_rgb.convert("RGBA"), (cx, bar_y))
            bd = ImageDraw.Draw(ov_bar)
        else:
            nw = bd.textlength(num_str, font=f_cnt_big)
            num_bb = bd.textbbox((0, 0), num_str, font=f_cnt_big)
            num_h = num_bb[3] - num_bb[1]
            mid_y = ny + max(int(12 * s), ((unit_y - int(10 * s) - ny) - num_h) // 2)
            bd.text((cx + (cur_cw - nw) // 2, mid_y - num_bb[1]), num_str, font=f_cnt_big, fill=ink_main[:3] + (255,))
        bd.text((cx + (cur_cw - unit_w) // 2, unit_y - unit_bb[1]), unit_str, font=f_cnt_lbl, fill=ink_muted[:3] + (255,))
        ml_bar = _crop_rgba_layer(ov_bar, t_col, 0.62, "grow_up")
        if ml_bar:
            layers.append(ml_bar)

        # Portrait photo popping cleanly on top of bar
        port_w = cur_cw
        port_h = min(int(cur_cw * (1.02 if is_vert else 0.72)), max(64, bar_y - top_limit - int(44 * s)))
        port_y = bar_y - port_h
        ov_p = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sample_mid = p.get("sample_media_id")
        port_img = resolver.load_media_image(sample_mid) if (not privacy_mode and sample_mid) else None
        if port_img is not None:
            tile = fit_cover(port_img, port_w, port_h, face_boxes=report.face_boxes_by_id.get(int(sample_mid)))
            _paste_rgb_onto_rgba(ov_p, tile, cx, port_y)
        else:
            av_sz = max(48, min(port_w, port_h) - int(24 * s))
            av = resolver.load_face_avatar(p["face_id"], p["name"], av_sz, palette, privacy_mode=privacy_mode)
            ov_p.paste(av, (cx + (cur_cw - av_sz) // 2, port_y + (port_h - av_sz) // 2), av)
        ml_p = _crop_rgba_layer(ov_p, t_col + 0.16, 0.46, "pop_spring")
        if ml_p:
            layers.append(ml_p)

        # Rank label
        ov_r = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        rd = ImageDraw.Draw(ov_r)
        r_txt = rank_labels.get(rank_num, f"#{rank_num}")
        rw = rd.textlength(r_txt, font=f_rank)
        rd.text(
            (cx + (cur_cw - rw) // 2, max(top_limit - int(6 * s), port_y - int(36 * s))),
            r_txt,
            font=f_rank,
            fill=_hex_rgba(palette["ink"]),
        )
        ml_r = _crop_rgba_layer(ov_r, t_col + 0.28, 0.35, "pop_spring")
        if ml_r:
            layers.append(ml_r)

    if payload["pair_text"]:
        ov_pr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        pd = ImageDraw.Draw(ov_pr)
        f_pair = _get_font("semibold", int(19 * s))
        pt = _truncate_text(pd, payload["pair_text"], f_pair, w - int(80 * s))
        pw = min(w - int(40 * s), int(pd.textlength(pt, font=f_pair) + 38 * s))
        ph = int(40 * s)
        px = (w - pw) // 2
        py = h - ph - int(18 * s)
        pd.rounded_rectangle((px, py, px + pw, py + ph), radius=ph // 2, fill=(255, 255, 255, 232))
        bb_p = pd.textbbox((0, 0), pt, font=f_pair)
        pd.text(
            (px + (pw - (bb_p[2] - bb_p[0])) // 2 - bb_p[0], py + (ph - (bb_p[3] - bb_p[1])) // 2 - bb_p[1]),
            pt,
            font=f_pair,
            fill=(18, 22, 32, 255),
        )
        ml_pr = _crop_rgba_layer(ov_pr, 1.72, 0.42, "slide_up")
        if ml_pr:
            layers.append(ml_pr)

    return layers


def _build_core_memories_layers(
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
) -> list[MotionLayer]:
    payload = get_slide_text_payload(report, "core_memories", privacy_mode=privacy_mode)
    memories = payload["memories"]
    if not memories:
        return []
    is_vert = h > w * 1.15
    pad = int((56 if is_vert else 60) * s)
    shown = memories[: (1 if is_vert else 3)]
    n = len(shown)
    layers: list[MotionLayer] = []

    f_kick = _get_font("bold", int(20 * s))
    f_title = _get_font("display", int((44 if is_vert else 30) * s))
    f_loc = _get_font("semibold", int(19 * s))
    f_day = _get_font("display", int((34 if is_vert else 28) * s))
    f_mon = _get_font("bold", int((16 if is_vert else 14) * s))
    badge_ink = "#181A20" if palette.get("multi_mood") == "nocturne" else str(palette["ink"])

    if is_vert:
        ov_k = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        kd = ImageDraw.Draw(ov_k)
        k_txt = f"CORE MEMORIES · {report.year_label.upper()}"
        kw = kd.textlength(k_txt, font=f_kick)
        kd.text(((w - kw) // 2, int(pad * 0.9)), k_txt, font=f_kick, fill=_hex_rgba(palette["accent"]))
        ml = _crop_rgba_layer(ov_k, 0.0, 0.45, "rise_mask")
        if ml:
            layers.append(ml)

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
            ov_c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            card = make_rounded_card(im, pw, ph, radius=int(28 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
            _paste_shadow_card_rgba(ov_c, card, px, py, radius=int(28 * s))
            loc_txt = mem["location"]
            if loc_txt:
                ld = ImageDraw.Draw(ov_c)
                loc_t = _truncate_text(ld, loc_txt, f_loc, pw - int(56 * s))
                lp_w = int(ld.textlength(loc_t, font=f_loc) + 30 * s)
                lp_h = int(36 * s)
                lp_x = px + int(18 * s)
                lp_y = py + ph - lp_h - int(18 * s)
                ld.rounded_rectangle((lp_x, lp_y, lp_x + lp_w, lp_y + lp_h), radius=lp_h // 2, fill=(14, 18, 28, 175))
                ld.text((lp_x + int(15 * s), lp_y + int(7 * s)), loc_t, font=f_loc, fill=(255, 255, 255, 255))
            ml_c = _crop_rgba_layer(ov_c, 0.22, 0.55, "slide_up")
            if ml_c:
                layers.append(ml_c)

        ov_b = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        tmp_rgb = Image.new("RGB", (w, h), (0, 0, 0))
        # Draw clover on RGBA using transparent helper mask
        _draw_clover_rgba(ov_b, w // 2, py + int(8 * s), str(mem["badge_day"]), str(mem["badge_month"]), s * 1.15, badge_ink, f_day, f_mon)
        del tmp_rgb
        ml_b = _crop_rgba_layer(ov_b, 0.48, 0.44, "pop_spring")
        if ml_b:
            layers.append(ml_b)

        ov_t = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        td = ImageDraw.Draw(ov_t)
        lines = wrap_two_lines(td, mem["title"], f_title, int(w * 0.88))
        ty = py + ph + int(34 * s)
        for li, line in enumerate(lines[:2]):
            lw = td.textlength(line, font=f_title)
            td.text(((w - lw) // 2, ty + li * int(50 * s)), line, font=f_title, fill=_hex_rgba(palette["ink"]))
        ml_t = _crop_rgba_layer(ov_t, 0.60, 0.45, "rise_mask")
        if ml_t:
            layers.append(ml_t)
        return layers

    ov_hd = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(ov_hd)
    top_y = _draw_header(hd, w, pad, payload["heading"], payload["subheading"], palette, s)
    ml_hd = _crop_rgba_layer(ov_hd, 0.0, 0.48, "rise_mask")
    if ml_hd:
        layers.append(ml_hd)

    gap = int(32 * s)
    badge_overhang = int(36 * s)
    footer_h = int(96 * s)
    avail_w = w - pad * 2
    cw = (avail_w - gap * (n - 1)) // n
    ph = max(140, h - top_y - badge_overhang - footer_h - pad)
    py = top_y + badge_overhang

    for idx, mem in enumerate(shown):
        cx = pad + idx * (cw + gap)
        t_c = 0.22 + idx * 0.30
        mid = mem["hero_media_id"]
        im = resolver.load_media_image(mid)
        if im is not None:
            ov_c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            card = make_rounded_card(im, cw, ph, radius=int(24 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
            _paste_shadow_card_rgba(ov_c, card, cx, py, radius=int(24 * s))
            loc_txt = mem["location"]
            if loc_txt and ph >= int(120 * s):
                ld = ImageDraw.Draw(ov_c)
                loc_t = _truncate_text(ld, loc_txt, f_loc, cw - int(48 * s))
                lp_w = int(ld.textlength(loc_t, font=f_loc) + 28 * s)
                lp_h = int(34 * s)
                lp_x = cx + int(14 * s)
                lp_y = py + ph - lp_h - int(14 * s)
                ld.rounded_rectangle((lp_x, lp_y, lp_x + lp_w, lp_y + lp_h), radius=lp_h // 2, fill=(14, 18, 28, 175))
                ld.text((lp_x + int(14 * s), lp_y + int(6 * s)), loc_t, font=f_loc, fill=(255, 255, 255, 255))
            ml_c = _crop_rgba_layer(ov_c, t_c, 0.55, "slide_up")
            if ml_c:
                layers.append(ml_c)

        ov_b = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        _draw_clover_rgba(ov_b, cx + cw // 2, py + int(6 * s), str(mem["badge_day"]), str(mem["badge_month"]), s, badge_ink, f_day, f_mon)
        ml_b = _crop_rgba_layer(ov_b, t_c + 0.24, 0.44, "pop_spring")
        if ml_b:
            layers.append(ml_b)

        ov_t = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        td = ImageDraw.Draw(ov_t)
        lines = wrap_two_lines(td, mem["title"], f_title, cw - int(12 * s))
        ty = py + ph + int(22 * s)
        for li, line in enumerate(lines[:2]):
            lw = td.textlength(line, font=f_title)
            td.text((cx + (cw - lw) // 2, ty + li * int(36 * s)), line, font=f_title, fill=_hex_rgba(palette["ink"]))
        ml_t = _crop_rgba_layer(ov_t, t_c + 0.34, 0.45, "rise_mask")
        if ml_t:
            layers.append(ml_t)

    return layers


def _draw_clover_rgba(
    dst_rgba: Image.Image,
    cx: int,
    cy: int,
    day_str: str,
    mon_str: str,
    s: float,
    ink_hex: str,
    font_day: Any,
    font_mon: Any,
) -> None:
    """Stamp a pure-white 4-lobe clover date badge onto an RGBA overlay."""
    sz = max(72, int(148 * s))
    pad = max(12, int(18 * s))
    patch_rgb = Image.new("RGB", (sz + pad * 2, sz + pad * 2), (245, 245, 245))
    # Render onto a black & white difference pair so we recover exact soft alpha cleanly
    white_bg = Image.new("RGB", patch_rgb.size, (255, 255, 255))
    black_bg = Image.new("RGB", patch_rgb.size, (0, 0, 0))
    pcx, pcy = patch_rgb.width // 2, patch_rgb.height // 2
    draw_clover_date_badge(white_bg, pcx, pcy, day_str, mon_str, s, ink_hex, font_day, font_mon)
    draw_clover_date_badge(black_bg, pcx, pcy, day_str, mon_str, s, ink_hex, font_day, font_mon)

    import numpy as np

    w_arr = np.asarray(white_bg, dtype=np.float32)
    b_arr = np.asarray(black_bg, dtype=np.float32)
    diff = np.mean(w_arr - b_arr, axis=2)
    alpha = np.clip(255.0 - diff, 0.0, 255.0)
    safe_a = np.maximum(alpha[..., None] / 255.0, 1e-4)
    rgb = np.clip(b_arr / safe_a, 0.0, 255.0).astype(np.uint8)
    out_rgba = Image.fromarray(np.dstack([rgb, alpha.astype(np.uint8)]), mode="RGBA")
    dst_rgba.alpha_composite(out_rgba, (cx - pcx, cy - pcy))


def _build_selfies_layers(
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> tuple[Image.Image, list[MotionLayer]]:
    payload = get_slide_text_payload(report, "selfies")
    mids = payload["media_ids"][:6]
    gutter_hex = str(palette.get("gutter_color", "#FBCFE8" if palette.get("multi_mood") else palette["card"]))
    bg_rgb = Image.new("RGB", (w, h), _hex_rgba(gutter_hex)[:3])
    if not mids:
        return bg_rgb, []

    is_vert = h > w * 1.15
    cols, rows = (2, 3) if is_vert else (3, 2)
    pad_over = int(max(w, h) * 0.16)
    ow, oh = w + pad_over * 2, h + pad_over * 2
    gap = max(10, int(16 * s))
    cell_w = (ow - gap * (cols + 1)) // cols
    cell_h = (oh - gap * (rows + 1)) // rows
    left_crop = pad_over
    top_crop = pad_over
    layers: list[MotionLayer] = []

    for slot in range(cols * rows):
        mid = mids[slot % len(mids)]
        r_i, c_i = divmod(slot, cols)
        x0 = gap + c_i * (cell_w + gap)
        y0 = gap + r_i * (cell_h + gap)
        im = resolver.load_media_image(mid)
        if im is None:
            continue
        grid_ov = Image.new("RGBA", (ow, oh), (0, 0, 0, 0))
        tile = make_rounded_card(im, cell_w, cell_h, radius=int(18 * s), face_boxes=report.face_boxes_by_id.get(int(mid)))
        grid_ov.paste(tile, (x0, y0), tile)
        rot = grid_ov.rotate(-6.0, resample=Image.Resampling.BICUBIC)
        cropped = rot.crop((left_crop, top_crop, left_crop + w, top_crop + h))
        ml = _crop_rgba_layer(cropped, 0.05 + (r_i + c_i) * 0.085, 0.48, "pop_spring")
        if ml:
            layers.append(ml)

    # Bottom scrim
    scrim_rgb = Image.new("RGB", (w, h), (255, 255, 255))
    paste_bottom_scrim(scrim_rgb, top_ratio=0.64, max_alpha=85)
    import numpy as np

    sc_arr = np.asarray(scrim_rgb, dtype=np.float32)
    sc_a = np.clip(255.0 - sc_arr[:, :, 0], 0.0, 255.0).astype(np.uint8)
    sc_rgba = Image.fromarray(np.dstack([np.zeros((h, w, 3), dtype=np.uint8), sc_a]), mode="RGBA")
    ml_sc = _crop_rgba_layer(sc_rgba, 0.72, 0.45, "fade")
    if ml_sc:
        layers.append(ml_sc)

    f_num = _get_font("display", int((172 if is_vert else 156) * s))
    f_sub = _get_font("display", int((48 if is_vert else 46) * s))
    tmp_d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    num_txt = payload["heading"]
    sub_txt = _truncate_text(tmp_d, payload["subheading"], f_sub, w - int(80 * s))
    nw = tmp_d.textlength(num_txt, font=f_num)
    sw_t = tmp_d.textlength(sub_txt, font=f_sub)
    num_y = h - int((278 if is_vert else 258) * s)

    ov_n = _render_shadow_text_rgba((w, h), ((w - nw) // 2, num_y), num_txt, f_num, shadow_alpha=145, blur_radius=12, offset=(0, 5))
    ml_n = _crop_rgba_layer(ov_n, 0.82, 0.52, "pop_spring")
    if ml_n:
        layers.append(ml_n)

    ov_s = _render_shadow_text_rgba((w, h), ((w - sw_t) // 2, num_y + int((164 if is_vert else 152) * s)), sub_txt, f_sub, shadow_alpha=155, blur_radius=10, offset=(0, 4))
    ml_s = _crop_rgba_layer(ov_s, 1.18, 0.48, "rise_mask")
    if ml_s:
        layers.append(ml_s)

    return bg_rgb, layers


def _render_shadow_text_rgba(
    size: tuple[int, int],
    xy: tuple[float, float],
    text: str,
    font: Any,
    *,
    shadow_alpha: int = 145,
    blur_radius: int = 10,
    offset: tuple[int, int] = (0, 4),
) -> Image.Image:
    from PIL import ImageFilter

    sh = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.text((xy[0] + offset[0], xy[1] + offset[1]), text, font=font, fill=(0, 0, 0, shadow_alpha))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1, blur_radius)))
    fd = ImageDraw.Draw(sh)
    fd.text(xy, text, font=font, fill=(255, 255, 255, 255))
    return sh


def _build_rhythm_layers(
    report: YearInReviewReport,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> list[MotionLayer]:
    payload = get_slide_text_payload(report, "rhythm")
    pad = int(60 * s)
    is_vert = h > w * 1.15
    box_w = w - pad * 2
    layers: list[MotionLayer] = []

    f_kick = _get_font("bold", int(19 * s))
    f_head = _get_font("display", int((48 if is_vert else 46) * s))
    f_sub = _get_font("semibold", int(23 * s))

    ov_hd = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(ov_hd)
    cur_y = pad
    hd.text((pad, cur_y), f"{report.year_label.upper()} · RHYTHM", font=f_kick, fill=_hex_rgba(palette["accent"]))
    cur_y += int(30 * s)
    head_lines = wrap_two_lines(hd, payload["heading"], f_head, box_w)
    for line in head_lines[:2]:
        hd.text((pad, cur_y), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        cur_y += int((52 if is_vert else 50) * s)
    hd.text((pad, cur_y + int(4 * s)), _truncate_text(hd, payload["subheading"], f_sub, box_w), font=f_sub, fill=_hex_rgba(palette["muted"]))
    cur_y += int(46 * s)
    ml_hd = _crop_rgba_layer(ov_hd, 0.0, 0.50, "rise_mask")
    if ml_hd:
        layers.append(ml_hd)

    chart_h = max(int(170 * s), int((h - cur_y - pad) * (0.44 if (report.year is not None or report.longest_streak_days >= 3) else 0.90)))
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

    ov_line = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(ov_line).line((pad, base_y + 2, pad + box_w, base_y + 2), fill=_hex_rgba(palette["border"], 140), width=max(1, int(2 * s)))
    ml_ln = _crop_rgba_layer(ov_line, 0.22, 0.35, "fade")
    if ml_ln:
        layers.append(ml_ln)

    for i, cnt in enumerate(report.monthly_counts):
        bh = int((cnt / float(max_m)) * max_bar_h) if cnt > 0 else max(3, int(5 * s))
        bx_i = pad + i * bar_slot + (bar_slot - bar_w) // 2
        bar_cx = bx_i + bar_w / 2.0
        ov_b = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(ov_b)
        if cnt > 0:
            tmp_bar = Image.new("RGB", (w, h), (0, 0, 0))
            draw_vertical_gradient_bar(
                tmp_bar,
                (bx_i, base_y - bh, bx_i + bar_w, base_y),
                str(palette["accent"]) if i == best_m else bar_top_col,
                bar_bot_col,
                int(10 * s),
            )
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle((bx_i, base_y - bh, bx_i + bar_w, base_y), radius=int(10 * s), fill=255)
            ov_b.paste(tmp_bar.convert("RGBA"), (0, 0), mask)
            bd = ImageDraw.Draw(ov_b)
        else:
            bd.rounded_rectangle((bx_i, base_y - bh, bx_i + bar_w, base_y), radius=max(2, int(3 * s)), fill=_hex_rgba(palette["border"], 110))

        if cnt > 0 and (i == best_m or i == first_active_m):
            v_str = f"{cnt:,}"
            vw = bd.textlength(v_str, font=f_bval)
            bd.text((int(round(bar_cx - vw / 2.0)), base_y - bh - val_h - int(4 * s)), v_str, font=f_bval, fill=_hex_rgba(palette["accent"] if i == best_m else palette["ink"]))
        lbl = m_short[i] if is_vert else m_labels[i]
        lw = bd.textlength(lbl, font=f_mlbl)
        bd.text((int(round(bar_cx - lw / 2.0)), base_y + int(10 * s)), lbl, font=f_mlbl, fill=_hex_rgba(palette["ink"] if i == best_m else palette["muted"]))
        ml_b = _crop_rgba_layer(ov_b, 0.25 + i * 0.06, 0.52, "grow_up")
        if ml_b:
            layers.append(ml_b)

    cur_y += chart_h + int(28 * s)

    if report.year is not None and (h - cur_y - pad) > int(120 * s):
        hm_colors = palette["heatmap"]
        cell_area_h = max(36, int((h - cur_y - pad) * (0.48 if report.longest_streak_days >= 3 else 0.72)))
        cell = max(4, min(box_w // 53, cell_area_h // 7) - 2)
        step = cell + max(2, int(2 * s))
        ox = pad + (box_w - 53 * step) // 2
        oy = cur_y + int(22 * s)
        ov_hm = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        hmd = ImageDraw.Draw(ov_hm)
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
                hmd.text((ox + col * step, cur_y), short_months[d.month - 1], font=f_hm, fill=_hex_rgba(palette["muted"]))
            cnt = report.daily_counts.get(d.isoformat(), 0)
            lvl = 0 if cnt <= 0 else (1 if cnt / float(max(1, max_day)) < 0.25 else (2 if cnt / float(max(1, max_day)) < 0.5 else (3 if cnt / float(max(1, max_day)) < 0.8 else 4)))
            hmd.rounded_rectangle((ox + col * step, oy + row * step, ox + col * step + cell, oy + row * step + cell), radius=max(2, cell // 4), fill=_hex_rgba(hm_colors[lvl]))
        ml_hm = _crop_rgba_layer(ov_hm, 1.08, 0.70, "wipe_right")
        if ml_hm:
            layers.append(ml_hm)
        cur_y = oy + 7 * step + int(28 * s)

    if report.longest_streak_days >= 3 and cur_y + int(68 * s) <= h - pad + int(10 * s):
        ov_sk = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        skd = ImageDraw.Draw(ov_sk)
        f_sk = _get_font("display", int(30 * s))
        s_txt = f"{report.longest_streak_days} days in a row"
        sw_t = skd.textlength(s_txt, font=f_sk)
        skd.text((pad + (box_w - sw_t) // 2, cur_y), s_txt, font=f_sk, fill=_hex_rgba(palette["accent"]))
        # Draw dots cleanly on RGB diff pair so we preserve crisp circles with transparent bg
        w_bg = Image.new("RGB", (w, h), (255, 255, 255))
        b_bg = Image.new("RGB", (w, h), (0, 0, 0))
        draw_streak_dots(w_bg, pad, cur_y + int(42 * s), box_w, report.longest_streak_days, str(palette["accent"]), str(palette["muted"]), s)
        draw_streak_dots(b_bg, pad, cur_y + int(42 * s), box_w, report.longest_streak_days, str(palette["accent"]), str(palette["muted"]), s)
        import numpy as np

        wa = np.asarray(w_bg, dtype=np.float32)
        ba = np.asarray(b_bg, dtype=np.float32)
        alpha = np.clip(255.0 - np.mean(wa - ba, axis=2), 0.0, 255.0)
        rgb = np.clip(ba / np.maximum(alpha[..., None] / 255.0, 1e-4), 0.0, 255.0).astype(np.uint8)
        ov_sk.alpha_composite(Image.fromarray(np.dstack([rgb, alpha.astype(np.uint8)]), mode="RGBA"))
        ml_sk = _crop_rgba_layer(ov_sk, 1.55, 0.60, "wipe_right")
        if ml_sk:
            layers.append(ml_sk)

    return layers


def _build_photo_clock_layers(
    report: YearInReviewReport,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
) -> list[MotionLayer]:
    payload = get_slide_text_payload(report, "photo_clock")
    pad = int(60 * s)
    is_vert = h > w * 1.15
    box_w = w - pad * 2
    layers: list[MotionLayer] = []

    f_kick = _get_font("bold", int(19 * s))
    f_head = _get_font("display", int((50 if is_vert else 48) * s))
    f_sub = _get_font("semibold", int(23 * s))

    ov_hd = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(ov_hd)
    cur_y = pad
    hd.text((pad, cur_y), f"{report.year_label.upper()} · PHOTO CLOCK", font=f_kick, fill=_hex_rgba(palette["accent"]))
    cur_y += int(30 * s)
    for line in wrap_two_lines(hd, payload["heading"], f_head, box_w)[:2]:
        hd.text((pad, cur_y), line, font=f_head, fill=_hex_rgba(palette["ink"]))
        cur_y += int((54 if is_vert else 52) * s)
    for line in wrap_two_lines(hd, payload["subheading"], f_sub, box_w)[:2]:
        hd.text((pad, cur_y + int(4 * s)), line, font=f_sub, fill=_hex_rgba(palette["muted"]))
        cur_y += int(30 * s)
    ml_hd = _crop_rgba_layer(ov_hd, 0.0, 0.50, "rise_mask")
    if ml_hd:
        layers.append(ml_hd)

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
        ov_b = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(ov_b).rounded_rectangle((bx, base_y - bh, bx + bw, base_y), radius=max(2, bw // 3), fill=_hex_rgba(col_hex, alpha))
        ml_b = _crop_rgba_layer(ov_b, 0.22 + hr * 0.03, 0.42, "grow_up")
        if ml_b:
            layers.append(ml_b)

    f_ax = _get_font("semibold", int(18 * s))
    ov_ax = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    axd = ImageDraw.Draw(ov_ax)
    for hr_lbl, lbl_txt in ((0, "12 am"), (6, "6 am"), (12, "12 pm"), (18, "6 pm"), (23, "11 pm")):
        ax_x = int(round(pad + (hr_lbl + 0.5) * slot))
        lw = axd.textlength(lbl_txt, font=f_ax)
        clamped_x = max(pad, min(pad + box_w - int(lw), int(round(ax_x - lw * 0.5))))
        axd.text((clamped_x, base_y + int(10 * s)), lbl_txt, font=f_ax, fill=_hex_rgba(palette["muted"]))
    ml_ax = _crop_rgba_layer(ov_ax, 0.90, 0.35, "fade")
    if ml_ax:
        layers.append(ml_ax)

    leg_y = base_y + int(46 * s)
    if pk_hr >= 0:
        ov_leg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(ov_leg)
        leg_txt = f"Your peak · {format_hour_12(pk_hr)} ({hourly[pk_hr]:,})"
        lw_leg = int(ld.textlength(leg_txt, font=f_sub) + 52 * s)
        lx0 = pad + max(0, (box_w - lw_leg) // 2)
        ld.rounded_rectangle((lx0, leg_y + int(10 * s), lx0 + int(28 * s), leg_y + int(18 * s)), radius=4, fill=_hex_rgba(peak_bar))
        ld.text((lx0 + int(38 * s), leg_y), leg_txt, font=f_sub, fill=_hex_rgba(palette["accent"]))
        ml_leg = _crop_rgba_layer(ov_leg, 1.12, 0.40, "pop_spring")
        if ml_leg:
            layers.append(ml_leg)
        leg_y += int(52 * s)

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
        for i, cnt in enumerate(report.weekday_counts):
            bh = int((cnt / float(max_w)) * w_max_bh) if cnt > 0 else int(5 * s)
            bx_i = pad + i * w_slot + (w_slot - w_bw) // 2
            col_h = palette["accent2"] if i == best_w else palette["accent"]
            ov_w = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            wd = ImageDraw.Draw(ov_w)
            wd.rounded_rectangle((bx_i, w_base - bh, bx_i + w_bw, w_base), radius=int(8 * s), fill=_hex_rgba(col_h, 240 if i == best_w else 145))
            lw = wd.textlength(w_names[i], font=f_ax)
            wd.text((bx_i + (w_bw - int(lw)) // 2, w_base + int(8 * s)), w_names[i], font=f_ax, fill=_hex_rgba(palette["ink"] if i == best_w else palette["muted"]))
            ml_w = _crop_rgba_layer(ov_w, 1.28 + i * 0.045, 0.38, "grow_up")
            if ml_w:
                layers.append(ml_w)

    return layers


# ---------------------------------------------------------------------------
# Region-Choreographed Scenes (Remaining 10 Slides)
# ---------------------------------------------------------------------------

def _measure_header_bottom(
    w: int,
    pad: int,
    title: str,
    subtitle: str,
    palette: dict[str, Any],
    s: float,
) -> int:
    """Measure the exact bottom y coordinate produced by ``_draw_header()``."""
    dummy = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    return int(_draw_header(dummy, w, pad, title, subtitle, palette, s))


def _build_person_spotlight_layers(
    report: YearInReviewReport,
    resolver: SlideImageResolver,
    palette: dict[str, Any],
    w: int,
    h: int,
    s: float,
    privacy_mode: bool,
    slide_id: str = "person_spotlight",
) -> tuple[Image.Image, list[MotionLayer]]:
    payload = get_slide_text_payload(report, slide_id, privacy_mode=privacy_mode)
    mids = payload["media_ids"][:6]
    bg_rgb = Image.new("RGB", (w, h), _hex_rgba(palette["bg"])[:3])
    if not mids:
        return bg_rgb, []

    is_vert = h > w * 1.15
    rects = _masonry_rects(len(mids), w, h, gap=2)

    layers: list[MotionLayer] = []
    for idx, (mid, (rx, ry, rw, rh)) in enumerate(zip(mids, rects)):
        im = resolver.load_media_image(mid)
        if im is not None and rw > 0 and rh > 0:
            tile = fit_cover(im, rw, rh, face_boxes=report.face_boxes_by_id.get(int(mid))).convert("RGBA")
            layers.append(
                MotionLayer(
                    image=tile,
                    x=int(rx),
                    y=int(ry),
                    enter_at_s=0.05 + idx * 0.09,
                    enter_dur_s=0.46,
                    motion_kind="pop_spring",
                )
            )

    from PIL import ImageFilter

    tmp_d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    f_big = _get_font("display", int((124 if is_vert else 138) * s))
    f_cnt = _get_font("display", int((66 if is_vert else 68) * s))
    accent_rgba = _hex_rgba(palette["accent"] if palette.get("multi_mood") else "#86EFAC", 255)

    name_txt = _truncate_text(tmp_d, payload["heading"], f_big, w - int(36 * s))
    nw = tmp_d.textlength(name_txt, font=f_big)
    name_y = int(h * (0.48 if is_vert else 0.44))
    ov_n = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(ov_n).text(((w - nw) // 2, name_y + 4), name_txt, font=f_big, fill=(0, 0, 0, 155))
    ov_n = ov_n.filter(ImageFilter.GaussianBlur(radius=10))
    ImageDraw.Draw(ov_n).text(((w - nw) // 2, name_y), name_txt, font=f_big, fill=accent_rgba)
    ml_n = _crop_rgba_layer(ov_n, 0.62, 0.48, "rise_mask")
    if ml_n:
        layers.append(ml_n)

    c_txt = payload["count_label"]
    cw_t = tmp_d.textlength(c_txt, font=f_cnt)
    cnt_y = h - int((112 if is_vert else 104) * s)
    ov_c = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(ov_c).text(((w - cw_t) // 2, cnt_y + 4), c_txt, font=f_cnt, fill=(0, 0, 0, 165))
    ov_c = ov_c.filter(ImageFilter.GaussianBlur(radius=10))
    ImageDraw.Draw(ov_c).text(((w - cw_t) // 2, cnt_y), c_txt, font=f_cnt, fill=accent_rgba)
    ml_c = _crop_rgba_layer(ov_c, 0.86, 0.44, "pop_spring")
    if ml_c:
        layers.append(ml_c)

    return bg_rgb, layers


def _build_region_layers(
    slide_id: str,
    final_rgb: Image.Image,
    report: YearInReviewReport,
    palette: dict[str, Any],
    privacy_mode: bool,
) -> tuple[list[MotionLayer], float | None]:
    w, h = final_rgb.size
    s = _scale_val(w, h)
    is_vert = h > w * 1.15
    is_wide = w >= h * 1.25
    layers: list[MotionLayer] = []
    shake_at: float | None = None

    def _add(rect: tuple[int, int, int, int], t: float, dur: float, kind: str) -> None:
        ml = _slice_region_layer(final_rgb, rect, t, dur, kind)
        if ml is not None:
            layers.append(ml)

    if slide_id == "colour_palette":
        payload = get_slide_text_payload(report, "colour_palette")
        pad = int(60 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        gap = int(20 * s)
        half_g = gap // 2
        avail_w = w - pad * 2
        avail_h = max(140, h - top_y - pad)
        colours = report.top_colours[:5]
        n = max(1, len(colours))
        _add((0, 0, w, max(10, top_y - half_g)), 0.0, 0.48, "rise_mask")
        if not is_vert:
            cw = (avail_w - gap * (n - 1)) // n
            for idx in range(n):
                cx = pad + idx * (cw + gap)
                cur_w = (pad + avail_w - cx) if idx == n - 1 else cw
                _add((0 if idx == 0 else cx - half_g, max(0, top_y - half_g), w if idx == n - 1 else cx + cur_w + half_g, h), 0.22 + idx * 0.11, 0.54, "grow_up")
        elif n <= 2:
            ch = (avail_h - gap * (n - 1)) // n
            for idx in range(n):
                cy = top_y + idx * (ch + gap)
                cur_h = (top_y + avail_h - cy) if idx == n - 1 else ch
                _add((0, max(0, cy - half_g), w, h if idx == n - 1 else cy + cur_h + half_g), 0.22 + idx * 0.14, 0.52, "slide_up")
        elif n == 3:
            h_top = int((avail_h - gap) * 0.38)
            h_bot = avail_h - h_top - gap
            cw2 = (avail_w - gap) // 2
            _add((0, max(0, top_y - half_g), w, top_y + h_top + half_g), 0.22, 0.50, "slide_up")
            _add((0, top_y + h_top + half_g, pad + cw2 + half_g, h), 0.38, 0.50, "grow_up")
            _add((pad + cw2 + half_g, top_y + h_top + half_g, w, h), 0.50, 0.50, "grow_up")
        elif n == 4:
            cw2 = (avail_w - gap) // 2
            ch2 = (avail_h - gap) // 2
            for idx in range(4):
                r_i, c_i = divmod(idx, 2)
                cx = pad + c_i * (cw2 + gap)
                cy = top_y + r_i * (ch2 + gap)
                cur_w = (pad + avail_w - cx) if c_i == 1 else cw2
                cur_h = (top_y + avail_h - cy) if r_i == 1 else ch2
                _add((0 if c_i == 0 else cx - half_g, max(0, cy - half_g), w if c_i == 1 else cx + cur_w + half_g, h if r_i == 1 else cy + cur_h + half_g), 0.22 + idx * 0.11, 0.50, "pop_spring")
        else:
            h_top = int((avail_h - gap * 2) * 0.30)
            rem_h = avail_h - h_top - gap
            ch2 = (rem_h - gap) // 2
            cw2 = (avail_w - gap) // 2
            _add((0, max(0, top_y - half_g), w, top_y + h_top + half_g), 0.22, 0.48, "slide_up")
            for idx in range(4):
                r_i, c_i = divmod(idx, 2)
                cx = pad + c_i * (cw2 + gap)
                cy = top_y + h_top + gap + r_i * (ch2 + gap)
                cur_w = (pad + avail_w - cx) if c_i == 1 else cw2
                cur_h = (top_y + avail_h - cy) if r_i == 1 else ch2
                _add((0 if c_i == 0 else cx - half_g, cy - half_g, w if c_i == 1 else cx + cur_w + half_g, h if r_i == 1 else cy + cur_h + half_g), 0.36 + idx * 0.10, 0.48, "pop_spring")

    elif slide_id == "favourites":
        payload = get_slide_text_payload(report, "favourites")
        pad = int(58 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], payload["subheading"], palette, s)
        gap = int(18 * s)
        half_g = gap // 2
        avail_w = w - pad * 2
        avail_h = max(140, h - top_y - pad)
        n = max(1, min(6, len(payload["media_ids"])))
        cols, rows = ((2, 3) if is_vert else (3, 2)) if n >= 6 else ((2, 2) if n >= 4 else ((1, n) if is_vert else (n, 1)))
        cw = (avail_w - gap * (cols - 1)) // max(1, cols)
        ch = (avail_h - gap * (rows - 1)) // max(1, rows)
        _add((0, 0, w, max(10, top_y - half_g)), 0.0, 0.48, "rise_mask")
        for idx in range(min(cols * rows, n)):
            r_i, c_i = divmod(idx, cols)
            cx = pad + c_i * (cw + gap)
            cy = top_y + r_i * (ch + gap)
            _add((0 if c_i == 0 else cx - half_g, max(0, cy - half_g), w if c_i == cols - 1 else cx + cw + half_g, h if r_i == rows - 1 else cy + ch + half_g), 0.22 + (r_i + c_i) * 0.11, 0.48, "pop_spring")

    elif slide_id == "top_subjects":
        payload = get_slide_text_payload(report, "top_subjects")
        pad = int(60 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        gap = int(20 * s)
        half_g = gap // 2
        avail_w = w - pad * 2
        avail_h = h - top_y - pad
        n = max(1, min(4, len(payload["subjects"])))
        cols, rows = (1, 1) if n == 1 else (((1, 2) if is_vert else (2, 1)) if n == 2 else (((1, 3) if is_vert else (3, 1)) if n == 3 else (2, 2)))
        cw = (avail_w - gap * (cols - 1)) // cols
        ch = (avail_h - gap * (rows - 1)) // rows
        _add((0, 0, w, max(10, top_y - half_g)), 0.0, 0.46, "rise_mask")
        for idx in range(n):
            r_i, c_i = divmod(idx, cols)
            cx = pad + c_i * (cw + gap)
            cy = top_y + r_i * (ch + gap)
            _add((0 if c_i == 0 else cx - half_g, max(0, cy - half_g), w if c_i == cols - 1 else cx + cw + half_g, h if r_i == rows - 1 else cy + ch + half_g), 0.18 + (r_i + c_i) * 0.11, 0.46, "pop_spring")

    elif slide_id == "highlights":
        payload = get_slide_text_payload(report, "highlights")
        pad = int(56 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        gap = int(16 * s)
        half_g = gap // 2
        avail_w = w - pad * 2
        avail_h = h - top_y - pad
        n = max(1, min(9, len(report.highlights)))
        if w >= h * 1.2:
            cols, rows, hero_top = (4, 2, False) if n >= 8 else ((3, 2, False) if n >= 6 else ((2, 2, False) if n >= 4 else (n, 1, False)))
        elif h > w * 1.45:
            cols, rows, hero_top = (2, 4, False) if n >= 8 else ((2, 3, True) if n == 7 else ((2, 3, False) if n >= 6 else ((2, 2, False) if n >= 4 else (1, n, False))))
        else:
            cols, rows, hero_top = (3, 3, False) if n >= 9 else ((3, 2, True) if n >= 7 else ((3, 2, False) if n >= 6 else ((2, 2, False) if n >= 4 else (1, n, False))))
        _add((0, 0, w, max(10, top_y - half_g)), 0.0, 0.46, "rise_mask")
        grid_top = top_y
        grid_h = avail_h
        if hero_top:
            hero_h = int(avail_h * 0.34)
            _add((0, max(0, top_y - half_g), w, top_y + hero_h + half_g), 0.18, 0.48, "pop_spring")
            grid_top = top_y + hero_h + gap
            grid_h = avail_h - hero_h - gap
        cw = (avail_w - gap * (cols - 1)) // max(1, cols)
        ch = (grid_h - gap * (rows - 1)) // max(1, rows)
        grid_count = min(cols * rows, n - (1 if hero_top else 0))
        for idx in range(grid_count):
            r_i, c_i = divmod(idx, cols)
            cx = pad + c_i * (cw + gap)
            cy = grid_top + r_i * (ch + gap)
            _add((0 if c_i == 0 else cx - half_g, max(0, cy - half_g), w if c_i == cols - 1 else cx + cw + half_g, h if r_i == rows - 1 else cy + ch + half_g), 0.22 + (r_i + c_i) * 0.08, 0.44, "pop_spring")

    elif slide_id == "biggest_day":
        payload = get_slide_text_payload(report, "biggest_day", privacy_mode=privacy_mode)
        pad = int(64 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        grid_y = top_y + int(106 * s)
        gap = int(20 * s)
        half_g = gap // 2
        avail_w = w - pad * 2
        avail_h = h - grid_y - pad
        n = max(1, min(4, len(report.biggest_day.sample_media_ids) if report.biggest_day else 1))
        cols = 2 if n > 1 else 1
        rows = 2 if n > 2 else 1
        cw = (avail_w - gap * (cols - 1)) // cols
        ch = (avail_h - gap * (rows - 1)) // rows
        _add((0, 0, w, max(10, grid_y - half_g)), 0.0, 0.48, "rise_mask")
        for idx in range(n):
            r_i, c_i = divmod(idx, cols)
            cx = pad + c_i * (cw + gap)
            cy = grid_y + r_i * (ch + gap)
            _add((0 if c_i == 0 else cx - half_g, max(0, cy - half_g), w if c_i == cols - 1 else cx + cw + half_g, h if r_i == rows - 1 else cy + ch + half_g), 0.24 + (r_i + c_i) * 0.12, 0.48, "pop_spring")

    elif slide_id == "places_trips":
        payload = get_slide_text_payload(report, "places_trips", privacy_mode=privacy_mode)
        pad = int(60 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], payload["summary"], palette, s)
        gap_col = int(32 * s)
        half_g = gap_col // 2
        has_furthest = bool(payload["furthest"])
        foot_h = int(64 * s) if has_furthest else 0
        avail_w = w - pad * 2
        avail_h = max(160, h - top_y - pad - foot_h)
        has_places = bool(payload["places"][:5])
        has_trips = bool(payload["trips"][:4])
        foot_y = (h - pad - int(48 * s) - int(10 * s)) if has_furthest else h
        _add((0, 0, w, max(10, top_y - int(8 * s))), 0.0, 0.46, "rise_mask")
        if is_vert and has_places and has_trips:
            p_area_h = max(int(100 * s), int(avail_h * 0.36) - int(40 * s))
            p_step = max(int(52 * s), min(int(112 * s), p_area_h // max(1, len(payload["places"][:5]))))
            split_y = top_y + int(38 * s) + p_step * len(payload["places"][:5]) + int(4 * s)
            _add((0, top_y - int(6 * s), w, split_y), 0.26, 0.50, "slide_right")
            _add((0, split_y, w, foot_y), 0.46, 0.52, "slide_left")
        elif has_places and has_trips:
            places_w = int((avail_w - gap_col) * 0.41)
            split_x = pad + places_w + half_g
            _add((0, top_y - int(6 * s), split_x, foot_y), 0.26, 0.50, "slide_right")
            _add((split_x, top_y - int(6 * s), w, foot_y), 0.46, 0.52, "slide_left")
        else:
            _add((0, top_y - int(6 * s), w, foot_y), 0.26, 0.52, "slide_up")
        if has_furthest:
            _add((0, foot_y, w, h), 0.88, 0.42, "pop_spring")

    elif slide_id == "first_last":
        payload = get_slide_text_payload(report, "first_last", privacy_mode=privacy_mode)
        pad = int(64 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        gap = int(32 * s)
        half_g = gap // 2
        _add((0, 0, w, max(10, top_y - half_g)), 0.0, 0.46, "rise_mask")
        if is_vert:
            avail_h = h - top_y - pad
            ch = (avail_h - gap) // 2
            mid_y = top_y + ch + half_g
            _add((0, max(0, top_y - half_g), w, mid_y), 0.28, 0.50, "slide_right")
            _add((0, mid_y, w, h), 0.54, 0.50, "slide_left")
        else:
            cw = (w - pad * 2 - gap) // 2
            mid_x = pad + cw + half_g
            _add((0, max(0, top_y - half_g), mid_x, h), 0.28, 0.50, "slide_right")
            _add((mid_x, max(0, top_y - half_g), w, h), 0.54, 0.50, "slide_left")

    elif slide_id == "personality":
        payload = get_slide_text_payload(report, "personality")
        pad = int(64 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        box_w = w - pad * 2
        avail_h = h - top_y - pad
        showcase_ids = [hp.media_id for hp in report.highlights[:3]]
        _add((0, 0, w, max(10, top_y - int(8 * s))), 0.0, 0.46, "rise_mask")
        if is_wide and showcase_ids:
            left_w = int(box_w * 0.58)
            split_x = pad + left_w + int(14 * s)
            _add((0, top_y - int(6 * s), split_x, h), 0.26, 0.52, "pop_spring")
            _add((split_x, top_y - int(6 * s), w, h), 0.48, 0.52, "slide_left")
        elif showcase_ids:
            card_h = int(avail_h * 0.64)
            split_y = top_y + card_h + int(10 * s)
            _add((0, top_y - int(6 * s), w, split_y), 0.26, 0.52, "pop_spring")
            _add((0, split_y, w, h), 0.50, 0.50, "slide_up")
        else:
            _add((0, top_y - int(6 * s), w, h), 0.26, 0.52, "pop_spring")
        shake_at = 0.62

    elif slide_id == "camera_dna":
        payload = get_slide_text_payload(report, "camera_dna")
        pad = int(64 * s)
        top_y = _measure_header_bottom(w, pad, payload["heading"], report.year_label, palette, s)
        hl_ids = [hl.media_id for hl in report.highlights[: (3 if is_vert else 2)]]
        show_side = is_wide and bool(hl_ids)
        total_box_w = w - pad * 2
        _add((0, 0, w, max(10, top_y - int(8 * s))), 0.0, 0.46, "rise_mask")
        if show_side:
            box_w = int(total_box_w * 0.64)
            split_x = pad + box_w + int(14 * s)
            _add((0, top_y - int(6 * s), split_x, h), 0.26, 0.52, "slide_right")
            _add((split_x, top_y - int(6 * s), w, h), 0.46, 0.52, "slide_left")
        elif is_vert and hl_ids:
            avail_h = max(160, h - top_y - pad)
            strip_reserve = int(avail_h * 0.27)
            split_y = h - pad - strip_reserve - int(8 * s)
            _add((0, top_y - int(6 * s), w, split_y), 0.26, 0.52, "slide_up")
            _add((0, split_y, w, h), 0.48, 0.50, "slide_up")
        else:
            _add((0, top_y - int(6 * s), w, h), 0.26, 0.52, "slide_up")

    elif slide_id == "summary_card":
        card_h = int(h * (0.68 if is_vert else 0.72))
        cy = (h - card_h) // 2 - int(18 * s)
        split_y = min(h - 10, cy + card_h + int(10 * s))
        _add((0, 0, w, split_y), 0.10, 0.62, "pop_spring")
        _add((0, split_y, w, h), 0.72, 0.48, "rise_mask")

    else:
        _add((0, 0, w, h), 0.0, 0.50, "slide_up")

    return layers, shake_at


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------

def build_slide_scene(
    report: YearInReviewReport,
    slide_id: str,
    *,
    resolver: SlideImageResolver | None = None,
    repo: Any | None = None,
    palette_id: str = "vibrant_recap",
    aspect_id: str = "widescreen",
    target_size: tuple[int, int] | None = None,
    privacy_mode: bool = False,
    base_duration_s: float | None = None,
) -> SlideScene:
    """Build a complete motion-graphics ``SlideScene`` for video or HTML5 export."""
    res = resolver if resolver is not None else SlideImageResolver(repo, report)
    base_palette = REVIEW_PALETTES.get(palette_id, REVIEW_PALETTES["vibrant_recap"])
    palette = resolve_slide_palette(base_palette, slide_id)
    aspect = REVIEW_ASPECTS.get(aspect_id, REVIEW_ASPECTS["widescreen"])
    nat_w, nat_h = aspect["export_size"]
    nat_s = _scale_val(nat_w, nat_h)

    final_nat = render_review_slide(
        report,
        slide_id,
        resolver=res,
        repo=repo,
        palette_id=palette_id,
        aspect_id=aspect_id,
        preview=False,
        privacy_mode=privacy_mode,
    )
    bg_nat = render_review_slide_backdrop(
        report,
        slide_id,
        palette_id=palette_id,
        aspect_id=aspect_id,
        preview=False,
        include_watermark=(slide_id != "cover"),
    )

    shake_at: float | None = None
    layers: list[MotionLayer] = []
    if slide_id == "cover":
        layers = _build_cover_layers(report, res, palette, nat_w, nat_h, nat_s, privacy_mode)
    elif slide_id == "people":
        layers = _build_people_layers(report, res, palette, nat_w, nat_h, nat_s, privacy_mode)
    elif slide_id == "core_memories":
        layers = _build_core_memories_layers(report, res, palette, nat_w, nat_h, nat_s, privacy_mode)
    elif slide_id == "selfies":
        bg_nat, layers = _build_selfies_layers(report, res, palette, nat_w, nat_h, nat_s)
    elif slide_id == "rhythm":
        layers = _build_rhythm_layers(report, palette, nat_w, nat_h, nat_s)
    elif slide_id == "photo_clock":
        layers = _build_photo_clock_layers(report, palette, nat_w, nat_h, nat_s)
    elif slide_id in ("person_spotlight", "person_spotlight_2", "subject_spotlight"):
        bg_nat, layers = _build_person_spotlight_layers(report, res, palette, nat_w, nat_h, nat_s, privacy_mode, slide_id=slide_id)
    else:
        layers, shake_at = _build_region_layers(slide_id, final_nat, report, palette, privacy_mode)

    if not layers:
        layers, shake_at = _build_region_layers(slide_id, final_nat, report, palette, privacy_mode)

    # Scale cleanly to target_size if requested
    out_w, out_h = target_size if target_size is not None else (nat_w, nat_h)
    if (out_w, out_h) != (nat_w, nat_h):
        sx = out_w / float(nat_w)
        sy = out_h / float(nat_h)
        bg_out = bg_nat.resize((out_w, out_h), Image.Resampling.LANCZOS)
        final_out = final_nat.resize((out_w, out_h), Image.Resampling.LANCZOS)
        scaled_layers: list[MotionLayer] = []
        for ml in layers:
            lw = max(1, int(round(ml.image.width * sx)))
            lh = max(1, int(round(ml.image.height * sy)))
            scaled_layers.append(
                MotionLayer(
                    image=ml.image.resize((lw, lh), Image.Resampling.LANCZOS),
                    x=int(round(ml.x * sx)),
                    y=int(round(ml.y * sy)),
                    enter_at_s=ml.enter_at_s,
                    enter_dur_s=ml.enter_dur_s,
                    motion_kind=ml.motion_kind,
                    origin_x=int(round(ml.origin_x * sx)) if ml.origin_x is not None else None,
                    origin_y=int(round(ml.origin_y * sy)) if ml.origin_y is not None else None,
                    start_angle=ml.start_angle,
                )
            )
        layers = scaled_layers
    else:
        bg_out = bg_nat
        final_out = final_nat

    all_titles = {sp.slide_id: sp.title for sp in build_slide_specs(report, privacy_mode=privacy_mode)}
    title = all_titles.get(slide_id, slide_id.replace("_", " ").title())
    dur = (
        max(1.2, float(base_duration_s))
        if base_duration_s is not None
        else SLIDE_DURATION_DEFAULTS.get(slide_id, 3.8)
    )
    return SlideScene(
        slide_id=slide_id,
        title=title,
        width=out_w,
        height=out_h,
        duration_s=dur,
        bg_rgb=bg_out.convert("RGB"),
        final_rgb=final_out.convert("RGB"),
        layers=layers,
        shake_at_s=shake_at,
    )
