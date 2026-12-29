"""
Pure-Python, Qt-free, cv2-free EXIF & XMP export and viewer save metadata
hygiene helpers for Essentials Photo Gallery.

Centralizes:
- Export metadata mode normalization (backward-compatible with `strip_metadata`)
- EXIF LensSpecification (0xA432) + LensMake (0xA435) formatting
- Post-transpose EXIF sanitization (Orientation=1, updated ExifImageWidth/Height,
  IFD1 thumbnail stripping, RAW EXIF reconstruction, and catalog metadata baking)
- Post-save lossless XMP embedding for JPEG, PNG, and WebP
"""

from __future__ import annotations

import logging
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from src.utils.xmp_parser import (
    extract_png_xmp_packet,
    extract_webp_xmp_packet,
    find_existing_xmp_sidecar,
)
from src.utils.xmp_writer import (
    NS,
    _epoch_to_datetime_utc,
    _extract_jpeg_xmp_packet,
    _extract_xmp_xml_slice,
    _inject_xmp_and_exif_into_jpeg_lossless,
    _inject_xmp_into_png_lossless,
    _inject_xmp_into_webp_lossless,
    _rating_to_microsoft_percent,
    build_wlpg_xmp_packet,
    merge_wlpg_xmp_packet,
)

logger = logging.getLogger(__name__)

EXPORT_META_FILE_ONLY = "file_only"
EXPORT_META_ALL_WITH_CATALOG = "all_with_catalog"
EXPORT_META_NO_GPS_WITH_CATALOG = "no_gps_with_catalog"
EXPORT_META_STRIP_ALL = "strip_all"

VALID_EXPORT_METADATA_MODES: frozenset[str] = frozenset(
    {
        EXPORT_META_FILE_ONLY,
        EXPORT_META_ALL_WITH_CATALOG,
        EXPORT_META_NO_GPS_WITH_CATALOG,
        EXPORT_META_STRIP_ALL,
    }
)

_RAW_DOT_EXTS: frozenset[str] = frozenset(
    {
        ".dng", ".raf", ".cr2", ".cr3", ".crw", ".nef", ".arw", ".orf", ".ori",
        ".rw2", ".rwl", ".pef", ".srw", ".3fr", ".iiq", ".kdc", ".mrw", ".nrw",
        ".sr2", ".srf", ".x3f", ".gpr",
    }
)
_JPEG_DOT_EXTS: frozenset[str] = frozenset({".jpg", ".jpeg", ".jfif"})
_PNG_DOT_EXTS: frozenset[str] = frozenset({".png"})
_WEBP_DOT_EXTS: frozenset[str] = frozenset({".webp"})

# IFD0 tags excluded when cloning into a fresh sanitized Exif (pointers & thumbnail tags)
_SKIP_IFD0_TAGS: frozenset[int] = frozenset(
    {
        0x0103,  # Compression (thumbnail)
        0x0201,  # JPEGInterchangeFormat
        0x0202,  # JPEGInterchangeFormatLength
        0x8769,  # ExifOffset pointer
        0x8825,  # GPSInfo pointer
        0xA005,  # InteropOffset pointer
    }
)
_SKIP_SUB_IFD_TAGS: frozenset[int] = frozenset(
    {
        0x927C,  # MakerNote (internal offsets invalid after Pillow re-serialization)
        0xA005,  # InteropOffset pointer
    }
)

_EXPOSURE_FRAC_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*s?\s*$", re.I)
_EXPOSURE_DEC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s?\s*$", re.I)


def normalize_export_metadata_mode(
    mode: Any = None,
    *,
    strip_metadata: bool | None = None,
) -> str:
    """Normalize an export metadata mode string with legacy `strip_metadata` compatibility."""
    if mode is not None:
        cand = str(mode).strip().lower()
        if cand in VALID_EXPORT_METADATA_MODES:
            return cand
    if strip_metadata is not None:
        return EXPORT_META_STRIP_ALL if bool(strip_metadata) else EXPORT_META_FILE_ONLY
    return EXPORT_META_FILE_ONLY


def _safe_pos_float(val: Any) -> float | None:
    """Convert an EXIF rational, tuple, int, or float into a finite positive float."""
    if val is None or isinstance(val, bool):
        return None
    try:
        if isinstance(val, tuple) and len(val) == 2:
            num, den = float(val[0]), float(val[1])
            if den == 0.0:
                return None
            f = num / den
        else:
            f = float(val)
    except Exception:
        return None
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


def _fmt_optical_num(val: float) -> str:
    if abs(val - round(val)) < 1e-3:
        return str(int(round(val)))
    return f"{val:.1f}".rstrip("0").rstrip(".")


def format_lens_specification(
    lens_spec: Any,
    lens_make: Any = None,
) -> str | None:
    """
    Format an EXIF `LensSpecification` (0xA432) 4-rational sequence
    `(min_fl, max_fl, min_f, max_f)` into a clean human-readable lens string
    (e.g. `"50mm f/1.8"`, `"24-70mm f/2.8"`, `"18-55mm f/3.5-5.6"`).

    Prefixes non-empty `lens_make` (0xA435) only when not already redundant.
    """
    if not isinstance(lens_spec, (tuple, list)) or len(lens_spec) < 2:
        return None

    min_fl = _safe_pos_float(lens_spec[0])
    max_fl = _safe_pos_float(lens_spec[1]) if len(lens_spec) >= 2 else None
    min_f = _safe_pos_float(lens_spec[2]) if len(lens_spec) >= 3 else None
    max_f = _safe_pos_float(lens_spec[3]) if len(lens_spec) >= 4 else None

    if min_fl is None:
        if max_fl is None:
            return None
        min_fl = max_fl

    if max_fl is None or abs(max_fl - min_fl) < 1e-2:
        fl_part = f"{_fmt_optical_num(min_fl)}mm"
    else:
        lo_fl, hi_fl = (min_fl, max_fl) if min_fl <= max_fl else (max_fl, min_fl)
        fl_part = f"{_fmt_optical_num(lo_fl)}-{_fmt_optical_num(hi_fl)}mm"

    f_part = ""
    if min_f is not None:
        if max_f is None or abs(max_f - min_f) < 1e-2:
            f_part = f" f/{_fmt_optical_num(min_f)}"
        else:
            lo_f, hi_f = (min_f, max_f) if min_f <= max_f else (max_f, min_f)
            f_part = f" f/{_fmt_optical_num(lo_f)}-{_fmt_optical_num(hi_f)}"

    spec_str = f"{fl_part}{f_part}"
    make_clean = str(lens_make or "").strip("\x00 ").strip()
    if make_clean and not spec_str.lower().startswith(make_clean.lower()):
        return f"{make_clean} {spec_str}"
    return spec_str


def _parse_exposure_time_rational(raw: Any) -> IFDRational | None:
    """Parse exposure strings like `'1/250s'` or `'0.50s'` or numeric seconds into an IFDRational."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        if not math.isfinite(f) or f <= 0.0:
            return None
        if f < 1.0:
            denom = max(1, int(round(1.0 / f)))
            return IFDRational(1, denom)
        return IFDRational(int(round(f * 100)), 100)
    s = str(raw).strip()
    if not s:
        return None
    m = _EXPOSURE_FRAC_RE.match(s)
    if m:
        num, den = int(m.group(1)), int(m.group(2))
        if num > 0 and den > 0:
            return IFDRational(num, den)
        return None
    m2 = _EXPOSURE_DEC_RE.match(s)
    if m2:
        f = float(m2.group(1))
        if math.isfinite(f) and f > 0.0:
            return IFDRational(int(round(f * 1000)), 1000)
    return None


def _float_to_rational(val: Any, scale: int = 100) -> IFDRational | None:
    f = _safe_pos_float(val)
    if f is None:
        return None
    return IFDRational(int(round(f * scale)), scale)


def _deg_to_exif_dms(deg_val: float) -> tuple[IFDRational, IFDRational, IFDRational]:
    """Convert decimal degrees to an EXIF 3-rational (deg, min, sec) tuple."""
    abs_val = abs(float(deg_val))
    d = int(abs_val)
    rem_min = (abs_val - d) * 60.0
    m = int(rem_min)
    s = (rem_min - m) * 60.0
    s_scaled = int(round(s * 10000))
    if s_scaled >= 600000:
        s_scaled = 0
        m += 1
        if m >= 60:
            m = 0
            d += 1
    return (IFDRational(d, 1), IFDRational(m, 1), IFDRational(s_scaled, 10000))


def _is_valid_gps(lat: Any, lon: Any) -> tuple[float, float] | None:
    if lat is None or lon is None:
        return None
    try:
        f_lat = float(lat)
        f_lon = float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(f_lat) and math.isfinite(f_lon)):
        return None
    if abs(f_lat) < 1e-5 and abs(f_lon) < 1e-5:
        return None
    if not (-90.0 <= f_lat <= 90.0 and -180.0 <= f_lon <= 180.0):
        return None
    return (f_lat, f_lon)


def _extract_tag_strings(catalog_detail: dict[str, Any]) -> list[str]:
    """Extract ordered, deduplicated tag strings from a catalog_detail dict."""
    raw_tags = catalog_detail.get("tags")
    out: list[str] = []
    seen: set[str] = set()
    candidates: list[str] = []
    if isinstance(raw_tags, list):
        for item in raw_tags:
            if isinstance(item, dict):
                val = str(item.get("full_path") or item.get("name") or "").strip()
            else:
                val = str(item or "").strip()
            if val:
                candidates.append(val)
    elif isinstance(catalog_detail.get("hierarchical_tags"), list):
        for item in catalog_detail["hierarchical_tags"]:
            val = str(item or "").strip()
            if val:
                candidates.append(val)
    for c in candidates:
        key = c.lower()
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _write_gps_ifd(out_exif: Image.Exif, f_lat: float, f_lon: float) -> None:
    gps_ifd = out_exif.get_ifd(0x8825)
    gps_ifd.clear()
    gps_ifd[1] = "N" if f_lat >= 0 else "S"
    gps_ifd[2] = _deg_to_exif_dms(f_lat)
    gps_ifd[3] = "E" if f_lon >= 0 else "W"
    gps_ifd[4] = _deg_to_exif_dms(f_lon)


def _strip_gps_ifd(out_exif: Image.Exif) -> None:
    try:
        gps_ifd = out_exif.get_ifd(0x8825)
        gps_ifd.clear()
    except Exception:
        pass
    out_exif.pop(0x8825, None)


def build_sanitized_export_exif(
    source_path: Path | str | None,
    out_size: tuple[int, int],
    metadata_mode: str = EXPORT_META_FILE_ONLY,
    *,
    catalog_detail: dict[str, Any] | None = None,
    source_exif: Any | None = None,
) -> bytes | None:
    """
    Build a clean, post-transpose EXIF byte payload for exported or saved images.

    - Returns `None` for `"strip_all"`.
    - Drops any `IFD1` embedded thumbnail by constructing a fresh `Image.Exif()`.
    - Normalizes `Orientation = 1` and `ExifImageWidth`/`ExifImageHeight` to `out_size`.
    - Applies viewer interop fills (`FocalLengthIn35mmFilm`, `LensModel`, and RAW camera
      EXIF reconstruction from `catalog_detail`).
    - In `"all_with_catalog"` / `"no_gps_with_catalog"`, bakes catalog edits (date_taken,
      caption, author, rating, XPKeywords, GPS) and cleans stale XP tags.
    """
    mode = normalize_export_metadata_mode(metadata_mode)
    if mode == EXPORT_META_STRIP_ALL:
        return None

    src_exif = source_exif
    is_raw_source = False
    if source_path is not None:
        src_p = Path(source_path)
        is_raw_source = src_p.suffix.lower() in _RAW_DOT_EXTS
        if src_exif is None and not is_raw_source and src_p.is_file():
            try:
                with Image.open(src_p) as im:
                    loaded = im.getexif()
                    if loaded:
                        src_exif = loaded
            except Exception:
                src_exif = None

    had_source_exif = bool(src_exif)
    out_exif = Image.Exif()
    sub_ifd = out_exif.get_ifd(0x8769)

    if src_exif:
        for tag_id, val in src_exif.items():
            if tag_id in _SKIP_IFD0_TAGS:
                continue
            try:
                out_exif[tag_id] = val
            except Exception:
                pass
        try:
            src_sub = src_exif.get_ifd(0x8769)
            if src_sub:
                for tag_id, val in src_sub.items():
                    if tag_id in _SKIP_SUB_IFD_TAGS:
                        continue
                    try:
                        sub_ifd[tag_id] = val
                    except Exception:
                        pass
        except Exception:
            pass
        if mode != EXPORT_META_NO_GPS_WITH_CATALOG:
            try:
                src_gps = src_exif.get_ifd(0x8825)
                if src_gps:
                    dst_gps = out_exif.get_ifd(0x8825)
                    for tag_id, val in src_gps.items():
                        try:
                            dst_gps[tag_id] = val
                        except Exception:
                            pass
            except Exception:
                pass

    # Normalize post-transpose geometry
    out_w = max(1, int(out_size[0]))
    out_h = max(1, int(out_size[1]))
    out_exif[0x0112] = 1
    sub_ifd[0xA002] = out_w
    sub_ifd[0xA003] = out_h

    cat = catalog_detail if isinstance(catalog_detail, dict) else {}

    # Greycard-style viewer interop touches (for all non-strip modes)
    existing_fl35 = _safe_pos_float(sub_ifd.get(0xA405))
    if existing_fl35 is None:
        cat_fl35 = _safe_pos_float(cat.get("focal_length_35mm"))
        if cat_fl35 is not None and 1.0 <= cat_fl35 <= 3000.0:
            sub_ifd[0xA405] = int(round(cat_fl35))

    existing_lens = str(sub_ifd.get(0xA434) or "").strip("\x00 ")
    if not existing_lens:
        cat_lens = str(cat.get("lens_model") or "").strip("\x00 ")
        if cat_lens:
            sub_ifd[0xA434] = cat_lens
        else:
            spec_str = format_lens_specification(sub_ifd.get(0xA432), sub_ifd.get(0xA435))
            if spec_str:
                sub_ifd[0xA434] = spec_str

    # For RAW sources or sources lacking Pillow EXIF, reconstruct core camera EXIF from catalog_detail
    if (is_raw_source or not had_source_exif) and cat:
        if not str(out_exif.get(0x010F) or "").strip("\x00 ") and cat.get("camera_make"):
            out_exif[0x010F] = str(cat["camera_make"]).strip("\x00 ")
        if not str(out_exif.get(0x0110) or "").strip("\x00 ") and cat.get("camera_model"):
            out_exif[0x0110] = str(cat["camera_model"]).strip("\x00 ")
        if not str(sub_ifd.get(0xA434) or "").strip("\x00 ") and cat.get("lens_model"):
            sub_ifd[0xA434] = str(cat["lens_model"]).strip("\x00 ")
        if 0x829A not in sub_ifd and cat.get("exposure_time") is not None:
            exp_r = _parse_exposure_time_rational(cat.get("exposure_time"))
            if exp_r is not None:
                sub_ifd[0x829A] = exp_r
        if 0x829D not in sub_ifd and cat.get("f_number") is not None:
            fn_r = _float_to_rational(cat.get("f_number"), scale=10)
            if fn_r is not None:
                sub_ifd[0x829D] = fn_r
        if 0x8827 not in sub_ifd and cat.get("iso") is not None:
            try:
                iso_i = int(cat["iso"])
                if iso_i > 0:
                    sub_ifd[0x8827] = iso_i
            except (TypeError, ValueError):
                pass
        if 0x920A not in sub_ifd and cat.get("focal_length") is not None:
            fl_r = _float_to_rational(cat.get("focal_length"), scale=10)
            if fl_r is not None:
                sub_ifd[0x920A] = fl_r
        if 0xA405 not in sub_ifd and cat.get("focal_length_35mm") is not None:
            fl35 = _safe_pos_float(cat.get("focal_length_35mm"))
            if fl35 is not None and 1.0 <= fl35 <= 3000.0:
                sub_ifd[0xA405] = int(round(fl35))
        if 0x9003 not in sub_ifd and cat.get("date_taken") is not None:
            try:
                dt_str = _epoch_to_datetime_utc(int(cat["date_taken"])).strftime("%Y:%m:%d %H:%M:%S")
                sub_ifd[0x9003] = dt_str
                sub_ifd[0x9004] = dt_str
            except Exception:
                pass
        if mode != EXPORT_META_NO_GPS_WITH_CATALOG:
            gps_pair = _is_valid_gps(cat.get("lat"), cat.get("lon"))
            if gps_pair is not None and not out_exif.get_ifd(0x8825):
                _write_gps_ifd(out_exif, gps_pair[0], gps_pair[1])

    # Bake catalog metadata for all_with_catalog & no_gps_with_catalog
    if mode in (EXPORT_META_ALL_WITH_CATALOG, EXPORT_META_NO_GPS_WITH_CATALOG) and cat:
        if cat.get("date_taken") is not None:
            try:
                dt_str = _epoch_to_datetime_utc(int(cat["date_taken"])).strftime("%Y:%m:%d %H:%M:%S")
                sub_ifd[0x9003] = dt_str
                sub_ifd[0x9004] = dt_str
            except Exception:
                pass

        if "caption" in cat:
            cap_clean = str(cat.get("caption") or "").strip()
            old_desc = str(out_exif.get(0x010E) or "").strip("\x00 ")
            if cap_clean:
                out_exif[0x010E] = cap_clean
            else:
                out_exif.pop(0x010E, None)
            if not cap_clean or cap_clean != old_desc:
                for xp_tag in (0x9C9B, 0x9C9C, 0x9C9F):
                    out_exif.pop(xp_tag, None)

        if "author" in cat:
            auth_clean = str(cat.get("author") or "").strip()
            if auth_clean:
                out_exif[0x013B] = auth_clean
                out_exif[0x9C9D] = auth_clean.encode("utf-16le") + b"\x00\x00"
            else:
                out_exif.pop(0x013B, None)
                out_exif.pop(0x9C9D, None)

        if "rating" in cat or "is_rejected" in cat:
            try:
                raw_rating = int(cat.get("rating") or 0)
            except (TypeError, ValueError):
                raw_rating = 0
            if raw_rating > 0:
                clamped = max(1, min(5, raw_rating))
                out_exif[0x4746] = clamped
                out_exif[0x4749] = _rating_to_microsoft_percent(clamped)
            else:
                out_exif.pop(0x4746, None)
                out_exif.pop(0x4749, None)

        if "tags" in cat or "hierarchical_tags" in cat:
            tag_list = _extract_tag_strings(cat)
            if tag_list:
                out_exif[0x9C9E] = ";".join(tag_list).encode("utf-16le") + b"\x00\x00"
            else:
                out_exif.pop(0x9C9E, None)

        if mode == EXPORT_META_NO_GPS_WITH_CATALOG:
            _strip_gps_ifd(out_exif)
        else:
            gps_pair = _is_valid_gps(cat.get("lat"), cat.get("lon"))
            if gps_pair is not None:
                _write_gps_ifd(out_exif, gps_pair[0], gps_pair[1])
            elif "lat" in cat and "lon" in cat and cat.get("lat") is None and cat.get("lon") is None:
                _strip_gps_ifd(out_exif)
    elif mode == EXPORT_META_NO_GPS_WITH_CATALOG:
        _strip_gps_ifd(out_exif)

    try:
        return out_exif.tobytes()
    except Exception:
        logger.debug("Failed to serialize sanitized export EXIF", exc_info=True)
        return None


def _read_existing_xmp_bytes(source_path: Path | str | None) -> bytes | None:
    if source_path is None:
        return None
    src = Path(source_path)
    sidecar = find_existing_xmp_sidecar(src)
    if sidecar is not None and sidecar.is_file():
        try:
            data = sidecar.read_bytes()
            if b"<x:xmpmeta" in data or b"<rdf:RDF" in data:
                return data
        except OSError:
            pass
    sfx = src.suffix.lower()
    if sfx in _JPEG_DOT_EXTS:
        return _extract_jpeg_xmp_packet(src)
    if sfx in _PNG_DOT_EXTS:
        return extract_png_xmp_packet(src)
    if sfx in _WEBP_DOT_EXTS:
        return extract_webp_xmp_packet(src)
    return None


def _inject_xmp_packet_by_ext(target: Path, xmp_packet: bytes) -> bool:
    sfx = target.suffix.lower()
    if sfx in _JPEG_DOT_EXTS:
        return _inject_xmp_and_exif_into_jpeg_lossless(target, xmp_packet, orientation=1)
    if sfx in _PNG_DOT_EXTS:
        return _inject_xmp_into_png_lossless(target, xmp_packet)
    if sfx in _WEBP_DOT_EXTS:
        return _inject_xmp_into_webp_lossless(target, xmp_packet)
    return False


def embed_export_xmp(
    target_path: Path | str,
    *,
    source_path: Path | str | None = None,
    out_size: tuple[int, int] | None = None,
    metadata_mode: str = EXPORT_META_FILE_ONLY,
    catalog_detail: dict[str, Any] | None = None,
    include_people: bool = False,
    existing_xmp_override: bytes | None = None,
) -> bool:
    """
    Post-save lossless XMP embedding helper for exported or saved JPEG, PNG, and WebP files.

    - `"strip_all"`: no-op (returns False).
    - `"file_only"`: copies existing XMP from `source_path` (or sidecar / override) losslessly.
    - `"all_with_catalog"` / `"no_gps_with_catalog"`: merges `catalog_detail` into any existing
      XMP (stripping GPS, location_name, and people in `"no_gps_with_catalog"`, and including
      confirmed people in `"all_with_catalog"` only when `include_people=True`).
    """
    mode = normalize_export_metadata_mode(metadata_mode)
    if mode == EXPORT_META_STRIP_ALL:
        return False

    target = Path(target_path)
    sfx = target.suffix.lower()
    if sfx not in (_JPEG_DOT_EXTS | _PNG_DOT_EXTS | _WEBP_DOT_EXTS) or not target.is_file():
        return False

    existing_xmp = (
        existing_xmp_override
        if existing_xmp_override is not None
        else _read_existing_xmp_bytes(source_path)
    )

    if mode == EXPORT_META_FILE_ONLY:
        if not existing_xmp:
            return False
        try:
            return _inject_xmp_packet_by_ext(target, existing_xmp)
        except Exception:
            logger.debug("Failed to embed file_only XMP into %s", target, exc_info=True)
            return False

    detail: dict[str, Any] = dict(catalog_detail) if isinstance(catalog_detail, dict) else {}
    detail["orientation"] = 1
    if out_size is not None:
        detail["width"] = max(1, int(out_size[0]))
        detail["height"] = max(1, int(out_size[1]))

    if mode == EXPORT_META_NO_GPS_WITH_CATALOG:
        detail["lat"] = None
        detail["lon"] = None
        detail["location_name"] = ""
        detail["people"] = []
    elif not include_people:
        detail["people"] = []

    try:
        merged_packet = merge_wlpg_xmp_packet(existing_xmp, detail)
        return _inject_xmp_packet_by_ext(target, merged_packet)
    except Exception:
        logger.debug("Failed to embed merged catalog XMP into %s", target, exc_info=True)
        return False


def update_xmp_regions_only(
    existing_xmp_bytes: bytes,
    people: list[dict[str, Any]] | None,
    out_size: tuple[int, int],
) -> bytes:
    """
    Replace or remove ONLY `MP:RegionInfo` and `mwg-rs:Regions` inside `existing_xmp_bytes`
    after a crop, preserving all other XMP metadata (caption, tags, rating, GPS, and third-party
    namespaces) untouched.
    """
    import io
    import xml.etree.ElementTree as ET

    existing_slice = _extract_xmp_xml_slice(existing_xmp_bytes)
    if not existing_slice:
        return existing_xmp_bytes

    region_tags = {
        f"{{{NS['MP']}}}RegionInfo",
        f"{{{NS['mwg-rs']}}}Regions",
    }
    try:
        for _ev, (prefix, uri) in ET.iterparse(io.BytesIO(existing_slice), events=("start-ns",)):
            if prefix and uri and uri not in NS.values():
                try:
                    ET.register_namespace(prefix, uri)
                except ValueError:
                    pass
        for prefix, uri in NS.items():
            ET.register_namespace(prefix, uri)

        root = ET.fromstring(existing_slice)
        rdf_tag = f"{{{NS['rdf']}}}RDF"
        desc_tag = f"{{{NS['rdf']}}}Description"
        rdf_el = root if root.tag == rdf_tag else root.find(f".//{rdf_tag}")
        if rdf_el is None:
            return existing_xmp_bytes
        descs = rdf_el.findall(desc_tag)
        if not descs:
            return existing_xmp_bytes

        had_regions = False
        for desc in descs:
            for child in list(desc):
                if child.tag in region_tags:
                    desc.remove(child)
                    had_regions = True

        confirmed = [p for p in (people or ()) if not p.get("is_unconfirmed")]
        if confirmed:
            fresh_bytes = build_wlpg_xmp_packet(
                {
                    "orientation": 1,
                    "width": max(1, int(out_size[0])),
                    "height": max(1, int(out_size[1])),
                    "people": confirmed,
                }
            )
            fresh_slice = _extract_xmp_xml_slice(fresh_bytes)
            if fresh_slice:
                fresh_root = ET.fromstring(fresh_slice)
                fresh_desc = fresh_root.find(f".//{desc_tag}")
                if fresh_desc is not None:
                    for child in list(fresh_desc):
                        if child.tag in region_tags:
                            descs[0].append(child)
                            had_regions = True

        if not had_regions:
            return existing_xmp_bytes

        try:
            ET.indent(root, space="  ")
        except Exception:
            pass
        xml_body = ET.tostring(root, encoding="unicode")
        return (
            '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            f"{xml_body}\n"
            '<?xpacket end="w"?>'
        ).encode("utf-8")
    except Exception:
        return existing_xmp_bytes


__all__ = [
    "EXPORT_META_ALL_WITH_CATALOG",
    "EXPORT_META_FILE_ONLY",
    "EXPORT_META_NO_GPS_WITH_CATALOG",
    "EXPORT_META_STRIP_ALL",
    "VALID_EXPORT_METADATA_MODES",
    "build_sanitized_export_exif",
    "embed_export_xmp",
    "format_lens_specification",
    "normalize_export_metadata_mode",
    "update_xmp_regions_only",
]
