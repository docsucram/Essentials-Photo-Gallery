"""
Zero-AI heuristic detection for Screenshots, Scans, Receipts & Documents.

Identifies non-camera screen captures and scanned/text-heavy documents purely
from indexed SQLite catalog metadata (filename tokens, missing camera EXIF,
screen display dimensions/formats, and indexed OCR text length) without any
neural model or image decoding overhead.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Filenames strongly indicating a screen capture, receipt, or document even if EXIF is quirky
SCREENSHOT_STRONG_FILENAME_TOKENS: tuple[str, ...] = (
    "screenshot",
    "screen shot",
    "screen_shot",
    "screen-shot",
    "snipping",
    "snip_",
    "_snip",
    "receipt",
    "invoice",
)

# Filename tokens counted only when camera EXIF, GPS, and detected faces are absent
NO_EXIF_SCAN_FILENAME_TOKENS: tuple[str, ...] = (
    "scan_",
    "_scan",
    "doc_",
    "document",
    "scrn",
)

SCREEN_IMAGE_EXTS: tuple[str, ...] = ("png", "bmp", "webp")

# Common desktop, laptop, tablet, and smartphone viewport dimensions (W, H) in either orientation
SCREEN_DIMENSIONS: tuple[tuple[int, int], ...] = (
    (750, 1334),
    (828, 1792),
    (1080, 1920),
    (1920, 1080),
    (1080, 2340),
    (1080, 2400),
    (1125, 2436),
    (1170, 2532),
    (1179, 2556),
    (1280, 720),
    (1280, 800),
    (1280, 1024),
    (1284, 2778),
    (1290, 2796),
    (1366, 768),
    (1440, 900),
    (1440, 2560),
    (2560, 1440),
    (1440, 3120),
    (1536, 864),
    (1600, 900),
    (1920, 1200),
    (2048, 1536),
    (1536, 2048),
    (2560, 1600),
    (2880, 1800),
    (3024, 1964),
    (3440, 1440),
    (3840, 2160),
)


def screenshot_doc_sql_clause(alias: str = "m", *, include: bool = True) -> str:
    """Returns a pure SQLite boolean expression matching screenshots, scans, and documents."""
    a = str(alias or "m").strip() or "m"
    no_cam_exif = (
        f"(COALESCE(TRIM({a}.camera_make), '') = '' "
        f"AND COALESCE(TRIM({a}.camera_model), '') = '' "
        f"AND {a}.exposure_time IS NULL "
        f"AND {a}.f_number IS NULL "
        f"AND {a}.iso IS NULL "
        f"AND {a}.focal_length IS NULL)"
    )
    no_gps = f"({a}.lat IS NULL AND {a}.lon IS NULL)"
    no_faces = (
        f"NOT EXISTS (SELECT 1 FROM media_people _mp "
        f"WHERE _mp.media_id = {a}.id AND COALESCE(_mp.state, 0) IN (0, 1))"
    )
    clean_non_photo = f"({no_cam_exif} AND {no_gps} AND {no_faces})"

    fn_col = f"LOWER(COALESCE({a}.filename, ''))"
    strong_fn = " OR ".join(f"{fn_col} LIKE '%{tok}%'" for tok in SCREENSHOT_STRONG_FILENAME_TOKENS)
    scan_fn = " OR ".join(f"{fn_col} LIKE '%{tok}%'" for tok in NO_EXIF_SCAN_FILENAME_TOKENS)

    ext_col = f"LOWER(LTRIM(COALESCE({a}.ext, ''), '.'))"
    ext_list = ",".join(f"'{e}'" for e in SCREEN_IMAGE_EXTS)
    dim_pairs = " OR ".join(
        f"({a}.width = {w} AND {a}.height = {h})" for (w, h) in SCREEN_DIMENSIONS
    )
    tall_scroll = (
        f"(COALESCE({a}.width, 0) BETWEEN 320 AND 1600 "
        f"AND COALESCE({a}.height, 0) >= 640 "
        f"AND CAST({a}.height AS REAL) >= CAST({a}.width AS REAL) * 1.95)"
    )
    screen_fmt = f"({clean_non_photo} AND {ext_col} IN ({ext_list}) AND (({dim_pairs}) OR {tall_scroll}))"
    ocr_len = f"LENGTH(TRIM(COALESCE({a}.ocr_text, '')))"
    ocr_heavy = f"({no_cam_exif} AND {ocr_len} >= 100 AND ({no_faces} OR {ocr_len} >= 180))"

    clause = (
        f"(COALESCE({a}.is_video, 0) = 0 AND ("
        f"({strong_fn}) "
        f"OR ({clean_non_photo} AND ({scan_fn})) "
        f"OR {screen_fmt} "
        f"OR {ocr_heavy}"
        f"))"
    )
    return clause if include else f"NOT {clause}"


def _read_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def is_screenshot_or_document(rec: Any) -> bool:
    """Python-side counterpart to screenshot_doc_sql_clause() for a media dict or MediaRecord."""
    if int(_read_field(rec, "is_video", 0) or 0):
        return False

    fname = str(_read_field(rec, "filename", "") or "").lower()
    if any(tok in fname for tok in SCREENSHOT_STRONG_FILENAME_TOKENS):
        return True

    has_cam_exif = bool(
        str(_read_field(rec, "camera_make", "") or "").strip()
        or str(_read_field(rec, "camera_model", "") or "").strip()
        or _read_field(rec, "exposure_time", None) is not None
        or _read_field(rec, "f_number", None) is not None
        or _read_field(rec, "iso", None) is not None
        or _read_field(rec, "focal_length", None) is not None
    )
    if has_cam_exif:
        return False

    has_gps = _read_field(rec, "lat", None) is not None or _read_field(rec, "lon", None) is not None
    has_faces = bool(_read_field(rec, "has_faces", False)) or int(_read_field(rec, "face_count", 0) or 0) > 0

    if not has_gps and not has_faces:
        if any(tok in fname for tok in NO_EXIF_SCAN_FILENAME_TOKENS):
            return True

        ext = str(_read_field(rec, "ext", "") or "").lower().lstrip(".")
        width = int(_read_field(rec, "width", 0) or 0)
        height = int(_read_field(rec, "height", 0) or 0)
        if ext in SCREEN_IMAGE_EXTS:
            if (width, height) in SCREEN_DIMENSIONS:
                return True
            if 320 <= width <= 1600 and height >= 640 and float(height) >= float(width) * 1.95:
                return True

    ocr_text = str(_read_field(rec, "ocr_text", "") or "").strip()
    min_ocr_len = 180 if has_faces else 100
    if len(ocr_text) >= min_ocr_len:
        return True

    return False
