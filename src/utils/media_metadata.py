"""
Pure-Python media metadata extraction (EXIF, IPTC, XMP, MP4 mvhd/tkhd, and
camera filename timestamp heuristics).

Kept free of db/, workers/, and ui/ imports so both catalog schema migrations
(src/db/connection.py) and background scan workers (src/workers/) can extract
metadata without circular imports.
"""

from __future__ import annotations

import calendar
import datetime
import math
import os
import re
import struct
from pathlib import Path
from typing import Any


from src.utils.export_metadata import format_lens_specification
from src.utils.runtime_helpers import _to_degrees_from_exif_gps
from src.utils.xmp_parser import (
    _ms_percent_to_stars,
    _parse_iso_or_exif_datetime,
    parse_xmp_packet_bytes,
    read_xmp_from_file,
)


_CAMERA_BOILERPLATE_PREFIXES: tuple[str, ...] = (
    "olympus digital camera",
    "sony dsc",
    "konica minolta digital camera",
    "minolta digital camera",
    "dcf 1.0",
    "exif_jpeg_",
    "default",
)


def _is_camera_boilerplate_description(text: str) -> bool:
    low = text.strip().lower()
    if not low:
        return True
    return any(low == p or low.startswith(p) for p in _CAMERA_BOILERPLATE_PREFIXES)


def _format_rational(val: Any) -> float | None:
    try:
        if isinstance(val, tuple) and len(val) == 2:
            return float(val[0]) / float(val[1]) if val[1] != 0 else None
        return float(val)
    except Exception:
        return None


def _format_exposure_str(val: Any) -> str | None:
    r = _format_rational(val)
    if r is None or r <= 0:
        return None
    if r < 1.0:
        return f"1/{int(round(1.0 / r))}s"
    return f"{r:.2f}s"


_35MM_DIAG_MM = 43.2666  # hypot(36.0, 24.0)
_FOCAL_PLANE_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0}
_HEIF_OPENER_REGISTERED = False


def _ensure_heif_opener(file_path: Path | str) -> None:
    """Lazily registers pillow_heif once when inspecting HEIC/HEIF headers."""
    global _HEIF_OPENER_REGISTERED
    if _HEIF_OPENER_REGISTERED or not str(file_path).lower().endswith((".heic", ".heif", ".hif")):
        return
    _HEIF_OPENER_REGISTERED = True
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        pass


def _extract_exif_maps(exif_raw: Any) -> tuple[dict[Any, Any], dict[Any, Any]]:
    """Extracts top-level EXIF + Exif Sub-IFD (0x8769) under both tag names and numeric IDs."""
    from PIL import ExifTags

    readable: dict[Any, Any] = {}
    sub: dict[Any, Any] = {}
    if not exif_raw:
        return readable, sub
    for k, v in exif_raw.items():
        readable[k] = v
        readable[ExifTags.TAGS.get(k, k)] = v
    sub.update(readable)
    try:
        exif_ifd = exif_raw.get_ifd(0x8769)
        if not exif_ifd:
            exif_ifd = exif_raw.get_ifd(ExifTags.IFD.Exif)
        if exif_ifd:
            for k, v in exif_ifd.items():
                sub[k] = v
                sub[ExifTags.TAGS.get(k, k)] = v
    except Exception:
        pass
    return readable, sub


_INTERCHANGEABLE_LENS_RE = re.compile(
    r"\b(?:eos|ilce|slt|nikon\s+[dz]\d|x-t\d|x-pro|x-e\d|x-h\d|x-s\d|gfx|dc-[sg]\d|om-\d|e-m\d|pen[-\s]|leica\s+(?:m|sl)|pentax\s+k)\b",
    re.I,
)
_CROP_FALLBACK_RULES: tuple[tuple[re.Pattern[str], float], ...] = (
    (re.compile(r"\bpowershot\s+(?:g\d*|s9[05]|s1[012]0)\b", re.I), 4.5),
    (re.compile(r"\b(?:powershot\s+(?:a|sd|sx|elph)|ixus)", re.I), 5.6),
    (re.compile(r"\bfinepix\s*(?:[fjzae]\d|xp|\d)", re.I), 5.6),
    (re.compile(r"\bdsc-rx100", re.I), 2.7),
    (re.compile(r"\bdsc-[wpnth]", re.I), 5.6),
    (re.compile(r"\b(?:cyber-?shot|fdmavica|hdr-)", re.I), 6.0),
    (re.compile(r"\bolympus\b.*\b(?:u|µ|sp|c)[-\s]?\d", re.I), 5.6),
    (re.compile(r"\bcoolpix\b", re.I), 5.6),
    (re.compile(r"\bnikon\s+e\d", re.I), 6.0),
    (re.compile(r"\bdmc-(?:tz|zs|fx|fs|ft|lz|fh|fp|sz)\d", re.I), 5.6),
    (re.compile(r"\bex-[a-z]?\d", re.I), 5.6),
    (re.compile(r"\beasyshare\b|\bkodak\s+[zmc]\d|\b(?:sanyo|dc210)\b", re.I), 6.0),
    (re.compile(r"\bxq-", re.I), 4.7),
    (re.compile(r"\bsony\s*ericsson\b", re.I), 7.0),
    (re.compile(r"\b(?:d58\d*|f83\d*|e58\d*|e66\d*|g8\d*|h8\d*|so-\d|xperia)", re.I), 5.7),
    (re.compile(r"\bhtc\b", re.I), 7.5),
    (re.compile(r"\b(?:nokia|hmd\s+global)\b", re.I), 5.6),
    (re.compile(r"\b(?:nexus|tegra|jolla)\b", re.I), 6.5),
    (re.compile(r"\bsamsung\b.*\b(?:sm-|gt-|galaxy|pl|dv|nv)|(?:^|\s)(?:sm-|gt-|galaxy)\s*[a-z0-9]", re.I), 5.6),
    (re.compile(r"\biphone\s*1[4-9]\b", re.I), 3.6),
    (re.compile(r"\biphone\b", re.I), 5.8),
    (re.compile(r"\bpixel\s*(?:[6-9]|1\d)\b", re.I), 3.8),
    (re.compile(r"\bpixel\s*[1-5]\b|\bpixel\b", re.I), 5.5),
)


def format_camera_display_name(make: str | None, model: str | None) -> str:
    """Formats Make + Model cleanly without duplicating manufacturer prefixes."""
    mk = str(make or "").strip("\x00 ")
    md = str(model or "").strip("\x00 ")
    if not mk:
        return md
    if not md:
        return mk
    mk_low = mk.lower()
    md_low = md.lower()
    if md_low.startswith(mk_low):
        return md
    first_tok = mk_low.split()[0]
    if len(first_tok) >= 3 and md_low.startswith(first_tok + " "):
        return md
    return f"{mk} {md}"


def compute_focal_length_35mm(
    focal_length: Any,
    focal_length_35mm_tag: Any = None,
    exif_dict: dict[Any, Any] | None = None,
    width: int | None = None,
    height: int | None = None,
    camera_make: str = "",
    camera_model: str = "",
) -> float | None:
    """Resolves 35mm-equivalent focal length via Direct EXIF -> FocalPlane math -> Camera lookup."""
    ex = exif_dict if isinstance(exif_dict, dict) else {}

    # Tier 1: Direct EXIF FocalLengthIn35mmFilm (0xA405)
    t1_raw = focal_length_35mm_tag
    if t1_raw is None:
        t1_raw = ex.get("FocalLengthIn35mmFilm")
    if t1_raw is None:
        t1_raw = ex.get(0xA405)
    t1_val = _format_rational(t1_raw) if t1_raw is not None else None
    if t1_val is not None and 1.0 <= t1_val <= 3000.0:
        return round(float(t1_val), 1)

    fl = _format_rational(focal_length) if focal_length is not None else None
    if fl is None or fl <= 0.0:
        return None

    # Tier 2: EXIF FocalPlane sensor-size math (0xA20E, 0xA20F, 0xA210)
    w_i = int(width or 0)
    h_i = int(height or 0)
    x_res = _format_rational(ex.get("FocalPlaneXResolution") if ex.get("FocalPlaneXResolution") is not None else ex.get(0xA20E))
    y_res = _format_rational(ex.get("FocalPlaneYResolution") if ex.get("FocalPlaneYResolution") is not None else ex.get(0xA20F))
    unit_raw = ex.get("FocalPlaneResolutionUnit") if ex.get("FocalPlaneResolutionUnit") is not None else ex.get(0xA210)
    unit_i = int(_format_rational(unit_raw) or 0) if unit_raw is not None else 0
    unit_mm = _FOCAL_PLANE_UNIT_MM.get(unit_i)
    if w_i > 0 and h_i > 0 and x_res and y_res and x_res > 0 and y_res > 0 and unit_mm:
        sensor_w = (float(w_i) / float(x_res)) * unit_mm
        sensor_h = (float(h_i) / float(y_res)) * unit_mm
        diag = math.hypot(sensor_w, sensor_h)
        if diag > 0.0:
            crop = _35MM_DIAG_MM / diag
            if 0.5 <= crop <= 10.0:
                return round(float(fl) * crop, 1)

    # Tier 3: Small-sensor compact / smartphone crop-factor lookup
    cam = f"{camera_make or ''} {camera_model or ''}".strip()
    if cam:
        for pat, crop in _CROP_FALLBACK_RULES:
            if pat.search(cam):
                return round(float(fl) * crop, 1)

    # Tier 3b: Small-sensor physics safeguard (< 8mm physical focal length on non-ILC cameras)
    if 0.0 < fl < 8.0 and (not cam or not _INTERCHANGEABLE_LENS_RE.search(cam)):
        return round(float(fl) * 6.0, 1)
    return None


def extract_focal_length_35mm_from_file(
    file_path: Path | str,
    *,
    width: int | None = None,
    height: int | None = None,
    focal_length: float | None = None,
    camera_make: str = "",
    camera_model: str = "",
) -> float | None:
    """Zero-decode EXIF header reader returning 35mm-equivalent focal length (or None)."""
    from PIL import Image

    try:
        _ensure_heif_opener(file_path)
        with Image.open(file_path) as img:
            raw_w = int(img.width or width or 0) or None
            raw_h = int(img.height or height or 0) or None
            readable, sub = _extract_exif_maps(img.getexif())
            mk = str(camera_make or readable.get("Make") or "").strip("\x00 ")
            md = str(camera_model or readable.get("Model") or "").strip("\x00 ")
            fl = focal_length
            if fl is None:
                fl_raw = sub.get("FocalLength") if sub.get("FocalLength") is not None else sub.get(0x920A)
                if fl_raw is not None:
                    fl = _format_rational(fl_raw)
            fl35_tag = sub.get("FocalLengthIn35mmFilm") if sub.get("FocalLengthIn35mmFilm") is not None else sub.get(0xA405)
            return compute_focal_length_35mm(fl, fl35_tag, sub, raw_w, raw_h, mk, md)
    except Exception:
        return compute_focal_length_35mm(focal_length, None, None, width, height, camera_make, camera_model)


_MAC_EPOCH_OFFSET = 2082844800  # seconds between 1904-01-01 (HFS+) and 1970-01-01 (Unix)
_MIN_VALID_CAMERA_EPOCH = 315532800   # 1980-01-01 00:00:00 UTC
_MAX_VALID_CAMERA_EPOCH = 2208988800  # 2040-01-01 00:00:00 UTC

_FB_MULTI_ID_RE = re.compile(r"^\d{5,}_\d{10,}_\d{5,}")
_FILENAME_TS_RE = re.compile(
    r"(?:^|(?<!\d))(?:VID_|IMG_|PXL_|WP_|PANO_|PHOTO_)?(19[89]\d|20[0-3]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])[\s_T-]+([01]\d|2[0-3])[._:-]?([0-5]\d)[._:-]?([0-5]\d)(?:[._]?\d{1,3})?(?!\d)"
)
_FILENAME_DATE_ONLY_RE = re.compile(
    r"(?:^|(?<=[_\-\s]))(?:WP_|VID[-_]|IMG[-_]|PANO_|PHOTO_|DSCF\d+_)(19[89]\d|20[0-3]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"
)


def _timestamp_from_filename(stem: str) -> int | None:
    """Parses camera-style filename timestamps (e.g. '2019-01-27 13.04.39' or 'WP_20130725_007') into a naive epoch."""
    if _FB_MULTI_ID_RE.match(stem):
        return None
    m = _FILENAME_TS_RE.search(stem)
    if m:
        try:
            y, mo, d, hh, mi, ss = (int(g) for g in m.groups())
            return int(calendar.timegm(datetime.datetime(y, mo, d, hh, mi, ss).timetuple()))
        except (ValueError, OverflowError):
            pass
    m_date = _FILENAME_DATE_ONLY_RE.search(stem)
    if m_date:
        try:
            y, mo, d = (int(g) for g in m_date.groups())
            return int(calendar.timegm(datetime.datetime(y, mo, d, 12, 0, 0).timetuple()))
        except (ValueError, OverflowError):
            pass
    return None


def _extract_mp4_creation_time(file_path: Path | str) -> int | None:
    """
    Walks ISO BMFF top-level atoms (never reading 'mdat' payloads) and returns the
    'mvhd' creation_time converted to a Unix epoch, or None.
    Supports both standard QuickTime 1904 HFS+ epoch values (> _MAC_EPOCH_OFFSET) and
    Android/camera encoders that wrote Unix 1970 epoch seconds directly into 'mvhd'.
    """
    try:
        with open(file_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_end = f.tell()
            f.seek(0)

            def _walk(start: int, end: int, want: bytes) -> tuple[int, int] | None:
                pos = start
                while pos + 8 <= end:
                    f.seek(pos)
                    hdr = f.read(8)
                    if len(hdr) < 8:
                        return None
                    size, box_type = struct.unpack(">I4s", hdr)
                    header_len = 8
                    if size == 1:
                        ext = f.read(8)
                        if len(ext) < 8:
                            return None
                        size = struct.unpack(">Q", ext)[0]
                        header_len = 16
                    elif size == 0:
                        size = end - pos
                    if size < header_len:
                        return None
                    if box_type == want:
                        return pos + header_len, min(pos + size, end)
                    pos += size
                return None

            moov = _walk(0, file_end, b"moov")
            if moov is None:
                return None
            mvhd = _walk(moov[0], moov[1], b"mvhd")
            if mvhd is None:
                return None
            f.seek(mvhd[0])
            data = f.read(12)
            if len(data) < 8:
                return None
            version = data[0]
            if version == 1:
                if len(data) < 12:
                    return None
                creation = struct.unpack(">Q", data[4:12])[0]
            else:
                creation = struct.unpack(">I", data[4:8])[0]
            if creation > _MAC_EPOCH_OFFSET:
                ts = int(creation - _MAC_EPOCH_OFFSET)
                if _MIN_VALID_CAMERA_EPOCH <= ts <= _MAX_VALID_CAMERA_EPOCH:
                    return ts
            elif _MIN_VALID_CAMERA_EPOCH <= creation <= _MAC_EPOCH_OFFSET:
                return int(creation)
    except Exception:
        return None
    return None


def _extract_mp4_orientation(file_path: Path | str) -> int:
    """
    Extracts display orientation (1, 3, 6, 8) from MP4/MOV track header matrix ('tkhd').
    Defaults to 1 (normal / 0 deg) if not found.
    """
    try:
        with open(file_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_end = f.tell()
            f.seek(0)

            def _walk(start: int, end: int, want: bytes) -> tuple[int, int] | None:
                pos = start
                while pos + 8 <= end:
                    f.seek(pos)
                    hdr = f.read(8)
                    if len(hdr) < 8:
                        return None
                    size, box_type = struct.unpack(">I4s", hdr)
                    header_len = 8
                    if size == 1:
                        ext = f.read(8)
                        if len(ext) < 8:
                            return None
                        size = struct.unpack(">Q", ext)[0]
                        header_len = 16
                    elif size == 0:
                        size = end - pos
                    if size < header_len:
                        return None
                    if box_type == want:
                        return pos + header_len, min(pos + size, end)
                    pos += size
                return None

            moov = _walk(0, file_end, b"moov")
            if moov is None:
                return 1
            trak_pos = moov[0]
            while trak_pos + 8 <= moov[1]:
                f.seek(trak_pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                trak_size, trak_type = struct.unpack(">I4s", hdr)
                trak_hlen = 8
                if trak_size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    trak_size = struct.unpack(">Q", ext)[0]
                    trak_hlen = 16
                elif trak_size == 0:
                    trak_size = moov[1] - trak_pos
                if trak_type == b"trak":
                    tkhd = _walk(trak_pos + trak_hlen, min(trak_pos + trak_size, moov[1]), b"tkhd")
                    if tkhd is not None:
                        f.seek(tkhd[0])
                        ver_flags = f.read(4)
                        if len(ver_flags) == 4:
                            ver = ver_flags[0]
                            matrix_offset = 40 if ver == 0 else 52
                            f.seek(tkhd[0] + matrix_offset)
                            mdata = f.read(36)
                            if len(mdata) == 36:
                                vals = struct.unpack(">9i", mdata)
                                a, b, _, c, d = vals[0], vals[1], vals[2], vals[3], vals[4]
                                if a != 65536 or b != 0 or c != 0 or d != 65536:
                                    deg = int(round(math.degrees(math.atan2(b, a)))) % 360
                                    orient = {0: 1, 90: 6, 180: 3, 270: 8}.get(deg, 1)
                                    if orient != 1:
                                        return orient
                trak_pos += trak_size
    except Exception:
        return 1
    return 1


def _find_embedded_xmp_packet(file_path: Path | str, chunk_bytes: int = 1024 * 1024) -> bytes | None:
    """Scans the first and last 1 MB of a video container for an embedded <x:xmpmeta> packet."""
    try:
        size = os.path.getsize(file_path)
        with open(file_path, "rb") as f:
            chunks = [f.read(chunk_bytes)]
            if size > chunk_bytes:
                f.seek(max(chunk_bytes, size - chunk_bytes))
                chunks.append(f.read(chunk_bytes))
        for blob in chunks:
            s = blob.find(b"<x:xmpmeta")
            if s < 0:
                continue
            e = blob.find(b"</x:xmpmeta>", s)
            if e >= 0:
                return blob[s : e + len(b"</x:xmpmeta>")]
    except Exception:
        return None
    return None


def _parse_video_xmp_packet(packet: bytes) -> dict[str, Any]:
    """Parses an embedded XMP packet (rating, date_taken, caption, tags) from a video container."""
    try:
        parsed = parse_xmp_packet_bytes(packet)
        if isinstance(parsed, dict) and (
            parsed.get("rating") is not None
            or parsed.get("date_taken") is not None
            or parsed.get("caption")
            or parsed.get("hierarchical_tags")
        ):
            return parsed
    except Exception:
        pass

    out: dict[str, Any] = {}
    text = packet.decode("utf-8", errors="ignore")
    m = re.search(r'MicrosoftPhoto:Rating\s*=\s*["\'](\d+)["\']|<MicrosoftPhoto:Rating>\s*(\d+)\s*<', text)
    if m:
        out["rating"] = _ms_percent_to_stars(int(m.group(1) or m.group(2)))
    else:
        m = re.search(r'xmp:Rating\s*=\s*["\'](\d+)["\']|<xmp:Rating>\s*(\d+)\s*<', text)
        if m:
            out["rating"] = max(0, min(5, int(m.group(1) or m.group(2))))
    m = re.search(r'xmp:CreateDate\s*=\s*["\']([^"\']+)["\']|<xmp:CreateDate>\s*([^<\s]+)\s*<', text)
    if m:
        try:
            out["date_taken"] = _parse_iso_or_exif_datetime(m.group(1) or m.group(2))
        except Exception:
            pass
    m = re.search(r"<dc:description>.*?<rdf:li[^>]*>([^<]*)</rdf:li>", text, re.S)
    if m and m.group(1).strip():
        out["caption"] = m.group(1).strip()
    sub = re.search(r"<dc:subject>(.*?)</dc:subject>", text, re.S)
    if sub:
        tags = [t.strip() for t in re.findall(r"<rdf:li[^>]*>([^<]*)</rdf:li>", sub.group(1)) if t.strip()]
        if tags:
            out["hierarchical_tags"] = tags
    return out


def extract_media_metadata(file_path: Path, is_video: bool) -> dict[str, Any]:
    """
    Extracts EXIF, XMP, and video stream metadata from `file_path` without decoding full image pixels.
    """
    from PIL import ExifTags, Image, IptcImagePlugin

    meta: dict[str, Any] = {
        "width": None,
        "height": None,
        "orientation": 1,
        "date_taken": None,
        "rating": 0,
        "caption": "",
        "camera_make": None,
        "camera_model": None,
        "lens_model": None,
        "author": None,
        "exposure_time": None,
        "f_number": None,
        "focal_length": None,
        "focal_length_35mm": None,
        "iso": None,
        "lat": None,
        "lon": None,
        "duration_ms": None,
        "video_codec": None,
        "video_fps": None,
        "is_hdr": 0,
        "hierarchical_tags": [],
        "people": [],
    }

    if not is_video:
        exif_rating_val = 0
        raw_w: int | None = None
        raw_h: int | None = None
        exif_img_desc: str = ""
        try:
            from src.imaging.hdr_detector import is_ultra_hdr_jpeg
            meta["is_hdr"] = 1 if is_ultra_hdr_jpeg(file_path) else 0
        except Exception:
            meta["is_hdr"] = 0
        try:
            _ensure_heif_opener(file_path)
            with Image.open(file_path) as img:
                raw_w, raw_h = img.width, img.height
                meta["width"], meta["height"] = img.width, img.height
                exif_raw = img.getexif()
                if exif_raw:
                    readable, sub = _extract_exif_maps(exif_raw)
                    raw_desc = readable.get("ImageDescription") or readable.get(0x010E)
                    if raw_desc:
                        desc_s = str(raw_desc).strip("\x00 ").strip()
                        if desc_s and not _is_camera_boilerplate_description(desc_s):
                            exif_img_desc = desc_s
                    orient = readable.get("Orientation")
                    if isinstance(orient, int) and 1 <= orient <= 8:
                        meta["orientation"] = orient
                        if orient in (5, 6, 7, 8):
                            meta["width"], meta["height"] = img.height, img.width

                    # DateTimeOriginal is the true Date Taken. Fall back to DateTimeDigitized.
                    # Never fall back to Tag 306 (DateTime) because Tag 306 is the file modification
                    # timestamp updated whenever an editor or viewer saves/rotates the file.
                    dt_str = (
                        sub.get("DateTimeOriginal")
                        or readable.get("DateTimeOriginal")
                        or sub.get("DateTimeDigitized")
                        or readable.get("DateTimeDigitized")
                    )
                    if dt_str:
                        meta["date_taken"] = _parse_iso_or_exif_datetime(str(dt_str))

                    if readable.get("Make"):
                        meta["camera_make"] = str(readable["Make"]).strip("\x00 ")
                    if readable.get("Model"):
                        meta["camera_model"] = str(readable["Model"]).strip("\x00 ")
                    if readable.get("Artist"):
                        meta["author"] = str(readable["Artist"]).strip("\x00 ")

                    # Check Exif SubIFD for ExposureTime, FNumber, FocalLength, ISO
                    if sub:
                        if "ExposureTime" in sub:
                            meta["exposure_time"] = _format_exposure_str(sub["ExposureTime"])
                        if "FNumber" in sub:
                            meta["f_number"] = _format_rational(sub["FNumber"])
                        if "FocalLength" in sub or 0x920A in sub:
                            fl_raw = sub.get("FocalLength") if sub.get("FocalLength") is not None else sub.get(0x920A)
                            meta["focal_length"] = _format_rational(fl_raw)
                        fl35_tag = sub.get("FocalLengthIn35mmFilm") if sub.get("FocalLengthIn35mmFilm") is not None else sub.get(0xA405)
                        meta["focal_length_35mm"] = compute_focal_length_35mm(
                            meta["focal_length"],
                            fl35_tag,
                            sub,
                            raw_w,
                            raw_h,
                            meta.get("camera_make") or "",
                            meta.get("camera_model") or "",
                        )
                        iso_raw = sub.get("ISOSpeedRatings")
                        if iso_raw is None:
                            iso_raw = sub.get(0x8827)
                        if iso_raw is None:
                            iso_raw = sub.get("RecommendedExposureIndex") or sub.get(0x8832)
                        if iso_raw is None:
                            iso_raw = sub.get("StandardOutputSensitivity") or sub.get(0x8831)
                        if iso_raw is not None:
                            try:
                                meta["iso"] = int(iso_raw[0] if isinstance(iso_raw, tuple) else iso_raw)
                            except Exception:
                                pass
                        if "LensModel" in sub and sub["LensModel"]:
                            meta["lens_model"] = str(sub["LensModel"]).strip("\x00 ")
                        if not meta["lens_model"]:
                            spec_raw = sub.get("LensSpecification") if sub.get("LensSpecification") is not None else sub.get(0xA432)
                            make_raw = sub.get("LensMake") if sub.get("LensMake") is not None else sub.get(0xA435)
                            meta["lens_model"] = format_lens_specification(spec_raw, make_raw)

                    # Check GPS IFD
                    try:
                        gps_ifd = exif_raw.get_ifd(ExifTags.IFD.GPSInfo)
                        if gps_ifd:
                            lat_val = gps_ifd.get(2)
                            lat_ref = gps_ifd.get(1)
                            lon_val = gps_ifd.get(4)
                            lon_ref = gps_ifd.get(3)
                            if lat_val and lat_ref and lon_val and lon_ref:
                                lat_deg = _to_degrees_from_exif_gps(lat_val)
                                lon_deg = _to_degrees_from_exif_gps(lon_val)
                                if str(lat_ref).upper().startswith("S"):
                                    lat_deg = -lat_deg
                                if str(lon_ref).upper().startswith("W"):
                                    lon_deg = -lon_deg
                                if abs(lat_deg) < 1e-5 and abs(lon_deg) < 1e-5:
                                    lat_deg = None
                                    lon_deg = None
                                meta["lat"] = lat_deg
                                meta["lon"] = lon_deg
                    except Exception:
                        pass

                    # EXIF Rating (tag 18246 = Rating, 18249 = RatingPercent)
                    r_val = exif_raw.get(18246)
                    if r_val is not None:
                        try:
                            exif_rating_val = int(r_val)
                        except Exception:
                            pass
                    if exif_rating_val == 0:
                        pct = exif_raw.get(18249)
                        if pct is not None:
                            try:
                                pct_int = int(pct)
                                if pct_int >= 88:
                                    exif_rating_val = 5
                                elif pct_int >= 63:
                                    exif_rating_val = 4
                                elif pct_int >= 38:
                                    exif_rating_val = 3
                                elif pct_int >= 13:
                                    exif_rating_val = 2
                                elif pct_int >= 1:
                                    exif_rating_val = 1
                            except Exception:
                                pass

                    # Windows XP tags (XPKeywords=40094, XPTitle=40091, XPComment=40092, XPSubject=40095, XPAuthor=40093)
                    xp_kw = exif_raw.get(40094)
                    if xp_kw:
                        try:
                            if isinstance(xp_kw, bytes):
                                kw_str = xp_kw.decode("utf-16le", errors="ignore").rstrip("\x00")
                            else:
                                kw_str = str(xp_kw).rstrip("\x00")
                            for kw in kw_str.split(";"):
                                kw_s = kw.strip().replace("|", "/")
                                if not kw_s:
                                    continue
                                leaf = kw_s.split("/")[-1].strip().lower()
                                if "/" in kw_s:
                                    if kw_s not in meta["hierarchical_tags"]:
                                        meta["hierarchical_tags"].append(kw_s)
                                else:
                                    existing_leaves = {t.split("/")[-1].strip().lower() for t in meta["hierarchical_tags"]}
                                    if leaf not in existing_leaves and kw_s not in meta["hierarchical_tags"]:
                                        meta["hierarchical_tags"].append(kw_s)
                        except Exception:
                            pass

                    if not meta["author"]:
                        xp_auth = exif_raw.get(40093)
                        if xp_auth:
                            try:
                                if isinstance(xp_auth, bytes):
                                    meta["author"] = xp_auth.decode("utf-16le", errors="ignore").rstrip("\x00").strip()
                                else:
                                    meta["author"] = str(xp_auth).rstrip("\x00").strip()
                            except Exception:
                                pass

                    for xp_cap_tag in (40095, 40091, 40092):
                        if not meta["caption"]:
                            xp_cap = exif_raw.get(xp_cap_tag)
                            if xp_cap:
                                try:
                                    if isinstance(xp_cap, bytes):
                                        c_s = xp_cap.decode("utf-16le", errors="ignore").rstrip("\x00").strip()
                                    else:
                                        c_s = str(xp_cap).rstrip("\x00").strip()
                                    if c_s:
                                        meta["caption"] = c_s
                                except Exception:
                                    pass

                # IPTC metadata
                try:
                    from PIL import IptcImagePlugin

                    iptc = IptcImagePlugin.getiptcinfo(img)
                    if iptc:
                        # (2, 25) Keywords
                        iptc_kw = iptc.get((2, 25))
                        if iptc_kw:
                            if isinstance(iptc_kw, (list, tuple)):
                                for k in iptc_kw:
                                    k_s = k.decode("utf-8", errors="ignore").strip() if isinstance(k, bytes) else str(k).strip()
                                    if k_s and k_s not in meta["hierarchical_tags"]:
                                        meta["hierarchical_tags"].append(k_s)
                            else:
                                k_s = iptc_kw.decode("utf-8", errors="ignore").strip() if isinstance(iptc_kw, bytes) else str(iptc_kw).strip()
                                if k_s and k_s not in meta["hierarchical_tags"]:
                                    meta["hierarchical_tags"].append(k_s)
                        # (2, 120) Caption/Abstract
                        if not meta["caption"]:
                            iptc_cap = iptc.get((2, 120))
                            if iptc_cap:
                                c_s = iptc_cap.decode("utf-8", errors="ignore").strip() if isinstance(iptc_cap, bytes) else str(iptc_cap).strip()
                                if c_s:
                                    meta["caption"] = c_s
                except Exception:
                    pass

        except Exception:
            pass

        if (meta["width"] is None or meta["height"] is None) and Path(file_path).suffix.lower() in (".jxr", ".wdp", ".hdp"):
            try:
                from src.imaging.wic_decoder import get_jxr_dimensions

                dims = get_jxr_dimensions(file_path)
                if dims is not None:
                    meta["width"], meta["height"] = dims
            except Exception:
                pass

        # Parse embedded XMP packet (tags, people regions, rating, caption, date_taken)
        xmp = read_xmp_from_file(
            file_path,
            image_width=meta.get("width"),
            image_height=meta.get("height"),
            raw_width=raw_w,
            raw_height=raw_h,
            orientation=meta.get("orientation", 1),
        )
        if xmp.get("rating") is not None:
            xr = int(xmp["rating"])
            if xr == -1:
                meta["rating"] = 0
                meta["is_rejected"] = 1
            elif xr > 0:
                meta["rating"] = xr
        elif exif_rating_val > 0:
            meta["rating"] = exif_rating_val

        if xmp.get("orientation") is not None:
            new_orient = int(xmp["orientation"])
            if 1 <= new_orient <= 8:
                meta["orientation"] = new_orient
        if meta.get("date_taken") is None and xmp.get("date_taken") is not None:
            meta["date_taken"] = xmp["date_taken"]
        if xmp.get("caption"):
            meta["caption"] = xmp["caption"]
        elif not meta["caption"] and exif_img_desc:
            meta["caption"] = exif_img_desc
        if xmp.get("hierarchical_tags"):
            meta["hierarchical_tags"] = list(xmp["hierarchical_tags"])
        if xmp.get("people"):
            meta["people"] = xmp["people"]

    else:
        # Video stream metadata via OpenCV
        try:
            import cv2

            cap = cv2.VideoCapture(str(file_path))
            try:
                if cap.isOpened():
                    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    rot_meta = float(cap.get(cv2.CAP_PROP_ORIENTATION_META) or 0.0)
                    orient = {0: 1, 90: 6, 180: 3, 270: 8}.get(int(round(rot_meta)) % 360, 1)
                    if orient == 1:
                        orient = _extract_mp4_orientation(file_path)
                    meta["orientation"] = orient
                    if w > 0 and h > 0:
                        if orient in (5, 6, 7, 8):
                            meta["width"] = h
                            meta["height"] = w
                        else:
                            meta["width"] = w
                            meta["height"] = h
                    fps = float(cap.get(cv2.CAP_PROP_FPS))
                    frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                    duration_sec = (frame_count / fps) if fps > 0 and frame_count > 0 else 0.0
                    if fps > 0:
                        meta["video_fps"] = round(fps, 2)
                        meta["fps"] = round(fps, 2)
                    if duration_sec > 0:
                        meta["duration_ms"] = int(duration_sec * 1000)
                        meta["duration"] = duration_sec
                        try:
                            size_bytes = os.path.getsize(file_path)
                            meta["bitrate_kbps"] = int((size_bytes * 8) / (duration_sec * 1000))
                        except OSError:
                            pass
                    fourcc = int(cap.get(cv2.CAP_PROP_FOURCC))
                    codec = "".join(chr((fourcc >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00 ")
                    if codec:
                        meta["video_codec"] = codec
            finally:
                cap.release()
        except Exception:
            pass

        # 1. XMP: sidecar first, then embedded packet inside the container
        xmp: dict[str, Any] = {}
        try:
            xmp = read_xmp_from_file(file_path) or {}
        except Exception:
            xmp = {}
        if not xmp.get("rating"):
            packet = _find_embedded_xmp_packet(file_path)
            if packet:
                emb = _parse_video_xmp_packet(packet)
                for k, v in emb.items():
                    if not xmp.get(k) and v not in (None, "", []):
                        xmp[k] = v

        if xmp.get("rating") is not None:
            xr = int(xmp["rating"])
            if xr == -1:
                meta["rating"] = 0
                meta["is_rejected"] = 1
            elif xr > 0:
                meta["rating"] = xr
        if xmp.get("caption"):
            meta["caption"] = xmp["caption"]
        if xmp.get("hierarchical_tags"):
            for t in xmp["hierarchical_tags"]:
                if t not in meta["hierarchical_tags"]:
                    meta["hierarchical_tags"].append(t)
        xmp_dt = xmp.get("date_taken")
        recovered_xmp_dt: int | None = None
        if xmp_dt is not None and xmp_dt < _MIN_VALID_CAMERA_EPOCH:
            # Exiv2 / digiKam sidecar bug: subtracted _MAC_EPOCH_OFFSET (66 years) from a Unix timestamp
            # (turning 2012-2014 into 1946-1948) or wrote unset epoch zero (1904-01-01 / 1969-12-31).
            shifted = int(xmp_dt) + _MAC_EPOCH_OFFSET
            if _MIN_VALID_CAMERA_EPOCH <= shifted <= _MAX_VALID_CAMERA_EPOCH:
                recovered_xmp_dt = shifted
            xmp_dt = None

        mvhd_dt = _extract_mp4_creation_time(file_path)
        fn_dt = _timestamp_from_filename(file_path.stem)

        if xmp_dt is not None:
            meta["date_taken"] = xmp_dt
        elif mvhd_dt is not None and fn_dt is not None:
            # If mvhd_dt and fn_dt represent the same capture within ~25h (e.g. Android 1904 leap-day +1d shift)
            # or mvhd_dt was truncated to midnight/hour (:00:00) while fn_dt has exact HH:MM:SS, prefer fn_dt.
            if abs(mvhd_dt - fn_dt) <= 90000 or (mvhd_dt % 3600 == 0 and fn_dt % 60 != 0):
                meta["date_taken"] = fn_dt
            else:
                meta["date_taken"] = mvhd_dt
        else:
            meta["date_taken"] = mvhd_dt or fn_dt or recovered_xmp_dt

    return meta



__all__ = [
    "_MAC_EPOCH_OFFSET",
    "_MAX_VALID_CAMERA_EPOCH",
    "_MIN_VALID_CAMERA_EPOCH",
    "_extract_mp4_creation_time",
    "_extract_mp4_orientation",
    "_find_embedded_xmp_packet",
    "_format_exposure_str",
    "_format_rational",
    "_parse_video_xmp_packet",
    "_timestamp_from_filename",
    "extract_media_metadata",
]
