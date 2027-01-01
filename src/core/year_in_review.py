"""
Offline Year in Review Analytics Engine for Essentials Photo Gallery.

Computes fast, read-only annual or all-time library reports over ``catalog.db``
and ``thumbnails.db`` with strict catalog visibility, privacy, and document/
screenshot hygiene rules. Strictly Qt-free (zero PySide6 imports).
"""

from __future__ import annotations

import datetime
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from collections.abc import Sequence
from typing import Any

from src.core.duplicate_finder import DOMINANT_COLOR_SWATCHES
from src.core.highlights_scorer import (
    compute_clip_aesthetic_scores,
    refine_shortlist_stage2,
    score_media_rows,
    select_diverse_keepers,
)
from src.core.screenshot_detector import screenshot_doc_sql_clause
from src.core.trip_clustering import (
    AWAY_FROM_HOME_KM,
    cluster_media_rows_into_trips,
    estimate_home_location,
    haversine_km,
)
from src.utils.media_metadata import format_camera_display_name

_MONTH_NAMES: tuple[str, ...] = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_WEEKDAY_NAMES: tuple[str, ...] = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)
_TIME_BUCKETS: tuple[str, ...] = (
    "Morning",
    "Afternoon",
    "Golden Hour & Evening",
    "Night",
)
_SLIDE_ORDER: tuple[tuple[str, str], ...] = (
    ("cover", "Cover"),
    ("core_memories", "Core Memories"),
    ("favourites", "Your Favourites"),
    ("person_spotlight_2", "Co-Star Spotlight"),
    ("person_spotlight", "Star Spotlight"),
    ("people", "People of the Year"),
    ("selfies", "Selfies & Close-Ups"),
    ("subject_spotlight", "Most Photographed"),
    ("top_subjects", "Favourite Subjects"),
    ("places_trips", "Places & Trips"),
    ("rhythm", "Calendar Rhythm"),
    ("biggest_day", "Biggest Day"),
    ("photo_clock", "Photo Clock"),
    ("camera_dna", "Camera Bag & Film DNA"),
    ("colour_palette", "Colour Palette"),
    ("first_last", "First & Latest"),
    ("personality", "Photographer Archetype"),
    ("highlights", "Best Highlights"),
    ("summary_card", "Summary Card"),
)

_GENERIC_FOLDER_NAMES: frozenset[str] = frozenset(
    {
        "pictures",
        "my pictures",
        "photos",
        "my photos",
        "camera roll",
        "camera",
        "dcim",
        "exports",
        "export",
        "downloads",
        "desktop",
        "images",
        "screenshots",
        "whatsapp images",
        "media",
        "library",
        "gallery",
        "unsorted",
        "misc",
        "new folder",
        "all photos",
        "originals",
        "edited",
        "100apple",
        "100andro",
        "100canon",
        "100nikon",
        "100msdcf",
        "100fuji",
        "tmp",
        "temp",
        "backup",
    }
)
_MONTH_TOKENS_LOWER: frozenset[str] = frozenset(
    m.lower() for m in _MONTH_NAMES
) | frozenset(m[:3].lower() for m in _MONTH_NAMES)
_DATE_PREFIX_RE = re.compile(
    r"^(?:\d{4}[-_.\s]\d{1,2}(?:[-_.\s]\d{1,2})?|\d{8})[-_.\s]+"
)
_DOC_SUBJECT_KEYS: frozenset[str] = frozenset(
    {"documents", "screenshots", "receipts", "whiteboard"}
)


@dataclass
class HighlightPhoto:
    media_id: int
    file_path: str
    date_taken: int | None
    date_label: str
    location_label: str
    caption: str
    width: int | None
    height: int | None
    orientation: int
    is_favourite: bool
    rating: int
    sharpness: float
    score: float


@dataclass
class PersonStat:
    person_id: int
    name: str
    photo_count: int
    face_id: int | None = None
    sample_media_id: int | None = None


@dataclass
class CoreMemoryStat:
    date_str: str
    badge_day: str
    badge_month: str
    title: str
    location_label: str
    photo_count: int
    hero_media_id: int
    sample_media_ids: list[int] = field(default_factory=list)


@dataclass
class SubjectStat:
    subject_key: str
    label: str
    count: int
    sample_media_id: int | None = None


@dataclass
class SelfieStat:
    count: int
    sample_media_ids: list[int] = field(default_factory=list)


@dataclass
class PlaceStat:
    name: str
    city: str
    country: str
    photo_count: int
    sample_media_id: int | None = None


@dataclass
class TripSummary:
    title: str
    date_label: str
    photo_count: int
    sample_media_id: int | None = None


@dataclass
class CameraStat:
    name: str
    count: int


@dataclass
class ColourStat:
    color_id: str
    name: str
    hex_color: str
    count: int
    percentage: float
    sample_media_id: int | None = None


@dataclass
class BiggestDayStat:
    date_str: str
    display_date: str
    count: int
    location_name: str
    sample_media_ids: list[int] = field(default_factory=list)


@dataclass
class ArchetypeResult:
    title: str
    tagline: str
    callouts: list[str] = field(default_factory=list)


@dataclass
class SlideSpec:
    slide_id: str
    title: str
    subtitle: str


@dataclass
class YearInReviewReport:
    year: int | None
    year_label: str
    include_private: bool
    exclude_docs_screenshots: bool
    highlight_seed: int
    total_items: int = 0
    photo_count: int = 0
    video_count: int = 0
    total_video_duration_ms: int = 0
    total_size_bytes: int = 0
    active_days: int = 0
    first_photo: HighlightPhoto | None = None
    last_photo: HighlightPhoto | None = None
    daily_counts: dict[str, int] = field(default_factory=dict)
    monthly_counts: list[int] = field(default_factory=lambda: [0] * 12)
    busiest_month: tuple[int, int] | None = None
    longest_streak_days: int = 0
    longest_streak_range: tuple[str, str] | None = None
    biggest_day: BiggestDayStat | None = None
    top_people: list[PersonStat] = field(default_factory=list)
    top_pair: tuple[str, str, int] | None = None
    countries_count: int = 0
    cities_count: int = 0
    top_places: list[PlaceStat] = field(default_factory=list)
    trips: list[TripSummary] = field(default_factory=list)
    furthest_place: tuple[str, float] | None = None
    time_of_day_counts: dict[str, int] = field(
        default_factory=lambda: {k: 0 for k in _TIME_BUCKETS}
    )
    weekday_counts: list[int] = field(default_factory=lambda: [0] * 7)
    busiest_weekday: tuple[int, int] | None = None
    hourly_counts: list[int] = field(default_factory=lambda: [0] * 24)
    peak_hour: tuple[int, int] | None = None
    late_night_count: int = 0
    top_cameras: list[CameraStat] = field(default_factory=list)
    top_lenses: list[CameraStat] = field(default_factory=list)
    top_film_modes: list[CameraStat] = field(default_factory=list)
    focal_mix: dict[str, int] = field(
        default_factory=lambda: {"Wide <35mm": 0, "Standard 35–70mm": 0, "Telephoto >70mm": 0}
    )
    top_colours: list[ColourStat] = field(default_factory=list)
    archetype: ArchetypeResult = field(
        default_factory=lambda: ArchetypeResult("The Everyday Chronicler", "Capturing life as it unfolds.")
    )
    highlights: list[HighlightPhoto] = field(default_factory=list)
    cover_media_ids: list[int] = field(default_factory=list)
    core_memories: list[CoreMemoryStat] = field(default_factory=list)
    favourites_count: int = 0
    favourites_media_ids: list[int] = field(default_factory=list)
    top_person_spotlight_ids: list[int] = field(default_factory=list)
    second_person_spotlight_ids: list[int] = field(default_factory=list)
    top_subjects: list[SubjectStat] = field(default_factory=list)
    top_subject_spotlight_ids: list[int] = field(default_factory=list)
    selfies: SelfieStat | None = None
    slide_candidate_pools: dict[str, list[int]] = field(default_factory=dict)
    file_paths_by_id: dict[int, str] = field(default_factory=dict)
    mtimes_by_id: dict[int, int] = field(default_factory=dict)
    face_boxes_by_id: dict[int, list[tuple[float, float, float, float]]] = field(default_factory=dict)


_MAKE_CAPITALIZATION: dict[str, str] = {
    "samsung": "Samsung",
    "apple": "Apple",
    "google": "Google",
    "nikon corporation": "Nikon",
    "nikon": "Nikon",
    "canon": "Canon",
    "canon inc.": "Canon",
    "fujifilm": "Fujifilm",
    "sony": "Sony",
    "sony corporation": "Sony",
    "panasonic": "Panasonic",
    "olympus": "Olympus",
    "om digital solutions": "OM System",
    "leica": "Leica",
    "leica camera ag": "Leica",
    "ricoh": "Ricoh",
    "ricoh imaging company, ltd.": "Ricoh",
    "pentax": "Pentax",
    "xiaomi": "Xiaomi",
    "huawei": "Huawei",
    "oneplus": "OnePlus",
    "oppo": "OPPO",
    "dji": "DJI",
    "gopro": "GoPro",
}


def _normalize_camera_display(make_str: str, model_str: str) -> str:
    mk_raw = (make_str or "").strip()
    md_raw = (model_str or "").strip()
    mk_norm = _MAKE_CAPITALIZATION.get(mk_raw.lower(), mk_raw)
    if mk_norm and md_raw.lower().startswith(mk_norm.lower()):
        return md_raw
    cam = format_camera_display_name(mk_norm, md_raw)
    if cam:
        parts = cam.split(" ", 1)
        if parts[0].lower() in _MAKE_CAPITALIZATION:
            return _MAKE_CAPITALIZATION[parts[0].lower()] + (f" {parts[1]}" if len(parts) > 1 else "")
    return cam


def _normalize_ts_seconds(raw_ts: int | float | None) -> float | None:
    if raw_ts is None:
        return None
    val = float(raw_ts)
    if val == 0.0:
        return None
    if abs(val) > 100_000_000_000.0:
        val /= 1000.0
    return val


def _ts_to_local_dt(raw_ts: int | float | None) -> datetime.datetime | None:
    sec = _normalize_ts_seconds(raw_ts)
    if sec is None:
        return None
    from src.utils.runtime_helpers import safe_fromtimestamp
    return safe_fromtimestamp(sec)


def _visibility_where_clauses(
    *,
    include_private: bool,
    exclude_docs_screenshots: bool,
) -> list[str]:
    clauses = [
        "COALESCE(m.is_missing, 0) = 0",
        "m.live_companion_for_id IS NULL",
        "(m.stack_parent_id IS NULL OR m.stack_parent_id = m.id)",
        "COALESCE(f.monitor_mode, 'always') != 'excluded'",
    ]
    if not include_private:
        clauses.append("COALESCE(f.is_private, 0) = 0")
    if exclude_docs_screenshots:
        doc_sql = screenshot_doc_sql_clause("m", include=True, mode="all")
        clauses.append(f"NOT ({doc_sql})")
    return clauses


def _iter_chunks(seq: list[int], size: int = 900):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def _format_place_label(city: str, country: str, location_name: str) -> str:
    c = (city or "").strip()
    co = (country or "").strip()
    ln = (location_name or "").strip()
    if c and co:
        return f"{c}, {co}"
    if c:
        return c
    if ln:
        return ln
    return co


def _time_bucket_for_hour(hour: int) -> str:
    if 5 <= hour <= 11:
        return "Morning"
    if 12 <= hour <= 16:
        return "Afternoon"
    if 17 <= hour <= 20:
        return "Golden Hour & Evening"
    return "Night"


def get_available_review_years(
    repo: Any,
    *,
    include_private: bool = False,
) -> list[int]:
    """Return distinct plausible calendar years (descending) that contain visible media."""
    conn = repo.engine.catalog_conn()
    clauses = _visibility_where_clauses(
        include_private=include_private,
        exclude_docs_screenshots=False,
    )
    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT COALESCE(NULLIF(m.date_taken, 0), m.mtime, 0) AS eff_dt
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE {where_sql}
          AND COALESCE(NULLIF(m.date_taken, 0), m.mtime, 0) != 0;
        """
    ).fetchall()
    years: set[int] = set()
    for r in rows:
        dt = _ts_to_local_dt(r[0])
        if dt is not None and 1900 <= dt.year <= 2100:
            years.add(dt.year)
    return sorted(years, reverse=True)


def pick_default_review_year(
    years: Sequence[int],
    *,
    current_year: int | None = None,
) -> int | None:
    """Return current_year if available, else the nearest previous year, else earliest available."""
    if not years:
        return None
    vals = sorted({int(y) for y in years})
    cur = int(current_year) if current_year is not None else datetime.date.today().year
    if cur in vals:
        return cur
    prev = [y for y in vals if y < cur]
    if prev:
        return max(prev)
    return vals[0]


def _fetch_sharpness_and_colors(
    repo: Any,
    media_ids: list[int],
) -> tuple[dict[int, float], dict[int, int]]:
    """Fetch (sharpness_by_id, color_mask_by_id) from thumbnails.db media_signatures."""
    sharpness, colors, _dh, _fs = _fetch_signatures_extended(repo, media_ids)
    return sharpness, colors


def _fetch_signatures_extended(
    repo: Any,
    media_ids: list[int],
    mtimes_by_id: dict[int, int] | None = None,
) -> tuple[dict[int, float], dict[int, int], dict[int, int], dict[int, float]]:
    """Fetch (sharpness, color_mask, dhash64, face_sharpness) from media_signatures."""
    sharpness: dict[int, float] = {}
    colors: dict[int, int] = {}
    dhashes: dict[int, int] = {}
    face_sharpness: dict[int, float] = {}
    if not media_ids:
        return sharpness, colors, dhashes, face_sharpness
    try:
        tconn = repo.engine.thumbnails_conn()
        cols = {r[1] for r in tconn.execute("PRAGMA table_info(media_signatures);").fetchall()}
        has_fs = "face_sharpness" in cols
        fs_expr = "face_sharpness" if has_fs else "NULL"
        for chunk in _iter_chunks(media_ids, 900):
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"SELECT media_id, COALESCE(sharpness, 0.0), COALESCE(color_mask, 0), dhash64, mtime, {fs_expr} "
                f"FROM media_signatures WHERE media_id IN ({ph});",
                chunk,
            ).fetchall()
            for mid, sh, cm, dh, mt_v, fs_v in rows:
                mid_i = int(mid)
                sharpness[mid_i] = float(sh or 0.0)
                colors[mid_i] = int(cm or 0)
                if dh is not None:
                    dhashes[mid_i] = int(dh) & 0xFFFFFFFFFFFFFFFF
                if fs_v is not None:
                    exp_mt = mtimes_by_id.get(mid_i) if mtimes_by_id is not None else None
                    if exp_mt is None or int(mt_v or 0) == int(exp_mt):
                        face_sharpness[mid_i] = float(fs_v)
    except Exception:
        pass
    return sharpness, colors, dhashes, face_sharpness


def _row_to_highlight(
    row: dict[str, Any],
    sharpness: float,
    score: float,
) -> HighlightPhoto:
    dt = row["local_dt"]
    date_label = dt.strftime("%d %b %Y").lstrip("0") if dt is not None else ""
    place = _format_place_label(row["city"], row["country"], row["location_name"])
    return HighlightPhoto(
        media_id=int(row["id"]),
        file_path=str(row["file_path"]),
        date_taken=row["eff_dt"],
        date_label=date_label,
        location_label=place,
        caption=str(row["caption"] or "").strip(),
        width=row["width"],
        height=row["height"],
        orientation=int(row["orientation"] or 1),
        is_favourite=bool(row["is_favourite"]),
        rating=int(row["rating"] or 0),
        sharpness=float(sharpness),
        score=float(score),
    )


def pick_diverse_highlights(
    photo_rows: list[dict[str, Any]],
    sharpness_by_id: dict[int, float],
    people_media_ids: set[int],
    *,
    max_items: int = 9,
    highlight_seed: int = 0,
    dhash_by_id: dict[int, int] | None = None,
    face_area_by_id: dict[int, float] | None = None,
    face_sharpness_by_id: dict[int, float] | None = None,
    aesthetic_boost_by_id: dict[int, float] | None = None,
    repo: Any = None,
    thumb_repo: Any = None,
) -> list[HighlightPhoto]:
    """
    Select up to ``max_items`` standout still photos spread across distinct
    months/days via the shared offline Best Shots v2 scorer.
    """
    if not photo_rows or max_items <= 0:
        return []

    rows_by_id = {int(r["id"]): r for r in photo_rows}
    candidates = score_media_rows(
        photo_rows,
        sharpness_by_id,
        people_media_ids,
        dhash_by_id,
        normalize_sharpness=False,
        face_area_by_id=face_area_by_id,
        face_sharpness_by_id=face_sharpness_by_id,
        aesthetic_boost_by_id=aesthetic_boost_by_id,
    )
    if repo is not None or thumb_repo is not None:
        candidates = refine_shortlist_stage2(
            candidates,
            repo=repo,
            thumb_repo=thumb_repo,
            target_count=max_items,
            shortlist_cap=min(max(max_items * 2, 36), 96),
        )
    selected = select_diverse_keepers(
        candidates,
        max_items=max_items,
        burst_window_sec=0.0,
        dhash_hamming_thresh=-1,
        seed=highlight_seed,
        bucket_by="month_then_day",
    )
    return [
        _row_to_highlight(
            rows_by_id[c.media_id],
            sharpness_by_id.get(c.media_id, 0.0),
            c.score,
        )
        for c in selected
        if c.media_id in rows_by_id
    ]


def _clean_event_folder_name(raw_name: str) -> str:
    """Strip leading date prefixes and discard generic container folder names."""
    name = (raw_name or "").strip()
    if not name:
        return ""
    cleaned = _DATE_PREFIX_RE.sub("", name).replace("_", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_.,")
    if len(cleaned) < 2:
        return ""
    low = cleaned.lower()
    if low in _GENERIC_FOLDER_NAMES or low in _MONTH_TOKENS_LOWER:
        return ""
    if re.fullmatch(r"\d+", cleaned):
        return ""
    return cleaned


def _trim_memory_title(text: str, max_len: int = 38) -> str:
    """Trim a memory title cleanly on a word boundary."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if len(t) <= max_len:
        return t
    cut = t[: max(1, max_len - 1)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def _polish_memory_title(title: str, *, is_tag: bool = False) -> str:
    """Gently capitalize all-lowercase titles while preserving mixed-case text."""
    t = (title or "").strip()
    if not t or not any(ch.isalpha() for ch in t) or t != t.lower():
        return t
    words = t.split()
    if is_tag and 1 <= len(words) <= 3:
        return " ".join(w[:1].upper() + w[1:] for w in words)
    for idx, ch in enumerate(t):
        if ch.isalpha():
            return t[:idx] + ch.upper() + t[idx + 1 :]
    return t


def _season_for_month(month: int) -> str:
    if month in (12, 1, 2):
        return "Winter"
    if month in (3, 4, 5):
        return "Spring"
    if month in (6, 7, 8):
        return "Summer"
    return "Autumn"


def _score_cached_semantic_subjects(
    repo: Any,
    scoped_still_ids: list[int],
    sharpness_by_id: dict[int, float],
    score_by_id: dict[int, float],
) -> tuple[list[SubjectStat], set[int], dict[str, list[int]], set[int]]:
    """
    Score scoped still photos against cached subject vectors in one vectorized matmul.
    Returns ``(top_subjects, selfie_hits, subj_pools, doc_hits)``.
    Never downloads models, never loads ONNX Runtime, and never creates a stray DB file.
    """
    if not scoped_still_ids:
        return [], set(), {}, set()

    sem_repo = getattr(repo, "semantic_repo", None)
    opened_locally = False
    try:
        if sem_repo is None:
            engine = getattr(repo, "engine", None)
            cat_path = getattr(engine, "catalog_path", None) if engine is not None else None
            if not cat_path or str(cat_path) == ":memory:":
                return [], set(), {}, set()
            sem_db = Path(cat_path).parent / "semantic_vectors.db"
            if not sem_db.is_file():
                return [], set(), {}, set()
            from src.core.semantic_engine import SemanticVectorRepository
            sem_repo = SemanticVectorRepository(sem_db)
            opened_locally = True

        mat_ids, mat_vecs = sem_repo.load_matrix()
        subj_vecs = sem_repo.get_subject_vectors()
        if mat_ids is None or mat_vecs is None or mat_ids.size == 0 or not subj_vecs:
            return [], set(), {}, set()

        import numpy as np
        from src.core.subject_catalog import get_all_subject_presets

        dim = int(mat_vecs.shape[1])
        id_set = set(int(m) for m in scoped_still_ids)
        mask = np.fromiter((int(mid) in id_set for mid in mat_ids), dtype=bool, count=int(mat_ids.size))
        if not np.any(mask):
            return [], set(), {}, set()
        sub_mids = mat_ids[mask]
        sub_vecs = mat_vecs[mask].astype(np.float32, copy=False)

        presets = get_all_subject_presets()
        preset_by_key = {p.key: p for p in presets}

        eligible: list[tuple[str, str, float, np.ndarray]] = []
        doc_eligible: list[tuple[float, np.ndarray]] = []
        for p in presets:
            vec = subj_vecs.get(p.key)
            if vec is None or int(vec.size) != dim:
                continue
            vec_f = vec.astype(np.float32, copy=False)
            if p.category == "Documents" or p.key.startswith("doc_") or p.key in _DOC_SUBJECT_KEYS:
                doc_eligible.append((float(p.threshold), vec_f))
                continue
            eligible.append((p.key, p.label, float(p.threshold), vec_f))

        # Also check "selfies" alias vector if stored separately in cached subject_vectors.
        extra_selfie_vec = subj_vecs.get("selfies") if "selfie" not in subj_vecs else None
        if extra_selfie_vec is not None and int(extra_selfie_vec.size) == dim:
            s_thr = float(preset_by_key["selfie"].threshold) if "selfie" in preset_by_key else 0.145
            eligible.append(("selfies", "Selfies", s_thr, extra_selfie_vec.astype(np.float32, copy=False)))

        doc_hits: set[int] = set()
        if doc_eligible:
            doc_mat = np.stack([item[1] for item in doc_eligible], axis=0)
            doc_sims = sub_vecs @ doc_mat.T
            for col_idx, (d_thr, _d_vec) in enumerate(doc_eligible):
                for hi in np.flatnonzero(doc_sims[:, col_idx] >= d_thr):
                    doc_hits.add(int(sub_mids[hi]))

        if not eligible:
            return [], set(), {}, doc_hits

        subj_mat = np.stack([item[3] for item in eligible], axis=0)
        sims = sub_vecs @ subj_mat.T

        selfie_hits: set[int] = set()
        scored_subjects: list[tuple[int, float, str, SubjectStat, list[int]]] = []
        for col_idx, (skey, slabel, thr, _vec) in enumerate(eligible):
            col_sims = sims[:, col_idx]
            hit_idxs = np.flatnonzero(col_sims >= thr)
            cnt = int(hit_idxs.size)
            if skey in ("selfie", "selfies") and cnt > 0:
                for hi in hit_idxs:
                    selfie_hits.add(int(sub_mids[hi]))
            if cnt < 3:
                continue
            ranked_hits = sorted(
                hit_idxs,
                key=lambda hi: (
                    float(col_sims[hi]),
                    sharpness_by_id.get(int(sub_mids[hi]), 0.0),
                    score_by_id.get(int(sub_mids[hi]), 0.0),
                    -int(sub_mids[hi]),
                ),
                reverse=True,
            )
            best_hi = ranked_hits[0]
            max_sim = float(np.max(col_sims[hit_idxs]))
            pool_ids = [int(sub_mids[hi]) for hi in ranked_hits[:8]]
            scored_subjects.append(
                (
                    cnt,
                    max_sim,
                    slabel,
                    SubjectStat(
                        subject_key=skey,
                        label=slabel,
                        count=cnt,
                        sample_media_id=int(sub_mids[best_hi]),
                    ),
                    pool_ids,
                )
            )

        scored_subjects.sort(key=lambda item: (-item[0], -item[1], item[2]))
        top4 = scored_subjects[:4]
        subj_pools = {item[3].subject_key: item[4] for item in top4}
        return [item[3] for item in top4], selfie_hits, subj_pools, doc_hits
    except Exception:
        return [], set(), {}, set()
    finally:
        if opened_locally and sem_repo is not None:
            try:
                sem_repo.close()
            except Exception:
                pass


def _select_core_memories(
    conn: Any,
    photo_rows: list[dict[str, Any]],
    score_by_id: dict[int, float],
    sharpness_by_id: dict[int, float],
    *,
    max_items: int = 4,
) -> list[CoreMemoryStat]:
    """Pick up to 4 well-spaced standout moments with clean auto-generated titles."""
    if not photo_rows:
        return []

    day_stills: dict[str, list[dict[str, Any]]] = defaultdict(list)
    still_ids: list[int] = []
    for r in photo_rows:
        dt = r["local_dt"]
        if dt is None:
            continue
        day_stills[dt.date().isoformat()].append(r)
        still_ids.append(int(r["id"]))
    if not day_stills:
        return []

    tags_by_mid: dict[int, list[str]] = defaultdict(list)
    for chunk in _iter_chunks(still_ids, 900):
        ph = ",".join("?" for _ in chunk)
        try:
            t_rows = conn.execute(
                f"""
                SELECT mt.media_id, t.name, t.full_path
                FROM media_tags mt
                JOIN tags t ON t.id = mt.tag_id
                WHERE mt.media_id IN ({ph});
                """,
                chunk,
            ).fetchall()
            for tr in t_rows:
                fpath = str(tr["full_path"] or "")
                if fpath.lower().startswith("peopletags/"):
                    continue
                tname = str(tr["name"] or "").strip()
                if tname and not tname.startswith("_"):
                    tags_by_mid[int(tr["media_id"])].append(tname)
        except Exception:
            break

    candidates: list[tuple[float, datetime.date, CoreMemoryStat]] = []
    for dstr, grp in day_stills.items():
        ranked = sorted(
            grp,
            key=lambda x: (score_by_id.get(int(x["id"]), 0.0), sharpness_by_id.get(int(x["id"]), 0.0), -int(x["id"])),
            reverse=True,
        )
        dt_obj = datetime.date.fromisoformat(dstr)

        # Short place & full location label
        loc_counts = Counter(
            _format_place_label(x["city"], x["country"], x["location_name"])
            for x in grp
            if _format_place_label(x["city"], x["country"], x["location_name"])
        )
        location_label = loc_counts.most_common(1)[0][0] if loc_counts else ""
        short_place_counts = Counter(
            (x["city"] or x["location_name"] or x["country"]).strip()
            for x in grp
            if (x["city"] or x["location_name"] or x["country"]).strip()
        )
        short_place = short_place_counts.most_common(1)[0][0] if short_place_counts else ""

        # Priority 1: Best non-empty photo caption
        title = ""
        is_tag_title = False
        named_bonus = 0.0
        for x in ranked:
            cap = str(x.get("caption") or "").strip()
            if cap:
                title = _trim_memory_title(cap, 38)
                named_bonus = 18.0
                break

        # Priority 2: Cleaned non-generic leaf folder name
        if not title:
            f_counts: Counter[str] = Counter()
            for x in grp:
                cleaned_fn = _clean_event_folder_name(str(x.get("folder_name") or ""))
                if cleaned_fn:
                    f_counts[cleaned_fn] += 1
            if f_counts:
                title = _trim_memory_title(f_counts.most_common(1)[0][0], 38)
                named_bonus = 14.0

        # Priority 3: Descriptive tag + place, or season + place, or tag alone
        if not title:
            t_counts: Counter[str] = Counter()
            for x in grp:
                for tg in tags_by_mid.get(int(x["id"]), ()):
                    t_counts[tg] += 1
            if t_counts and short_place:
                title = _trim_memory_title(f"{t_counts.most_common(1)[0][0]} in {short_place}", 38)
                named_bonus = 8.0
            elif t_counts:
                title = _trim_memory_title(t_counts.most_common(1)[0][0], 38)
                is_tag_title = True
                named_bonus = 6.0
            elif short_place:
                title = _trim_memory_title(f"{_season_for_month(dt_obj.month)} in {short_place}", 38)
                named_bonus = 5.0

        if not title:
            continue
        title = _polish_memory_title(title, is_tag=is_tag_title)

        top_scores = [score_by_id.get(int(x["id"]), 0.0) for x in ranked[:3]]
        avg_top = sum(top_scores) / float(len(top_scores))
        day_score = avg_top + min(24.0, len(grp) * 3.0) + named_bonus
        sample_ids = [int(x["id"]) for x in ranked[:6]]
        mem = CoreMemoryStat(
            date_str=dstr,
            badge_day=str(dt_obj.day),
            badge_month=dt_obj.strftime("%b").upper(),
            title=title,
            location_label=location_label,
            photo_count=len(grp),
            hero_media_id=sample_ids[0],
            sample_media_ids=sample_ids,
        )
        candidates.append((day_score, dt_obj, mem))

    if not candidates:
        return []

    candidates.sort(key=lambda item: (-item[0], item[1]))
    chosen: list[tuple[datetime.date, CoreMemoryStat]] = []
    used_months: set[tuple[int, int]] = set()

    # Pass 1: distinct month AND >= 10 days apart
    for _sc, d_obj, mem in candidates:
        if len(chosen) >= max_items:
            break
        mk = (d_obj.year, d_obj.month)
        if mk in used_months:
            continue
        if any(abs((d_obj - prev_d).days) < 10 for prev_d, _m in chosen):
            continue
        chosen.append((d_obj, mem))
        used_months.add(mk)

    # Pass 2: fill remaining slots keeping >= 10 days apart
    if len(chosen) < max_items:
        used_dates = {d for d, _m in chosen}
        for _sc, d_obj, mem in candidates:
            if len(chosen) >= max_items:
                break
            if d_obj in used_dates:
                continue
            if any(abs((d_obj - prev_d).days) < 10 for prev_d, _m in chosen):
                continue
            chosen.append((d_obj, mem))
            used_dates.add(d_obj)

    chosen.sort(key=lambda item: item[0])
    return [mem for _d, mem in chosen]


def classify_photographer_archetype(report: YearInReviewReport) -> ArchetypeResult:
    """Pure deterministic classifier returning a data-backed photographer archetype."""
    total = max(1, report.total_items)
    golden_cnt = report.time_of_day_counts.get("Golden Hour & Evening", 0)
    night_cnt = report.time_of_day_counts.get("Night", 0)
    weekend_cnt = report.weekday_counts[5] + report.weekday_counts[6]

    top_person_cnt = report.top_people[0].photo_count if report.top_people else 0
    people_ratio = float(top_person_cnt) / float(total)
    golden_ratio = float(golden_cnt) / float(total)
    night_ratio = float(night_cnt) / float(total)
    weekend_ratio = float(weekend_cnt) / float(total)

    fallback_callouts: list[str] = [f"{report.active_days:,} active shooting days"]
    if report.busiest_month is not None:
        m_idx, m_cnt = report.busiest_month
        fallback_callouts.append(f"Peak month: {_MONTH_NAMES[m_idx - 1]} ({m_cnt:,})")
    if report.top_subjects:
        ts0 = report.top_subjects[0]
        fallback_callouts.append(f"Favourite subject: {ts0.label} ({ts0.count:,})")
    if report.top_cameras:
        fallback_callouts.append(f"Go-to camera: {report.top_cameras[0].name}")
    elif report.top_places:
        fallback_callouts.append(f"Top place: {report.top_places[0].name}")
    elif report.longest_streak_days > 1:
        fallback_callouts.append(f"{report.longest_streak_days}-day streak")

    if report.countries_count >= 2 or len(report.trips) >= 2:
        travel_callouts = [f"{report.countries_count} countries · {report.cities_count} places"]
        if report.trips:
            travel_callouts.append(f"{len(report.trips)} multi-day trip{'s' if len(report.trips) != 1 else ''}")
        if report.furthest_place is not None:
            fp_name, fp_km = report.furthest_place
            travel_callouts.append(f"Furthest: {fp_name} ({fp_km:,.0f} km)")
        elif report.top_places:
            travel_callouts.append(f"Top destination: {report.top_places[0].name}")
        for fc in fallback_callouts:
            if len(travel_callouts) < 3 and fc not in travel_callouts:
                travel_callouts.append(fc)
        return ArchetypeResult(
            title="The Globe-Trotter",
            tagline="Always chasing new horizons, stamps, and stories on the road.",
            callouts=travel_callouts[:3],
        )
    if people_ratio >= 0.30 and report.top_people:
        tp = report.top_people[0]
        p_pct = round((tp.photo_count * 100.0) / float(total))
        p_callouts = [
            f"Most photographed: {tp.name} ({tp.photo_count:,})",
            f"{p_pct}% of moments feature {tp.name}",
            fallback_callouts[0],
        ]
        return ArchetypeResult(
            title="The Portrait Keeper",
            tagline="Focused on the faces, expressions, and moments shared with loved ones.",
            callouts=p_callouts[:3],
        )
    if golden_ratio >= 0.32:
        g_pct = round(golden_ratio * 100.0)
        g_callouts = [
            f"{golden_cnt:,} golden-hour moments ({g_pct}%)",
            fallback_callouts[1] if len(fallback_callouts) > 1 else fallback_callouts[0],
            fallback_callouts[2] if len(fallback_callouts) > 2 else fallback_callouts[0],
        ]
        return ArchetypeResult(
            title="The Golden Hour Storyteller",
            tagline="Drawn to warm late-afternoon light and long evening shadows.",
            callouts=g_callouts[:3],
        )
    if night_ratio >= 0.25:
        n_pct = round(night_ratio * 100.0)
        n_callouts = [
            f"{night_cnt:,} after-dark shots ({n_pct}%)",
            fallback_callouts[1] if len(fallback_callouts) > 1 else fallback_callouts[0],
            fallback_callouts[2] if len(fallback_callouts) > 2 else fallback_callouts[0],
        ]
        return ArchetypeResult(
            title="The Night Owl",
            tagline="Thriving after dusk with city lights, indoor gatherings, and starlight.",
            callouts=n_callouts[:3],
        )
    if weekend_ratio >= 0.48:
        w_pct = round(weekend_ratio * 100.0)
        w_callouts = [
            f"{weekend_cnt:,} weekend moments ({w_pct}%)",
            fallback_callouts[0],
            fallback_callouts[2] if len(fallback_callouts) > 2 else fallback_callouts[1],
        ]
        return ArchetypeResult(
            title="The Weekend Explorer",
            tagline="Making the most of Saturdays and Sundays with camera in hand.",
            callouts=w_callouts[:3],
        )
    if len(report.top_lenses) == 1 and report.photo_count >= 10:
        l_callouts = [
            f"Signature lens: {report.top_lenses[0].name}",
            fallback_callouts[0],
            fallback_callouts[2] if len(fallback_callouts) > 2 else fallback_callouts[1],
        ]
        return ArchetypeResult(
            title="The Prime-Lens Purist",
            tagline="Consistent, intentional framing with a single trusted lens.",
            callouts=l_callouts[:3],
        )
    if report.top_subjects and report.top_subjects[0].count >= 5:
        ts = report.top_subjects[0]
        skey = ts.subject_key.lower()
        subj_archetypes = (
            ({"food", "coffee", "dessert", "restaurant", "cooking", "drinks", "breakfast", "bbq", "pizza", "seafood", "fruit"},
             "The Culinary Chronicler", "Documenting favourite meals, cafes, and tables worth remembering."),
            ({"pets", "dogs", "cats", "birds", "wildlife", "horses", "insects", "marine_life", "farm_animals", "zoo"},
             "The Animal Whisperer", "Always ready with the shutter for furry, feathered, and wild companions."),
            ({"landscape", "nature", "beach", "mountains", "forest", "snow", "waterfall", "lake", "garden", "autumn", "flowers", "island", "hiking"},
             "The Nature Seeker", "Finding quiet light along trails, coastlines, and open skies."),
            ({"architecture", "cityscape", "street", "bridge", "church", "museum", "castle", "street_art"},
             "The Urban Explorer", "Framing geometry, skylines, and the pulse of every city street."),
            ({"concert", "music", "festival", "fireworks"},
             "The Live-Stage Regular", "Capturing glowing lights, big energy, and nights out in full colour."),
            ({"sports", "football", "running", "cycling", "swimming", "skiing", "water_sports"},
             "The Action Chaser", "Freezing motion, grit, and finish-line moments as they happen."),
        )
        for keys, s_title, s_tag in subj_archetypes:
            if skey in keys:
                s_callouts = [
                    f"Top subject: {ts.label} ({ts.count:,})",
                    fallback_callouts[0],
                    fallback_callouts[1] if len(fallback_callouts) > 1 else fallback_callouts[0],
                ]
                return ArchetypeResult(title=s_title, tagline=s_tag, callouts=s_callouts[:3])
    return ArchetypeResult(
        title="The Everyday Chronicler",
        tagline="Turning ordinary days into a lasting visual diary.",
        callouts=fallback_callouts[:3],
    )


def build_slide_specs(
    report: YearInReviewReport,
    *,
    privacy_mode: bool = False,
) -> list[SlideSpec]:
    """Return ordered active slides for the report, omitting any slide whose data is empty."""
    if report.total_items <= 0:
        return []

    specs: list[SlideSpec] = []
    for sid, title in _SLIDE_ORDER:
        if sid == "core_memories" and not report.core_memories:
            continue
        if sid == "favourites" and len(report.favourites_media_ids) < 3:
            continue
        if sid == "person_spotlight_2" and (
            privacy_mode
            or len(report.top_people) < 2
            or len(report.second_person_spotlight_ids) < 4
        ):
            continue
        if sid == "people" and not report.top_people:
            continue
        if sid == "person_spotlight" and (
            privacy_mode
            or not report.top_people
            or len(report.top_person_spotlight_ids) < 4
        ):
            continue
        if sid == "selfies" and (
            report.selfies is None
            or report.selfies.count < 4
            or not report.selfies.sample_media_ids
        ):
            continue
        if sid == "subject_spotlight" and (
            not report.top_subjects
            or len(report.top_subject_spotlight_ids) < 4
        ):
            continue
        if sid == "top_subjects" and not report.top_subjects:
            continue
        if sid == "first_last" and (
            report.photo_count < 2 or report.first_photo is None or report.last_photo is None
        ):
            continue
        if sid == "rhythm" and report.active_days <= 0:
            continue
        if sid == "biggest_day" and (report.biggest_day is None or report.biggest_day.count <= 0):
            continue
        if sid == "places_trips" and (
            report.countries_count == 0
            and report.cities_count == 0
            and not report.top_places
            and not report.trips
        ):
            continue
        if sid == "photo_clock" and sum(report.time_of_day_counts.values()) <= 0:
            continue
        if sid == "camera_dna" and (
            not report.top_cameras and not report.top_lenses and not report.top_film_modes
        ):
            continue
        if sid == "colour_palette" and not report.top_colours:
            continue
        if sid == "highlights" and not report.highlights:
            continue

        disp_title = title
        subtitle = f"{report.year_label} · {report.total_items:,} moments"
        if sid == "favourites":
            subtitle = f"{report.favourites_count:,} starred & flagged keepers"
        elif sid == "person_spotlight_2" and len(report.top_people) >= 2:
            disp_title = f"Spotlight: {report.top_people[1].name}"
            subtitle = f"{report.top_people[1].photo_count:,} photos in {report.year_label}"
        elif sid == "person_spotlight" and report.top_people:
            disp_title = f"Spotlight: {report.top_people[0].name}"
            subtitle = f"{report.top_people[0].photo_count:,} photos in {report.year_label}"
        elif sid == "subject_spotlight" and report.top_subjects:
            disp_title = f"Most Captured: {report.top_subjects[0].label}"
            subtitle = f"{report.top_subjects[0].count:,} photos in {report.year_label}"
        elif sid in ("people", "core_memories") and privacy_mode:
            subtitle = f"{report.year_label} · Privacy mode active"
        elif sid == "places_trips" and privacy_mode:
            subtitle = f"{report.countries_count} countries · {report.cities_count} places"
        specs.append(SlideSpec(slide_id=sid, title=disp_title, subtitle=subtitle))

    return specs


def _compute_longest_streak(day_keys: list[str]) -> tuple[int, tuple[str, str] | None]:
    if not day_keys:
        return 0, None
    dates = sorted(datetime.date.fromisoformat(d) for d in set(day_keys))
    best_len = 1
    best_start = dates[0]
    best_end = dates[0]
    cur_len = 1
    cur_start = dates[0]
    for i in range(1, len(dates)):
        if (dates[i] - dates[i - 1]).days == 1:
            cur_len += 1
        else:
            if cur_len > best_len:
                best_len = cur_len
                best_start = cur_start
                best_end = dates[i - 1]
            cur_len = 1
            cur_start = dates[i]
    if cur_len > best_len:
        best_len = cur_len
        best_start = cur_start
        best_end = dates[-1]
    return best_len, (best_start.isoformat(), best_end.isoformat())


def build_year_in_review(
    repo: Any,
    year: int | None = None,
    *,
    include_private: bool = False,
    exclude_docs_screenshots: bool = True,
    highlight_seed: int = 0,
) -> YearInReviewReport:
    """
    Build a complete offline Year in Review report for ``year`` (or All Time
    when ``year is None``).
    """
    year_label = str(year) if year is not None else "All Time"
    report = YearInReviewReport(
        year=year,
        year_label=year_label,
        include_private=include_private,
        exclude_docs_screenshots=exclude_docs_screenshots,
        highlight_seed=highlight_seed,
    )

    conn = repo.engine.catalog_conn()
    clauses = _visibility_where_clauses(
        include_private=include_private,
        exclude_docs_screenshots=exclude_docs_screenshots,
    )
    where_sql = " AND ".join(clauses)

    rows = conn.execute(
        f"""
        SELECT
            m.id,
            f.path AS folder_path,
            f.name AS folder_name,
            m.filename,
            m.size,
            m.mtime,
            COALESCE(NULLIF(m.date_taken, 0), m.mtime, 0) AS eff_dt,
            m.is_video,
            COALESCE(m.duration_ms, 0) AS duration_ms,
            m.width,
            m.height,
            COALESCE(m.orientation, 1) AS orientation,
            COALESCE(m.is_favourite, 0) AS is_favourite,
            COALESCE(m.rating, 0) AS rating,
            COALESCE(m.flag, 0) AS flag,
            m.edited_at,
            m.iso,
            m.f_number,
            m.exposure_time,
            m.lat,
            m.lon,
            COALESCE(m.location_name, '') AS location_name,
            COALESCE(m.location_city, '') AS location_city,
            COALESCE(m.location_country, '') AS location_country,
            COALESCE(m.caption, '') AS caption,
            LENGTH(TRIM(COALESCE(m.ocr_text, ''))) AS ocr_len,
            m.camera_make,
            m.camera_model,
            m.lens_model,
            m.film_mode,
            m.focal_length_35mm,
            m.focal_length
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE {where_sql}
        ORDER BY COALESCE(NULLIF(m.date_taken, 0), m.mtime, 0) ASC, m.id ASC;
        """
    ).fetchall()

    scoped_rows: list[dict[str, Any]] = []
    all_library_geo_rows: list[tuple[int | None, float | None, float | None, str, str]] = []

    for r in rows:
        eff_dt = int(r["eff_dt"] or 0)
        local_dt = _ts_to_local_dt(eff_dt)
        lat = float(r["lat"]) if r["lat"] is not None else None
        lon = float(r["lon"]) if r["lon"] is not None else None
        city = str(r["location_city"] or "").strip()
        country = str(r["location_country"] or "").strip()
        if lat is not None or lon is not None or city or country:
            all_library_geo_rows.append((eff_dt if eff_dt != 0 else None, lat, lon, city, country))

        if year is not None:
            if local_dt is None or local_dt.year != year:
                continue

        fpath = os.path.join(str(r["folder_path"]), str(r["filename"]))
        mid = int(r["id"])
        report.file_paths_by_id[mid] = fpath
        report.mtimes_by_id[mid] = int(r["mtime"] or 0)
        scoped_rows.append(
            {
                "id": mid,
                "mtime": int(r["mtime"] or 0),
                "file_path": fpath,
                "folder_name": str(r["folder_name"] or "").strip(),
                "size": int(r["size"] or 0),
                "eff_dt": eff_dt,
                "local_dt": local_dt,
                "is_video": int(r["is_video"] or 0),
                "duration_ms": int(r["duration_ms"] or 0),
                "width": r["width"],
                "height": r["height"],
                "orientation": int(r["orientation"] or 1),
                "is_favourite": int(r["is_favourite"] or 0),
                "rating": int(r["rating"] or 0),
                "flag": int(r["flag"] or 0),
                "edited_at": r["edited_at"],
                "iso": r["iso"],
                "f_number": r["f_number"],
                "exposure_time": r["exposure_time"],
                "lat": lat,
                "lon": lon,
                "location_name": str(r["location_name"] or "").strip(),
                "city": city,
                "country": country,
                "caption": str(r["caption"] or "").strip(),
                "ocr_len": int(r["ocr_len"] or 0),
                "camera_make": r["camera_make"],
                "camera_model": r["camera_model"],
                "lens_model": str(r["lens_model"] or "").strip(),
                "film_mode": str(r["film_mode"] or "").strip(),
                "focal_35": r["focal_length_35mm"] if r["focal_length_35mm"] is not None else r["focal_length"],
            }
        )

    if not scoped_rows:
        return report

    scoped_ids = [r["id"] for r in scoped_rows]
    sharpness_by_id, colors_by_id, dhash_by_id, face_sharpness_by_id = _fetch_signatures_extended(
        repo, scoped_ids, mtimes_by_id=report.mtimes_by_id
    )
    aesthetic_boost_by_id: dict[int, float] = {}
    _sem_repo_yir = getattr(repo, "semantic_repo", None)
    _opened_sem_yir = False
    try:
        if _sem_repo_yir is None:
            _eng_yir = getattr(repo, "engine", None)
            _cat_path_yir = getattr(_eng_yir, "catalog_path", None) if _eng_yir is not None else None
            if _cat_path_yir and str(_cat_path_yir) != ":memory:":
                _sem_db_yir = Path(_cat_path_yir).parent / "semantic_vectors.db"
                if _sem_db_yir.is_file():
                    from src.core.semantic_engine import SemanticVectorRepository
                    _sem_repo_yir = SemanticVectorRepository(_sem_db_yir)
                    _opened_sem_yir = True
        if _sem_repo_yir is not None:
            aesthetic_boost_by_id = compute_clip_aesthetic_scores(
                _sem_repo_yir, scoped_ids, allow_text_encode=False
            )
    except Exception:
        aesthetic_boost_by_id = {}
    finally:
        if _opened_sem_yir and _sem_repo_yir is not None:
            try:
                _sem_repo_yir.close_thread_connection()
                _sem_repo_yir.close()
            except Exception:
                pass

    day_items: dict[str, list[dict[str, Any]]] = defaultdict(list)
    monthly = [0] * 12
    weekdays = [0] * 7
    hourly = [0] * 24
    late_night = 0
    tod = {k: 0 for k in _TIME_BUCKETS}

    camera_counts: Counter[str] = Counter()
    lens_counts: Counter[str] = Counter()
    film_counts: Counter[str] = Counter()
    focal_mix = {"Wide <35mm": 0, "Standard 35–70mm": 0, "Telephoto >70mm": 0}

    countries_set: set[str] = set()
    cities_set: set[str] = set()
    place_counts: Counter[tuple[str, str, str]] = Counter()
    place_samples: dict[tuple[str, str, str], int] = {}

    photo_rows: list[dict[str, Any]] = []

    for r in scoped_rows:
        report.total_items += 1
        report.total_size_bytes += r["size"]
        if r["is_video"]:
            report.video_count += 1
            report.total_video_duration_ms += r["duration_ms"]
        else:
            report.photo_count += 1
            photo_rows.append(r)

        dt = r["local_dt"]
        if dt is not None:
            dstr = dt.date().isoformat()
            report.daily_counts[dstr] = report.daily_counts.get(dstr, 0) + 1
            day_items[dstr].append(r)
            monthly[dt.month - 1] += 1
            weekdays[dt.weekday()] += 1
            hourly[dt.hour] += 1
            if dt.hour >= 22 or dt.hour <= 4:
                late_night += 1
            tod[_time_bucket_for_hour(dt.hour)] += 1

        cam = _normalize_camera_display(r["camera_make"], r["camera_model"])
        if cam:
            camera_counts[cam] += 1
        if r["lens_model"]:
            lens_counts[r["lens_model"]] += 1
        if r["film_mode"]:
            film_counts[r["film_mode"]] += 1
        if r["focal_35"] is not None:
            try:
                fl = float(r["focal_35"])
                if fl > 0.0:
                    if fl < 35.0:
                        focal_mix["Wide <35mm"] += 1
                    elif fl <= 70.0:
                        focal_mix["Standard 35–70mm"] += 1
                    else:
                        focal_mix["Telephoto >70mm"] += 1
            except (TypeError, ValueError):
                pass

        city = r["city"]
        country = r["country"]
        if country:
            countries_set.add(country)
        if city:
            cities_set.add(city)
        pl_label = _format_place_label(city, country, r["location_name"])
        if pl_label:
            pkey = (pl_label, city, country)
            place_counts[pkey] += 1
            place_samples.setdefault(pkey, r["id"])

    report.active_days = len(report.daily_counts)
    report.monthly_counts = monthly
    if any(monthly):
        best_m_idx = max(range(12), key=lambda i: monthly[i])
        report.busiest_month = (best_m_idx + 1, monthly[best_m_idx])

    report.weekday_counts = weekdays
    if any(weekdays):
        best_w_idx = max(range(7), key=lambda i: weekdays[i])
        report.busiest_weekday = (best_w_idx, weekdays[best_w_idx])

    report.hourly_counts = hourly
    report.late_night_count = late_night
    if any(hourly):
        best_h_idx = max(range(24), key=lambda hr: (hourly[hr], -hr))
        report.peak_hour = (best_h_idx, hourly[best_h_idx])

    report.time_of_day_counts = tod
    report.longest_streak_days, report.longest_streak_range = _compute_longest_streak(
        list(report.daily_counts.keys())
    )

    if photo_rows:
        first_r = photo_rows[0]
        last_r = photo_rows[-1]
        report.first_photo = _row_to_highlight(
            first_r, sharpness_by_id.get(first_r["id"], 0.0), 0.0
        )
        report.last_photo = _row_to_highlight(
            last_r, sharpness_by_id.get(last_r["id"], 0.0), 0.0
        )

    if day_items:
        best_day_str = max(day_items.keys(), key=lambda d: (len(day_items[d]), d))
        b_rows = day_items[best_day_str]
        b_locs = Counter(
            _format_place_label(x["city"], x["country"], x["location_name"])
            for x in b_rows
            if _format_place_label(x["city"], x["country"], x["location_name"])
        )
        b_loc = b_locs.most_common(1)[0][0] if b_locs else ""
        b_stills = [x for x in b_rows if not x["is_video"]] or b_rows
        # Strongly prefer real camera photos over stripped images or small PNG/icon grids
        b_ranked = sorted(
            b_stills,
            key=lambda x: (
                1 if (x["camera_model"] or "").strip() else 0,
                0 if os.path.splitext(str(x.get("file_path") or ""))[1].lower() in (".png", ".ico", ".gif", ".bmp") else 1,
                1 if max(int(x["width"] or 0), int(x["height"] or 0)) >= 800 else 0,
                sharpness_by_id.get(x["id"], 0.0),
            ),
            reverse=True,
        )
        step = max(1, len(b_ranked) // 4)
        sample_ids = [b_ranked[i]["id"] for i in range(0, len(b_ranked), step)][:4]
        biggest_day_pool = [int(x["id"]) for x in b_ranked[:16]]
        report.slide_candidate_pools["biggest_day"] = biggest_day_pool
        disp = datetime.date.fromisoformat(best_day_str).strftime("%d %b %Y").lstrip("0")
        report.biggest_day = BiggestDayStat(
            date_str=best_day_str,
            display_date=disp,
            count=len(b_rows),
            location_name=b_loc,
            sample_media_ids=sample_ids,
        )

    # People, Face Metrics & Co-occurrence
    people_media_ids: set[int] = set()
    person_photo_counts: Counter[int] = Counter()
    person_names: dict[int, str] = {}
    person_face_id: dict[int, int] = {}
    person_media_area: dict[int, dict[int, float]] = defaultdict(dict)
    media_to_people: dict[int, set[int]] = defaultdict(set)
    media_active_face_count: Counter[int] = Counter()
    media_max_face_area: dict[int, float] = {}
    still_rows_by_id = {int(r["id"]): r for r in photo_rows}
    still_id_list = list(still_rows_by_id.keys())

    for chunk in _iter_chunks(scoped_ids, 900):
        ph = ",".join("?" for _ in chunk)
        p_rows = conn.execute(
            f"""
            SELECT mp.id AS face_id, mp.media_id, mp.person_id, p.name, mp.state,
                   COALESCE(mp.rect_w, 0.0) AS rect_w,
                   COALESCE(mp.rect_h, 0.0) AS rect_h,
                   COALESCE(mp.rect_w * mp.rect_h, 0.0) AS face_area
            FROM media_people mp
            LEFT JOIN people p ON p.id = mp.person_id
            WHERE mp.media_id IN ({ph})
              AND COALESCE(mp.state, 0) >= 0
            ORDER BY face_area DESC, mp.id ASC;
            """,
            chunk,
        ).fetchall()
        for pr in p_rows:
            mid = int(pr["media_id"])
            f_area = float(pr["face_area"] or 0.0)
            if float(pr["rect_w"] or 0.0) > 0.001 and float(pr["rect_h"] or 0.0) > 0.001:
                media_active_face_count[mid] += 1
                if f_area > media_max_face_area.get(mid, 0.0):
                    media_max_face_area[mid] = f_area

            if int(pr["state"] or 0) != 1 or pr["person_id"] is None or pr["name"] is None:
                continue
            pid = int(pr["person_id"])
            fid = int(pr["face_id"])
            people_media_ids.add(mid)
            person_names[pid] = str(pr["name"])
            person_face_id.setdefault(pid, fid)
            if f_area > person_media_area[pid].get(mid, 0.0):
                person_media_area[pid][mid] = f_area
            if pid not in media_to_people[mid]:
                media_to_people[mid].add(pid)
                person_photo_counts[pid] += 1

    # Score all still photos once for Core Memories, Person Spotlight, Selfies & Subjects
    all_scored_stills = score_media_rows(
        photo_rows,
        sharpness_by_id,
        people_media_ids,
        dhash_by_id,
        normalize_sharpness=False,
        face_area_by_id=media_max_face_area,
        face_sharpness_by_id=face_sharpness_by_id,
        aesthetic_boost_by_id=aesthetic_boost_by_id,
    )
    score_by_id = {c.media_id: c.score for c in all_scored_stills}

    top_person_stats: list[PersonStat] = []
    for p_idx, (pid, cnt) in enumerate(person_photo_counts.most_common(6)):
        still_mids_for_p = [m for m in person_media_area.get(pid, {}) if m in still_rows_by_id]
        sample_mid: int | None = None
        if still_mids_for_p:
            def _portrait_rank(mid: int, _pid: int = pid) -> tuple[int, int, float, float, int]:
                area = person_media_area[_pid].get(mid, 0.0)
                solo = 1 if media_active_face_count.get(mid, 0) == 1 else 0
                good_frame = 1 if 0.025 <= area <= 0.35 else 0
                return (
                    solo,
                    good_frame,
                    score_by_id.get(mid, 0.0),
                    sharpness_by_id.get(mid, 0.0),
                    -mid,
                )
            ranked_portraits = sorted(still_mids_for_p, key=_portrait_rank, reverse=True)
            sample_mid = ranked_portraits[0]
            if p_idx < 3:
                report.slide_candidate_pools[f"person:{pid}"] = ranked_portraits[:6]
        top_person_stats.append(
            PersonStat(
                person_id=pid,
                name=person_names[pid],
                photo_count=cnt,
                face_id=person_face_id.get(pid),
                sample_media_id=sample_mid,
            )
        )
    report.top_people = top_person_stats

    # Favourites / Top-Rated Wall (flagged or rated >= 4 stars)
    fav_still_rows = [
        r for r in still_rows_by_id.values()
        if int(r.get("flag") or 0) == 1 or int(r.get("rating") or 0) >= 4
    ]
    report.favourites_count = len(fav_still_rows)
    if len(fav_still_rows) >= 3:
        fav_cands = score_media_rows(
            fav_still_rows,
            sharpness_by_id,
            people_media_ids,
            normalize_sharpness=False,
        )
        fav_sel = select_diverse_keepers(
            fav_cands,
            max_items=24,
            burst_window_sec=0.0,
            dhash_hamming_thresh=-1,
            seed=highlight_seed,
            bucket_by="month_then_day",
        )
        fav_pool = [c.media_id for c in fav_sel]
        report.slide_candidate_pools["favourites"] = fav_pool
        report.favourites_media_ids = fav_pool[:6]

    def _build_person_spotlight_pool(person_id: int) -> list[int]:
        p_still_rows = [
            still_rows_by_id[m]
            for m in person_media_area.get(person_id, {})
            if m in still_rows_by_id
        ]
        if len(p_still_rows) < 4:
            return []
        p_cands = score_media_rows(
            p_still_rows,
            sharpness_by_id,
            people_media_ids,
            normalize_sharpness=False,
        )
        p_sel = select_diverse_keepers(
            p_cands,
            max_items=24,
            burst_window_sec=0.0,
            dhash_hamming_thresh=-1,
            seed=highlight_seed,
            bucket_by="month_then_day",
        )
        return [c.media_id for c in p_sel]

    if report.top_people:
        p1_pool = _build_person_spotlight_pool(report.top_people[0].person_id)
        if p1_pool:
            report.slide_candidate_pools["person_spotlight"] = p1_pool
            report.top_person_spotlight_ids = p1_pool[:6]
    if len(report.top_people) >= 2:
        p2_pool = _build_person_spotlight_pool(report.top_people[1].person_id)
        if p2_pool:
            report.slide_candidate_pools["person_spotlight_2"] = p2_pool
            report.second_person_spotlight_ids = p2_pool[:6]

    pair_counts: Counter[tuple[int, int]] = Counter()
    for pids in media_to_people.values():
        if len(pids) >= 2:
            sorted_p = sorted(pids)
            for i in range(len(sorted_p)):
                for j in range(i + 1, len(sorted_p)):
                    pair_counts[(sorted_p[i], sorted_p[j])] += 1
    if pair_counts:
        (pa, pb), pcnt = pair_counts.most_common(1)[0]
        if pcnt >= 2:
            report.top_pair = (person_names[pa], person_names[pb], pcnt)

    # Optional zero-model-load cached semantic subjects, selfie & document signal
    report.top_subjects, semantic_selfie_ids, subject_pools, semantic_doc_ids = _score_cached_semantic_subjects(
        repo,
        still_id_list,
        sharpness_by_id,
        score_by_id,
    )
    high_ocr_ids: set[int] = (
        {int(r["id"]) for r in photo_rows if int(r.get("ocr_len") or 0) >= 180}
        if exclude_docs_screenshots
        else set()
    )
    extra_doc_ids: set[int] = (semantic_doc_ids | high_ocr_ids) if exclude_docs_screenshots else set()

    def _drop_docs_keep_nonempty(seq: list[int]) -> list[int]:
        if not extra_doc_ids or not seq:
            return seq
        filtered = [m for m in seq if int(m) not in extra_doc_ids]
        return filtered if filtered else seq

    if extra_doc_ids:
        if report.favourites_media_ids:
            fav_pool = _drop_docs_keep_nonempty(list(report.slide_candidate_pools.get("favourites", report.favourites_media_ids)))
            report.slide_candidate_pools["favourites"] = fav_pool
            report.favourites_media_ids = fav_pool[:9]
        if report.top_person_spotlight_ids:
            p1_pool = _drop_docs_keep_nonempty(list(report.slide_candidate_pools.get("person_spotlight", report.top_person_spotlight_ids)))
            report.slide_candidate_pools["person_spotlight"] = p1_pool
            report.top_person_spotlight_ids = p1_pool[:6]
        if report.second_person_spotlight_ids:
            p2_pool = _drop_docs_keep_nonempty(list(report.slide_candidate_pools.get("person_spotlight_2", report.second_person_spotlight_ids)))
            report.slide_candidate_pools["person_spotlight_2"] = p2_pool
            report.second_person_spotlight_ids = p2_pool[:6]
        if report.core_memories:
            cleaned_mems: list[CoreMemoryStat] = []
            for cm in report.core_memories:
                samples = _drop_docs_keep_nonempty(list(cm.sample_media_ids))
                hero_id = cm.hero_media_id if cm.hero_media_id not in extra_doc_ids else (samples[0] if samples else cm.hero_media_id)
                cleaned_mems.append(replace(cm, hero_media_id=hero_id, sample_media_ids=samples))
            report.core_memories = cleaned_mems

    for skey, s_pool in subject_pools.items():
        clean_s_pool = _drop_docs_keep_nonempty(list(s_pool))
        if clean_s_pool:
            report.slide_candidate_pools[f"subject:{skey}"] = clean_s_pool

    if report.top_subjects:
        top_skey = report.top_subjects[0].subject_key
        s_raw_pool = _drop_docs_keep_nonempty(list(subject_pools.get(top_skey, ())))
        if len(s_raw_pool) >= 4:
            s_rows = [still_rows_by_id[m] for m in s_raw_pool if m in still_rows_by_id]
            if len(s_rows) >= 4:
                s_cands = score_media_rows(
                    s_rows,
                    sharpness_by_id,
                    people_media_ids,
                    normalize_sharpness=False,
                )
                s_sel = select_diverse_keepers(
                    s_cands,
                    max_items=24,
                    burst_window_sec=0.0,
                    dhash_hamming_thresh=-1,
                    seed=highlight_seed,
                    bucket_by="month_then_day",
                )
                sub_spot_pool = [c.media_id for c in s_sel]
                report.slide_candidate_pools["subject_spotlight"] = sub_spot_pool
                report.top_subject_spotlight_ids = sub_spot_pool[:6]

    # Selfies & Close-Up Portraits
    selfie_candidate_ids: set[int] = set()
    for mid in still_id_list:
        max_area = media_max_face_area.get(mid, 0.0)
        is_selfie = max_area >= 0.055
        if not is_selfie and max_area >= 0.035:
            raw_fl = still_rows_by_id[mid].get("focal_35")
            if raw_fl is not None:
                try:
                    fl_val = float(raw_fl)
                    if 0.0 < fl_val <= 28.0:
                        is_selfie = True
                except (TypeError, ValueError):
                    pass
        if not is_selfie and mid in semantic_selfie_ids:
            is_selfie = True
        if is_selfie:
            selfie_candidate_ids.add(mid)

    if len(selfie_candidate_ids) >= 4:
        selfie_rows = [still_rows_by_id[mid] for mid in selfie_candidate_ids]
        selfie_cands = score_media_rows(
            selfie_rows,
            sharpness_by_id,
            people_media_ids,
            normalize_sharpness=False,
        )
        selfie_sel = select_diverse_keepers(
            selfie_cands,
            max_items=24,
            burst_window_sec=0.0,
            dhash_hamming_thresh=-1,
            seed=highlight_seed,
            bucket_by="month_then_day",
        )
        selfie_pool = [c.media_id for c in selfie_sel]
        report.slide_candidate_pools["selfies"] = selfie_pool
        report.selfies = SelfieStat(
            count=len(selfie_candidate_ids),
            sample_media_ids=selfie_pool[:6],
        )

    # Core Memories (up to 4 well-spaced standout moments)
    report.core_memories = _select_core_memories(
        conn,
        photo_rows,
        score_by_id,
        sharpness_by_id,
        max_items=4,
    )

    # Places, Trips & Furthest Place
    report.countries_count = len(countries_set)
    report.cities_count = len(cities_set)
    report.top_places = [
        PlaceStat(
            name=pkey[0],
            city=pkey[1],
            country=pkey[2],
            photo_count=cnt,
            sample_media_id=place_samples.get(pkey),
        )
        for pkey, cnt in place_counts.most_common(6)
    ]

    home_lat, home_lon, _hc, _hco = estimate_home_location(all_library_geo_rows)
    if home_lat is not None and home_lon is not None:
        best_dist = 0.0
        best_place = ""
        for r in scoped_rows:
            if r["lat"] is not None and r["lon"] is not None:
                if abs(r["lat"]) > 1e-5 or abs(r["lon"]) > 1e-5:
                    d_km = haversine_km(home_lat, home_lon, r["lat"], r["lon"])
                    if d_km >= AWAY_FROM_HOME_KM and d_km > best_dist:
                        lbl = _format_place_label(r["city"], r["country"], r["location_name"])
                        if lbl:
                            best_dist = d_km
                            best_place = lbl
        if best_place:
            report.furthest_place = (best_place, round(best_dist, 1))

    trip_input = [
        (r["eff_dt"] if r["eff_dt"] != 0 else None, r["lat"], r["lon"], r["city"], r["country"])
        for r in scoped_rows
    ]
    trip_labels = cluster_media_rows_into_trips(trip_input)
    trip_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r, lbl in zip(scoped_rows, trip_labels):
        if lbl.startswith("Trip"):
            trip_groups[lbl].append(r)

    trip_summaries: list[TripSummary] = []
    for t_idx, (lbl, grp) in enumerate(sorted(trip_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))):
        parts = lbl.split(" — ", 1)
        title = parts[0]
        date_lbl = parts[1] if len(parts) > 1 else ""
        stills = [x for x in grp if not x["is_video"]] or grp
        if t_idx < 4:
            ranked_tr = sorted(
                stills,
                key=lambda x: (score_by_id.get(int(x["id"]), 0.0), sharpness_by_id.get(int(x["id"]), 0.0), -int(x["id"])),
                reverse=True,
            )
            tr_pool = [int(stills[0]["id"])] + [int(x["id"]) for x in ranked_tr if int(x["id"]) != int(stills[0]["id"])]
            report.slide_candidate_pools[f"trip:{t_idx}"] = tr_pool[:8]
        trip_summaries.append(
            TripSummary(
                title=title,
                date_label=date_lbl,
                photo_count=len(grp),
                sample_media_id=stills[0]["id"],
            )
        )
    report.trips = trip_summaries[:4]

    # Camera Bag & Film DNA
    report.top_cameras = [CameraStat(name=k, count=v) for k, v in camera_counts.most_common(4)]
    report.top_lenses = [CameraStat(name=k, count=v) for k, v in lens_counts.most_common(4)]
    report.top_film_modes = [CameraStat(name=k, count=v) for k, v in film_counts.most_common(4)]
    report.focal_mix = focal_mix

    # Colour Palette (deduplicate sample photos, preferring pure-colour sharp stills)
    swatch_counts: Counter[str] = Counter()
    swatch_candidates: dict[str, list[tuple[int, int, float, int]]] = defaultdict(list)
    total_swatch_hits = 0
    for r in scoped_rows:
        mid = r["id"]
        cm = colors_by_id.get(mid, 0)
        if cm:
            bit_cnt = int(cm).bit_count()
            is_vid_flag = 1 if r["is_video"] else 0
            neg_sharp = -float(sharpness_by_id.get(mid, 0.0))
            for cid, _cname, _chex, bit in DOMINANT_COLOR_SWATCHES:
                if cm & bit:
                    swatch_counts[cid] += 1
                    total_swatch_hits += 1
                    swatch_candidates[cid].append((is_vid_flag, bit_cnt, neg_sharp, int(mid)))

    if total_swatch_hits > 0:
        swatch_meta = {cid: (cname, chex) for cid, cname, chex, _bit in DOMINANT_COLOR_SWATCHES}
        used_sample_ids: set[int] = set()
        top_colour_stats: list[ColourStat] = []
        for cid, cnt in swatch_counts.most_common(5):
            cands = sorted(swatch_candidates.get(cid, ()))
            chosen_mid: int | None = None
            for _iv, _bc, _ns, cmid in cands:
                if cmid not in used_sample_ids:
                    chosen_mid = cmid
                    used_sample_ids.add(cmid)
                    break
            if chosen_mid is None and cands:
                chosen_mid = cands[0][3]
            dedup_pool: list[int] = []
            seen_c: set[int] = set()
            if chosen_mid is not None:
                dedup_pool.append(chosen_mid)
                seen_c.add(chosen_mid)
            for _iv, _bc, _ns, cmid in cands:
                if cmid not in seen_c:
                    seen_c.add(cmid)
                    dedup_pool.append(cmid)
                    if len(dedup_pool) >= 8:
                        break
            if dedup_pool:
                report.slide_candidate_pools[f"colour:{cid}"] = dedup_pool
            top_colour_stats.append(
                ColourStat(
                    color_id=cid,
                    name=swatch_meta[cid][0],
                    hex_color=swatch_meta[cid][1],
                    count=cnt,
                    percentage=round((cnt * 100.0) / float(total_swatch_hits), 1),
                    sample_media_id=chosen_mid,
                )
            )
        report.top_colours = top_colour_stats

    hl_source_rows = [r for r in photo_rows if int(r["id"]) not in extra_doc_ids] if extra_doc_ids else photo_rows
    if not hl_source_rows:
        hl_source_rows = photo_rows
    full_highlights = pick_diverse_highlights(
        hl_source_rows,
        sharpness_by_id,
        people_media_ids,
        max_items=36,
        highlight_seed=highlight_seed,
        dhash_by_id=dhash_by_id,
        face_area_by_id=media_max_face_area,
        face_sharpness_by_id=face_sharpness_by_id,
        aesthetic_boost_by_id=aesthetic_boost_by_id,
        repo=repo,
    )
    hl_pool = [int(h.media_id) for h in full_highlights]
    report.slide_candidate_pools["cover"] = list(hl_pool)
    report.slide_candidate_pools["highlights"] = list(hl_pool)
    report.highlights = full_highlights[:9]
    report.archetype = classify_photographer_archetype(report)

    # Fetch face bounding boxes for all referenced visual tiles so fit_cover preserves headroom
    ref_mids: set[int] = {int(h.media_id) for h in report.highlights}
    if report.first_photo:
        ref_mids.add(int(report.first_photo.media_id))
    if report.last_photo:
        ref_mids.add(int(report.last_photo.media_id))
    if report.biggest_day:
        ref_mids.update(int(m) for m in report.biggest_day.sample_media_ids)
    for tr in report.trips:
        if tr.sample_media_id is not None:
            ref_mids.add(int(tr.sample_media_id))
    for pl in report.top_places:
        if pl.sample_media_id is not None:
            ref_mids.add(int(pl.sample_media_id))
    for col in report.top_colours:
        if col.sample_media_id is not None:
            ref_mids.add(int(col.sample_media_id))
    for p in report.top_people:
        if p.sample_media_id is not None:
            ref_mids.add(int(p.sample_media_id))
    ref_mids.update(int(m) for m in report.favourites_media_ids)
    ref_mids.update(int(m) for m in report.top_person_spotlight_ids)
    ref_mids.update(int(m) for m in report.second_person_spotlight_ids)
    ref_mids.update(int(m) for m in report.top_subject_spotlight_ids)
    for cm in report.core_memories:
        ref_mids.add(int(cm.hero_media_id))
        ref_mids.update(int(m) for m in cm.sample_media_ids)
    for sub in report.top_subjects:
        if sub.sample_media_id is not None:
            ref_mids.add(int(sub.sample_media_id))
    if report.selfies is not None:
        ref_mids.update(int(m) for m in report.selfies.sample_media_ids)
    for pool_ids in report.slide_candidate_pools.values():
        ref_mids.update(int(m) for m in pool_ids)

    if ref_mids:
        for chunk in _iter_chunks(sorted(ref_mids), 900):
            ph = ",".join("?" for _ in chunk)
            f_rows = conn.execute(
                f"""
                SELECT media_id, rect_x, rect_y, rect_w, rect_h
                FROM media_people
                WHERE media_id IN ({ph})
                  AND COALESCE(rect_w, 0) > 0.001
                  AND COALESCE(rect_h, 0) > 0.001
                  AND COALESCE(state, 0) >= 0;
                """,
                chunk,
            ).fetchall()
            for fr in f_rows:
                report.face_boxes_by_id.setdefault(int(fr["media_id"]), []).append(
                    (float(fr["rect_x"]), float(fr["rect_y"]), float(fr["rect_w"]), float(fr["rect_h"]))
                )

    return report


def _rotate_list(seq: list[int], offset: int, stride: int = 1) -> list[int]:
    n = len(seq)
    if n <= 1 or offset == 0:
        return list(seq)
    shift = (offset * stride) % n
    if shift == 0:
        shift = offset % n
    return seq[shift:] + seq[:shift]


def slide_supports_photo_swap(report: YearInReviewReport | None, slide_id: str) -> bool:
    """Return True when ``slide_id`` has alternative candidate photos available to swap."""
    if report is None:
        return False
    pools = report.slide_candidate_pools
    if slide_id in (
        "cover",
        "favourites",
        "highlights",
        "person_spotlight",
        "person_spotlight_2",
        "subject_spotlight",
        "selfies",
        "biggest_day",
    ):
        return len(pools.get(slide_id, ())) > 1
    if slide_id == "core_memories":
        return any(len(m.sample_media_ids) > 1 for m in report.core_memories)
    if slide_id == "people":
        return any(len(pools.get(f"person:{p.person_id}", ())) > 1 for p in report.top_people[:3])
    if slide_id == "top_subjects":
        return any(len(pools.get(f"subject:{s.subject_key}", ())) > 1 for s in report.top_subjects)
    if slide_id == "places_trips":
        return any(len(pools.get(f"trip:{i}", ())) > 1 for i in range(len(report.trips)))
    if slide_id == "colour_palette":
        return any(len(pools.get(f"colour:{c.color_id}", ())) > 1 for c in report.top_colours)
    return False


def build_report_with_slide_overrides(
    report: YearInReviewReport,
    slide_offsets: dict[str, int],
) -> YearInReviewReport:
    """
    Return a shallow-copied report with candidate photos rotated strictly for
    slide IDs with non-zero offsets. Zero DB queries; never mutates ``report``.
    """
    active = {str(k): int(v) for k, v in (slide_offsets or {}).items() if int(v) != 0}
    if not active:
        return report

    out = replace(report)
    pools = report.slide_candidate_pools

    if "cover" in active:
        pool = pools.get("cover") or [h.media_id for h in report.highlights]
        if len(pool) > 1:
            out.cover_media_ids = _rotate_list(list(pool), active["cover"], stride=3)[:9]

    if "highlights" in active:
        pool = pools.get("highlights") or [h.media_id for h in report.highlights]
        if len(pool) > 1:
            existing_hl = {int(h.media_id): h for h in report.highlights}
            rot = _rotate_list(list(pool), active["highlights"], stride=4)[:9]
            new_hl: list[HighlightPhoto] = []
            for mid in rot:
                hp = existing_hl.get(int(mid))
                if hp is not None:
                    new_hl.append(hp)
                else:
                    new_hl.append(
                        HighlightPhoto(
                            media_id=int(mid),
                            file_path=report.file_paths_by_id.get(int(mid), ""),
                            date_taken=None,
                            date_label="",
                            location_label="",
                            caption="",
                            width=None,
                            height=None,
                            orientation=1,
                            is_favourite=False,
                            rating=0,
                            sharpness=0.0,
                            score=0.0,
                        )
                    )
            out.highlights = new_hl

    if "core_memories" in active and report.core_memories:
        off = active["core_memories"]
        out.core_memories = [
            replace(m, hero_media_id=int(m.sample_media_ids[off % len(m.sample_media_ids)]))
            if len(m.sample_media_ids) > 1
            else m
            for m in report.core_memories
        ]

    if "people" in active and report.top_people:
        off = active["people"]
        new_people: list[PersonStat] = []
        for idx, p in enumerate(report.top_people):
            pp = pools.get(f"person:{p.person_id}", ())
            if idx < 3 and len(pp) > 1:
                new_people.append(replace(p, sample_media_id=int(pp[off % len(pp)])))
            else:
                new_people.append(p)
        out.top_people = new_people

    if "favourites" in active:
        pool = pools.get("favourites") or list(report.favourites_media_ids)
        if len(pool) > 1:
            out.favourites_media_ids = _rotate_list(list(pool), active["favourites"], stride=3)[:6]

    if "person_spotlight" in active:
        pool = pools.get("person_spotlight") or list(report.top_person_spotlight_ids)
        if len(pool) > 1:
            out.top_person_spotlight_ids = _rotate_list(list(pool), active["person_spotlight"], stride=3)[:6]

    if "person_spotlight_2" in active:
        pool = pools.get("person_spotlight_2") or list(report.second_person_spotlight_ids)
        if len(pool) > 1:
            out.second_person_spotlight_ids = _rotate_list(list(pool), active["person_spotlight_2"], stride=3)[:6]

    if "subject_spotlight" in active:
        pool = pools.get("subject_spotlight") or list(report.top_subject_spotlight_ids)
        if len(pool) > 1:
            out.top_subject_spotlight_ids = _rotate_list(list(pool), active["subject_spotlight"], stride=3)[:6]

    if "selfies" in active and report.selfies is not None:
        pool = pools.get("selfies") or list(report.selfies.sample_media_ids)
        if len(pool) > 1:
            out.selfies = replace(
                report.selfies,
                sample_media_ids=_rotate_list(list(pool), active["selfies"], stride=3)[:6],
            )

    if "top_subjects" in active and report.top_subjects:
        off = active["top_subjects"]
        new_subs: list[SubjectStat] = []
        for s in report.top_subjects:
            sp = pools.get(f"subject:{s.subject_key}", ())
            if len(sp) > 1:
                new_subs.append(replace(s, sample_media_id=int(sp[off % len(sp)])))
            else:
                new_subs.append(s)
        out.top_subjects = new_subs

    if "biggest_day" in active and report.biggest_day is not None:
        pool = pools.get("biggest_day") or list(report.biggest_day.sample_media_ids)
        if len(pool) > 1:
            out.biggest_day = replace(
                report.biggest_day,
                sample_media_ids=_rotate_list(list(pool), active["biggest_day"], stride=2)[:4],
            )

    if "places_trips" in active and report.trips:
        off = active["places_trips"]
        new_trips: list[TripSummary] = []
        for idx, tr in enumerate(report.trips):
            tp = pools.get(f"trip:{idx}", ())
            if len(tp) > 1:
                new_trips.append(replace(tr, sample_media_id=int(tp[off % len(tp)])))
            else:
                new_trips.append(tr)
        out.trips = new_trips

    if "colour_palette" in active and report.top_colours:
        off = active["colour_palette"]
        used_c: set[int] = set()
        new_cols: list[ColourStat] = []
        for c in report.top_colours:
            cp = pools.get(f"colour:{c.color_id}", ())
            if len(cp) > 1:
                rot = _rotate_list(list(cp), off, stride=1)
                chosen = next((int(m) for m in rot if int(m) not in used_c), int(rot[0]))
                used_c.add(chosen)
                new_cols.append(replace(c, sample_media_id=chosen))
            else:
                if c.sample_media_id is not None:
                    used_c.add(int(c.sample_media_id))
                new_cols.append(c)
        out.top_colours = new_cols

    return out


def resolve_slide_gallery_target(
    report: YearInReviewReport | None,
    slide_id: str,
) -> dict[str, Any] | None:
    """Resolve a Year in Review slide into a Gallery filter descriptor dict."""
    if report is None or report.total_items <= 0:
        return None

    def _dedup(seq: list[int]) -> list[int]:
        out_ids: list[int] = []
        seen: set[int] = set()
        for m in seq:
            mi = int(m)
            if mi not in seen:
                seen.add(mi)
                out_ids.append(mi)
        return out_ids

    def _year_or_all() -> dict[str, Any]:
        if report.year is not None:
            return {"kind": "year", "year": int(report.year), "label": str(report.year_label)}
        return {"kind": "all", "label": "All Time"}

    if slide_id in ("people", "person_spotlight") and report.top_people:
        tp = report.top_people[0]
        return {
            "kind": "person",
            "person_id": int(tp.person_id),
            "year": report.year,
            "label": f"{tp.name} ({report.year_label})",
        }

    if slide_id == "person_spotlight_2" and len(report.top_people) >= 2:
        tp2 = report.top_people[1]
        return {
            "kind": "person",
            "person_id": int(tp2.person_id),
            "year": report.year,
            "label": f"{tp2.name} ({report.year_label})",
        }

    if slide_id == "biggest_day" and report.biggest_day is not None:
        return {
            "kind": "date",
            "date_str": report.biggest_day.date_str,
            "label": f"Biggest Day — {report.biggest_day.display_date}",
        }

    mids: list[int] = []
    label = f"Year in Review — {report.year_label}"
    if slide_id == "favourites":
        mids = list(report.slide_candidate_pools.get("favourites") or report.favourites_media_ids)
        label = f"Favourites ({report.year_label})"
    elif slide_id == "subject_spotlight" and report.top_subjects:
        mids = list(report.slide_candidate_pools.get("subject_spotlight") or report.top_subject_spotlight_ids)
        label = f"{report.top_subjects[0].label} ({report.year_label})"
    elif slide_id == "core_memories":
        for m in report.core_memories:
            mids.append(m.hero_media_id)
            mids.extend(m.sample_media_ids)
        label = f"Core Memories ({report.year_label})"
    elif slide_id == "selfies" and report.selfies is not None:
        mids = list(report.slide_candidate_pools.get("selfies") or report.selfies.sample_media_ids)
        label = f"Selfies & Close-Ups ({report.year_label})"
    elif slide_id == "highlights":
        mids = [h.media_id for h in report.highlights]
        label = f"Highlights ({report.year_label})"
    elif slide_id == "first_last":
        if report.first_photo:
            mids.append(report.first_photo.media_id)
        if report.last_photo:
            mids.append(report.last_photo.media_id)
        label = f"First & Latest ({report.year_label})"
    elif slide_id == "top_subjects":
        for s in report.top_subjects:
            if s.sample_media_id is not None:
                mids.append(s.sample_media_id)
            mids.extend(report.slide_candidate_pools.get(f"subject:{s.subject_key}", ()))
        label = f"Favourite Subjects ({report.year_label})"
    elif slide_id == "colour_palette":
        for c in report.top_colours:
            if c.sample_media_id is not None:
                mids.append(c.sample_media_id)
            mids.extend(report.slide_candidate_pools.get(f"colour:{c.color_id}", ()))
        label = f"Colour Palette ({report.year_label})"
    elif slide_id == "places_trips":
        for tr_i, tr in enumerate(report.trips):
            if tr.sample_media_id is not None:
                mids.append(tr.sample_media_id)
            mids.extend(report.slide_candidate_pools.get(f"trip:{tr_i}", ()))
        for pl in report.top_places:
            if pl.sample_media_id is not None:
                mids.append(pl.sample_media_id)
        label = f"Places & Trips ({report.year_label})"
    else:
        return _year_or_all()

    clean_mids = _dedup(mids)
    if clean_mids:
        return {"kind": "media_ids", "media_ids": clean_mids, "label": label}
    return _year_or_all()
