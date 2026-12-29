"""
Qt-Free Photo Movie / Motion Reel Rendering Engine.

Creates smooth HD photo movies and single-photo motion clips using sub-pixel
Ken Burns pan/zoom trajectories (face-aware framing), linear-light cross-fades,
optional Ambient Backdrop framing, clean Outfit typography title cards and
date/place captions, and H.264 MP4 export via FFmpeg (with optional AAC music
muxing and automatic ``cv2.VideoWriter`` fallback) plus animated GIF / WebP.

Strictly Qt-free; ``cv2`` is imported strictly function-local so cold boot never
loads OpenCV.
"""

from __future__ import annotations

import math
import os
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from src.imaging.year_in_review_video import (
    _find_ffmpeg,
    _open_ffmpeg_writer,
    linear_light_crossfade,
)

ASPECT_RATIOS: dict[str, tuple[str, int, int]] = {
    "widescreen": ("Widescreen (16:9)", 16, 9),
    "vertical": ("Vertical (9:16)", 9, 16),
    "square": ("Square (1:1)", 1, 1),
    "original": ("Match Photo", 0, 0),
}

MOTION_STYLES: dict[str, str] = {
    "ken_burns": "Ken Burns (Auto)",
    "push_in": "Slow Push-In",
    "pan_drift": "Gentle Pan",
    "static": "Still Frame",
}

TRANSITION_STYLES: dict[str, str] = {
    "crossfade": "Smooth Crossfade",
    "dip_black": "Dip to Black",
    "slide": "Smooth Slide",
    "cut": "Cut",
}

FIT_MODES: dict[str, str] = {
    "fill": "Smart Fill (Crop)",
    "ambient": "Ambient Backdrop (No Crop)",
}

TITLE_CARD_DURATION_S = 2.2
OPEN_FADE_S = 0.45
CLOSE_FADE_S = 0.65
_FILL_OVERSCAN = 1.20
_CINEMA_CHARCOAL_BGR = (16, 12, 10)  # #0A0C10 in BGR


@dataclass
class PhotoMovieClip:
    """Input descriptor for one photo clip inside a Photo Movie timeline."""

    path: Path | None = None
    image_bgr: np.ndarray | None = None
    date_label: str = ""
    location_label: str = ""
    caption: str = ""
    focus_xy: tuple[float, float] | None = None
    face_boxes: Sequence[tuple[int, int, int, int]] | None = None

    def display_caption(self) -> str:
        if self.caption.strip():
            return self.caption.strip()
        parts = [p.strip() for p in (self.location_label, self.date_label) if p and p.strip()]
        return " · ".join(parts)


@dataclass
class PhotoMovieConfig:
    """Canonical settings shared between live preview playback and final export."""

    aspect: str = "widescreen"
    max_long_edge: int = 1920
    fps: int = 30
    clip_duration_s: float = 4.0
    transition_s: float = 0.7
    transition_style: str = "crossfade"
    motion_style: str = "ken_burns"
    fit_mode: str = "fill"
    motion_intensity: float = 0.55
    title_text: str = ""
    subtitle_text: str = ""
    show_captions: bool = False
    music_path: Path | None = None


@dataclass
class PreparedMovieClip:
    """Pre-scaled image layers and cached caption overlay for real-time rendering."""

    source_bgr: np.ndarray
    focus_xy: tuple[float, float]
    fit_mode: str
    ambient_bg_bgr: np.ndarray | None = None
    inset_bgr: np.ndarray | None = None
    caption_text: str = ""
    caption_bgra: np.ndarray | None = None
    thumb_bgr: np.ndarray | None = None
    title_bg_bgr: np.ndarray | None = None


def _smoothstep(t: float) -> float:
    c = max(0.0, min(1.0, float(t)))
    return c * c * (3.0 - 2.0 * c)


def _cinema_ease(t: float) -> float:
    c = max(0.0, min(1.0, float(t)))
    return 0.85 * c + 0.15 * _smoothstep(c)


def _resolve_outfit_font_path() -> Path | None:
    try:
        from src.utils.paths import get_bundle_dir

        cand = get_bundle_dir() / "assets" / "fonts" / "Outfit.ttf"
        if cand.is_file():
            return cand
    except Exception:
        pass
    cand_local = Path(__file__).resolve().parent.parent.parent / "assets" / "fonts" / "Outfit.ttf"
    return cand_local if cand_local.is_file() else None


def _load_font(size_px: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    sz = max(10, int(size_px))
    fp = _resolve_outfit_font_path()
    if fp is not None:
        try:
            font = ImageFont.truetype(str(fp), sz)
            if bold and hasattr(font, "set_variation_by_axes"):
                try:
                    font.set_variation_by_axes([700])
                except Exception:
                    pass
            return font
        except Exception:
            pass
    for win_name in ("segoeuib.ttf" if bold else "segoeui.ttf", "arialbd.ttf" if bold else "arial.ttf"):
        try:
            return ImageFont.truetype(win_name, sz)
        except Exception:
            continue
    return ImageFont.load_default()


def _normalize_bgr(img: np.ndarray) -> np.ndarray:
    import cv2

    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def _load_clip_bgr(clip: PhotoMovieClip) -> np.ndarray | None:
    if clip.image_bgr is not None and clip.image_bgr.size > 0:
        return _normalize_bgr(clip.image_bgr)
    if clip.path is None:
        return None
    p = Path(clip.path)
    if not p.is_file():
        return None
    try:
        with Image.open(str(p)) as im:
            im = ImageOps.exif_transpose(im)
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        import cv2

        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:
        try:
            from src.imaging.creative_effects import load_bgr_exif_safe

            loaded = load_bgr_exif_safe(p)
            return _normalize_bgr(loaded) if loaded is not None else None
        except Exception:
            return None


def compute_movie_dimensions(
    aspect: str,
    first_size: tuple[int, int],
    max_long_edge: int = 1920,
) -> tuple[int, int]:
    """Compute even ``(width, height)`` >= ``(16, 16)`` matching ``aspect`` capped at ``max_long_edge``."""
    long_edge = max(64, int(max_long_edge))
    _, rw, rh = ASPECT_RATIOS.get(aspect, ASPECT_RATIOS["widescreen"])
    if rw <= 0 or rh <= 0:
        sw, sh = max(1, int(first_size[0])), max(1, int(first_size[1]))
        scale = min(1.0, float(long_edge) / float(max(sw, sh)))
        tw = int(round(sw * scale))
        th = int(round(sh * scale))
    elif rw >= rh:
        tw = long_edge
        th = int(round(long_edge * (float(rh) / float(rw))))
    else:
        th = long_edge
        tw = int(round(long_edge * (float(rw) / float(rh))))
    tw = max(16, tw & ~1)
    th = max(16, th & ~1)
    return tw, th


def estimate_focus_point(
    image_bgr: np.ndarray,
    face_boxes: Sequence[tuple[int, int, int, int]] | None = None,
) -> tuple[float, float]:
    """Return normalized ``(cx, cy)`` focus anchor biased toward detected faces."""
    if image_bgr is None or image_bgr.size == 0:
        return (0.5, 0.46)
    h, w = image_bgr.shape[:2]
    boxes = list(face_boxes) if face_boxes else []
    if not boxes and face_boxes is None:
        try:
            import cv2

            cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            clf = cv2.CascadeClassifier(cascade_path)
            gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
            scale = max(1.0, max(h, w) / 480.0)
            if scale > 1.05:
                small = cv2.resize(
                    gray,
                    (max(16, int(round(w / scale))), max(16, int(round(h / scale)))),
                    interpolation=cv2.INTER_AREA,
                )
            else:
                small = gray
            raw = clf.detectMultiScale(small, scaleFactor=1.12, minNeighbors=4, minSize=(22, 22))
            for rx, ry, rw, rh in raw:
                boxes.append(
                    (
                        int(round(rx * scale)),
                        int(round(ry * scale)),
                        int(round(rw * scale)),
                        int(round(rh * scale)),
                    )
                )
        except Exception:
            boxes = []

    if boxes:
        total_area = 0.0
        sum_x = 0.0
        sum_y = 0.0
        for bx, by, bw, bh in boxes:
            area = max(1.0, float(bw * bh))
            sum_x += (float(bx) + float(bw) * 0.5) * area
            sum_y += (float(by) + float(bh) * 0.5) * area
            total_area += area
        if total_area > 0.0:
            cx = (sum_x / total_area) / float(max(1, w))
            cy = (sum_y / total_area) / float(max(1, h))
            return (max(0.15, min(0.85, cx)), max(0.15, min(0.85, cy)))
    return (0.5, 0.46)


def _scale_cover(cv2_mod: Any, img_bgr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    sh, sw = img_bgr.shape[:2]
    scale = max(float(target_w) / float(max(1, sw)), float(target_h) / float(max(1, sh)))
    nw = max(target_w, int(round(sw * scale)))
    nh = max(target_h, int(round(sh * scale)))
    interp = cv2_mod.INTER_AREA if scale < 1.0 else cv2_mod.INTER_LINEAR
    resized = cv2_mod.resize(img_bgr, (nw, nh), interpolation=interp)
    x0 = max(0, (nw - target_w) // 2)
    y0 = max(0, (nh - target_h) // 2)
    return np.ascontiguousarray(resized[y0 : y0 + target_h, x0 : x0 + target_w])


def _scale_contain(
    cv2_mod: Any, img_bgr: np.ndarray, max_w: int, max_h: int
) -> np.ndarray:
    sh, sw = img_bgr.shape[:2]
    scale = min(float(max_w) / float(max(1, sw)), float(max_h) / float(max(1, sh)))
    nw = max(2, int(round(sw * scale)))
    nh = max(2, int(round(sh * scale)))
    interp = cv2_mod.INTER_AREA if scale < 1.0 else cv2_mod.INTER_LINEAR
    return np.ascontiguousarray(cv2_mod.resize(img_bgr, (nw, nh), interpolation=interp))


def _build_ambient_backdrop(cv2_mod: Any, img_bgr: np.ndarray, tw: int, th: int) -> np.ndarray:
    cover = _scale_cover(cv2_mod, img_bgr, tw, th)
    small_w = max(16, tw // 8)
    small_h = max(16, th // 8)
    small = cv2_mod.resize(cover, (small_w, small_h), interpolation=cv2_mod.INTER_AREA)
    blurred = cv2_mod.GaussianBlur(small, (0, 0), sigmaX=max(2.0, small_w * 0.06))
    up = cv2_mod.resize(blurred, (tw, th), interpolation=cv2_mod.INTER_LINEAR)
    darkened = (up.astype(np.float32) * 0.44).clip(0.0, 255.0).astype(np.uint8)
    return np.ascontiguousarray(darkened)


def _render_caption_overlay_bgra(text: str, tw: int, th: int) -> np.ndarray | None:
    label = (text or "").strip()
    if not label:
        return None
    import cv2

    band_h = max(48, int(round(th * 0.16)))
    img = Image.new("RGBA", (tw, band_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for y in range(band_h):
        frac = y / float(max(1, band_h - 1))
        alpha = int(round(165.0 * (frac * frac)))
        draw.line([(0, y), (tw, y)], fill=(8, 10, 14, alpha))

    font_sz = max(13, int(round(min(tw, th) * 0.036)))
    font = _load_font(font_sz, bold=False)
    margin_x = max(16, int(round(tw * 0.04)))
    margin_b = max(12, int(round(th * 0.032)))
    max_text_w = max(40, tw - margin_x * 2)

    shown = label
    while len(shown) > 4:
        bbox = draw.textbbox((0, 0), shown, font=font)
        if (bbox[2] - bbox[0]) <= max_text_w:
            break
        shown = shown[:-2].rstrip() + "…"

    bbox = draw.textbbox((0, 0), shown, font=font)
    text_h = bbox[3] - bbox[1]
    ty = max(4, band_h - margin_b - text_h)
    draw.text((margin_x + 1, ty + 1), shown, font=font, fill=(0, 0, 0, 150))
    draw.text((margin_x, ty), shown, font=font, fill=(248, 250, 252, 240))
    rgba = np.asarray(img, dtype=np.uint8)
    return np.ascontiguousarray(cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))


def _composite_bottom_overlay(dst_bgr: np.ndarray, overlay_bgra: np.ndarray, opacity: float = 1.0) -> None:
    op = max(0.0, min(1.0, float(opacity)))
    if op <= 0.005:
        return
    dh, dw = dst_bgr.shape[:2]
    oh, ow = overlay_bgra.shape[:2]
    if ow != dw or oh > dh:
        return
    y0 = dh - oh
    roi = dst_bgr[y0:dh, 0:dw]
    alpha = (overlay_bgra[:, :, 3:4].astype(np.float32) * op).astype(np.uint16)
    inv_a = 255 - alpha
    blended = (overlay_bgra[:, :, :3].astype(np.uint16) * alpha + roi.astype(np.uint16) * inv_a) // 255
    dst_bgr[y0:dh, 0:dw] = blended.astype(np.uint8)


def prepare_movie_clip(
    clip: PhotoMovieClip,
    target_size: tuple[int, int],
    *,
    fit_mode: str = "fill",
    show_captions: bool = False,
) -> PreparedMovieClip:
    """Load and pre-scale a single ``PhotoMovieClip`` for smooth preview and export."""
    import cv2

    tw, th = max(16, int(target_size[0])), max(16, int(target_size[1]))
    raw_bgr = _load_clip_bgr(clip)
    if raw_bgr is None:
        raw_bgr = np.full((th, tw, 3), _CINEMA_CHARCOAL_BGR, dtype=np.uint8)

    focus = clip.focus_xy
    if focus is None:
        focus = estimate_focus_point(raw_bgr, face_boxes=clip.face_boxes)
    focus = (max(0.15, min(0.85, float(focus[0]))), max(0.15, min(0.85, float(focus[1]))))

    eff_fit = "ambient" if fit_mode == "ambient" else "fill"
    ov_w = max(tw + 4, int(round(tw * _FILL_OVERSCAN)))
    ov_h = max(th + 4, int(round(th * _FILL_OVERSCAN)))
    source_bgr = _scale_cover(cv2, raw_bgr, ov_w, ov_h)

    ambient_bg_bgr: np.ndarray | None = None
    inset_bgr: np.ndarray | None = None
    if eff_fit == "ambient":
        ambient_bg_bgr = _build_ambient_backdrop(cv2, raw_bgr, tw, th)
        inset_bgr = _scale_contain(cv2, raw_bgr, int(round(tw * 0.90)), int(round(th * 0.90)))

    caption_text = clip.display_caption() if show_captions else ""
    caption_bgra = _render_caption_overlay_bgra(caption_text, tw, th) if caption_text else None
    thumb_bgr = _scale_cover(cv2, raw_bgr, 96, 60)

    return PreparedMovieClip(
        source_bgr=source_bgr,
        focus_xy=focus,
        fit_mode=eff_fit,
        ambient_bg_bgr=ambient_bg_bgr,
        inset_bgr=inset_bgr,
        caption_text=caption_text,
        caption_bgra=caption_bgra,
        thumb_bgr=thumb_bgr,
        title_bg_bgr=_build_ambient_backdrop(cv2, raw_bgr, tw, th),
    )


def _resolve_clip_motion(motion_style: str, clip_index: int) -> str:
    style = (motion_style or "ken_burns").lower()
    if style == "ken_burns":
        return ("zoom_in", "pan_lr", "zoom_out", "pan_rl")[clip_index % 4]
    if style == "push_in":
        return "zoom_in"
    if style == "pan_drift":
        return "pan_lr" if (clip_index % 2 == 0) else "pan_rl"
    return "static"


def _warp_fill_frame(
    cv2_mod: Any,
    src_bgr: np.ndarray,
    tw: int,
    th: int,
    zoom: float,
    pan_x: float,
    pan_y: float,
    focus_xy: tuple[float, float],
) -> np.ndarray:
    """
    Sub-pixel crop/zoom warp from overscanned ``src_bgr`` into ``(tw, th)``.

    ``zoom >= 1.0`` where ``1.0`` matches the exact canvas height/width inside the
    overscanned buffer; ``pan_x`` / ``pan_y`` are normalized shifts in ``[-1, 1]``
    bounded strictly inside the available overscan margin so no borders show.
    """
    sh, sw = src_bgr.shape[:2]
    win_w = float(tw) / max(1.0, float(zoom))
    win_h = float(th) / max(1.0, float(zoom))

    max_cx_off = max(0.0, (float(sw) - win_w) * 0.5)
    max_cy_off = max(0.0, (float(sh) - win_h) * 0.5)

    # Bias base center slightly toward detected face focus point
    base_cx = float(sw) * 0.5 + (focus_xy[0] - 0.5) * max_cx_off * 0.9
    base_cy = float(sh) * 0.5 + (focus_xy[1] - 0.5) * max_cy_off * 0.9

    cx = max(win_w * 0.5, min(float(sw) - win_w * 0.5, base_cx + pan_x * max_cx_off))
    cy = max(win_h * 0.5, min(float(sh) - win_h * 0.5, base_cy + pan_y * max_cy_off))

    scale = float(tw) / win_w
    tx = (float(tw) * 0.5) - cx * scale
    ty = (float(th) * 0.5) - cy * scale
    mat = np.array([[scale, 0.0, tx], [0.0, scale, ty]], dtype=np.float32)
    return cv2_mod.warpAffine(
        src_bgr,
        mat,
        (tw, th),
        flags=cv2_mod.INTER_LINEAR,
        borderMode=cv2_mod.BORDER_REPLICATE,
    )


def render_movie_clip_frame(
    prep: PreparedMovieClip,
    t: float,
    target_size: tuple[int, int],
    *,
    motion_style: str = "ken_burns",
    clip_index: int = 0,
    intensity: float = 0.55,
) -> np.ndarray:
    """Render one frame for ``prep`` at normalized progress ``t`` in ``[0, 1]``."""
    import cv2

    tw, th = int(target_size[0]), int(target_size[1])
    amp = max(0.0, min(1.0, float(intensity)))
    p = _cinema_ease(t)
    mode = _resolve_clip_motion(motion_style, clip_index)

    if mode == "static" or amp <= 0.005:
        zoom = 1.0
        pan_x = 0.0
        pan_y = 0.0
    elif mode == "zoom_in":
        zoom = 1.0 + 0.14 * amp * p
        pan_x = 0.0
        pan_y = -0.10 * amp * p
    elif mode == "zoom_out":
        zoom = 1.0 + 0.14 * amp * (1.0 - p)
        pan_x = 0.0
        pan_y = 0.08 * amp * (1.0 - p)
    elif mode == "pan_lr":
        zoom = 1.0 + 0.06 * amp
        pan_x = (-0.65 + 1.30 * p) * amp
        pan_y = 0.0
    else:  # pan_rl
        zoom = 1.0 + 0.06 * amp
        pan_x = (0.65 - 1.30 * p) * amp
        pan_y = 0.0

    if prep.fit_mode == "ambient" and prep.ambient_bg_bgr is not None and prep.inset_bgr is not None:
        frame = prep.ambient_bg_bgr.copy()
        ih, iw = prep.inset_bgr.shape[:2]
        inset_zoom = 1.0 + (zoom - 1.0) * 0.45
        cx = tw * 0.5 + pan_x * (tw * 0.015)
        cy = th * 0.5 + pan_y * (th * 0.015)
        scx, scy = iw * 0.5, ih * 0.5
        half_w = iw * inset_zoom * 0.5
        half_h = ih * inset_zoom * 0.5
        x0 = max(0, int(math.floor(cx - half_w)))
        y0 = max(0, int(math.floor(cy - half_h)))
        x1 = min(tw, int(math.ceil(cx + half_w)))
        y1 = min(th, int(math.ceil(cy + half_h)))
        if x1 > x0 and y1 > y0:
            # Soft shadow rim behind the photo card
            sx0, sy0 = max(0, x0 + 4), max(0, y0 + 6)
            sx1, sy1 = min(tw, x1 + 4), min(th, y1 + 6)
            frame[sy0:sy1, sx0:sx1] = (frame[sy0:sy1, sx0:sx1].astype(np.uint16) * 45 // 100).astype(np.uint8)
            mat = np.array(
                [
                    [inset_zoom, 0.0, (cx - x0) - scx * inset_zoom],
                    [0.0, inset_zoom, (cy - y0) - scy * inset_zoom],
                ],
                dtype=np.float32,
            )
            warped = cv2.warpAffine(
                prep.inset_bgr,
                mat,
                (x1 - x0, y1 - y0),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
            frame[y0:y1, x0:x1] = warped
            cv2.rectangle(frame, (x0, y0), (x1 - 1, y1 - 1), (225, 232, 240), 1)
    else:
        frame = _warp_fill_frame(cv2, prep.source_bgr, tw, th, zoom, pan_x, pan_y, prep.focus_xy)

    if prep.caption_bgra is not None:
        cap_op = min(1.0, max(0.0, (float(t) - 0.05) / 0.14)) * min(1.0, max(0.0, (0.97 - float(t)) / 0.12))
        _composite_bottom_overlay(frame, prep.caption_bgra, opacity=cap_op)

    return np.ascontiguousarray(frame)


def render_title_card_frame(
    first_prep: PreparedMovieClip,
    title_text: str,
    subtitle_text: str,
    target_size: tuple[int, int],
    t: float,
) -> np.ndarray:
    """Render an opening cinema title card over a softly blurred backdrop from clip 0."""
    import cv2

    tw, th = int(target_size[0]), int(target_size[1])
    bg = first_prep.title_bg_bgr if first_prep.title_bg_bgr is not None else np.full((th, tw, 3), _CINEMA_CHARCOAL_BGR, dtype=np.uint8)
    zoom = 1.0 + 0.05 * _cinema_ease(t)
    mat = np.array(
        [[zoom, 0.0, (1.0 - zoom) * tw * 0.5], [0.0, zoom, (1.0 - zoom) * th * 0.5]],
        dtype=np.float32,
    )
    frame = cv2.warpAffine(bg, mat, (tw, th), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    frame = (frame.astype(np.float32) * 0.72).astype(np.uint8)

    fade_in = _smoothstep(min(1.0, max(0.0, t / 0.28)))
    if fade_in <= 0.01:
        return frame

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    title_sz = max(20, int(round(min(tw, th) * 0.088)))
    sub_sz = max(12, int(round(min(tw, th) * 0.038)))
    f_title = _load_font(title_sz, bold=True)
    f_sub = _load_font(sub_sz, bold=False)

    t_str = (title_text or "").strip()
    s_str = (subtitle_text or "").strip()
    a_title = int(round(250 * fade_in))
    a_sub = int(round(215 * fade_in))
    a_sh = int(round(130 * fade_in))

    # Simple word wrap up to 2 lines for title
    words = t_str.split()
    lines: list[str] = []
    max_w = int(round(tw * 0.82))
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        bb = draw.textbbox((0, 0), cand, font=f_title)
        if not cur or (bb[2] - bb[0]) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lines = lines[:3]

    line_heights = [draw.textbbox((0, 0), ln, font=f_title)[3] - draw.textbbox((0, 0), ln, font=f_title)[1] for ln in lines]
    gap = max(6, int(round(title_sz * 0.22)))
    total_h = sum(line_heights) + gap * max(0, len(lines) - 1)
    if s_str:
        sbb = draw.textbbox((0, 0), s_str, font=f_sub)
        total_h += gap * 2 + (sbb[3] - sbb[1])

    y_cur = (th - total_h) // 2
    for ln, lh in zip(lines, line_heights):
        bb = draw.textbbox((0, 0), ln, font=f_title)
        lw = bb[2] - bb[0]
        x = (tw - lw) // 2
        draw.text((x + 2, y_cur + 2), ln, font=f_title, fill=(0, 0, 0, a_sh))
        draw.text((x, y_cur), ln, font=f_title, fill=(248, 250, 252, a_title))
        y_cur += lh + gap

    if s_str:
        y_cur += gap
        bb = draw.textbbox((0, 0), s_str, font=f_sub)
        sw = bb[2] - bb[0]
        x = (tw - sw) // 2
        draw.text((x + 1, y_cur + 1), s_str, font=f_sub, fill=(0, 0, 0, a_sh))
        draw.text((x, y_cur), s_str, font=f_sub, fill=(203, 213, 225, a_sub))

    rgba = np.asarray(overlay, dtype=np.uint8)
    alpha = rgba[:, :, 3:4].astype(np.uint16)
    inv_a = 255 - alpha
    rgb_bgr = rgba[:, :, [2, 1, 0]].astype(np.uint16)
    blended = (rgb_bgr * alpha + frame.astype(np.uint16) * inv_a) // 255
    return np.ascontiguousarray(blended.astype(np.uint8))


def _effective_transition_s(config: PhotoMovieConfig) -> float:
    if config.transition_style == "cut":
        return 0.0
    max_t = max(0.0, float(config.clip_duration_s) * 0.40)
    return max(0.0, min(float(config.transition_s), max_t))


def total_timeline_seconds(num_clips: int, config: PhotoMovieConfig) -> float:
    """Return total movie duration in seconds including optional title card and overlaps."""
    n = max(0, int(num_clips))
    if n == 0:
        return 0.0
    dur = max(0.5, float(config.clip_duration_s))
    trans = _effective_transition_s(config)
    total = n * dur - max(0, n - 1) * trans
    if (config.title_text or "").strip():
        total += max(0.0, TITLE_CARD_DURATION_S - trans)
    return max(0.5, total)


def _blend_transition(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    alpha: float,
    style: str,
) -> np.ndarray:
    a = _smoothstep(alpha)
    if style == "cut":
        return frame_b if alpha >= 0.5 else frame_a
    if style == "dip_black":
        black = np.full_like(frame_a, _CINEMA_CHARCOAL_BGR)
        if a < 0.5:
            return linear_light_crossfade(frame_a, black, a * 2.0)
        return linear_light_crossfade(black, frame_b, (a - 0.5) * 2.0)
    if style == "slide":
        h, w = frame_a.shape[:2]
        shift = int(round(w * a))
        out = np.empty_like(frame_a)
        if shift <= 0:
            return frame_a
        if shift >= w:
            return frame_b
        out[:, : w - shift] = frame_a[:, shift:]
        out[:, w - shift :] = frame_b[:, :shift]
        return out
    return linear_light_crossfade(frame_a, frame_b, a)


def active_clip_index_at_time(
    num_clips: int,
    time_s: float,
    config: PhotoMovieConfig,
) -> int:
    """Return the 0-based photo clip index visible at ``time_s`` seconds."""
    if num_clips <= 1:
        return 0
    dur = max(0.5, float(config.clip_duration_s))
    trans = _effective_transition_s(config)
    step = max(0.1, dur - trans)
    offset = max(0.0, TITLE_CARD_DURATION_S - trans) if (config.title_text or "").strip() else 0.0
    local = max(0.0, float(time_s) - offset)
    return max(0, min(num_clips - 1, int(local // step)))


def render_timeline_frame_at_time(
    prepared_clips: Sequence[PreparedMovieClip],
    time_s: float,
    target_size: tuple[int, int],
    config: PhotoMovieConfig,
) -> np.ndarray:
    """Canonical WYSIWYG timeline evaluator shared by live preview and export."""
    tw, th = int(target_size[0]), int(target_size[1])
    if not prepared_clips:
        return np.full((th, tw, 3), _CINEMA_CHARCOAL_BGR, dtype=np.uint8)

    total_s = total_timeline_seconds(len(prepared_clips), config)
    t_clamped = max(0.0, min(total_s, float(time_s)))
    dur = max(0.5, float(config.clip_duration_s))
    trans = _effective_transition_s(config)
    step = max(0.1, dur - trans)
    has_title = bool((config.title_text or "").strip())

    # Build chronological segments: ("title", 0, start, end) and ("clip", idx, start, end)
    segments: list[tuple[str, int, float, float]] = []
    cursor = 0.0
    if has_title:
        segments.append(("title", 0, 0.0, TITLE_CARD_DURATION_S))
        cursor = max(0.0, TITLE_CARD_DURATION_S - trans)
    for idx in range(len(prepared_clips)):
        start = cursor + idx * step
        segments.append(("clip", idx, start, start + dur))

    def _eval_seg(kind: str, idx: int, start: float, end: float) -> np.ndarray:
        local_t = (t_clamped - start) / max(0.001, end - start)
        if kind == "title":
            return render_title_card_frame(
                prepared_clips[0], config.title_text, config.subtitle_text, (tw, th), local_t
            )
        return render_movie_clip_frame(
            prepared_clips[idx],
            local_t,
            (tw, th),
            motion_style=config.motion_style,
            clip_index=idx,
            intensity=config.motion_intensity,
        )

    # Find active segment(s)
    _EPS = 1e-9
    frame: np.ndarray | None = None
    for i, (kind, idx, start, end) in enumerate(segments):
        is_last = i == len(segments) - 1
        if not is_last:
            n_kind, n_idx, n_start, n_end = segments[i + 1]
            if trans > 0.0 and n_start <= t_clamped < end - _EPS:
                a_img = _eval_seg(kind, idx, start, end)
                b_img = _eval_seg(n_kind, n_idx, n_start, n_end)
                alpha = (t_clamped - n_start) / max(0.001, end - n_start)
                frame = _blend_transition(a_img, b_img, alpha, config.transition_style)
                break
        if (start <= t_clamped < end - _EPS) or (is_last and start <= t_clamped <= end + _EPS):
            frame = _eval_seg(kind, idx, start, end)
            break

    if frame is None:
        last_kind, last_idx, l_start, l_end = segments[-1]
        frame = _eval_seg(last_kind, last_idx, l_start, l_end)

    # Opening fade-in and closing fade-out to cinema charcoal
    if OPEN_FADE_S > 0.0 and t_clamped < OPEN_FADE_S:
        black = np.full_like(frame, _CINEMA_CHARCOAL_BGR)
        frame = linear_light_crossfade(black, frame, _smoothstep(t_clamped / OPEN_FADE_S))
    rem = total_s - t_clamped
    if CLOSE_FADE_S > 0.0 and rem < CLOSE_FADE_S:
        black = np.full_like(frame, _CINEMA_CHARCOAL_BGR)
        frame = linear_light_crossfade(black, frame, _smoothstep(max(0.0, rem) / CLOSE_FADE_S))

    return np.ascontiguousarray(frame)


def _first_source_size(clips: Sequence[PhotoMovieClip]) -> tuple[int, int]:
    for c in clips:
        bgr = _load_clip_bgr(c)
        if bgr is not None:
            return (bgr.shape[1], bgr.shape[0])
    return (1920, 1080)


def export_photo_movie_video(
    clips: Sequence[PhotoMovieClip],
    output_path: str | Path,
    config: PhotoMovieConfig,
    *,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> Path | None:
    """
    Export ``clips`` as an H.264 MP4 movie using FFmpeg (+ optional AAC audio mux)
    with automatic ``cv2.VideoWriter`` fallback (``avc1`` / ``mp4v``).
    """
    import cv2

    if not clips:
        raise ValueError("Need at least 1 photo clip to export a Photo Movie.")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first_sz = _first_source_size(clips)
    tw, th = compute_movie_dimensions(config.aspect, first_sz, max_long_edge=config.max_long_edge)
    eff_fps = max(1, int(config.fps))

    fd, tmp_name = tempfile.mkstemp(prefix=".epg_movie_", suffix=".mp4", dir=str(out_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    ff_proc = None
    cv_writer = None
    cancelled = False
    completed = False

    try:
        prepared: list[PreparedMovieClip] = []
        for idx, clip in enumerate(clips):
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                return None
            if progress_cb is not None:
                progress_cb(int(10 * idx / max(1, len(clips))), f"Preparing photo {idx + 1} of {len(clips)}…")
            prepared.append(
                prepare_movie_clip(
                    clip,
                    (tw, th),
                    fit_mode=config.fit_mode,
                    show_captions=config.show_captions,
                )
            )

        total_s = total_timeline_seconds(len(prepared), config)
        total_frames = max(1, int(round(total_s * eff_fps)))
        music_p = Path(config.music_path) if config.music_path else None

        ffmpeg_exe = _find_ffmpeg()
        if ffmpeg_exe is not None:
            try:
                ff_proc = _open_ffmpeg_writer(ffmpeg_exe, tmp_path, tw, th, eff_fps, total_s, music_p)
            except Exception:
                ff_proc = None

        if ff_proc is None:
            for codec in ("avc1", "mp4v"):
                fourcc = cv2.VideoWriter_fourcc(*codec)
                cand = cv2.VideoWriter(str(tmp_path), fourcc, float(eff_fps), (tw, th))
                if cand.isOpened():
                    cv_writer = cand
                    break
                cand.release()
            if cv_writer is None:
                raise RuntimeError("Could not initialize MP4 video encoder (ffmpeg/avc1/mp4v).")

        for f_i in range(total_frames):
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                return None
            t_s = f_i / float(eff_fps)
            frame = np.ascontiguousarray(render_timeline_frame_at_time(prepared, t_s, (tw, th), config))
            if ff_proc is not None and ff_proc.stdin is not None:
                ff_proc.stdin.write(frame.tobytes())
            elif cv_writer is not None:
                cv_writer.write(frame)
            if progress_cb is not None and (f_i == 0 or (f_i + 1) % 4 == 0 or f_i + 1 == total_frames):
                pct = 10 + int(round(90.0 * (f_i + 1) / float(total_frames)))
                progress_cb(min(99, pct), f"Rendering frame {f_i + 1} / {total_frames}…")

        if ff_proc is not None:
            if ff_proc.stdin is not None:
                ff_proc.stdin.close()
            rc = ff_proc.wait(timeout=180)
            ff_proc = None
            if rc != 0:
                raise RuntimeError(f"FFmpeg exited with status {rc}.")
        if cv_writer is not None:
            cv_writer.release()
            cv_writer = None

        if cancel_cb is not None and cancel_cb():
            cancelled = True
            return None
        os.replace(tmp_path, out_path)
        completed = True
        if progress_cb is not None:
            progress_cb(100, "Done")
        return out_path
    finally:
        if ff_proc is not None:
            try:
                if ff_proc.stdin is not None and not ff_proc.stdin.closed:
                    ff_proc.stdin.close()
                ff_proc.kill()
                ff_proc.wait(timeout=5)
            except Exception:
                pass
        if cv_writer is not None:
            try:
                cv_writer.release()
            except Exception:
                pass
        if (cancelled or not completed) and tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def export_photo_movie_animated(
    clips: Sequence[PhotoMovieClip],
    output_path: str | Path,
    config: PhotoMovieConfig,
    *,
    fmt: str = "gif",
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> Path | None:
    """Export ``clips`` as an animated ``.gif`` or ``.webp`` at 15 fps capped at <= 960 px."""
    import cv2

    if not clips:
        raise ValueError("Need at least 1 photo clip to export an animation.")

    ext = ".webp" if str(fmt).lower().strip(".") == "webp" else ".gif"
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first_sz = _first_source_size(clips)
    tw, th = compute_movie_dimensions(config.aspect, first_sz, max_long_edge=min(960, int(config.max_long_edge)))
    eff_fps = 15

    fd, tmp_name = tempfile.mkstemp(prefix=".epg_movie_", suffix=ext, dir=str(out_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    cancelled = False
    completed = False

    try:
        prepared: list[PreparedMovieClip] = []
        for idx, clip in enumerate(clips):
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                return None
            if progress_cb is not None:
                progress_cb(int(12 * idx / max(1, len(clips))), f"Preparing photo {idx + 1} of {len(clips)}…")
            prepared.append(
                prepare_movie_clip(clip, (tw, th), fit_mode=config.fit_mode, show_captions=config.show_captions)
            )

        total_s = total_timeline_seconds(len(prepared), config)
        total_frames = max(6, int(round(total_s * eff_fps)))
        pil_frames: list[Image.Image] = []
        for f_i in range(total_frames):
            if cancel_cb is not None and cancel_cb():
                cancelled = True
                return None
            frame_bgr = render_timeline_frame_at_time(prepared, f_i / float(eff_fps), (tw, th), config)
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pil_frames.append(Image.fromarray(rgb))
            if progress_cb is not None and (f_i == 0 or (f_i + 1) % 3 == 0 or f_i + 1 == total_frames):
                pct = 12 + int(round(78.0 * (f_i + 1) / float(total_frames)))
                progress_cb(min(90, pct), f"Rendering frame {f_i + 1} / {total_frames}…")

        if cancel_cb is not None and cancel_cb():
            cancelled = True
            return None
        if progress_cb is not None:
            progress_cb(94, f"Encoding {ext.upper().lstrip('.')}…")

        pil_frames[0].save(
            str(tmp_path),
            save_all=True,
            append_images=pil_frames[1:],
            duration=int(round(1000.0 / eff_fps)),
            loop=0,
        )
        os.replace(tmp_path, out_path)
        completed = True
        if progress_cb is not None:
            progress_cb(100, "Done")
        return out_path
    finally:
        if (cancelled or not completed) and tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
