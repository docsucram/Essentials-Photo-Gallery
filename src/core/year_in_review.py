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
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from src.core.duplicate_finder import DOMINANT_COLOR_SWATCHES
from src.core.highlights_scorer import score_media_rows, select_diverse_keepers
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
    ("first_last", "First & Latest"),
    ("rhythm", "Calendar Rhythm"),
    ("biggest_day", "Biggest Day"),
    ("people", "People of the Year"),
    ("places_trips", "Places & Trips"),
    ("photo_clock", "Photo Clock"),
    ("camera_dna", "Camera Bag & Film DNA"),
    ("colour_palette", "Colour Palette"),
    ("personality", "Photographer Archetype"),
    ("highlights", "Best Highlights"),
    ("summary_card", "Summary Card"),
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
    if val <= 0.0:
        return None
    if val > 100_000_000_000.0:
        val /= 1000.0
    return val


def _ts_to_local_dt(raw_ts: int | float | None) -> datetime.datetime | None:
    sec = _normalize_ts_seconds(raw_ts)
    if sec is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(sec)
    except (OSError, OverflowError, ValueError):
        return None


def _visibility_where_clauses(
    *,
    include_private: bool,
    exclude_docs_screenshots: bool,
) -> list[str]:
    clauses = [
        "COALESCE(m.is_missing, 0) = 0",
        "m.live_companion_for_id IS NULL",
        "m.stack_parent_id IS NULL",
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
          AND COALESCE(NULLIF(m.date_taken, 0), m.mtime, 0) > 0;
        """
    ).fetchall()
    years: set[int] = set()
    for r in rows:
        dt = _ts_to_local_dt(r[0])
        if dt is not None and 1970 <= dt.year <= 2100:
            years.add(dt.year)
    return sorted(years, reverse=True)


def _fetch_sharpness_and_colors(
    repo: Any,
    media_ids: list[int],
) -> tuple[dict[int, float], dict[int, int]]:
    """Fetch (sharpness_by_id, color_mask_by_id) from thumbnails.db media_signatures."""
    sharpness: dict[int, float] = {}
    colors: dict[int, int] = {}
    if not media_ids:
        return sharpness, colors
    try:
        tconn = repo.engine.thumbnails_conn()
        for chunk in _iter_chunks(media_ids, 900):
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"SELECT media_id, COALESCE(sharpness, 0.0), COALESCE(color_mask, 0) "
                f"FROM media_signatures WHERE media_id IN ({ph});",
                chunk,
            ).fetchall()
            for mid, sh, cm in rows:
                mid_i = int(mid)
                sharpness[mid_i] = float(sh or 0.0)
                colors[mid_i] = int(cm or 0)
    except Exception:
        pass
    return sharpness, colors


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
) -> list[HighlightPhoto]:
    """
    Select up to ``max_items`` standout still photos spread across distinct
    months/days via the shared offline highlights scorer.
    """
    if not photo_rows or max_items <= 0:
        return []

    rows_by_id = {int(r["id"]): r for r in photo_rows}
    candidates = score_media_rows(
        photo_rows,
        sharpness_by_id,
        people_media_ids,
        normalize_sharpness=False,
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
        if sid == "first_last" and (
            report.photo_count < 2 or report.first_photo is None or report.last_photo is None
        ):
            continue
        if sid == "rhythm" and report.active_days <= 0:
            continue
        if sid == "biggest_day" and (report.biggest_day is None or report.biggest_day.count <= 0):
            continue
        if sid == "people" and not report.top_people:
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

        subtitle = f"{report.year_label} · {report.total_items:,} moments"
        if sid == "people" and privacy_mode:
            subtitle = f"{report.year_label} · Privacy mode active"
        elif sid == "places_trips" and privacy_mode:
            subtitle = f"{report.countries_count} countries · {report.cities_count} places"
        specs.append(SlideSpec(slide_id=sid, title=title, subtitle=subtitle))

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
            m.lat,
            m.lon,
            COALESCE(m.location_name, '') AS location_name,
            COALESCE(m.location_city, '') AS location_city,
            COALESCE(m.location_country, '') AS location_country,
            COALESCE(m.caption, '') AS caption,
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
            all_library_geo_rows.append((eff_dt if eff_dt > 0 else None, lat, lon, city, country))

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
                "file_path": fpath,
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
                "lat": lat,
                "lon": lon,
                "location_name": str(r["location_name"] or "").strip(),
                "city": city,
                "country": country,
                "caption": str(r["caption"] or "").strip(),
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
    sharpness_by_id, colors_by_id = _fetch_sharpness_and_colors(repo, scoped_ids)

    day_items: dict[str, list[dict[str, Any]]] = defaultdict(list)
    monthly = [0] * 12
    weekdays = [0] * 7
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
        disp = datetime.date.fromisoformat(best_day_str).strftime("%d %b %Y").lstrip("0")
        report.biggest_day = BiggestDayStat(
            date_str=best_day_str,
            display_date=disp,
            count=len(b_rows),
            location_name=b_loc,
            sample_media_ids=sample_ids,
        )

    # People & Co-occurrence
    people_media_ids: set[int] = set()
    person_photo_counts: Counter[int] = Counter()
    person_names: dict[int, str] = {}
    person_face_id: dict[int, int] = {}
    media_to_people: dict[int, set[int]] = defaultdict(set)

    for chunk in _iter_chunks(scoped_ids, 900):
        ph = ",".join("?" for _ in chunk)
        p_rows = conn.execute(
            f"""
            SELECT mp.id AS face_id, mp.media_id, mp.person_id, p.name,
                   COALESCE(mp.rect_w * mp.rect_h, 0.0) AS face_area
            FROM media_people mp
            JOIN people p ON p.id = mp.person_id
            WHERE mp.media_id IN ({ph})
              AND mp.state = 1
              AND mp.person_id IS NOT NULL
            ORDER BY face_area DESC, mp.id ASC;
            """,
            chunk,
        ).fetchall()
        for pr in p_rows:
            mid = int(pr["media_id"])
            pid = int(pr["person_id"])
            fid = int(pr["face_id"])
            people_media_ids.add(mid)
            person_names[pid] = str(pr["name"])
            person_face_id.setdefault(pid, fid)
            if pid not in media_to_people[mid]:
                media_to_people[mid].add(pid)
                person_photo_counts[pid] += 1

    report.top_people = [
        PersonStat(
            person_id=pid,
            name=person_names[pid],
            photo_count=cnt,
            face_id=person_face_id.get(pid),
        )
        for pid, cnt in person_photo_counts.most_common(6)
    ]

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
        (r["eff_dt"] if r["eff_dt"] > 0 else None, r["lat"], r["lon"], r["city"], r["country"])
        for r in scoped_rows
    ]
    trip_labels = cluster_media_rows_into_trips(trip_input)
    trip_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r, lbl in zip(scoped_rows, trip_labels):
        if lbl.startswith("Trip"):
            trip_groups[lbl].append(r)

    trip_summaries: list[TripSummary] = []
    for lbl, grp in sorted(trip_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        parts = lbl.split(" — ", 1)
        title = parts[0]
        date_lbl = parts[1] if len(parts) > 1 else ""
        stills = [x for x in grp if not x["is_video"]] or grp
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

    # Colour Palette
    swatch_counts: Counter[str] = Counter()
    swatch_samples: dict[str, int] = {}
    total_swatch_hits = 0
    for r in scoped_rows:
        mid = r["id"]
        cm = colors_by_id.get(mid, 0)
        if cm:
            for cid, _cname, _chex, bit in DOMINANT_COLOR_SWATCHES:
                if cm & bit:
                    swatch_counts[cid] += 1
                    total_swatch_hits += 1
                    swatch_samples.setdefault(cid, mid)

    if total_swatch_hits > 0:
        swatch_meta = {cid: (cname, chex) for cid, cname, chex, _bit in DOMINANT_COLOR_SWATCHES}
        report.top_colours = [
            ColourStat(
                color_id=cid,
                name=swatch_meta[cid][0],
                hex_color=swatch_meta[cid][1],
                count=cnt,
                percentage=round((cnt * 100.0) / float(total_swatch_hits), 1),
                sample_media_id=swatch_samples.get(cid),
            )
            for cid, cnt in swatch_counts.most_common(5)
        ]

    report.highlights = pick_diverse_highlights(
        photo_rows,
        sharpness_by_id,
        people_media_ids,
        max_items=9,
        highlight_seed=highlight_seed,
    )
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
