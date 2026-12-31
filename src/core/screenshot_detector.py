"""
Zero-AI heuristic detection for Screenshots, Scans, Receipts & Documents.

Identifies non-camera screen captures and scanned/text-heavy documents purely
from indexed SQLite catalog metadata (filename tokens, missing camera EXIF,
screen display dimensions/formats, and indexed OCR text length) without any
neural model or image decoding overhead.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
from typing import Any


# Screenshot-specific filename tokens (screen captures, snips)
SCREENSHOT_ONLY_FILENAME_TOKENS: tuple[str, ...] = (
    "screenshot",
    "screen shot",
    "screen_shot",
    "screen-shot",
    "snipping",
    "snip_",
    "_snip",
    "scrn",
)

# Document-specific strong filename tokens
DOCUMENT_STRONG_FILENAME_TOKENS: tuple[str, ...] = (
    "receipt",
    "invoice",
)

# Combined strong tokens kept for backward compatibility
SCREENSHOT_STRONG_FILENAME_TOKENS: tuple[str, ...] = (
    *SCREENSHOT_ONLY_FILENAME_TOKENS,
    *DOCUMENT_STRONG_FILENAME_TOKENS,
)

# Document scan filename tokens counted only when camera EXIF, GPS, and detected faces are absent
DOCUMENT_NO_EXIF_FILENAME_TOKENS: tuple[str, ...] = (
    "scan_",
    "_scan",
    "doc_",
    "document",
)

NO_EXIF_SCAN_FILENAME_TOKENS: tuple[str, ...] = (
    *DOCUMENT_NO_EXIF_FILENAME_TOKENS,
    "scrn",
)

# Flatbed / sheetfed scanner Make/Model tokens (EXIF has Make/Model but no camera exposure fields)
SCANNER_EXIF_TOKENS: tuple[str, ...] = (
    "scanner",
    "deskjet",
    "officejet",
    "envy",
    "laserjet",
    "photosmart",
    "scanjet",
    "canoscan",
    "lide",
    "pixma",
    "perfection",
    "workforce",
    "ecotank",
    "scansnap",
    "twain",
    "wia",
    "sane",
    "vuescan",
    "naps2",
    "epson",
    "brother",
    "xerox",
    "plustek",
    "mustek",
)

# Exact folder-name / path-segment markers (matched on segment boundaries to avoid "Tuscany"/"Landscape")
SCREENSHOT_FOLDER_SEGMENTS: tuple[str, ...] = ("screenshot", "screenshots")
DOCUMENT_FOLDER_SEGMENTS: tuple[str, ...] = ("scan", "scans", "document", "documents", "receipt", "receipts")

SCREEN_IMAGE_EXTS: tuple[str, ...] = ("png", "bmp", "webp")

# Common desktop, laptop, tablet, and smartphone viewport dimensions (W, H) in either orientation
SCREEN_DIMENSIONS: tuple[tuple[int, int], ...] = (
    (750, 1334),
    (828, 1792),
    (1080, 1920),
    (1920, 1080),
    (1080, 2340),
    (1080, 2400),
    (1080, 2424),
    (1125, 2436),
    (1170, 2532),
    (1179, 2556),
    (1206, 2622),
    (1280, 720),
    (1280, 800),
    (1280, 1024),
    (1280, 2856),
    (1284, 2778),
    (1290, 2796),
    (1320, 2868),
    (1344, 2992),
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


# Layer 2 (Zero-AI Thumbnail Pixel Heuristics): threshold calibrated for [0.0, 1.0] score
DOC_SCREEN_PIXEL_THRESHOLD: float = 0.62


def compute_doc_screen_score(arr: Any) -> float:
    """
    Zero-AI thumbnail heuristic score in [0.0, 1.0] for screenshots, receipts,
    whiteboards, and scanned documents (~0.1-0.2 ms/image in pure NumPy).

    Channel-order invariant: works identically on `(H, W, 3)` uint8 RGB (`QImage`)
    or BGR (`cv2.imdecode`) arrays.
    """
    if arr is None:
        return 0.0
    import numpy as np

    np_arr = np.asarray(arr)
    if np_arr.ndim != 3 or np_arr.shape[2] < 3:
        return 0.0
    h, w = int(np_arr.shape[0]), int(np_arr.shape[1])
    if h < 16 or w < 16:
        return 0.0

    step = max(1, max(h, w) // 64)
    sub = np_arr[::step, ::step, :3].astype(np.int16, copy=False)
    sh, sw = int(sub.shape[0]), int(sub.shape[1])
    n_px = sh * sw
    if n_px <= 0:
        return 0.0

    # 1. Neighbor flatness (tolerant of JPEG / scan grain up to ~6/channel on flat UI & paper)
    dx = np.abs(sub[:, 1:, :] - sub[:, :-1, :]).sum(axis=2)
    dy = np.abs(sub[1:, :, :] - sub[:-1, :, :]).sum(axis=2)
    flat_ratio = 0.5 * (float((dx <= 18).mean()) + float((dy <= 18).mean()))

    # 2. Quantized 9-bit RGB palette concentration (top 4 of 512 bins)
    q = ((sub[:, :, 0] >> 5) << 6) | ((sub[:, :, 1] >> 5) << 3) | (sub[:, :, 2] >> 5)
    counts = np.bincount(q.ravel(), minlength=512)
    top4_ratio = float(np.partition(counts, -4)[-4:].sum()) / float(n_px)

    # 3. Bright low-chroma paper / document / light UI ratio
    cmax = sub.max(axis=2)
    cmin = sub.min(axis=2)
    paper_ratio = float(((cmax >= 190) & ((cmax - cmin) <= 28)).mean())

    # 4. Orthogonal horizontal/vertical edge bias (UI boxes, borders, text vs camera diagonals)
    gx = np.abs(sub[:-1, 1:, :] - sub[:-1, :-1, :]).max(axis=2)
    gy = np.abs(sub[1:, :-1, :] - sub[:-1, :-1, :]).max(axis=2)
    strong = np.maximum(gx, gy) >= 16
    n_strong = int(strong.sum())
    edge_density = float(n_strong) / float(max(1, strong.size))
    if n_strong >= 20:
        ortho_only = ((gx >= 16) & (gy <= 4)) | ((gy >= 16) & (gx <= 4))
        ortho_bias = float((ortho_only & strong).sum()) / float(n_strong)
    else:
        ortho_bias = 0.0

    edge_factor = min(1.0, edge_density / 0.015) if n_strong >= 20 else 0.0
    uniform_score = min(1.0, max(0.0, (flat_ratio - 0.52) / 0.36))
    palette_score = min(1.0, max(0.0, (top4_ratio - 0.20) / 0.45))
    paper_score = min(1.0, max(0.0, (paper_ratio - 0.22) / 0.55))
    ortho_score = min(1.0, max(0.0, (ortho_bias - 0.42) / 0.38)) * edge_factor

    raw = (
        0.26 * uniform_score
        + 0.24 * palette_score
        + 0.22 * paper_score
        + 0.28 * ortho_score
    )
    if paper_ratio < 0.25 and ortho_score < 0.35:
        raw *= 0.65
    return round(float(max(0.0, min(1.0, raw))), 4)


def get_doc_screen_media_ids(
    thumb_repo: Any,
    threshold: float = DOC_SCREEN_PIXEL_THRESHOLD,
) -> tuple[int, ...]:
    """Returns cached thumbnail media_ids whose Layer 2 pixel heuristic >= threshold."""
    if thumb_repo is None or not hasattr(thumb_repo, "engine"):
        return ()
    try:
        conn = thumb_repo.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        rows = cur.execute(
            "SELECT media_id FROM media_signatures WHERE doc_screen_score >= ?;",
            (float(threshold),),
        ).fetchall()
        return tuple(sorted(int(r[0]) for r in rows))
    except Exception:
        return ()


# Layer 3 (Optional MobileCLIP2-S2 Boost): split semantic keys & calibrated cutoffs
CLIP_DOC_SUBJECT_KEYS: tuple[str, ...] = ("documents", "receipts")
CLIP_SCREENSHOT_SUBJECT_KEYS: tuple[str, ...] = ("screenshots",)
CLIP_DOC_SCREENSHOT_SUBJECT_KEYS: tuple[str, ...] = (
    "documents",
    "screenshots",
    "receipts",
)
CLIP_DOC_SCREENSHOT_THRESHOLDS: dict[str, float] = {
    "mobileclip2_s2": 0.265,
    "mobileclip_s1": 0.195,
}
_SEMANTIC_DOC_CACHE: dict[tuple[int, int, str], tuple[tuple[int, ...], tuple[int, ...]]] = {}
DOC_SCREENSHOT_MODES: tuple[str, ...] = (
    "docs_screenshots",
    "documents",
    "screenshots",
    "hide_screenshots",
)


_SEMANTIC_DOC_CACHE_TS: dict[tuple[int, str], tuple[float, int, tuple[int, ...], tuple[int, ...]]] = {}
_SEMANTIC_DOC_TTL_SEC = 5.0


def get_semantic_doc_screenshot_split(
    sem_engine: Any,
    sem_repo: Any,
    *,
    limit: int = 5000,
) -> dict[str, set[int]]:
    """
    Layer 3 optional CLIP boost returning separated `{"documents": set[int], "screenshots": set[int]}`
    sets when a semantic add-on is installed (empty sets when unavailable).
    """
    import time

    empty: dict[str, set[int]] = {"documents": set(), "screenshots": set()}
    if sem_engine is None or sem_repo is None:
        return empty
    is_avail = getattr(sem_engine, "is_available", None)
    if callable(is_avail) and not bool(is_avail()):
        return empty

    try:
        mid_fn = getattr(sem_engine, "active_model_id", None)
        model_id = str((mid_fn() if callable(mid_fn) else None) or "mobileclip2_s2")
    except Exception:
        model_id = "mobileclip2_s2"
    thr = float(CLIP_DOC_SCREENSHOT_THRESHOLDS.get(model_id, 0.265))

    ttl_key = (id(sem_repo), model_id)
    now = time.monotonic()
    ttl_hit = _SEMANTIC_DOC_CACHE_TS.get(ttl_key)
    if ttl_hit is not None and (now - ttl_hit[0]) < _SEMANTIC_DOC_TTL_SEC:
        return {"documents": set(ttl_hit[2]), "screenshots": set(ttl_hit[3])}

    try:
        indexed_cnt = int(sem_repo.count_indexed())
    except Exception:
        indexed_cnt = -1

    cache_key = (id(sem_repo), indexed_cnt, model_id)
    if indexed_cnt >= 0 and cache_key in _SEMANTIC_DOC_CACHE:
        doc_t, scr_t = _SEMANTIC_DOC_CACHE[cache_key]
        _SEMANTIC_DOC_CACHE_TS[ttl_key] = (now, indexed_cnt, doc_t, scr_t)
        return {"documents": set(doc_t), "screenshots": set(scr_t)}

    try:
        subj_vecs = dict(sem_repo.get_subject_vectors() or {})
        missing_keys = [k for k in CLIP_DOC_SCREENSHOT_SUBJECT_KEYS if k not in subj_vecs]
        if missing_keys and hasattr(sem_engine, "ensure_subject_vectors"):
            built = sem_engine.ensure_subject_vectors(sem_repo, keys=missing_keys) or {}
            subj_vecs.update(built)

        doc_ids: set[int] = set()
        scr_ids: set[int] = set()
        for key in CLIP_DOC_SCREENSHOT_SUBJECT_KEYS:
            q_vec = subj_vecs.get(key)
            if q_vec is None:
                continue
            rows = (
                sem_engine.query_by_vector(
                    sem_repo,
                    q_vec,
                    threshold=thr,
                    limit=int(limit),
                )
                or ()
            )
            target = scr_ids if key in CLIP_SCREENSHOT_SUBJECT_KEYS else doc_ids
            for mid, _sc in rows:
                imid = int(mid)
                if imid > 0:
                    target.add(imid)
        doc_t = tuple(sorted(doc_ids))
        scr_t = tuple(sorted(scr_ids))
    except Exception:
        return empty

    if indexed_cnt >= 0:
        if len(_SEMANTIC_DOC_CACHE) >= 8:
            _SEMANTIC_DOC_CACHE.clear()
        _SEMANTIC_DOC_CACHE[cache_key] = (doc_t, scr_t)
        if len(_SEMANTIC_DOC_CACHE_TS) >= 8:
            _SEMANTIC_DOC_CACHE_TS.clear()
        _SEMANTIC_DOC_CACHE_TS[ttl_key] = (now, indexed_cnt, doc_t, scr_t)
    return {"documents": set(doc_t), "screenshots": set(scr_t)}


def get_semantic_doc_screenshot_ids(
    sem_engine: Any,
    sem_repo: Any,
    *,
    limit: int = 5000,
    split: bool = False,
) -> tuple[int, ...] | dict[str, set[int]]:
    """
    Layer 3 optional CLIP boost for Documents & Screenshots.
    Returns `{"documents": set[int], "screenshots": set[int]}` when `split=True`,
    or a sorted union tuple when `split=False`.
    """
    res = get_semantic_doc_screenshot_split(sem_engine, sem_repo, limit=limit)
    if split:
        return res
    return tuple(sorted(res["documents"] | res["screenshots"]))


def _format_chunked_id_union(alias: str, media_ids: Sequence[int] | None) -> str:
    if not media_ids:
        return ""
    clean_ids = sorted({int(mid) for mid in media_ids if mid is not None and int(mid) > 0})
    if not clean_ids:
        return ""
    chunks = [clean_ids[i : i + 900] for i in range(0, len(clean_ids), 900)]
    return " OR ".join(f"{alias}.id IN ({','.join(str(x) for x in ch)})" for ch in chunks)


def _folder_segment_sql_clause(alias: str, segments: tuple[str, ...]) -> str:
    """Match folder name or path segment boundaries without false positives like 'Tuscany'."""
    norm_path = f"LOWER(REPLACE(COALESCE(_fd.path, ''), '\\', '/'))"
    norm_name = f"LOWER(TRIM(COALESCE(_fd.name, '')))"
    name_in = ",".join(f"'{s}'" for s in segments)
    path_parts = " OR ".join(
        f"{norm_path} LIKE '%/{s}' OR {norm_path} LIKE '%/{s}/%'"
        for s in segments
    )
    return (
        f"EXISTS (SELECT 1 FROM folders _fd WHERE _fd.id = {alias}.folder_id "
        f"AND ({norm_name} IN ({name_in}) OR {path_parts}))"
    )


def _has_folder_segment(folder_name: str, folder_path: str, segments: tuple[str, ...]) -> bool:
    name_l = str(folder_name or "").strip().lower()
    if name_l in segments:
        return True
    path_l = str(folder_path or "").replace("\\", "/").strip().lower().rstrip("/")
    if not path_l:
        return False
    parts = [p for p in path_l.split("/") if p]
    return any(p in segments for p in parts)


def screenshot_doc_sql_clause(
    alias: str = "m",
    *,
    include: bool = True,
    mode: str = "all",
    pixel_media_ids: Sequence[int] | None = None,
    extra_media_ids: Sequence[int] | None = None,
    doc_boost_ids: Sequence[int] | None = None,
    screenshot_boost_ids: Sequence[int] | None = None,
    scr_folder_ids: Sequence[int] | None = None,
    doc_folder_ids: Sequence[int] | None = None,
) -> str:
    """
    Returns a pure SQLite boolean expression matching screenshots, documents, or both,
    respecting explicit `media.doc_override` (`0`=not doc/scr, `1`=document, `2`=screenshot).
    """
    a = str(alias or "m").strip() or "m"
    m_norm = str(mode or "all").strip().lower()
    if m_norm in ("docs_screenshots", "any", "hide_screenshots"):
        m_norm = "all"
    elif m_norm in ("document", "documents"):
        m_norm = "documents"
    elif m_norm in ("screenshot", "screenshots"):
        m_norm = "screenshots"
    else:
        m_norm = "all"

    no_exposure_exif = (
        f"(COALESCE(TRIM({a}.exposure_time), '') = '' "
        f"AND ({a}.f_number IS NULL OR {a}.f_number = '' OR CAST({a}.f_number AS REAL) <= 0) "
        f"AND ({a}.iso IS NULL OR {a}.iso = '' OR CAST({a}.iso AS REAL) <= 0) "
        f"AND ({a}.focal_length IS NULL OR {a}.focal_length = '' OR CAST({a}.focal_length AS REAL) <= 0))"
    )
    make_model_expr = f"LOWER(COALESCE({a}.camera_make, '') || ' ' || COALESCE({a}.camera_model, ''))"
    scanner_make_model = "(" + " OR ".join(f"INSTR({make_model_expr}, '{tok}') > 0" for tok in SCANNER_EXIF_TOKENS) + ")"
    no_make_model = (
        f"(COALESCE(TRIM({a}.camera_make), '') = '' "
        f"AND COALESCE(TRIM({a}.camera_model), '') = '')"
    )
    no_cam_exif = (
        f"({a}.width IS NOT NULL "
        f"AND {no_exposure_exif} "
        f"AND ({no_make_model} OR {scanner_make_model}))"
    )
    no_gps = f"({a}.lat IS NULL AND {a}.lon IS NULL)"
    no_faces = (
        f"NOT EXISTS (SELECT 1 FROM media_people _mp "
        f"WHERE _mp.media_id = {a}.id AND COALESCE(_mp.state, 0) IN (0, 1))"
    )
    clean_non_photo = f"({no_cam_exif} AND {no_gps} AND {no_faces})"

    fn_col = f"LOWER(COALESCE({a}.filename, ''))"
    scr_fn = " OR ".join(f"INSTR({fn_col}, '{tok}') > 0" for tok in SCREENSHOT_ONLY_FILENAME_TOKENS)
    doc_strong_fn = " OR ".join(f"INSTR({fn_col}, '{tok}') > 0" for tok in DOCUMENT_STRONG_FILENAME_TOKENS)
    doc_scan_fn = " OR ".join(f"INSTR({fn_col}, '{tok}') > 0" for tok in DOCUMENT_NO_EXIF_FILENAME_TOKENS)

    ext_col = f"LOWER(LTRIM(COALESCE({a}.ext, ''), '.'))"
    ext_list = ",".join(f"'{e}'" for e in SCREEN_IMAGE_EXTS)
    dim_pairs = " OR ".join(
        f"(COALESCE({a}.width, 0) = {w} AND COALESCE({a}.height, 0) = {h})" for (w, h) in SCREEN_DIMENSIONS
    )
    tall_scroll = (
        f"(COALESCE({a}.width, 0) BETWEEN 320 AND 1600 "
        f"AND COALESCE({a}.height, 0) >= 640 "
        f"AND CAST({a}.height AS REAL) >= CAST({a}.width AS REAL) * 1.95)"
    )
    screen_fmt = (
        f"({no_cam_exif} AND {no_gps} AND {ext_col} IN ({ext_list}) "
        f"AND (({no_faces} AND ({dim_pairs})) OR {tall_scroll}))"
    )
    ocr_len = f"LENGTH(TRIM(COALESCE({a}.ocr_text, '')))"
    ocr_heavy = f"({no_cam_exif} AND {ocr_len} >= 100 AND ({no_faces} OR {ocr_len} >= 180))"

    if scr_folder_ids is not None:
        s_ids = sorted({int(x) for x in scr_folder_ids if x is not None})
        scr_folder = f"({no_cam_exif} AND {no_gps} AND {a}.folder_id IN ({','.join(str(x) for x in s_ids)}))" if s_ids else "0"
    else:
        scr_folder = f"({no_cam_exif} AND {no_gps} AND {_folder_segment_sql_clause(a, SCREENSHOT_FOLDER_SEGMENTS)})"

    if doc_folder_ids is not None:
        d_ids = sorted({int(x) for x in doc_folder_ids if x is not None})
        doc_folder = f"({no_cam_exif} AND {no_gps} AND {a}.folder_id IN ({','.join(str(x) for x in d_ids)}))" if d_ids else "0"
    else:
        doc_folder = f"({no_cam_exif} AND {no_gps} AND {_folder_segment_sql_clause(a, DOCUMENT_FOLDER_SEGMENTS)})"

    pixel_id_union = _format_chunked_id_union(a, pixel_media_ids)
    doc_clip_union = _format_chunked_id_union(a, doc_boost_ids)
    scr_clip_union = _format_chunked_id_union(a, screenshot_boost_ids)
    extra_id_union = _format_chunked_id_union(a, extra_media_ids)

    if m_norm == "all":
        # Non-duplicative union: avoids repeating doc_excl, clean_non_photo, and ID chunks
        all_parts = [f"({scr_fn})", f"({doc_strong_fn})", screen_fmt, scr_folder, doc_folder, ocr_heavy, f"({clean_non_photo} AND ({doc_scan_fn}))"]
        if pixel_id_union:
            all_parts.append(f"({clean_non_photo} AND ({pixel_id_union}))")
        if doc_clip_union:
            all_parts.append(f"({doc_clip_union})")
        if scr_clip_union:
            all_parts.append(f"({scr_clip_union})")
        if extra_id_union:
            all_parts.append(f"({extra_id_union})")
        auto_all = "(" + " OR ".join(all_parts) + ")"
        ov_expr = f"(COALESCE({a}.doc_override, -1) IN (1, 2) OR ({a}.doc_override IS NULL AND COALESCE(({auto_all}), 0) = 1))"
    else:
        doc_excl = f"({doc_strong_fn}) OR ({clean_non_photo} AND ({doc_scan_fn}))"
        scr_parts = [f"({scr_fn})", screen_fmt, scr_folder]
        if pixel_id_union:
            scr_parts.append(f"({clean_non_photo} AND ({pixel_id_union}) AND NOT ({doc_excl}))")
        if scr_clip_union:
            scr_parts.append(
                f"(({scr_clip_union}) AND NOT ({doc_excl}))"
                if not doc_clip_union
                else f"(({scr_clip_union}) AND NOT ({doc_clip_union}) AND NOT ({doc_excl}))"
            )
        auto_scr = "(" + " OR ".join(scr_parts) + ")"

        if m_norm == "screenshots":
            ov_expr = f"(COALESCE({a}.doc_override, -1) = 2 OR ({a}.doc_override IS NULL AND COALESCE(({auto_scr}), 0) = 1))"
        else:
            doc_parts = [
                f"({doc_strong_fn})",
                f"({clean_non_photo} AND ({doc_scan_fn}))",
                ocr_heavy,
                doc_folder,
            ]
            if pixel_id_union:
                doc_parts.append(f"({clean_non_photo} AND ({pixel_id_union}))")
            if doc_clip_union:
                doc_parts.append(f"({doc_clip_union})")
            if extra_id_union and not doc_clip_union and not scr_clip_union:
                doc_parts.append(f"({extra_id_union})")
            auto_doc = "((" + " OR ".join(doc_parts) + f") AND NOT {auto_scr})"
            ov_expr = f"(COALESCE({a}.doc_override, -1) = 1 OR ({a}.doc_override IS NULL AND COALESCE(({auto_doc}), 0) = 1))"

    clause = f"(COALESCE({a}.is_video, 0) = 0 AND ({ov_expr}))"
    return clause if include else f"NOT COALESCE({clause}, 0)"


_SCR_FN_RE = re.compile("|".join(re.escape(t) for t in SCREENSHOT_ONLY_FILENAME_TOKENS))
_DOC_STRONG_FN_RE = re.compile("|".join(re.escape(t) for t in DOCUMENT_STRONG_FILENAME_TOKENS))
_DOC_SCAN_FN_RE = re.compile("|".join(re.escape(t) for t in DOCUMENT_NO_EXIF_FILENAME_TOKENS))
_SCANNER_EXIF_RE = re.compile("|".join(re.escape(t) for t in SCANNER_EXIF_TOKENS))
_SCREEN_EXT_SET = frozenset(SCREEN_IMAGE_EXTS)
_SCREEN_DIM_SET = frozenset(SCREEN_DIMENSIONS)


def compute_doc_screenshot_ids(
    conn: Any,
    *,
    mode: str = "all",
    pixel_media_ids: Sequence[int] | None = None,
    extra_media_ids: Sequence[int] | None = None,
    doc_boost_ids: Sequence[int] | None = None,
    screenshot_boost_ids: Sequence[int] | None = None,
) -> frozenset[int]:
    """
    Single linear pass returning media IDs matching `mode` (`"all"`, `"documents"`, or
    `"screenshots"`) with exact parity to `screenshot_doc_sql_clause(..., include=True)`.
    Eliminates per-row correlated subqueries and chunked IN/json_each SQL loops.
    """
    m_norm = str(mode or "all").strip().lower()
    if m_norm in ("docs_screenshots", "any", "hide_screenshots"):
        m_norm = "all"
    elif m_norm in ("document", "documents"):
        m_norm = "documents"
    elif m_norm in ("screenshot", "screenshots"):
        m_norm = "screenshots"
    else:
        m_norm = "all"

    scr_fids: set[int] = set()
    doc_fids: set[int] = set()
    for fid, fname, fpath in conn.execute("SELECT id, name, path FROM folders;").fetchall():
        if _has_folder_segment(fname, fpath, SCREENSHOT_FOLDER_SEGMENTS):
            scr_fids.add(int(fid))
        if _has_folder_segment(fname, fpath, DOCUMENT_FOLDER_SEGMENTS):
            doc_fids.add(int(fid))

    face_mids = {
        int(r[0])
        for r in conn.execute(
            "SELECT DISTINCT media_id FROM media_people WHERE COALESCE(state, 0) IN (0, 1);"
        ).fetchall()
    }
    px_set = {int(x) for x in (pixel_media_ids or ()) if x is not None}
    doc_boost_set = {int(x) for x in (doc_boost_ids or ()) if x is not None}
    scr_boost_set = {int(x) for x in (screenshot_boost_ids or ()) if x is not None}
    extra_set = {int(x) for x in (extra_media_ids or ()) if x is not None}
    all_boost_set = doc_boost_set | scr_boost_set | extra_set

    scr_fn_search = _SCR_FN_RE.search
    doc_strong_search = _DOC_STRONG_FN_RE.search
    doc_scan_search = _DOC_SCAN_FN_RE.search
    scanner_search = _SCANNER_EXIF_RE.search
    ext_set = _SCREEN_EXT_SET
    dim_set = _SCREEN_DIM_SET
    matched: set[int] = set()

    rows = conn.execute(
        "SELECT id, folder_id, filename, ext, width, height, exposure_time, f_number, iso, "
        "focal_length, camera_make, camera_model, lat, lon, ocr_text, doc_override "
        "FROM media WHERE COALESCE(is_video, 0) = 0 AND (doc_override IS NULL OR doc_override IN (1, 2));"
    ).fetchall()

    for (
        mid, fid, fname, ext, w, h, exp_t, f_num, iso,
        focal, make, model, lat, lon, ocr, ov,
    ) in rows:
        if m_norm == "all":
            if ov in (1, 2):
                matched.add(mid)
                continue
            if mid in all_boost_set:
                matched.add(mid)
                continue
        elif m_norm == "screenshots":
            if ov == 2:
                matched.add(mid)
                continue
            if ov == 1:
                continue
        else:
            if ov == 1:
                matched.add(mid)
                continue
            if ov == 2:
                continue

        fn_l = (fname or "").lower()
        has_scr_fn = bool(fn_l and scr_fn_search(fn_l))
        has_doc_strong_fn = bool(fn_l and doc_strong_search(fn_l))

        if m_norm == "all" and (has_scr_fn or has_doc_strong_fn):
            matched.add(mid)
            continue

        # Compute camera EXIF / GPS / face flags lazily only when needed
        no_cam_exif = False
        no_gps = False
        has_face = mid in face_mids
        clean_non_photo = False
        if w is not None:
            has_exp = bool(exp_t and str(exp_t).strip())
            if not has_exp:
                if f_num not in (None, "") and float(f_num) > 0:
                    has_exp = True
                elif iso not in (None, "") and float(iso) > 0:
                    has_exp = True
                elif focal not in (None, "") and float(focal) > 0:
                    has_exp = True
            if not has_exp:
                mk = (make or "").strip()
                md = (model or "").strip()
                if not (mk or md) or scanner_search(f"{mk} {md}".lower()):
                    no_cam_exif = True
                    no_gps = (lat is None and lon is None)
                    clean_non_photo = no_cam_exif and no_gps and (not has_face)

        if m_norm == "all":
            if not no_cam_exif:
                continue
            ocr_len = len(ocr.strip()) if ocr else 0
            if ocr_len >= 100 and (not has_face or ocr_len >= 180):
                matched.add(mid)
                continue
            if not no_gps:
                continue
            if fid in scr_fids or fid in doc_fids:
                matched.add(mid)
                continue
            if not has_face:
                if mid in px_set:
                    matched.add(mid)
                    continue
                if fn_l and doc_scan_search(fn_l):
                    matched.add(mid)
                    continue
            ext_l = (ext or "").lstrip(".").lower()
            if ext_l in ext_set:
                wi = int(w or 0)
                hi = int(h or 0)
                if (not has_face and (wi, hi) in dim_set) or (320 <= wi <= 1600 and hi >= 640 and hi >= wi * 1.95):
                    matched.add(mid)
            continue

        # Split modes ("documents" / "screenshots") matching screenshot_doc_sql_clause parity
        doc_excl = has_doc_strong_fn or (clean_non_photo and bool(fn_l and doc_scan_search(fn_l)))
        screen_fmt = False
        if no_cam_exif and no_gps:
            ext_l = (ext or "").lstrip(".").lower()
            if ext_l in ext_set:
                wi = int(w or 0)
                hi = int(h or 0)
                screen_fmt = (not has_face and (wi, hi) in dim_set) or (320 <= wi <= 1600 and hi >= 640 and hi >= wi * 1.95)
        is_scr = (
            has_scr_fn
            or screen_fmt
            or (no_cam_exif and no_gps and fid in scr_fids)
            or (clean_non_photo and (mid in px_set) and not doc_excl)
            or ((mid in scr_boost_set) and (mid not in doc_boost_set) and not doc_excl)
        )
        if m_norm == "screenshots":
            if is_scr:
                matched.add(mid)
        else:
            if is_scr:
                continue
            ocr_len = len(ocr.strip()) if ocr else 0
            ocr_heavy = no_cam_exif and ocr_len >= 100 and (not has_face or ocr_len >= 180)
            is_doc = (
                has_doc_strong_fn
                or (clean_non_photo and bool(fn_l and doc_scan_search(fn_l)))
                or ocr_heavy
                or (no_cam_exif and no_gps and fid in doc_fids)
                or (clean_non_photo and (mid in px_set))
                or (mid in doc_boost_set)
                or (bool(extra_set) and not doc_boost_set and not scr_boost_set and (mid in extra_set))
            )
            if is_doc:
                matched.add(mid)

    return frozenset(matched)


def compute_hidden_doc_screenshot_ids(
    conn: Any,
    *,
    pixel_media_ids: Sequence[int] | None = None,
    extra_media_ids: Sequence[int] | None = None,
    doc_boost_ids: Sequence[int] | None = None,
    screenshot_boost_ids: Sequence[int] | None = None,
) -> frozenset[int]:
    """
    Single linear pass returning media IDs hidden by `hide_docs_screenshots=True`
    with exact parity to `screenshot_doc_sql_clause(..., include=False, mode='all')`.
    Eliminates per-row correlated subqueries and chunked IN/json_each SQL loops.
    """
    return compute_doc_screenshot_ids(
        conn,
        mode="all",
        pixel_media_ids=pixel_media_ids,
        extra_media_ids=extra_media_ids,
        doc_boost_ids=doc_boost_ids,
        screenshot_boost_ids=screenshot_boost_ids,
    )


def _read_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _has_pos_num(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip()
    if not s:
        return False
    try:
        return float(s) > 0.0
    except (TypeError, ValueError):
        return False


def is_screenshot_or_document(rec: Any, *, mode: str = "all") -> bool:
    """Python-side counterpart to screenshot_doc_sql_clause() for a media dict or MediaRecord."""
    if int(_read_field(rec, "is_video", 0) or 0):
        return False
    m_norm = str(mode or "all").strip().lower()
    if m_norm in ("docs_screenshots", "any", "hide_screenshots"):
        m_norm = "all"
    elif m_norm in ("document", "documents"):
        m_norm = "documents"
    elif m_norm in ("screenshot", "screenshots"):
        m_norm = "screenshots"

    ov = _read_field(rec, "doc_override", None)
    if ov is not None:
        try:
            ov_i = int(ov)
            if ov_i == 0:
                return False
            if ov_i == 1:
                return m_norm in ("all", "documents")
            if ov_i == 2:
                return m_norm in ("all", "screenshots")
        except (TypeError, ValueError):
            pass

    fname = str(_read_field(rec, "filename", "") or "").lower()
    cam_make = str(_read_field(rec, "camera_make", "") or "").strip()
    cam_model = str(_read_field(rec, "camera_model", "") or "").strip()
    make_model_l = f"{cam_make} {cam_model}".lower()
    is_scanner_exif = bool((cam_make or cam_model) and any(tok in make_model_l for tok in SCANNER_EXIF_TOKENS))
    has_exposure_exif = bool(
        str(_read_field(rec, "exposure_time", "") or "").strip()
        or _has_pos_num(_read_field(rec, "f_number", None))
        or _has_pos_num(_read_field(rec, "iso", None))
        or _has_pos_num(_read_field(rec, "focal_length", None))
    )
    has_cam_exif = bool(
        has_exposure_exif
        or ((cam_make or cam_model) and not is_scanner_exif)
    )
    is_enriched = _read_field(rec, "width", None) is not None
    has_gps = _read_field(rec, "lat", None) is not None or _read_field(rec, "lon", None) is not None
    has_faces = bool(_read_field(rec, "has_faces", False)) or int(_read_field(rec, "face_count", 0) or 0) > 0
    no_cam_and_gps = is_enriched and (not has_cam_exif) and (not has_gps)
    clean_non_photo = no_cam_and_gps and (not has_faces)

    folder_name = str(_read_field(rec, "folder_name", "") or "")
    folder_path = str(_read_field(rec, "folder_path", "") or "")
    is_scr = any(tok in fname for tok in SCREENSHOT_ONLY_FILENAME_TOKENS)
    if not is_scr and no_cam_and_gps:
        ext = str(_read_field(rec, "ext", "") or "").lower().lstrip(".")
        width = int(_read_field(rec, "width", 0) or 0)
        height = int(_read_field(rec, "height", 0) or 0)
        if ext in SCREEN_IMAGE_EXTS:
            if (not has_faces) and (width, height) in SCREEN_DIMENSIONS:
                is_scr = True
            elif 320 <= width <= 1600 and height >= 640 and float(height) >= float(width) * 1.95:
                is_scr = True
        if not is_scr and _has_folder_segment(folder_name, folder_path, SCREENSHOT_FOLDER_SEGMENTS):
            is_scr = True

    if m_norm == "screenshots":
        return is_scr

    ocr_text = str(_read_field(rec, "ocr_text", "") or "").strip()
    min_ocr_len = 180 if has_faces else 100
    is_doc = (
        any(tok in fname for tok in DOCUMENT_STRONG_FILENAME_TOKENS)
        or (clean_non_photo and any(tok in fname for tok in DOCUMENT_NO_EXIF_FILENAME_TOKENS))
        or (is_enriched and (not has_cam_exif) and len(ocr_text) >= min_ocr_len)
        or (no_cam_and_gps and _has_folder_segment(folder_name, folder_path, DOCUMENT_FOLDER_SEGMENTS))
    )
    if m_norm == "documents":
        return is_doc and not is_scr
    return is_scr or is_doc


def should_bypass_hide_docs(
    spec: Any,
    *,
    active_folder_names: Sequence[str] = (),
    parsed_query: Any = None,
    active_smart_album_rules: Any = None,
    active_subject_keys: Sequence[str] = (),
) -> bool:
    """
    Auto-suspend sticky `hide_docs_screenshots` at query time whenever the user is
    explicitly browsing a Docs/Screenshots filter, folder, Smart Album, or Document Subject.
    """
    if bool(getattr(spec, "last_import_only", False)):
        return True

    mt = str(getattr(spec, "media_type", "") or "").strip().lower()
    if mt in ("docs_screenshots", "documents", "screenshots"):
        return True

    maint = str(getattr(spec, "maintenance_filter", "") or "").strip().lower()
    if maint in ("offline_missing", "missing_date"):
        return True

    if parsed_query is not None:
        pmt = str(getattr(parsed_query, "media_type", "") or "").strip().lower()
        if pmt in ("docs_screenshots", "documents", "screenshots"):
            return True
        raw_q = str(getattr(parsed_query, "raw_query", "") or "").lower()
        if any(w in raw_q for w in ("screenshot", "document", "receipt", "invoice")):
            return True
        folder_vals: list[str] = [
            str(fv or "")
            for _m, fv in (getattr(parsed_query, "folder_filters", ()) or ())
        ]
        for grp in (getattr(parsed_query, "folder_or_groups", ()) or ()):
            for _m, fv in grp:
                folder_vals.append(str(fv or ""))
        for fv in folder_vals:
            fvl = fv.lower()
            if any(w in fvl for w in ("screenshot", "document", "receipt", "scan")):
                return True

    st = str(getattr(spec, "search_text", "") or "").lower()
    if st and any(w in st for w in ("screenshot", "document", "receipt", "invoice")):
        return True

    for fname in active_folder_names or ():
        fl = str(fname or "").lower()
        if any(w in fl for w in ("screenshot", "document", "receipt", "scan")):
            return True

    if active_subject_keys:
        from src.core.subject_catalog import get_preset_by_key

        for sk in active_subject_keys:
            ks = str(sk or "").strip().lower()
            if ks in ("documents", "screenshots", "receipts", "whiteboard", "books"):
                return True
            p = get_preset_by_key(ks)
            if p is not None and p.category == "Documents":
                return True

    rules = active_smart_album_rules
    if isinstance(rules, dict):
        rules = rules.get("rules") or ()
    for r in rules or ():
        if not isinstance(r, dict):
            continue
        rf = str(r.get("field") or "").strip().lower()
        rv = str(r.get("value") or "").strip().lower()
        if rf in ("screenshot_doc", "screenshots", "is_screenshot"):
            return True
        if rf == "media_type" and rv in ("screenshots", "screenshot", "documents", "document", "docs_screenshots", "screenshot_doc"):
            return True
    return False


def compile_screenshot_doc_rule_sql(alias: str, op: str, val_str: str) -> tuple[str, list[Any]]:
    """Compile Smart Album `screenshot_doc` / docs-or-screenshots `media_type` rule into SQL."""
    v = str(val_str or "").strip().lower()
    op_n = str(op or "").strip().lower()
    neg = op_n in ("is_not", "neq", "!=") or v in ("0", "false", "no", "hide", "hide_screenshots")
    if v in ("document", "documents"):
        mode = "documents"
    elif v in ("screenshot", "screenshots"):
        mode = "screenshots"
    else:
        mode = "all"
    return screenshot_doc_sql_clause(alias, include=not neg, mode=mode), []


def attach_doc_screenshot_boost(
    spec: Any,
    *,
    thumb_repo: Any = None,
    sem_engine: Any = None,
    sem_repo: Any = None,
) -> Any:
    """Attach Layer 2 pixel IDs and Layer 3 split doc/screenshot CLIP IDs when relevant."""
    mt = str(getattr(spec, "media_type", "") or "").lower()
    hide = bool(getattr(spec, "hide_docs_screenshots", False))
    if not hide and mt not in DOC_SCREENSHOT_MODES:
        return spec
    from dataclasses import replace as _dc_replace

    updates: dict[str, Any] = {}
    if not getattr(spec, "screenshot_pixel_ids", ()) and thumb_repo is not None:
        px_ids = get_doc_screen_media_ids(thumb_repo, DOC_SCREEN_PIXEL_THRESHOLD)
        if px_ids:
            updates["screenshot_pixel_ids"] = px_ids
    if not getattr(spec, "doc_boost_ids", ()) and not getattr(spec, "screenshot_only_boost_ids", ()) and not getattr(spec, "screenshot_boost_ids", ()):
        split = get_semantic_doc_screenshot_split(sem_engine, sem_repo)
        d_ids = tuple(sorted(split["documents"]))
        s_ids = tuple(sorted(split["screenshots"]))
        if d_ids:
            updates["doc_boost_ids"] = d_ids
        if s_ids:
            updates["screenshot_only_boost_ids"] = s_ids
        if d_ids or s_ids:
            updates["screenshot_boost_ids"] = tuple(sorted(split["documents"] | split["screenshots"]))
    return _dc_replace(spec, **updates) if updates else spec


def set_media_doc_override_db(
    engine: Any,
    media_ids: Sequence[int],
    override: int | None,
) -> int:
    """Update `media.doc_override` (`None`, `0`, `1`, `2`) for single or batch media IDs."""
    if override not in (None, 0, 1, 2):
        raise ValueError(f"Invalid doc_override value: {override!r}")
    clean_ids = sorted({int(m) for m in (media_ids or ()) if m is not None and int(m) > 0})
    if not clean_ids or engine is None:
        return 0
    conn = engine.catalog_conn()
    cur = conn.cursor()
    updated = 0
    val = None if override is None else int(override)
    for i in range(0, len(clean_ids), 900):
        chunk = clean_ids[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        cur.execute(f"UPDATE media SET doc_override = ? WHERE id IN ({ph});", [val, *chunk])
        updated += max(0, int(cur.rowcount or 0))
    conn.commit()
    return updated


def get_media_doc_override_db(engine: Any, media_id: int) -> int | None:
    """Fetch `media.doc_override` (`None`, `0`, `1`, `2`) for one media item."""
    if engine is None or not media_id:
        return None
    row = engine.catalog_conn().execute(
        "SELECT doc_override FROM media WHERE id = ? LIMIT 1;",
        (int(media_id),),
    ).fetchone()
    if not row or row[0] is None:
        return None
    return int(row[0])
