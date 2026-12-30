"""
Qt-free, OpenCV-free offline HTML5 photo gallery engine for Essentials Photo Gallery.

Encodes upright sRGB JPEG photo/thumbnail pairs with all EXIF, GPS, and embedded
thumbnails stripped, builds self-contained zero-CDN responsive HTML5 galleries
(masonry, justified mosaic, uniform 4:3 grid, hero cover, light/dark toggle, and
fullscreen lightbox with keyboard, touch-swipe, and slideshow controls), and
exports atomically as a folder, ZIP archive, or single embedded HTML file.
"""

from __future__ import annotations

import base64
import html
import io
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.imaging.image_loader import (
    JXR_DOT_EXT_SET,
    RAW_DOT_EXT_SET,
    decode_jxr_pil,
    decode_pil_to_srgb_and_alpha,
    decode_raw_to_srgb,
    decode_wic_to_srgb,
    register_nextgen_codecs,
)
from src.utils.paths import is_cloud_only_stat
from src.utils.runtime_helpers import safe_fromtimestamp

logger = logging.getLogger(__name__)

WEB_GALLERY_THEMES: tuple[str, ...] = ("clean_light", "warm_paper", "dark_studio")
WEB_GALLERY_LAYOUTS: tuple[str, ...] = ("masonry", "mosaic", "grid")
WEB_GALLERY_FORMATS: tuple[str, ...] = ("folder", "zip", "single_html")
WEB_GALLERY_MAX_EDGES: tuple[int, ...] = (1200, 1600, 2400)
WEB_GALLERY_THUMB_EDGE: int = 480

WEB_GALLERY_THEME_META: dict[str, dict[str, str]] = {
    "clean_light": {
        "label": "Clean Light",
        "bg": "#F7F8FA",
        "surface": "#FFFFFF",
        "text": "#181B20",
        "muted": "#5C6470",
        "border": "#E3E6EC",
        "accent": "#2563EB",
    },
    "warm_paper": {
        "label": "Warm Paper",
        "bg": "#F6F1E9",
        "surface": "#FBF8F3",
        "text": "#2B2520",
        "muted": "#72665A",
        "border": "#E4DACB",
        "accent": "#9A5B2F",
    },
    "dark_studio": {
        "label": "Dark Studio",
        "bg": "#0F1115",
        "surface": "#181B22",
        "text": "#F2F4F8",
        "muted": "#9AA3B2",
        "border": "#262B36",
        "accent": "#60A5FA",
    },
}

_GENERIC_FOLDER_NAMES: frozenset[str] = frozenset(
    {
        "pictures",
        "my pictures",
        "photos",
        "my photos",
        "dcim",
        "camera roll",
        "saved pictures",
        "desktop",
        "downloads",
        "documents",
        "tmp",
        "temp",
        "images",
        "media",
        "export",
        "exports",
        "users",
        "home",
        "onedrive",
    }
)

_ILLEGAL_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_DATE_PREFIX_CLEAN_RE = re.compile(r"^\d{4}[-_.]\d{2}[-_.]\d{2}\s*[-_–]\s*")
_MULTISPACE_RE = re.compile(r"\s+")
_MONTH_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_CODECS_READY = False


@dataclass
class WebGalleryPhoto:
    """Photo item metadata passed to the Web Gallery preview and exporter."""

    media_id: int | None
    source_path: Path
    filename: str
    caption: str = ""
    date_label: str = ""
    date_epoch: float | None = None
    location_label: str = ""
    camera_label: str = ""
    width: int = 0
    height: int = 0


@dataclass
class WebGalleryConfig:
    """Configuration controlling gallery styling, layout, metadata, and export format."""

    title: str
    subtitle: str = ""
    cover_index: int = 0
    theme: str = "clean_light"
    layout: str = "masonry"
    export_format: str = "folder"
    max_edge: int = 1600
    jpeg_quality: int = 86
    show_captions: bool = True
    show_dates: bool = True
    show_locations: bool = True
    show_camera: bool = False


def _ensure_codecs() -> None:
    global _CODECS_READY
    if not _CODECS_READY:
        register_nextgen_codecs()
        _CODECS_READY = True


def _normalize_theme(theme: str) -> str:
    t = str(theme or "").strip().lower()
    return t if t in WEB_GALLERY_THEMES else "clean_light"


def _normalize_layout(layout: str) -> str:
    lay = str(layout or "").strip().lower()
    return lay if lay in WEB_GALLERY_LAYOUTS else "masonry"


def _normalize_format(fmt: str) -> str:
    f = str(fmt or "").strip().lower()
    return f if f in WEB_GALLERY_FORMATS else "folder"


def format_photo_date_short(epoch: float | int | None) -> str:
    """Format a Unix timestamp as a concise human-readable date using safe_fromtimestamp()."""
    dt = safe_fromtimestamp(epoch)
    if dt is None:
        return ""
    return f"{dt.day} {_MONTH_SHORT[dt.month - 1]} {dt.year}"


def compute_date_span_label(photos: Sequence[WebGalleryPhoto]) -> str:
    """Compute a concise date span string (e.g. '12–18 Aug 2026') across *photos*."""
    dates = []
    for p in photos:
        dt = safe_fromtimestamp(p.date_epoch)
        if dt is not None:
            dates.append(dt.date())
    if not dates:
        return ""
    lo = min(dates)
    hi = max(dates)
    lo_m = _MONTH_SHORT[lo.month - 1]
    hi_m = _MONTH_SHORT[hi.month - 1]
    if lo == hi:
        return f"{lo.day} {lo_m} {lo.year}"
    if lo.year == hi.year and lo.month == hi.month:
        return f"{lo.day}\u2013{hi.day} {lo_m} {lo.year}"
    if lo.year == hi.year:
        return f"{lo.day} {lo_m} \u2013 {hi.day} {hi_m} {lo.year}"
    return f"{lo.day} {lo_m} {lo.year} \u2013 {hi.day} {hi_m} {hi.year}"


def _clean_folder_title(raw_name: str) -> str:
    name = raw_name.strip().replace("_", " ")
    name = _DATE_PREFIX_CLEAN_RE.sub("", name)
    name = _MULTISPACE_RE.sub(" ", name).strip(" -_\u2013\u2014.")
    return name


def suggest_gallery_title(
    photos: Sequence[WebGalleryPhoto],
    initial_title: str = "",
) -> str:
    """Suggest a clean default gallery title from initial_title, folder name, or date range."""
    explicit = str(initial_title or "").strip()
    if explicit:
        return explicit

    parent_names: list[str] = []
    for p in photos:
        src = Path(p.source_path)
        parent = src.parent
        name = parent.name.strip()
        if not name or parent == parent.parent:
            continue
        if name.lower() in _GENERIC_FOLDER_NAMES:
            continue
        parent_names.append(name)

    if parent_names:
        unique_low = {n.lower() for n in parent_names}
        if len(unique_low) == 1:
            cleaned = _clean_folder_title(parent_names[0])
            if cleaned and cleaned.lower() not in _GENERIC_FOLDER_NAMES:
                return cleaned
        else:
            # Find most common non-generic folder if it represents a clear majority
            counts: dict[str, tuple[int, str]] = {}
            for n in parent_names:
                key = n.lower()
                c, orig = counts.get(key, (0, n))
                counts[key] = (c + 1, orig)
            best_count, best_name = max(counts.values(), key=lambda x: x[0])
            if best_count >= max(2, (len(parent_names) + 1) // 2):
                cleaned = _clean_folder_title(best_name)
                if cleaned and cleaned.lower() not in _GENERIC_FOLDER_NAMES:
                    return cleaned

    span = compute_date_span_label(photos)
    if span:
        return span
    return "Photo Gallery"


def sanitize_gallery_stem(title: str) -> str:
    """Convert a gallery title into a safe Windows/cross-platform filename or folder stem."""
    cleaned = _ILLEGAL_NAME_RE.sub(" ", str(title or ""))
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        return "Photo Gallery"
    return cleaned[:96].rstrip(" .") or "Photo Gallery"


def _allocate_collision_safe_path(target: Path, *, is_dir: bool = False) -> Path:
    """Return *target* if unused, else append ``_2``, ``_3``, ... before extension."""
    target = Path(target)
    if not target.exists():
        return target
    parent = target.parent
    if is_dir:
        stem = target.name
        suffix = ""
    else:
        stem = target.stem
        suffix = target.suffix
    idx = 2
    while True:
        candidate = parent / f"{stem}_{idx}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _composite_rgb_on_white(rgb: Any, alpha: Any) -> Any:
    """Flatten an sRGB uint8 array with an alpha mask onto pure white without cv2."""
    import numpy as np

    a_f = alpha.astype(np.float32)[:, :, None] / 255.0
    comp = rgb.astype(np.float32) * a_f + 255.0 * (1.0 - a_f) + 0.5
    return np.ascontiguousarray(np.clip(comp, 0.0, 255.0).astype(np.uint8))


def _pil_to_white_rgb(img: Any) -> Any:
    """Convert any PIL Image to flat RGB composited on white if it carries alpha."""
    from PIL import Image

    if img.mode == "RGB":
        return img
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in getattr(img, "info", {})
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


def decode_upright_srgb_pil(src_path: Path | str) -> Any:
    """Decode *src_path* to an upright, white-flattened sRGB PIL Image.

    Checks ``os.stat(..., follow_symlinks=False)`` and ``is_cloud_only_stat(st)``
    before opening so online-only cloud placeholders are never hydrated.
    """
    import numpy as np
    from PIL import Image

    p = Path(src_path)
    st = os.stat(p, follow_symlinks=False)
    if is_cloud_only_stat(st):
        raise PermissionError(f"Cloud-only placeholder skipped: {p}")
    if not stat.S_ISREG(st.st_mode) or st.st_size <= 0:
        raise FileNotFoundError(f"Missing or empty image file: {p}")

    _ensure_codecs()
    ext = p.suffix.lower()

    if ext in JXR_DOT_EXT_SET:
        jxr_img = decode_jxr_pil(p)
        if jxr_img is None:
            raise ValueError(f"Failed to decode JPEG XR image: {p}")
        return _pil_to_white_rgb(jxr_img)

    if ext in RAW_DOT_EXT_SET:
        raw_rgb = decode_raw_to_srgb(p)
        if raw_rgb is None:
            raise ValueError(f"Failed to decode RAW image: {p}")
        return Image.fromarray(np.ascontiguousarray(raw_rgb), mode="RGB")

    try:
        with Image.open(p) as im:
            rgb, alpha = decode_pil_to_srgb_and_alpha(im)
        if alpha is not None:
            rgb = _composite_rgb_on_white(rgb, alpha)
        return Image.fromarray(rgb, mode="RGB")
    except Exception as pil_exc:
        wic_rgb = decode_wic_to_srgb(p)
        if wic_rgb is not None:
            return Image.fromarray(np.ascontiguousarray(wic_rgb), mode="RGB")
        raise ValueError(f"Unable to decode image {p}: {pil_exc}") from pil_exc


def _resize_long_edge(img: Any, max_edge: int) -> Any:
    """Downscale *img* so its longest edge is at most *max_edge* without upscaling."""
    from PIL import Image

    w, h = img.size
    long_edge = max(w, h)
    limit = max(64, int(max_edge))
    if long_edge <= limit or long_edge <= 0:
        return img
    scale = limit / float(long_edge)
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    return img.resize((nw, nh), Image.Resampling.LANCZOS)


def _encode_clean_jpeg_bytes(img: Any, quality: int) -> bytes:
    """Encode an RGB PIL Image to JPEG bytes with zero EXIF, ICC, XMP, or thumbnails."""
    from PIL import Image

    rgb = img if img.mode == "RGB" else img.convert("RGB")
    # Fresh image built solely from raw RGB pixel bytes guarantees zero metadata carry-over.
    clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
    buf = io.BytesIO()
    q = max(40, min(98, int(quality)))
    clean.save(buf, format="JPEG", quality=q, optimize=True, progressive=True)
    return buf.getvalue()


def encode_gallery_image_pair(
    src_path: Path | str,
    max_edge: int = 1600,
    thumb_edge: int = WEB_GALLERY_THUMB_EDGE,
    quality: int = 86,
) -> tuple[bytes, bytes, int, int]:
    """Decode *src_path* and return metadata-free ``(full_jpeg, thumb_jpeg, out_w, out_h)``.

    Never hydrates cloud-only placeholders (raises ``PermissionError`` before open).
    """
    pil_rgb = decode_upright_srgb_pil(src_path)
    full_img = _resize_long_edge(pil_rgb, max_edge)
    out_w, out_h = full_img.size
    full_bytes = _encode_clean_jpeg_bytes(full_img, quality=quality)

    if max(out_w, out_h) <= max(64, int(thumb_edge)):
        thumb_bytes = full_bytes
    else:
        thumb_img = _resize_long_edge(full_img, thumb_edge)
        thumb_bytes = _encode_clean_jpeg_bytes(thumb_img, quality=min(quality, 82))

    return full_bytes, thumb_bytes, int(out_w), int(out_h)


def _safe_json_for_script(obj: Any) -> str:
    """Serialize *obj* to JSON safe for embedding inside an inline HTML <script> tag."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _compose_meta_line(item: dict[str, Any], config: WebGalleryConfig) -> str:
    parts: list[str] = []
    if config.show_dates and item.get("date_label"):
        parts.append(str(item["date_label"]).strip())
    if config.show_locations and item.get("location_label"):
        parts.append(str(item["location_label"]).strip())
    if config.show_camera and item.get("camera_label"):
        parts.append(str(item["camera_label"]).strip())
    return " · ".join(p for p in parts if p)


def build_web_gallery_html(
    items: Sequence[dict[str, Any]],
    config: WebGalleryConfig,
    *,
    date_span: str = "",
) -> str:
    """Generate a self-contained, zero-CDN, file://-safe responsive HTML5 gallery document."""
    theme = _normalize_theme(config.theme)
    layout = _normalize_layout(config.layout)
    title_raw = str(config.title or "").strip() or "Photo Gallery"
    subtitle_raw = str(config.subtitle or "").strip()
    count = len(items)
    cover_idx = int(config.cover_index) if items else 0
    cover_idx = max(0, min(max(0, count - 1), cover_idx))

    title_esc = html.escape(title_raw, quote=True)
    subtitle_esc = html.escape(subtitle_raw, quote=True)
    count_label = "1 photo" if count == 1 else f"{count} photos"
    stats_parts = [p for p in (date_span.strip(), count_label) if p]
    stats_esc = html.escape(" · ".join(stats_parts), quote=True)

    cover_src = ""
    if items:
        cover_src = str(items[cover_idx].get("full_src") or items[cover_idx].get("thumb_src") or "")
    cover_src_esc = html.escape(cover_src, quote=True)

    cards_html: list[str] = []
    manifest: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        w = max(1, int(item.get("width") or 1200))
        h = max(1, int(item.get("height") or 800))
        thumb_src = str(item.get("thumb_src") or "")
        full_src = str(item.get("full_src") or thumb_src)
        filename = str(item.get("filename") or f"Photo {idx + 1}")
        caption = str(item.get("caption") or "").strip()
        date_label = str(item.get("date_label") or "").strip()
        location_label = str(item.get("location_label") or "").strip()
        camera_label = str(item.get("camera_label") or "").strip()

        alt_text = caption or filename
        alt_esc = html.escape(alt_text, quote=True)
        thumb_esc = html.escape(thumb_src, quote=True)
        meta_line = _compose_meta_line(item, config)
        show_cap = bool(config.show_captions and caption)
        show_meta = bool(meta_line)

        meta_html = ""
        if show_cap or show_meta:
            cap_part = f'<div class="card-cap">{html.escape(caption, quote=True)}</div>' if show_cap else ""
            sub_part = f'<div class="card-meta">{html.escape(meta_line, quote=True)}</div>' if show_meta else ""
            meta_html = f'<figcaption class="card-info">{cap_part}{sub_part}</figcaption>'

        cards_html.append(
            f'<figure class="photo-card" data-idx="{idx}" data-w="{w}" data-h="{h}" tabindex="0" role="button" aria-label="Open {alt_esc}">'
            f'<div class="img-wrap" style="aspect-ratio:{w}/{h}">'
            f'<img src="{thumb_esc}" alt="{alt_esc}" width="{w}" height="{h}" loading="lazy" decoding="async">'
            f"</div>"
            f"{meta_html}"
            f"</figure>"
        )

        manifest.append(
            {
                "full": full_src,
                "thumb": thumb_src,
                "w": w,
                "h": h,
                "alt": alt_text,
                "caption": caption if config.show_captions else "",
                "date": date_label if config.show_dates else "",
                "location": location_label if config.show_locations else "",
                "camera": camera_label if config.show_camera else "",
            }
        )

    manifest_json = _safe_json_for_script(manifest)
    subtitle_block = f'<p class="hero-sub">{subtitle_esc}</p>' if subtitle_esc else ""
    hero_img_block = (
        f'<img class="hero-bg" src="{cover_src_esc}" alt="" aria-hidden="true">' if cover_src_esc else ""
    )
    cards_markup = "\n".join(cards_html)

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="{theme}" data-default-theme="{theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{title_esc}</title>
<style>
:root,html[data-theme="clean_light"]{{
  --bg:#F7F8FA;--surface:#FFFFFF;--text:#181B20;--muted:#5C6470;--border:#E3E6EC;--accent:#2563EB;
  --shadow:0 2px 10px rgba(15,23,42,.06);--shadow-h:0 10px 26px rgba(15,23,42,.12);
}}
html[data-theme="warm_paper"]{{
  --bg:#F6F1E9;--surface:#FBF8F3;--text:#2B2520;--muted:#72665A;--border:#E4DACB;--accent:#9A5B2F;
  --shadow:0 2px 10px rgba(62,42,24,.07);--shadow-h:0 10px 26px rgba(62,42,24,.14);
}}
html[data-theme="dark_studio"]{{
  --bg:#0F1115;--surface:#181B22;--text:#F2F4F8;--muted:#9AA3B2;--border:#262B36;--accent:#60A5FA;
  --shadow:0 2px 12px rgba(0,0,0,.35);--shadow-h:0 12px 30px rgba(0,0,0,.55);
}}
*,*::before,*::after{{box-sizing:border-box}}
html,body{{margin:0;padding:0;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  line-height:1.45;-webkit-font-smoothing:antialiased;transition:background .22s ease,color .22s ease;}}
.hero{{position:relative;min-height:clamp(260px,42vh,460px);display:flex;align-items:flex-end;
  overflow:hidden;background:#11141B;color:#FFFFFF;}}
.hero-bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:center 38%;
  transform:scale(1.02);filter:brightness(.74);}}
.hero-scrim{{position:absolute;inset:0;
  background:linear-gradient(180deg,rgba(10,12,18,.28) 0%,rgba(10,12,18,.18) 42%,rgba(10,12,18,.78) 100%);}}
.hero-inner{{position:relative;z-index:2;width:100%;max-width:1440px;margin:0 auto;
  padding:clamp(28px,5vw,56px) clamp(20px,4vw,48px) clamp(24px,4vw,40px);}}
.hero-title{{margin:0;font-size:clamp(1.75rem,4vw,3.1rem);font-weight:700;letter-spacing:-.025em;
  line-height:1.12;text-shadow:0 2px 16px rgba(0,0,0,.35);word-wrap:break-word;}}
.hero-sub{{margin:.5rem 0 0;max-width:68ch;font-size:clamp(.98rem,1.4vw,1.18rem);font-weight:400;
  color:rgba(255,255,255,.9);text-shadow:0 1px 10px rgba(0,0,0,.35);}}
.hero-stats{{margin:.7rem 0 0;font-size:.9rem;font-weight:500;color:rgba(255,255,255,.82);letter-spacing:.01em;}}
.theme-btn{{position:absolute;top:16px;right:18px;z-index:3;display:inline-flex;align-items:center;gap:6px;
  padding:7px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.28);
  background:rgba(15,17,21,.46);color:#FFFFFF;font:600 12.5px/1 inherit;cursor:pointer;
  backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);transition:background .15s ease,transform .15s ease;}}
.theme-btn:hover{{background:rgba(15,17,21,.72);transform:translateY(-1px);}}
.theme-btn:focus-visible{{outline:2px solid #FFFFFF;outline-offset:2px;}}
.theme-btn svg{{width:14px;height:14px;flex-shrink:0;}}
main{{max-width:1440px;margin:0 auto;padding:clamp(18px,3vw,34px) clamp(14px,3vw,36px) 56px;}}
.gallery{{width:100%;}}
.photo-card{{margin:0;background:var(--surface);border:1px solid var(--border);border-radius:10px;
  overflow:hidden;box-shadow:var(--shadow);cursor:pointer;
  transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease;}}
.photo-card:hover,.photo-card:focus-visible{{transform:translateY(-2px);box-shadow:var(--shadow-h);
  border-color:var(--accent);outline:none;}}
.img-wrap{{width:100%;background:var(--border);overflow:hidden;line-height:0;}}
.img-wrap img{{display:block;width:100%;height:100%;object-fit:cover;transition:transform .28s ease;}}
.photo-card:hover .img-wrap img{{transform:scale(1.025);}}
.card-info{{padding:9px 11px 10px;border-top:1px solid var(--border);}}
.card-cap{{font-size:.87rem;font-weight:600;color:var(--text);word-wrap:break-word;}}
.card-meta{{font-size:.76rem;color:var(--muted);margin-top:2px;word-wrap:break-word;}}
.gallery[data-layout="masonry"]{{column-count:3;column-gap:16px;}}
.gallery[data-layout="masonry"] .photo-card{{break-inside:avoid;-webkit-column-break-inside:avoid;margin-bottom:16px;}}
@media (min-width:1280px){{.gallery[data-layout="masonry"]{{column-count:4;}}}}
@media (max-width:900px){{.gallery[data-layout="masonry"]{{column-count:2;column-gap:12px;}}
  .gallery[data-layout="masonry"] .photo-card{{margin-bottom:12px;}}}}
@media (max-width:520px){{.gallery[data-layout="masonry"]{{column-count:1;}}}}
.gallery[data-layout="grid"]{{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px;}}
.gallery[data-layout="grid"] .img-wrap{{aspect-ratio:4/3 !important;}}
.gallery[data-layout="mosaic"]{{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start;}}
.gallery[data-layout="mosaic"] .photo-card{{flex:0 0 auto;}}
.gallery[data-layout="mosaic"].mosaic-ready{{display:flex;flex-direction:column;gap:12px;}}
.mosaic-row{{display:flex;gap:12px;width:100%;align-items:stretch;}}
.mosaic-row .photo-card{{display:flex;flex-direction:column;flex:0 0 auto;}}
.mosaic-row .img-wrap{{flex:0 0 auto;}}
.footer{{text-align:center;color:var(--muted);font-size:.8rem;padding:0 20px 36px;}}
.lightbox{{position:fixed;inset:0;z-index:1000;display:none;flex-direction:column;
  background:rgba(8,10,14,.96);color:#F3F4F6;user-select:none;touch-action:pan-y;}}
.lightbox.open{{display:flex;}}
.lb-top{{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;gap:12px;z-index:2;}}
.lb-counter{{font-size:.9rem;font-weight:600;color:rgba(243,244,246,.88);font-variant-numeric:tabular-nums;}}
.lb-actions{{display:flex;align-items:center;gap:8px;}}
.lb-btn{{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-width:36px;height:36px;
  padding:0 11px;border-radius:8px;border:1px solid rgba(255,255,255,.18);
  background:rgba(255,255,255,.08);color:#FFFFFF;font:600 13px/1 inherit;cursor:pointer;
  transition:background .15s ease;}}
.lb-btn:hover{{background:rgba(255,255,255,.2);}}
.lb-btn:focus-visible{{outline:2px solid #FFFFFF;outline-offset:2px;}}
.lb-btn svg{{width:16px;height:16px;flex-shrink:0;}}
.lb-stage{{position:relative;flex:1 1 auto;min-height:0;display:flex;align-items:center;
  justify-content:center;padding:6px 64px;overflow:hidden;}}
@media (max-width:640px){{.lb-stage{{padding:6px 10px;}}.lb-nav{{width:36px;height:52px;}}}}
.lb-img{{max-width:100%;max-height:100%;object-fit:contain;border-radius:4px;
  box-shadow:0 12px 40px rgba(0,0,0,.55);transition:opacity .18s ease;}}
.lb-nav{{position:absolute;top:50%;transform:translateY(-50%);width:44px;height:68px;
  border:none;border-radius:10px;background:rgba(255,255,255,.08);color:#FFFFFF;cursor:pointer;
  display:flex;align-items:center;justify-content:center;transition:background .15s ease;}}
.lb-nav:hover{{background:rgba(255,255,255,.2);}}
.lb-prev{{left:12px;}}
.lb-next{{right:12px;}}
.lb-nav svg{{width:24px;height:24px;}}
.lb-info{{padding:12px 20px 18px;text-align:center;min-height:54px;
  background:linear-gradient(180deg,rgba(8,10,14,0) 0%,rgba(8,10,14,.85) 100%);}}
.lb-cap{{font-size:.98rem;font-weight:600;color:#FFFFFF;max-width:72ch;margin:0 auto;}}
.lb-meta{{font-size:.83rem;color:rgba(243,244,246,.76);margin-top:3px;}}
</style>
</head>
<body>
<header class="hero">
  {hero_img_block}
  <div class="hero-scrim" aria-hidden="true"></div>
  <button type="button" class="theme-btn" id="themeToggle" aria-label="Toggle light or dark theme">
    <svg id="themeIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"></svg>
    <span id="themeLabel">Theme</span>
  </button>
  <div class="hero-inner">
    <h1 class="hero-title">{title_esc}</h1>
    {subtitle_block}
    <p class="hero-stats">{stats_esc}</p>
  </div>
</header>

<main>
  <section class="gallery" id="gallery" data-layout="{layout}" aria-label="{title_esc}">
    {cards_markup}
  </section>
</main>

<footer class="footer">{title_esc} &middot; {html.escape(count_label, quote=True)}</footer>

<div class="lightbox" id="lightbox" role="dialog" aria-modal="true" aria-label="Photo viewer">
  <div class="lb-top">
    <div class="lb-counter" id="lbCounter">1 / {max(1, count)}</div>
    <div class="lb-actions">
      <button type="button" class="lb-btn" id="lbPlay" aria-label="Play slideshow">
        <svg id="lbPlayIcon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"></svg>
        <span id="lbPlayText">Play</span>
      </button>
      <button type="button" class="lb-btn" id="lbClose" aria-label="Close viewer">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
          <path d="M18 6L6 18M6 6l12 12"/>
        </svg>
      </button>
    </div>
  </div>
  <div class="lb-stage" id="lbStage">
    <button type="button" class="lb-nav lb-prev" id="lbPrev" aria-label="Previous photo">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>
    </button>
    <img class="lb-img" id="lbImg" alt="">
    <button type="button" class="lb-nav lb-next" id="lbNext" aria-label="Next photo">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18l6-6-6-6"/></svg>
    </button>
  </div>
  <div class="lb-info">
    <div class="lb-cap" id="lbCap"></div>
    <div class="lb-meta" id="lbMeta"></div>
  </div>
</div>

<script id="gallery-data" type="application/json">{manifest_json}</script>
<script>
(function(){{
  "use strict";
  var dataEl = document.getElementById("gallery-data");
  var items = [];
  try {{ items = JSON.parse(dataEl.textContent || "[]"); }} catch (_e) {{ items = []; }}
  var root = document.documentElement;
  var defaultTheme = root.getAttribute("data-default-theme") || "clean_light";
  var lightTheme = (defaultTheme === "warm_paper") ? "warm_paper" : "clean_light";
  var themeToggle = document.getElementById("themeToggle");
  var themeLabel = document.getElementById("themeLabel");
  var themeIcon = document.getElementById("themeIcon");

  function syncThemeBtn() {{
    var isDark = root.getAttribute("data-theme") === "dark_studio";
    themeLabel.textContent = isDark ? "Light" : "Dark";
    themeIcon.innerHTML = isDark
      ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'
      : '<path d="M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z"/>';
  }}
  syncThemeBtn();
  themeToggle.addEventListener("click", function(){{
    var cur = root.getAttribute("data-theme");
    root.setAttribute("data-theme", cur === "dark_studio" ? lightTheme : "dark_studio");
    syncThemeBtn();
  }});

  // Justified Mosaic Layout
  var gallery = document.getElementById("gallery");
  var originalCards = Array.prototype.slice.call(gallery.querySelectorAll(".photo-card"));
  var mosaicRaf = 0;

  function layoutMosaic() {{
    if (gallery.getAttribute("data-layout") !== "mosaic" || originalCards.length === 0) return;
    var cw = Math.floor(gallery.clientWidth);
    if (cw < 120) return;
    var gap = cw < 640 ? 8 : 12;
    var targetH = cw < 560 ? 180 : (cw < 960 ? 220 : 255);
    var rows = [];
    var cur = [];
    var ratioSum = 0;

    for (var i = 0; i < originalCards.length; i++) {{
      var card = originalCards[i];
      var w = parseFloat(card.getAttribute("data-w")) || 4;
      var h = parseFloat(card.getAttribute("data-h")) || 3;
      var ar = Math.max(0.45, Math.min(2.6, w / Math.max(1, h)));
      cur.push({{ card: card, ar: ar }});
      ratioSum += ar;
      var estRowH = (cw - gap * (cur.length - 1)) / ratioSum;
      if (estRowH <= targetH && cur.length >= 1) {{
        rows.push({{ entries: cur, ratioSum: ratioSum, full: true }});
        cur = [];
        ratioSum = 0;
      }}
    }}
    if (cur.length > 0) rows.push({{ entries: cur, ratioSum: ratioSum, full: false }});

    var frag = document.createDocumentFragment();
    for (var r = 0; r < rows.length; r++) {{
      var rowObj = rows[r];
      var rowEl = document.createElement("div");
      rowEl.className = "mosaic-row";
      rowEl.style.gap = gap + "px";
      var avail = cw - gap * (rowObj.entries.length - 1);
      var rowH = rowObj.full ? Math.max(120, Math.min(targetH * 1.45, avail / rowObj.ratioSum)) : targetH;
      var used = 0;
      for (var j = 0; j < rowObj.entries.length; j++) {{
        var e = rowObj.entries[j];
        var cwItem = Math.floor(rowH * e.ar);
        if (rowObj.full && j === rowObj.entries.length - 1) {{
          cwItem = Math.max(60, avail - used);
        }}
        used += cwItem;
        e.card.style.width = cwItem + "px";
        var wrap = e.card.querySelector(".img-wrap");
        if (wrap) {{
          wrap.style.aspectRatio = "auto";
          wrap.style.height = Math.round(rowH) + "px";
          wrap.style.width = "100%";
        }}
        rowEl.appendChild(e.card);
      }}
      frag.appendChild(rowEl);
    }}
    gallery.innerHTML = "";
    gallery.appendChild(frag);
    gallery.classList.add("mosaic-ready");
  }}

  if (gallery.getAttribute("data-layout") === "mosaic") {{
    layoutMosaic();
    window.addEventListener("resize", function(){{
      if (mosaicRaf) cancelAnimationFrame(mosaicRaf);
      mosaicRaf = requestAnimationFrame(layoutMosaic);
    }});
    if (typeof ResizeObserver !== "undefined") {{
      new ResizeObserver(function(){{
        if (mosaicRaf) cancelAnimationFrame(mosaicRaf);
        mosaicRaf = requestAnimationFrame(layoutMosaic);
      }}).observe(gallery);
    }}
  }}

  // Lightbox
  var lb = document.getElementById("lightbox");
  var lbImg = document.getElementById("lbImg");
  var lbCounter = document.getElementById("lbCounter");
  var lbCap = document.getElementById("lbCap");
  var lbMeta = document.getElementById("lbMeta");
  var lbPlay = document.getElementById("lbPlay");
  var lbPlayIcon = document.getElementById("lbPlayIcon");
  var lbPlayText = document.getElementById("lbPlayText");
  var lbStage = document.getElementById("lbStage");
  var curIdx = 0;
  var slideTimer = null;
  var touchStartX = null;

  function syncPlayBtn() {{
    var playing = slideTimer !== null;
    lbPlayText.textContent = playing ? "Pause" : "Play";
    lbPlay.setAttribute("aria-label", playing ? "Pause slideshow" : "Play slideshow");
    lbPlayIcon.innerHTML = playing
      ? '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>'
      : '<polygon points="6,4 20,12 6,20"/>';
  }}

  function stopSlideshow() {{
    if (slideTimer !== null) {{
      clearInterval(slideTimer);
      slideTimer = null;
      syncPlayBtn();
    }}
  }}

  function toggleSlideshow() {{
    if (items.length <= 1) return;
    if (slideTimer !== null) {{
      stopSlideshow();
    }} else {{
      slideTimer = setInterval(function(){{ showAt(curIdx + 1); }}, 4000);
      syncPlayBtn();
    }}
  }}

  function showAt(index) {{
    if (!items.length) return;
    curIdx = (index + items.length) % items.length;
    var it = items[curIdx];
    lbImg.src = it.full || it.thumb || "";
    lbImg.alt = it.alt || "";
    lbCounter.textContent = (curIdx + 1) + " / " + items.length;
    lbCap.textContent = it.caption || "";
    lbCap.style.display = it.caption ? "block" : "none";
    var mp = [];
    if (it.date) mp.push(it.date);
    if (it.location) mp.push(it.location);
    if (it.camera) mp.push(it.camera);
    lbMeta.textContent = mp.join(" · ");
    lbMeta.style.display = mp.length ? "block" : "none";
    // Preload neighbour for smoother stepping
    if (items.length > 1) {{
      var nxt = items[(curIdx + 1) % items.length];
      if (nxt && nxt.full) {{ var pre = new Image(); pre.src = nxt.full; }}
    }}
  }}

  function openLb(idx) {{
    if (!items.length) return;
    showAt(idx);
    lb.classList.add("open");
    document.body.style.overflow = "hidden";
    syncPlayBtn();
  }}

  function closeLb() {{
    stopSlideshow();
    lb.classList.remove("open");
    document.body.style.overflow = "";
    lbImg.removeAttribute("src");
  }}

  gallery.addEventListener("click", function(ev){{
    var card = ev.target.closest ? ev.target.closest(".photo-card") : null;
    if (!card) return;
    var idx = parseInt(card.getAttribute("data-idx"), 10);
    if (!isNaN(idx)) openLb(idx);
  }});
  gallery.addEventListener("keydown", function(ev){{
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var card = ev.target.closest ? ev.target.closest(".photo-card") : null;
    if (!card) return;
    ev.preventDefault();
    var idx = parseInt(card.getAttribute("data-idx"), 10);
    if (!isNaN(idx)) openLb(idx);
  }});

  document.getElementById("lbClose").addEventListener("click", closeLb);
  document.getElementById("lbPrev").addEventListener("click", function(){{ showAt(curIdx - 1); }});
  document.getElementById("lbNext").addEventListener("click", function(){{ showAt(curIdx + 1); }});
  lbPlay.addEventListener("click", toggleSlideshow);
  lbStage.addEventListener("click", function(ev){{ if (ev.target === lbStage) closeLb(); }});

  document.addEventListener("keydown", function(ev){{
    if (!lb.classList.contains("open")) return;
    if (ev.key === "Escape") closeLb();
    else if (ev.key === "ArrowLeft") showAt(curIdx - 1);
    else if (ev.key === "ArrowRight") showAt(curIdx + 1);
    else if (ev.key === " ") {{ ev.preventDefault(); toggleSlideshow(); }}
  }});

  lbStage.addEventListener("touchstart", function(ev){{
    if (ev.touches && ev.touches.length === 1) touchStartX = ev.touches[0].clientX;
  }}, {{ passive: true }});
  lbStage.addEventListener("touchend", function(ev){{
    if (touchStartX === null || !ev.changedTouches || !ev.changedTouches.length) return;
    var dx = ev.changedTouches[0].clientX - touchStartX;
    touchStartX = null;
    if (Math.abs(dx) > 45) showAt(dx < 0 ? curIdx + 1 : curIdx - 1);
  }}, {{ passive: true }});
}})();
</script>
</body>
</html>
"""


def export_web_gallery(
    photos: Sequence[WebGalleryPhoto],
    output_path: Path | str,
    config: WebGalleryConfig,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
    stats: dict[str, int] | None = None,
) -> Path | None:
    """Export *photos* atomically as a folder, ZIP archive, or single offline HTML file.

    Returns the final committed output ``Path``, or ``None`` if cancelled cooperatively.
    """
    fmt = _normalize_format(config.export_format)
    total = len(photos)
    if total == 0:
        raise ValueError("No photos provided for Web Gallery export.")

    out_target = Path(output_path)
    if fmt == "zip" and out_target.suffix.lower() != ".zip":
        out_target = out_target.with_suffix(".zip")
    elif fmt == "single_html" and out_target.suffix.lower() not in (".html", ".htm"):
        out_target = out_target.with_suffix(".html")

    out_target.parent.mkdir(parents=True, exist_ok=True)
    max_edge = max(480, int(config.max_edge or 1600))
    quality = max(40, min(98, int(config.jpeg_quality or 86)))
    req_cover_idx = max(0, min(total - 1, int(config.cover_index or 0)))

    stage_dir: Path | None = None
    tmp_file: Path | None = None
    zf: zipfile.ZipFile | None = None
    committed = False
    skipped_count = 0
    exported_items: list[dict[str, Any]] = []
    exported_photos: list[WebGalleryPhoto] = []
    mapped_cover_idx: int | None = None

    try:
        if fmt == "folder":
            stage_dir = Path(tempfile.mkdtemp(prefix=".epg_webgal_", dir=str(out_target.parent)))
            (stage_dir / "photos").mkdir(parents=True, exist_ok=True)
            (stage_dir / "thumbs").mkdir(parents=True, exist_ok=True)
        elif fmt == "zip":
            fd, tmp_name = tempfile.mkstemp(
                prefix=".epg_webgal_", suffix=".zip", dir=str(out_target.parent)
            )
            os.close(fd)
            tmp_file = Path(tmp_name)
            zf = zipfile.ZipFile(tmp_file, mode="w", allowZip64=True)
        else:
            fd, tmp_name = tempfile.mkstemp(
                prefix=".epg_webgal_", suffix=".html", dir=str(out_target.parent)
            )
            os.close(fd)
            tmp_file = Path(tmp_name)

        for idx, photo in enumerate(photos):
            if cancel_cb is not None and cancel_cb():
                return None

            label = photo.filename or Path(photo.source_path).name or f"Photo {idx + 1}"
            if progress_cb is not None:
                progress_cb(idx, total, f"Encoding {label} ({idx + 1}/{total})…")

            try:
                full_bytes, thumb_bytes, out_w, out_h = encode_gallery_image_pair(
                    photo.source_path,
                    max_edge=max_edge,
                    thumb_edge=WEB_GALLERY_THUMB_EDGE,
                    quality=quality,
                )
            except Exception as exc:
                logger.info("Web Gallery skipped %s: %s", photo.source_path, exc)
                skipped_count += 1
                continue

            if cancel_cb is not None and cancel_cb():
                return None

            seq_num = len(exported_items) + 1
            rel_name = f"{seq_num:04d}.jpg"
            if idx == req_cover_idx:
                mapped_cover_idx = seq_num - 1

            if fmt == "folder":
                assert stage_dir is not None
                (stage_dir / "photos" / rel_name).write_bytes(full_bytes)
                (stage_dir / "thumbs" / rel_name).write_bytes(thumb_bytes)
                full_src = f"photos/{rel_name}"
                thumb_src = f"thumbs/{rel_name}"
            elif fmt == "zip":
                assert zf is not None
                zf.writestr(f"photos/{rel_name}", full_bytes, compress_type=zipfile.ZIP_STORED)
                zf.writestr(f"thumbs/{rel_name}", thumb_bytes, compress_type=zipfile.ZIP_STORED)
                full_src = f"photos/{rel_name}"
                thumb_src = f"thumbs/{rel_name}"
            else:
                full_b64 = base64.b64encode(full_bytes).decode("ascii")
                full_src = f"data:image/jpeg;base64,{full_b64}"
                if thumb_bytes == full_bytes:
                    thumb_src = full_src
                else:
                    thumb_b64 = base64.b64encode(thumb_bytes).decode("ascii")
                    thumb_src = f"data:image/jpeg;base64,{thumb_b64}"

            date_label = photo.date_label.strip() or format_photo_date_short(photo.date_epoch)
            exported_items.append(
                {
                    "full_src": full_src,
                    "thumb_src": thumb_src,
                    "width": out_w,
                    "height": out_h,
                    "filename": label,
                    "caption": photo.caption,
                    "date_label": date_label,
                    "location_label": photo.location_label,
                    "camera_label": photo.camera_label,
                }
            )
            exported_photos.append(photo)

        if cancel_cb is not None and cancel_cb():
            return None

        if not exported_items:
            raise ValueError("No readable local photos were available to export.")

        eff_cfg = WebGalleryConfig(
            title=config.title,
            subtitle=config.subtitle,
            cover_index=mapped_cover_idx if mapped_cover_idx is not None else 0,
            theme=config.theme,
            layout=config.layout,
            export_format=fmt,
            max_edge=max_edge,
            jpeg_quality=quality,
            show_captions=config.show_captions,
            show_dates=config.show_dates,
            show_locations=config.show_locations,
            show_camera=config.show_camera,
        )
        date_span = compute_date_span_label(exported_photos)
        html_doc = build_web_gallery_html(exported_items, eff_cfg, date_span=date_span)

        if progress_cb is not None:
            progress_cb(total, total, "Writing gallery page…")

        if cancel_cb is not None and cancel_cb():
            return None

        if fmt == "folder":
            assert stage_dir is not None
            (stage_dir / "index.html").write_text(html_doc, encoding="utf-8")
            final_dir = _allocate_collision_safe_path(out_target, is_dir=True)
            if cancel_cb is not None and cancel_cb():
                return None
            os.replace(stage_dir, final_dir)
            committed = True
            final_path = final_dir
        elif fmt == "zip":
            assert zf is not None and tmp_file is not None
            zf.writestr("index.html", html_doc.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.close()
            zf = None
            if cancel_cb is not None and cancel_cb():
                return None
            final_zip = _allocate_collision_safe_path(out_target, is_dir=False)
            os.replace(tmp_file, final_zip)
            committed = True
            final_path = final_zip
        else:
            assert tmp_file is not None
            tmp_file.write_text(html_doc, encoding="utf-8")
            if cancel_cb is not None and cancel_cb():
                return None
            final_html = _allocate_collision_safe_path(out_target, is_dir=False)
            os.replace(tmp_file, final_html)
            committed = True
            final_path = final_html

        if stats is not None:
            stats["exported_count"] = len(exported_items)
            stats["skipped_count"] = skipped_count
        return final_path
    finally:
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass
        if not committed:
            if stage_dir is not None and stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)
            if tmp_file is not None and tmp_file.exists():
                try:
                    tmp_file.unlink(missing_ok=True)
                except OSError:
                    pass
