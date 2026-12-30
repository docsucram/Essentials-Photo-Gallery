"""
Pure-Python Ambiguity-Safe Hybrid Natural-Language Query Parser.

Zero Qt / UI imports. Converts free-form user queries such as:
  - "May at a castle in Dover rated 5 stars"
  - "videos 2024 summer beach"
into structured catalog constraints plus a clean visual residual for
MobileCLIP-S1 search, while tracking multi-category collisions (Person vs.
Place vs. Tag vs. Month) and user overrides without mutating typed input.
"""
from __future__ import annotations

import calendar
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.db.repository import CatalogRepository, FilterQuerySpec

_MONTH_NAME_MAP: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_SEASON_MONTHS: dict[str, tuple[int, int]] = {
    "spring": (3, 5),
    "summer": (6, 8),
    "autumn": (9, 11),
    "fall": (9, 11),
    "winter": (12, 2),
}

_CONNECTING_STOPWORDS: frozenset[str] = frozenset({
    "at", "in", "of", "with", "from", "a", "an", "the",
    "on", "rated", "photos", "photo", "pictures", "picture", "images", "image",
})

_DAY_NAME_MAP: dict[str, tuple[int, int, str]] = {
    # word_lower -> (python_weekday 0=Mon..6=Sun, sqlite_w 0=Sun..6=Sat, canonical_plural_or_singular)
    "monday": (0, 1, "Monday"),
    "mondays": (0, 1, "Mondays"),
    "tuesday": (1, 2, "Tuesday"),
    "tuesdays": (1, 2, "Tuesdays"),
    "wednesday": (2, 3, "Wednesday"),
    "wednesdays": (2, 3, "Wednesdays"),
    "thursday": (3, 4, "Thursday"),
    "thursdays": (3, 4, "Thursdays"),
    "friday": (4, 5, "Friday"),
    "fridays": (4, 5, "Fridays"),
    "saturday": (5, 6, "Saturday"),
    "saturdays": (5, 6, "Saturdays"),
    "sunday": (6, 0, "Sunday"),
    "sundays": (6, 0, "Sundays"),
}

_COMMON_VISUAL_NOUNS: frozenset[str] = frozenset({
    "rose", "cliff", "iris", "lily", "violet", "daisy", "summer", "autumn", "spring", "winter",
    "sky", "brook", "robin", "jay", "fox", "wolf", "bear", "stone", "rock", "lake", "river",
    "forest", "hill", "field", "ash", "olive", "hazel", "amber", "pearl", "ruby", "jade",
    "crystal", "star", "sunny", "rain", "snow", "grace", "hope", "faith", "joy",
    "beach", "sunset", "sunrise", "mountain", "mountains", "ocean", "sea", "food",
    "dog", "dogs", "cat", "cats", "bird", "birds", "flower", "flowers", "tree", "trees",
    "clouds", "car", "cars",
})

_GENERIC_FOLDER_STOPWORDS: frozenset[str] = frozenset({
    "photos", "pictures", "images", "videos", "movies", "camera", "camera roll",
    "camera uploads", "dcim", "downloads", "desktop", "documents", "screenshots",
    "imports", "export", "exports", "misc", "other", "new folder", "temp",
    "backup", "backups", "originals",
})

_FOLDER_DATE_PREFIX_RE = re.compile(
    r"^(?:\d{4}[-_.\s]\d{2}(?:[-_.\s]\d{2})?|\d{8})[-_.\s]+"
)


@dataclass(frozen=True, slots=True)
class CatalogEntityIndex:
    """In-memory lowercase lookup dictionaries built from catalog.db entities."""

    people: dict[str, tuple[int, str]]
    places: dict[str, tuple[str, str, str, str]]
    tags: dict[str, tuple[int, str]]
    first_name_people: dict[str, tuple[tuple[int, str], ...]] = field(default_factory=dict)
    tag_word_matches: dict[str, tuple[tuple[int, str], ...]] = field(default_factory=dict)
    lens_models: dict[str, str] = field(default_factory=dict)
    film_modes: dict[str, str] = field(default_factory=dict)
    camera_models: dict[str, str] = field(default_factory=dict)
    camera_makes: dict[str, str] = field(default_factory=dict)
    folders: dict[str, tuple[tuple[int, ...], str]] = field(default_factory=dict)
    folder_aliases: dict[str, tuple[tuple[int, ...], str]] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> CatalogEntityIndex:
        return cls(
            people={},
            places={},
            tags={},
            first_name_people={},
            tag_word_matches={},
            lens_models={},
            film_modes={},
            camera_models={},
            camera_makes={},
            folders={},
            folder_aliases={},
        )


@dataclass(frozen=True, slots=True)
class ParsedToken:
    """One interpreted structured span or overridden literal token in a query."""

    key: str
    raw_text: str
    kind: str  # person | place | tag | rating | flag | favourites | media_type | orientation | year | month | month_year | date_range | day_of_week | file_size | quoted_phrase | visual_exclude | literal | dismissed
    value: Any
    display: str
    start: int
    end: int
    alternatives: tuple[tuple[str, str], ...] = ()
    ambiguous: bool = False
    negated: bool = False


@dataclass(frozen=True, slots=True)
class ParsedSearchQuery:
    """Complete result of parsing a hybrid natural-language search string."""

    raw_text: str
    text_only: bool = False
    tokens: tuple[ParsedToken, ...] = ()
    visual_query: str = ""
    literal_fts_query: str = ""
    person_ids: tuple[int, ...] = ()
    tag_ids: tuple[int, ...] = ()
    locations: tuple[tuple[str, str, str], ...] = ()
    ratings: tuple[int, ...] = ()
    flag_filter: int | None = None
    favourites_only: bool = False
    media_type: str | None = None
    orientation_filter: str | None = None
    date_year: int | None = None
    date_month: int | None = None
    date_from: int | None = None
    date_to: int | None = None
    month_day_ranges: tuple[tuple[str, str], ...] = ()
    exclude_month_day_ranges: tuple[tuple[str, str], ...] = ()
    exclude_date_ranges: tuple[tuple[int, int], ...] = ()
    days_of_week: tuple[int, ...] = ()
    visual_tag_matches: tuple[tuple[int, str], ...] = ()
    literal_phrases: tuple[str, ...] = ()
    exclude_literal_phrases: tuple[str, ...] = ()
    exclude_person_ids: tuple[int, ...] = ()
    exclude_tag_ids: tuple[int, ...] = ()
    exclude_places: tuple[tuple[str, str, str], ...] = ()
    exclude_media_types: tuple[str, ...] = ()
    exclude_orientations: tuple[str, ...] = ()
    exclude_flags: tuple[int, ...] = ()
    exclude_favourites: bool = False
    exclude_ratings: tuple[int, ...] = ()
    person_or_groups: tuple[tuple[int, ...], ...] = ()
    place_or_groups: tuple[tuple[tuple[str, str, str], ...], ...] = ()
    media_type_or_groups: tuple[tuple[str, ...], ...] = ()
    visual_or_groups: tuple[tuple[str, ...], ...] = ()
    exclude_visual_queries: tuple[str, ...] = ()
    lens_models: tuple[str, ...] = ()
    exclude_lens_models: tuple[str, ...] = ()
    lens_or_groups: tuple[tuple[str, ...], ...] = ()
    film_modes: tuple[str, ...] = ()
    exclude_film_modes: tuple[str, ...] = ()
    film_mode_or_groups: tuple[tuple[str, ...], ...] = ()
    camera_models: tuple[str, ...] = ()
    exclude_camera_models: tuple[str, ...] = ()
    camera_or_groups: tuple[tuple[str, ...], ...] = ()
    folder_filters: tuple[tuple[str, str], ...] = ()
    exclude_folder_filters: tuple[tuple[str, str], ...] = ()
    folder_or_groups: tuple[tuple[tuple[str, str], ...], ...] = ()
    min_iso: int | None = None
    max_iso: int | None = None
    min_aperture: float | None = None
    max_aperture: float | None = None
    min_focal_mm: float | None = None
    max_focal_mm: float | None = None
    min_megapixels: float | None = None
    max_megapixels: float | None = None
    min_size_bytes: int | None = None
    max_size_bytes: int | None = None
    or_after_keys: tuple[str, ...] = ()
    best_shots: bool = False
    has_faces: bool = False
    exclude_has_faces: bool = False

    @property
    def has_structured_tokens(self) -> bool:
        return (
            any(t.kind not in ("literal", "dismissed") for t in self.tokens)
            or bool(self.exclude_visual_queries)
            or bool(self.visual_or_groups)
        )


def build_catalog_entity_index(repo: CatalogRepository | None) -> CatalogEntityIndex:
    """Load confirmed People, Places, and Descriptive Tags from CatalogRepository."""
    if repo is None:
        return CatalogEntityIndex.empty()
    try:
        conn = repo.engine.catalog_conn()
        priv_clause = repo._private_folder_clause("f") if hasattr(repo, "_private_folder_clause") else "1=1"
        people: dict[str, tuple[int, str]] = {}
        first_fn_map: dict[str, list[tuple[int, str]]] = {}
        for row in conn.execute(
            f"SELECT p.id, p.name, COUNT(DISTINCT mp.media_id) AS cnt "
            f"FROM people p "
            f"JOIN media_people mp ON mp.person_id = p.id AND mp.state = 1 "
            f"JOIN media m ON m.id = mp.media_id "
            f"JOIN folders f ON f.id = m.folder_id "
            f"WHERE COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL AND {priv_clause} "
            f"GROUP BY p.id, p.name "
            f"ORDER BY cnt DESC, p.name ASC;"
        ).fetchall():
            pid = int(row[0])
            name = str(row[1] or "").strip()
            if name:
                people.setdefault(name.lower(), (pid, name))
                parts = [w.strip().lower() for w in re.split(r"\s+", name) if w.strip()]
                if len(parts) >= 2 and len(parts[0]) >= 2:
                    lst = first_fn_map.setdefault(parts[0], [])
                    if not any(x[0] == pid for x in lst):
                        lst.append((pid, name))

        tags: dict[str, tuple[int, str]] = {}
        for row in conn.execute("SELECT id, name, full_path FROM tags;").fetchall():
            tid = int(row[0])
            tname = str(row[1] or "").strip()
            tfull = str(row[2] or "").strip()
            if tname:
                tags.setdefault(tname.lower(), (tid, tname))
            if tfull:
                tags.setdefault(tfull.lower(), (tid, tname or tfull))

        places: dict[str, tuple[str, str, str, str]] = {}
        for row in conn.execute(
            "SELECT DISTINCT location_country, location_state, location_city "
            "FROM media WHERE is_missing = 0 "
            "AND (location_country IS NOT NULL OR location_state IS NOT NULL OR location_city IS NOT NULL);"
        ).fetchall():
            c = str(row[0] or "").strip()
            s = str(row[1] or "").strip()
            ci = str(row[2] or "").strip()
            if ci:
                places.setdefault(ci.lower(), (c, s, ci, ci))
            if s:
                places.setdefault(s.lower(), (c, s, "", s))
            if c:
                places.setdefault(c.lower(), (c, "", "", c))

        lens_models: dict[str, str] = {}
        for row in conn.execute(
            "SELECT DISTINCT TRIM(lens_model) FROM media "
            "WHERE COALESCE(is_missing, 0) = 0 AND TRIM(COALESCE(lens_model, '')) != '';"
        ).fetchall():
            lm = str(row[0] or "").strip()
            if lm:
                lens_models.setdefault(lm.lower(), lm)

        film_modes: dict[str, str] = {}
        for row in conn.execute(
            "SELECT DISTINCT TRIM(film_mode) FROM media "
            "WHERE COALESCE(is_missing, 0) = 0 AND TRIM(COALESCE(film_mode, '')) != '';"
        ).fetchall():
            fm = str(row[0] or "").strip()
            if fm:
                film_modes.setdefault(fm.lower(), fm)

        from src.utils.media_metadata import format_camera_display_name

        camera_models: dict[str, str] = {}
        camera_makes: dict[str, str] = {}
        for row in conn.execute(
            f"SELECT DISTINCT TRIM(COALESCE(m.camera_make, '')), TRIM(COALESCE(m.camera_model, '')) "
            f"FROM media m JOIN folders f ON f.id = m.folder_id "
            f"WHERE COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL AND {priv_clause} "
            f"AND (TRIM(COALESCE(m.camera_make, '')) != '' OR TRIM(COALESCE(m.camera_model, '')) != '');"
        ).fetchall():
            mk = str(row[0] or "").strip()
            md = str(row[1] or "").strip()
            disp = format_camera_display_name(mk, md)
            if disp:
                camera_models.setdefault(disp.lower(), disp)
            if md:
                camera_models.setdefault(md.lower(), md)
            if mk:
                camera_makes.setdefault(mk.lower(), mk)
                camera_models.setdefault(mk.lower(), mk)

        folder_ids_by_low: dict[str, list[int]] = {}
        folder_disp_by_low: dict[str, str] = {}
        for row in conn.execute(
            f"SELECT f.id, TRIM(f.name) FROM folders f "
            f"WHERE COALESCE(f.monitor_mode, 'always') != 'excluded' "
            f"AND LOWER(TRIM(COALESCE(f.name, ''))) NOT IN ('', '.originalfiles') "
            f"AND {priv_clause} "
            f"AND EXISTS ("
            f"SELECT 1 FROM media m WHERE m.folder_id = f.id "
            f"AND COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL"
            f") ORDER BY TRIM(f.name) ASC, f.id ASC;"
        ).fetchall():
            fid = int(row[0])
            fname = str(row[1] or "").strip()
            if not fname:
                continue
            fkey = fname.lower()
            folder_ids_by_low.setdefault(fkey, []).append(fid)
            folder_disp_by_low.setdefault(fkey, fname)

        folders: dict[str, tuple[tuple[int, ...], str]] = {
            k: (tuple(ids), folder_disp_by_low[k])
            for k, ids in folder_ids_by_low.items()
        }

        alias_ids_by_low: dict[str, list[int]] = {}
        alias_disp_by_low: dict[str, str] = {}
        for fkey, (fids, fdisp) in folders.items():
            stripped = _FOLDER_DATE_PREFIX_RE.sub("", fdisp).strip()
            akey = stripped.lower()
            if (
                not stripped
                or akey == fkey
                or len(akey) < 4
                or akey in folders
                or akey in _GENERIC_FOLDER_STOPWORDS
                or akey in _COMMON_VISUAL_NOUNS
            ):
                continue
            bucket = alias_ids_by_low.setdefault(akey, [])
            for fid in fids:
                if fid not in bucket:
                    bucket.append(fid)
            alias_disp_by_low.setdefault(akey, fdisp)

        folder_aliases: dict[str, tuple[tuple[int, ...], str]] = {
            k: (tuple(ids), alias_disp_by_low[k])
            for k, ids in alias_ids_by_low.items()
        }

        return CatalogEntityIndex(
            people=people,
            places=places,
            tags=tags,
            first_name_people={k: tuple(v) for k, v in first_fn_map.items()},
            tag_word_matches={},
            lens_models=lens_models,
            film_modes=film_modes,
            camera_models=camera_models,
            camera_makes=camera_makes,
            folders=folders,
            folder_aliases=folder_aliases,
        )
    except Exception:
        return CatalogEntityIndex.empty()


def _month_ts_bounds(year: int, month: int) -> tuple[int, int]:
    last_day = calendar.monthrange(year, month)[1]
    t0 = int(datetime(year, month, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp())
    t1 = int(datetime(year, month, last_day, 23, 59, 59, tzinfo=timezone.utc).timestamp())
    return t0, t1


def _year_ts_bounds(y1: int, y2: int) -> tuple[int, int]:
    lo, hi = min(y1, y2), max(y1, y2)
    t0 = int(datetime(lo, 1, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp())
    t1 = int(datetime(hi, 12, 31, 23, 59, 59, tzinfo=timezone.utc).timestamp())
    return t0, t1


def _season_ts_bounds(season: str, year: int) -> tuple[int, int]:
    m_start, m_end = _SEASON_MONTHS[season.lower()]
    if m_start <= m_end:
        t0, _ = _month_ts_bounds(year, m_start)
        _, t1 = _month_ts_bounds(year, m_end)
        return t0, t1
    t0, _ = _month_ts_bounds(year - 1, m_start)
    _, t1 = _month_ts_bounds(year, m_end)
    return t0, t1


def _local_day_ts_bounds(start_d: date, end_d: date) -> tuple[int, int]:
    """Return UTC unix epoch bounds covering start_d 00:00:00 through end_d 23:59:59."""
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    t0 = int((datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=timezone.utc) - epoch).total_seconds())
    t1 = int((datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=timezone.utc) - epoch).total_seconds())
    return t0, t1


def _entity_alts_for_phrase(key: str, idx: CatalogEntityIndex) -> list[tuple[str, str]]:
    """Collect matching Tag / Place / Person alternatives for exact key or singular form."""
    alts: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    cand_keys = [key]
    if key.endswith("s") and len(key) > 3:
        cand_keys.append(key[:-1])
    for ck in cand_keys:
        if ck in idx.tags and f"tag:{idx.tags[ck][0]}" not in seen_keys:
            seen_keys.add(f"tag:{idx.tags[ck][0]}")
            alts.append(("tag", idx.tags[ck][1]))
        if ck in idx.places and f"place:{idx.places[ck][3]}" not in seen_keys:
            seen_keys.add(f"place:{idx.places[ck][3]}")
            alts.append(("place", idx.places[ck][3]))
        if ck in idx.people and f"person:{idx.people[ck][0]}" not in seen_keys:
            seen_keys.add(f"person:{idx.people[ck][0]}")
            alts.append(("person", idx.people[ck][1]))
    return alts


def _span_overlaps(start: int, end: int, used: list[tuple[int, int]]) -> bool:
    return any(not (end <= us or start >= ue) for us, ue in used)


def _match_override(raw_key: str, overrides: Mapping[str, str]) -> str | None:
    if not overrides:
        return None
    k = raw_key.lower().strip()
    if k in overrides:
        return str(overrides[k]).lower().strip()
    return None


_SIZE_UNITS: dict[str, int] = {
    "kb": 1024,
    "mb": 1024 ** 2,
    "gb": 1024 ** 3,
}


def _find_negation_prefix(
    raw: str,
    start: int,
    consumed_spans: list[tuple[int, int]],
) -> int | None:
    """Return start index of an unconsumed `NOT ` or token-boundary `-` prefix immediately before `start`."""
    if start <= 0:
        return None
    if raw[start - 1] == "-":
        p = start - 1
        if (p == 0 or raw[p - 1].isspace()) and not _span_overlaps(p, start, consumed_spans):
            return p
    m = re.search(r"\bNOT\s+$", raw[:start], re.IGNORECASE)
    if m is not None:
        p = m.start()
        if not _span_overlaps(p, start, consumed_spans):
            return p
    return None


def _subtract_calendar_months(ref_day: date, months: int) -> date:
    """Subtract `months` calendar months from `ref_day`, clamping day to month length."""
    total_m = (ref_day.year * 12 + (ref_day.month - 1)) - max(0, int(months))
    y, m0 = divmod(total_m, 12)
    m = m0 + 1
    y = max(1, y)
    max_d = calendar.monthrange(y, m)[1]
    return date(y, m, min(ref_day.day, max_d))


def parse_hybrid_query(
    raw_text: str,
    entity_index: CatalogEntityIndex | None = None,
    overrides: Mapping[str, str] | None = None,
    text_only: bool = False,
    *,
    today: date | None = None,
    semantic_available: bool = True,
) -> ParsedSearchQuery:
    """
    Parse free-form text into deterministic SQL constraints + visual residual phrase.
    Bare month names never auto-resolve as dates without explicit date context.
    """
    raw = str(raw_text or "")
    trimmed = raw.strip()
    if not trimmed:
        return ParsedSearchQuery(raw_text=raw, text_only=bool(text_only))
    if text_only:
        return ParsedSearchQuery(raw_text=raw, text_only=True, literal_fts_query=trimmed)

    idx = entity_index or CatalogEntityIndex.empty()
    if idx.people and not idx.first_name_people:
        auto_fn: dict[str, list[tuple[int, str]]] = {}
        for _k, (pid, pname) in idx.people.items():
            parts = [w.strip().lower() for w in re.split(r"\s+", pname) if w.strip()]
            if len(parts) >= 2 and len(parts[0]) >= 2:
                auto_fn.setdefault(parts[0], []).append((pid, pname))
        idx = CatalogEntityIndex(
            people=idx.people,
            places=idx.places,
            tags=idx.tags,
            first_name_people={k: tuple(v) for k, v in auto_fn.items()},
            tag_word_matches={},
            lens_models=idx.lens_models,
            film_modes=idx.film_modes,
            camera_models=idx.camera_models,
            camera_makes=idx.camera_makes,
            folders=idx.folders,
            folder_aliases=idx.folder_aliases,
        )
    ov_map = {str(k).lower().strip(): str(v).lower().strip() for k, v in (overrides or {}).items()}
    ref_day = today or date.today()

    tokens: list[ParsedToken] = []
    consumed_spans: list[tuple[int, int]] = []
    kept_literal_spans: list[tuple[int, int]] = []

    def _add_token(tok: ParsedToken, *, consume: bool = True) -> None:
        tokens.append(tok)
        if consume:
            consumed_spans.append((tok.start, tok.end))
        elif tok.kind in ("literal", "visual"):
            consumed_spans.append((tok.start, tok.end))
            kept_literal_spans.append((tok.start, tok.end))

    # --- Pass 0: Exact-Phrase Quotes ("...") before entity/date peeling ---
    for m in re.finditer(r'(?:(\bNOT\s+|(?<!\S)-))?"([^"]+)"', raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        if s > 0 and re.search(r"\bfolder:$", raw[:s], re.IGNORECASE):
            continue
        inner = m.group(2).strip()
        if not inner:
            continue
        is_neg = bool(m.group(1))
        span_txt = m.group(0)
        key = f'not "{inner.lower()}"' if is_neg else f'"{inner.lower()}"'
        ov = _match_override(key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, f'"{inner}"', s, e, negated=is_neg), consume=True)
        else:
            _add_token(ParsedToken(key, span_txt, "quoted_phrase", inner, f'"{inner}"', s, e, negated=is_neg))

    # --- Pass 0b: Explicit folder: syntax ---
    for m in re.finditer(r'(?:(\bNOT\s+|(?<!\S)-))?\bfolder:(?:"([^"]+)"|([^\s]+))', raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        raw_val = (m.group(2) if m.group(2) is not None else m.group(3) or "").strip()
        if not raw_val:
            continue
        is_neg = bool(m.group(1))
        span_txt = m.group(0)
        val_low = raw_val.lower()
        if val_low in idx.folders:
            canon_disp = idx.folders[val_low][1]
            val_pair: tuple[str, str] = ("exact", canon_disp)
        else:
            canon_disp = raw_val
            val_pair = ("contains", raw_val)
        key = f"not:folder:{val_low}" if is_neg else f"folder:{val_low}"
        ov = _match_override(key, ov_map)
        alts = (("folder", canon_disp), ("literal", span_txt))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, canon_disp, s, e, alts, True, negated=is_neg), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts, True), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "folder", val_pair, canon_disp, s, e, alts, True, negated=is_neg))

    # --- Pass 1: Context-gated multi-word & deterministic rules ---
    # 1-size. File size filters (KB / MB / GB)
    for m in re.finditer(
        r"\b(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(kb|mb|gb)\b",
        raw,
        re.IGNORECASE,
    ):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        v1, v2 = float(m.group(1)), float(m.group(2))
        unit = m.group(3).upper()
        mult = _SIZE_UNITS[unit.lower()]
        b1, b2 = int(round(min(v1, v2) * mult)), int(round(max(v1, v2) * mult))
        disp = f"{m.group(1)}–{m.group(2)} {unit}"
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "file_size", (b1, b2), disp, s, e))

    for m in re.finditer(
        r"(?:(>=|<=|>|<)\s*|(\b(?:over|above|under|below)\s+))(\d+(?:\.\d+)?)\s*(kb|mb|gb)\b",
        raw,
        re.IGNORECASE,
    ):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        sym = (m.group(1) or "").strip()
        word_op = (m.group(2) or "").strip().lower()
        num_str = m.group(3)
        unit = m.group(4).upper()
        val_bytes = int(round(float(num_str) * _SIZE_UNITS[unit.lower()]))
        if sym == ">" or word_op in ("over", "above"):
            bounds = (val_bytes + 1, None)
            disp = f">{num_str} {unit}"
        elif sym == ">=":
            bounds = (val_bytes, None)
            disp = f">={num_str} {unit}"
        elif sym == "<" or word_op in ("under", "below"):
            bounds = (None, max(0, val_bytes - 1))
            disp = f"<{num_str} {unit}"
        else:
            bounds = (None, val_bytes)
            disp = f"<={num_str} {unit}"
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "file_size", bounds, disp, s, e))

    # 1a-cal. Natural Calendar Day & Date-Range Grammar (before Year/Month+Year/-term peeling)
    _m_pat = "|".join(sorted(_MONTH_NAME_MAP.keys(), key=len, reverse=True))
    _d_pat = r"(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?"
    _y_pat = r"(?:19|20)\d{2}"
    _sep_pat = r"(?:\s*(?:-|–|\.\.)\s*|\s+to\s+)"

    def _p_day(s_day: str) -> int:
        return int(re.sub(r"(?:st|nd|rd|th)$", "", s_day.strip(), flags=re.IGNORECASE))

    def _valid_cal_d(yr: int | None, mo: int, dy: int) -> date | None:
        try:
            return date(yr if yr is not None else 2000, mo, dy)
        except ValueError:
            return None

    def _emit_cal(s_pos: int, e_pos: int, kind: str, val: Any, disp: str, *, allow_neg: bool = True) -> None:
        is_neg = False
        if allow_neg:
            neg_s = _find_negation_prefix(raw, s_pos, consumed_spans)
            if neg_s is not None:
                is_neg = True
                s_pos = neg_s
        span_txt = raw[s_pos:e_pos]
        tok_key = f"not:{span_txt.lower()}" if is_neg else span_txt.lower()
        ov = _match_override(tok_key, ov_map)
        alts = ((kind, disp), ("literal", span_txt))
        if ov == "dismissed":
            _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, disp, s_pos, e_pos, alts, True, negated=is_neg), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s_pos, e_pos, alts, True), consume=False)
        else:
            _add_token(ParsedToken(tok_key, span_txt, kind, val, disp, s_pos, e_pos, alts, True, negated=is_neg))

    # 1a-cal.1 ISO Date Ranges (2025-03-14 to 2025-03-16, 2025-03-14..2025-03-16)
    for m in re.finditer(rf"\b({_y_pat})-(\d{{2}})-(\d{{2}}){_sep_pat}({_y_pat})-(\d{{2}})-(\d{{2}})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        d1 = _valid_cal_d(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        d2 = _valid_cal_d(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        if d1 and d2:
            if d1 > d2:
                d1, d2 = d2, d1
            disp = f"{d1.day} {calendar.month_abbr[d1.month]} {d1.year}–{d2.day} {calendar.month_abbr[d2.month]} {d2.year}"
            _emit_cal(s, e, "date_range", _local_day_ts_bounds(d1, d2), disp)

    # 1a-cal.2 ISO Single Date with optional before/until/after/since
    for m in re.finditer(rf"(?:\b(before|until|after|since)\s+)?\b({_y_pat})-(\d{{2}})-(\d{{2}})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        d1 = _valid_cal_d(int(m.group(2)), int(m.group(3)), int(m.group(4)))
        if not d1:
            continue
        op_w = (m.group(1) or "").strip().lower()
        t0, t1 = _local_day_ts_bounds(d1, d1)
        d_lbl = f"{d1.day} {calendar.month_abbr[d1.month]} {d1.year}"
        if op_w == "before":
            _emit_cal(s, e, "date_range", (None, t0 - 1), f"Before {d_lbl}", allow_neg=False)
        elif op_w == "until":
            _emit_cal(s, e, "date_range", (None, t1), f"Until {d_lbl}", allow_neg=False)
        elif op_w == "after":
            _emit_cal(s, e, "date_range", (t1 + 1, None), f"After {d_lbl}", allow_neg=False)
        elif op_w == "since":
            _emit_cal(s, e, "date_range", (t0, None), f"Since {d_lbl}", allow_neg=False)
        else:
            _emit_cal(s, e, "date_range", (t0, t1), d_lbl)

    # 1a-cal.3 Cross-Month Day+Month Ranges (with or without year)
    for pat, m_first in (
        (rf"\b({_d_pat})\s+({_m_pat})(?:\s*,?\s*({_y_pat}))?{_sep_pat}({_d_pat})\s+({_m_pat})(?:\s*,?\s*({_y_pat}))?\b", False),
        (rf"\b({_m_pat})\s+({_d_pat})(?:\s*,?\s*({_y_pat}))?{_sep_pat}({_m_pat})\s+({_d_pat})(?:\s*,?\s*({_y_pat}))?\b", True),
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            if m_first:
                mo1, dy1, yr1_s = _MONTH_NAME_MAP[m.group(1).lower()], _p_day(m.group(2)), m.group(3)
                mo2, dy2, yr2_s = _MONTH_NAME_MAP[m.group(4).lower()], _p_day(m.group(5)), m.group(6)
            else:
                dy1, mo1, yr1_s = _p_day(m.group(1)), _MONTH_NAME_MAP[m.group(2).lower()], m.group(3)
                dy2, mo2, yr2_s = _p_day(m.group(4)), _MONTH_NAME_MAP[m.group(5).lower()], m.group(6)
            yr1 = int(yr1_s) if yr1_s else (int(yr2_s) if yr2_s else None)
            yr2 = int(yr2_s) if yr2_s else (int(yr1_s) if yr1_s else None)
            d1, d2 = _valid_cal_d(yr1, mo1, dy1), _valid_cal_d(yr2, mo2, dy2)
            if not (d1 and d2):
                continue
            if yr1 is not None and yr2 is not None:
                if d1 > d2:
                    d1, d2 = d2, d1
                y_suf = f" {d2.year}" if d1.year == d2.year else f" {d2.year}"
                y1_part = "" if d1.year == d2.year else f" {d1.year}"
                disp = f"{d1.day} {calendar.month_abbr[d1.month]}{y1_part}–{d2.day} {calendar.month_abbr[d2.month]}{y_suf}"
                _emit_cal(s, e, "date_range", _local_day_ts_bounds(d1, d2), disp)
            else:
                disp = f"{d1.day} {calendar.month_abbr[mo1]}–{d2.day} {calendar.month_abbr[mo2]}"
                _emit_cal(s, e, "month_day_range", (f"{mo1:02d}-{dy1:02d}", f"{mo2:02d}-{dy2:02d}"), disp)

    # 1a-cal.4 Month-to-Month Ranges with Year ("March to May 2025", "Oct 2024 to Feb 2025")
    for m in re.finditer(rf"\b({_m_pat})(?:\s+({_y_pat}))?{_sep_pat}({_m_pat})\s+({_y_pat})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        mo1, mo2 = _MONTH_NAME_MAP[m.group(1).lower()], _MONTH_NAME_MAP[m.group(3).lower()]
        yr2 = int(m.group(4))
        yr1 = int(m.group(2)) if m.group(2) else yr2
        d1 = date(yr1, mo1, 1)
        d2 = date(yr2, mo2, calendar.monthrange(yr2, mo2)[1])
        if d1 > d2:
            d1, d2 = date(yr2, mo2, 1), date(yr1, mo1, calendar.monthrange(yr1, mo1)[1])
        y1_part = "" if d1.year == d2.year else f" {d1.year}"
        disp = f"{calendar.month_abbr[d1.month]}{y1_part}–{calendar.month_abbr[d2.month]} {d2.year}"
        _emit_cal(s, e, "date_range", _local_day_ts_bounds(d1, d2), disp)

    # 1a-cal.5 Same-Month Day Ranges ("14-16 March 2025", "March 14-16, 2025", "14-16 March", "March 14-16")
    for pat, m_first in (
        (rf"\b({_d_pat}){_sep_pat}({_d_pat})\s+({_m_pat})(?:\s*,?\s*({_y_pat}))?\b", False),
        (rf"\b({_m_pat})\s+({_d_pat}){_sep_pat}({_d_pat})(?:\s*,?\s*({_y_pat}))?\b", True),
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            if m_first:
                mo, dy1, dy2, yr_s = _MONTH_NAME_MAP[m.group(1).lower()], _p_day(m.group(2)), _p_day(m.group(3)), m.group(4)
            else:
                dy1, dy2, mo, yr_s = _p_day(m.group(1)), _p_day(m.group(2)), _MONTH_NAME_MAP[m.group(3).lower()], m.group(4)
            yr = int(yr_s) if yr_s else None
            lo_d, hi_d = min(dy1, dy2), max(dy1, dy2)
            d1, d2 = _valid_cal_d(yr, mo, lo_d), _valid_cal_d(yr, mo, hi_d)
            if not (d1 and d2):
                continue
            if yr is not None:
                _emit_cal(s, e, "date_range", _local_day_ts_bounds(d1, d2), f"{lo_d}–{hi_d} {calendar.month_abbr[mo]} {yr}")
            else:
                _emit_cal(s, e, "month_day_range", (f"{mo:02d}-{lo_d:02d}", f"{mo:02d}-{hi_d:02d}"), f"{lo_d}–{hi_d} {calendar.month_abbr[mo]}")

    # 1a-cal.6 Bounded Single Calendar Date or Month+Year (before/until/after/since)
    for pat, m_first in (
        (rf"\b(before|until|after|since)\s+({_d_pat})\s+({_m_pat})(?:\s*,?\s*({_y_pat}))\b", False),
        (rf"\b(before|until|after|since)\s+({_m_pat})\s+({_d_pat})(?:\s*,?\s*({_y_pat}))\b", True),
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            op_w = m.group(1).lower()
            mo = _MONTH_NAME_MAP[m.group(2 if m_first else 3).lower()]
            dy = _p_day(m.group(3 if m_first else 2))
            yr = int(m.group(4))
            d1 = _valid_cal_d(yr, mo, dy)
            if not d1:
                continue
            t0, t1 = _local_day_ts_bounds(d1, d1)
            d_lbl = f"{dy} {calendar.month_abbr[mo]} {yr}"
            if op_w == "before":
                _emit_cal(s, e, "date_range", (None, t0 - 1), f"Before {d_lbl}", allow_neg=False)
            elif op_w == "until":
                _emit_cal(s, e, "date_range", (None, t1), f"Until {d_lbl}", allow_neg=False)
            elif op_w == "after":
                _emit_cal(s, e, "date_range", (t1 + 1, None), f"After {d_lbl}", allow_neg=False)
            else:
                _emit_cal(s, e, "date_range", (t0, None), f"Since {d_lbl}", allow_neg=False)

    for m in re.finditer(rf"\b(before|until|after|since)\s+({_m_pat})\s+({_y_pat})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        op_w, mo, yr = m.group(1).lower(), _MONTH_NAME_MAP[m.group(2).lower()], int(m.group(3))
        d_first = date(yr, mo, 1)
        d_last = date(yr, mo, calendar.monthrange(yr, mo)[1])
        t0, t1 = _local_day_ts_bounds(d_first, d_last)
        m_lbl = f"{calendar.month_abbr[mo]} {yr}"
        if op_w == "before":
            _emit_cal(s, e, "date_range", (None, t0 - 1), f"Before {m_lbl}", allow_neg=False)
        elif op_w == "until":
            _emit_cal(s, e, "date_range", (None, t1), f"Until {m_lbl}", allow_neg=False)
        elif op_w == "after":
            _emit_cal(s, e, "date_range", (t1 + 1, None), f"After {m_lbl}", allow_neg=False)
        else:
            _emit_cal(s, e, "date_range", (t0, None), f"Since {m_lbl}", allow_neg=False)

    # 1a-cal.7 Single Calendar Date (With Year or Yearless Day+Month)
    for pat, m_first in (
        (rf"\b({_d_pat})\s+({_m_pat})(?:\s*,?\s*({_y_pat}))?\b", False),
        (rf"\b({_m_pat})\s+({_d_pat})(?:\s*,?\s*({_y_pat}))?\b", True),
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            mo = _MONTH_NAME_MAP[m.group(1 if m_first else 2).lower()]
            dy = _p_day(m.group(2 if m_first else 1))
            yr = int(m.group(3)) if m.group(3) else None
            d1 = _valid_cal_d(yr, mo, dy)
            if not d1:
                continue
            if yr is not None:
                _emit_cal(s, e, "date_range", _local_day_ts_bounds(d1, d1), f"{dy} {calendar.month_abbr[mo]} {yr}")
            else:
                _emit_cal(s, e, "month_day_range", (f"{mo:02d}-{dy:02d}", f"{mo:02d}-{dy:02d}"), f"{dy} {calendar.month_abbr[mo]}")

    # 1a. Year ranges & comparisons (e.g. "2020-2023", "2020 to 2023", "between 2020 and 2023", "before 2020", ">2023")
    for m in re.finditer(r"\bbetween\s+((?:19|20)\d{2})\s+and\s+((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        y1, y2 = int(m.group(1)), int(m.group(2))
        if not (1900 <= y1 <= 2100 and 1900 <= y2 <= 2100):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", _year_ts_bounds(y1, y2), f"{min(y1, y2)}–{max(y1, y2)}", s, e))

    for m in re.finditer(r"\b((?:19|20)\d{2})\s*(?:-|–|\.\.|to)\s*((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        y1, y2 = int(m.group(1)), int(m.group(2))
        if not (1900 <= y1 <= 2100 and 1900 <= y2 <= 2100):
            continue
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", _year_ts_bounds(y1, y2), f"{min(y1, y2)}–{max(y1, y2)}", s, e))

    for m in re.finditer(r"(?:(\bbefore\s+|\buntil\s+)|(<=|<)\s*)((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        yr = int(m.group(3))
        if not (1900 <= yr <= 2100):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        t0, t1 = _year_ts_bounds(yr, yr)
        is_inclusive = (m.group(2) == "<=") or ((m.group(1) or "").strip().lower() == "until")
        bounds = (None, t1 if is_inclusive else t0 - 1)
        disp = f"Until {yr}" if (m.group(1) or "").strip().lower() == "until" else (f"<={yr}" if is_inclusive else f"Before {yr}")
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", bounds, disp, s, e))

    for m in re.finditer(r"(?:(\bafter\s+|\bsince\s+)|(>=|>)\s*)((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        yr = int(m.group(3))
        if not (1900 <= yr <= 2100):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        t0, t1 = _year_ts_bounds(yr, yr)
        is_inclusive = (m.group(2) == ">=") or ((m.group(1) or "").strip().lower() == "since")
        bounds = (t0 if is_inclusive else t1 + 1, None)
        disp = f"Since {yr}" if (m.group(1) or "").strip().lower() == "since" else (f">={yr}" if is_inclusive else f"After {yr}")
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", bounds, disp, s, e))

    # 1b. Season + Year (e.g. "summer 2023")
    for m in re.finditer(r"\b(spring|summer|autumn|fall|winter)\s+((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        season, yr = m.group(1).capitalize(), int(m.group(2))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", _season_ts_bounds(season, yr), f"{season} {yr}", s, e))

    # 1c. Month + Year (e.g. "May 2024")
    month_pat = "|".join(sorted(_MONTH_NAME_MAP.keys(), key=len, reverse=True))
    for m in re.finditer(rf"\b({month_pat})\s+((?:19|20)\d{{2}})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        m_word = m.group(1)
        m_low = m_word.lower()
        yr = int(m.group(2))
        m_num = _MONTH_NAME_MAP[m_low]
        canon_m = calendar.month_name[m_num]
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map) or _match_override(m_low, ov_map)

        alts: list[tuple[str, str]] = [("month_year", f"{canon_m} {yr}")]
        has_collision = m_low in idx.people or m_low in idx.places or m_low in idx.tags
        if m_low in idx.people:
            alts.append(("person", idx.people[m_low][1]))
        if m_low in idx.places:
            alts.append(("place", idx.places[m_low][3]))
        if m_low in idx.tags:
            alts.append(("tag", idx.tags[m_low][1]))
        alts.append(("literal", span_txt))

        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e, tuple(alts), has_collision), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, tuple(alts), has_collision), consume=False)
        elif ov == "person" and m_low in idx.people:
            ms, me = m.span(1)
            ys, ye = m.span(2)
            _add_token(ParsedToken(m_low, m_word, "person", idx.people[m_low], idx.people[m_low][1], ms, me, tuple(alts), True))
            _add_token(ParsedToken(str(yr), str(yr), "year", yr, str(yr), ys, ye))
        elif ov == "place" and m_low in idx.places:
            ms, me = m.span(1)
            ys, ye = m.span(2)
            _add_token(ParsedToken(m_low, m_word, "place", idx.places[m_low], idx.places[m_low][3], ms, me, tuple(alts), True))
            _add_token(ParsedToken(str(yr), str(yr), "year", yr, str(yr), ys, ye))
        elif ov == "tag" and m_low in idx.tags:
            ms, me = m.span(1)
            ys, ye = m.span(2)
            _add_token(ParsedToken(m_low, m_word, "tag", idx.tags[m_low], idx.tags[m_low][1], ms, me, tuple(alts), True))
            _add_token(ParsedToken(str(yr), str(yr), "year", yr, str(yr), ys, ye))
        else:
            _add_token(
                ParsedToken(key, span_txt, "month_year", (yr, m_num), f"{canon_m} {yr}", s, e, tuple(alts), has_collision)
            )

    # 1d. Preposition-gated Month ("taken in May", "in May", "from May") — only if NOT a confirmed Person
    for m in re.finditer(rf"\b((?:taken\s+in|in|from)\s+)({month_pat})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        m_word = m.group(2)
        m_low = m_word.lower()
        if m_low in idx.people:
            # Leave for Person dictionary matcher (with month listed as alternative)
            continue
        m_num = _MONTH_NAME_MAP[m_low]
        canon_m = calendar.month_name[m_num]
        span_txt = m.group(0)
        key = m_low
        ov = _match_override(key, ov_map) or _match_override(span_txt.lower(), ov_map)
        alts_m = (("month", canon_m), ("literal", m_word))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e, alts_m, True), consume=True)
        elif ov == "literal":
            ms, me = m.span(2)
            _add_token(ParsedToken(key, m_word, "literal", m_word, m_word, ms, me, alts_m, True), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "month", m_num, canon_m, s, e, alts_m, True))

    # 1e-0. Flexible relative date windows ("last 30 days", "past 6 months", "last 2 weeks", "last 3 years")
    for m in re.finditer(
        r"\b(?:last|past)\s+(\d+)\s+(days?|weeks?|months?|years?)\b",
        raw,
        re.IGNORECASE,
    ):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        n_val = max(1, int(m.group(1)))
        unit_raw = m.group(2).lower()
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        if unit_raw.startswith("day"):
            start_d = ref_day - timedelta(days=n_val)
            unit_lbl = "day" if n_val == 1 else "days"
        elif unit_raw.startswith("week"):
            start_d = ref_day - timedelta(days=n_val * 7)
            unit_lbl = "week" if n_val == 1 else "weeks"
        elif unit_raw.startswith("month"):
            start_d = _subtract_calendar_months(ref_day, n_val)
            unit_lbl = "month" if n_val == 1 else "months"
        else:
            start_d = _subtract_calendar_months(ref_day, n_val * 12)
            unit_lbl = "year" if n_val == 1 else "years"
        disp = f"Last {n_val} {unit_lbl}"
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", _local_day_ts_bounds(start_d, ref_day), disp, s, e))

    # 1e. Relative date phrases
    rel_patterns: tuple[tuple[str, str], ...] = (
        (r"\blast\s+month\b", "last_month"),
        (r"\bthis\s+month\b", "this_month"),
        (r"\bthis\s+week\b", "this_week"),
        (r"\blast\s+year\b", "last_year"),
        (r"\bthis\s+year\b", "this_year"),
        (r"\byesterday\b", "yesterday"),
        (r"\btoday\b", "today"),
    )
    for pat, rkind in rel_patterns:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
                continue
            if ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
                continue
            if rkind == "yesterday":
                d = ref_day - timedelta(days=1)
                t0 = int(datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc).timestamp())
                t1 = int(datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc).timestamp())
                _add_token(ParsedToken(key, span_txt, "date_range", (t0, t1), "Yesterday", s, e))
            elif rkind == "today":
                d = ref_day
                t0 = int(datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc).timestamp())
                t1 = int(datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc).timestamp())
                _add_token(ParsedToken(key, span_txt, "date_range", (t0, t1), "Today", s, e))
            elif rkind == "this_week":
                start_d = ref_day - timedelta(days=ref_day.weekday())
                t0 = int(datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=timezone.utc).timestamp())
                t1 = int(datetime(ref_day.year, ref_day.month, ref_day.day, 23, 59, 59, tzinfo=timezone.utc).timestamp())
                _add_token(ParsedToken(key, span_txt, "date_range", (t0, t1), "This week", s, e))
            elif rkind == "last_month":
                pm = 12 if ref_day.month == 1 else ref_day.month - 1
                py = ref_day.year - 1 if ref_day.month == 1 else ref_day.year
                _add_token(ParsedToken(key, span_txt, "month_year", (py, pm), f"{calendar.month_name[pm]} {py}", s, e))
            elif rkind == "this_month":
                _add_token(ParsedToken(key, span_txt, "month_year", (ref_day.year, ref_day.month), f"{calendar.month_name[ref_day.month]} {ref_day.year}", s, e))
            elif rkind == "last_year":
                _add_token(ParsedToken(key, span_txt, "year", ref_day.year - 1, str(ref_day.year - 1), s, e))
            elif rkind == "this_year":
                _add_token(ParsedToken(key, span_txt, "year", ref_day.year, str(ref_day.year), s, e))

    # 1e-bis. Weekend / Weekday / Full Day-of-Week Date Rules (never 3-letter abbreviations)
    for m in re.finditer(r"\b(last|this)\s+weekend\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        rel_kw = m.group(1).lower()
        wd = ref_day.weekday()  # Mon=0..Sun=6
        if rel_kw == "this":
            if wd == 5:
                sat = ref_day
            elif wd == 6:
                sat = ref_day - timedelta(days=1)
            else:
                sat = ref_day + timedelta(days=(5 - wd))
            disp = "This weekend"
        else:
            if wd == 5:
                sat = ref_day - timedelta(days=7)
            elif wd == 6:
                sat = ref_day - timedelta(days=8)
            else:
                sat = ref_day - timedelta(days=(wd + 2))
            disp = "Last weekend"
        bounds = _local_day_ts_bounds(sat, sat + timedelta(days=1))
        ent_alts = _entity_alts_for_phrase(key, idx)
        alts_w = tuple([("date_range", disp)] + ent_alts + [("literal", span_txt)])
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e, alts_w, True), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts_w, True), consume=False)
        elif ov == "tag" and any(k == "tag" for k, _ in ent_alts):
            ck = key if key in idx.tags else key.rstrip("s")
            val_t = idx.tags[ck]
            _add_token(ParsedToken(key, span_txt, "tag", val_t, val_t[1], s, e, alts_w, True))
        elif ov == "place" and any(k == "place" for k, _ in ent_alts):
            ck = key if key in idx.places else key.rstrip("s")
            val_p = idx.places[ck]
            _add_token(ParsedToken(key, span_txt, "place", val_p, val_p[3], s, e, alts_w, True))
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", bounds, disp, s, e, alts_w, True))

    full_days_pat = "mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?"
    for m in re.finditer(rf"\b(last|this)\s+({full_days_pat})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        rel_kw = m.group(1).lower()
        d_info = _DAY_NAME_MAP[m.group(2).lower()]
        target_wd = d_info[0]
        canon_day = d_info[2].rstrip("s")
        if rel_kw == "last":
            delta = (ref_day.weekday() - target_wd) % 7 or 7
            target_d = ref_day - timedelta(days=delta)
            disp = f"Last {canon_day}"
        else:
            week_mon = ref_day - timedelta(days=ref_day.weekday())
            target_d = week_mon + timedelta(days=target_wd)
            disp = f"This {canon_day}"
        bounds = _local_day_ts_bounds(target_d, target_d)
        alts_d = (("date_range", disp), ("literal", span_txt))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e, alts_d, True), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts_d, True), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", bounds, disp, s, e, alts_d, True))

    for pat, dow_vals, disp_def in (
        (r"\bweekends?\b", (0, 6), "Weekends"),
        (r"\bweekdays?\b", (1, 2, 3, 4, 5), "Weekdays"),
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            ent_alts = _entity_alts_for_phrase(key, idx)
            alts_dw = tuple([("day_of_week", disp_def)] + ent_alts + [("literal", span_txt)])
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp_def, s, e, alts_dw, True), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts_dw, True), consume=False)
            elif ov == "tag" and any(k == "tag" for k, _ in ent_alts):
                ck = key if key in idx.tags else key.rstrip("s")
                val_t = idx.tags[ck]
                _add_token(ParsedToken(key, span_txt, "tag", val_t, val_t[1], s, e, alts_dw, True))
            elif ov == "place" and any(k == "place" for k, _ in ent_alts):
                ck = key if key in idx.places else key.rstrip("s")
                val_p = idx.places[ck]
                _add_token(ParsedToken(key, span_txt, "place", val_p, val_p[3], s, e, alts_dw, True))
            else:
                _add_token(ParsedToken(key, span_txt, "day_of_week", dow_vals, disp_def, s, e, alts_dw, True))

    for m in re.finditer(rf"\b({full_days_pat})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        _py_wd, sq_w, canon_label = _DAY_NAME_MAP[key]
        ent_alts = _entity_alts_for_phrase(key, idx)
        alts_dn = tuple([("day_of_week", canon_label)] + ent_alts + [("literal", span_txt)])
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, canon_label, s, e, alts_dn, True), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts_dn, True), consume=False)
        elif ov == "tag" and any(k == "tag" for k, _ in ent_alts):
            ck = key if key in idx.tags else key.rstrip("s")
            val_t = idx.tags[ck]
            _add_token(ParsedToken(key, span_txt, "tag", val_t, val_t[1], s, e, alts_dn, True))
        elif ov == "place" and any(k == "place" for k, _ in ent_alts):
            ck = key if key in idx.places else key.rstrip("s")
            val_p = idx.places[ck]
            _add_token(ParsedToken(key, span_txt, "place", val_p, val_p[3], s, e, alts_dn, True))
        else:
            _add_token(ParsedToken(key, span_txt, "day_of_week", (sq_w,), canon_label, s, e, alts_dn, True))

    # 1f. Ratings (OR groups, ranges, comparisons, exact, standalone rated/unrated)
    def _emit_rating_token(s_pos: int, e_pos: int, r_vals: tuple[int, ...], disp_txt: str) -> None:
        neg_s = _find_negation_prefix(raw, s_pos, consumed_spans)
        is_neg = neg_s is not None
        if neg_s is not None:
            s_pos = neg_s
        span_txt = raw[s_pos:e_pos]
        tok_key = span_txt.lower()
        ov = _match_override(tok_key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, disp_txt, s_pos, e_pos, negated=is_neg), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s_pos, e_pos), consume=False)
        else:
            _add_token(ParsedToken(tok_key, span_txt, "rating", r_vals, disp_txt, s_pos, e_pos, negated=is_neg))

    # 1f-1. Discrete OR ("4 or 5 stars", "4 stars OR 5 stars", "unrated OR 1 star")
    for m in re.finditer(
        r"\b(?:unrated|[1-5](?:\s*(?:stars?\b|\*))?)(?:\s+or\s+(?:unrated|[1-5](?:\s*(?:stars?\b|\*))?))+",
        raw,
        re.IGNORECASE,
    ):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        txt = m.group(0)
        if not re.search(r"unrated|stars?|\*", txt, re.IGNORECASE):
            continue
        vals_set: set[int] = set()
        for part in re.split(r"\s+or\s+", txt, flags=re.IGNORECASE):
            pl = part.strip().lower()
            if pl == "unrated":
                vals_set.add(0)
            else:
                dm = re.match(r"([1-5])", pl)
                if dm:
                    vals_set.add(int(dm.group(1)))
        if vals_set:
            sorted_v = tuple(sorted(vals_set))
            lbl = " or ".join("Unrated" if v == 0 else str(v) for v in sorted_v)
            _emit_rating_token(s, e, sorted_v, f"★ {lbl}")

    # 1f-2. Ranges ("4-5 stars", "3 to 5 stars", "between 3 and 5 stars", "rated 4-5", "4-5*")
    for pat in (
        r"\bbetween\s+([1-5])\s+and\s+([1-5])\s*(?:stars?\b|\*)",
        r"\brated\s+([1-5])\s*(?:-|–|to)\s*([1-5])\b",
        r"\b([1-5])\s*(?:-|–|to)\s*([1-5])\s*(?:stars?\b|\*)",
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            a, b = int(m.group(1)), int(m.group(2))
            lo, hi = min(a, b), max(a, b)
            disp = f"★ {lo}" if lo == hi else f"★ {lo}–{hi}"
            _emit_rating_token(s, e, tuple(range(lo, hi + 1)), disp)

    # 1f-3. Comparisons (symbol & word operators)
    comp_rating_pats: tuple[tuple[str, str], ...] = (
        (r"\brated\s*(>=|<=|>|<)\s*([0-5])\b", "sym_g1_n2"),
        (r"(>=|<=|>|<)\s*([0-5])\s*(?:stars?\b|\*)", "sym_g1_n2"),
        (r"\b(?:over|above|more\s+than)\s+([0-5])\s*(?:stars?\b|\*)", "gt"),
        (r"\bat\s+least\s+([1-5])\s*(?:stars?\b|\*)", "gte"),
        (r"\b(?:under|below|less\s+than)\s+([1-5])\s*(?:stars?\b|\*)", "lt"),
        (r"\b(?:at\s+most|up\s+to)\s+([0-5])\s*(?:stars?\b|\*)", "lte"),
        (r"\b([1-5])\s*\+\s*(?:stars?\b|\*)", "plus"),
        (r"\b([1-5])\s*stars?\s*\+", "plus"),
        (r"\brated\s*(?:at\s+least\s+)?([1-5])\s*\+", "plus"),
    )
    for pat, mode in comp_rating_pats:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            if mode == "sym_g1_n2":
                op_s, n_val = m.group(1), int(m.group(2))
                op_k = {">": "gt", ">=": "gte", "<": "lt", "<=": "lte"}[op_s]
            else:
                op_k, n_val = mode, int(m.group(1))
            if op_k == "gt":
                r_tup = tuple(range(min(6, n_val + 1), 6)) or (-1,)
                disp = f"★ >{n_val}"
            elif op_k in ("gte", "plus"):
                r_tup = tuple(range(n_val, 6))
                disp = f"★ {n_val}+" if op_k == "plus" else f"★ ≥{n_val}"
            elif op_k == "lt":
                r_tup = tuple(range(0, max(0, n_val))) or (-1,)
                disp = f"★ <{n_val}"
            else:
                r_tup = tuple(range(0, n_val + 1))
                disp = f"★ ≤{n_val}"
            _emit_rating_token(s, e, r_tup, disp)

    # 1f-4. Exact & Standalone ("rated 4", "4 stars", "4*", "unrated", "rated")
    for pat in (
        r"\brated\s+([1-5])(?:\s*stars?)?\b",
        r"\b([1-5])\s*(?:stars?\b|\*)",
    ):
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            n_val = int(m.group(1))
            _emit_rating_token(s, e, (n_val,), f"★ {n_val}")

    for m in re.finditer(r"\bunrated\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        _emit_rating_token(s, e, (0,), "Unrated")

    for m in re.finditer(r"\brated\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        _emit_rating_token(s, e, (1, 2, 3, 4, 5), "★ Rated")

    # 1g-pre. Best Shots / Highlights
    for m in re.finditer(r"\b(?:best\s+shots?|best\s+photos?|highlights?)\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = raw[s:e]
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        alts_bs: tuple[tuple[str, str], ...] = (
            ("best_shots", "Best shots"),
            ("literal", span_txt),
        )
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, "✨ Best shots", s, e, alts_bs, True), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts_bs, True), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "best_shots", True, "✨ Best shots", s, e, alts_bs, True))

    # 1g. Flags & Favourites
    flag_rules: tuple[tuple[str, str, Any, str], ...] = (
        (r"\bfavou?rites?\b", "favourites", True, "♥ Favourites"),
        (r"\b(?:flagged|picked)\b", "flag", 1, "Picked"),
        (r"\brejected\b", "flag", -1, "Rejected"),
    )
    for pat, knd, val, disp in flag_rules:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            neg_s = _find_negation_prefix(raw, s, consumed_spans)
            is_neg = neg_s is not None
            if neg_s is not None:
                s = neg_s
            span_txt = raw[s:e]
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e, negated=is_neg), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
            else:
                _add_token(ParsedToken(key, span_txt, knd, val, disp, s, e, negated=is_neg))

    # 1h. Media types & Orientation
    media_rules: tuple[tuple[str, str, str, str], ...] = (
        (r"\b(?:videos?|movies?|clips?)\b", "media_type", "video", "Videos"),
        (r"\braws?\b", "media_type", "raw", "RAW"),
        (r"\b(?:ultra\s+)?hdr\b", "media_type", "hdr", "HDR"),
        (r"\bscreenshots?\b", "media_type", "screenshots", "Screenshots"),
        (r"\b(?:documents?|docs?|receipts?)\b", "media_type", "documents", "Documents"),
        (r"\bpanoramas?\b", "orientation", "panorama", "Panorama"),
        (r"\b(?:portrait\s+(?:orientation|aspect)|vertical|tall)\b", "orientation", "portrait", "Vertical"),
        (r"\b(?:landscape\s+(?:orientation|aspect)|horizontal|wide)\b", "orientation", "landscape", "Horizontal"),
    )
    for pat, knd, val, disp in media_rules:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            neg_s = _find_negation_prefix(raw, s, consumed_spans)
            is_neg = neg_s is not None
            if neg_s is not None:
                s = neg_s
            span_txt = raw[s:e]
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e, negated=is_neg), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
            else:
                _add_token(ParsedToken(key, span_txt, knd, val, disp, s, e, negated=is_neg))

    # 1h-bis. Ambiguous portrait/portraits & landscape/landscapes (Visual / Faces / Orientation / Literal)
    for m in re.finditer(r"\b(portraits?|landscapes?)\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        word_low = m.group(1).lower()
        is_portrait_word = word_low.startswith("portrait")
        is_plural = word_low.endswith("s")

        neg_s = _find_negation_prefix(raw, s, consumed_spans)
        is_neg = neg_s is not None
        if neg_s is not None:
            s = neg_s
        span_txt = raw[s:e]
        key = span_txt.lower()
        ov = _match_override(key, ov_map)

        rest_txt = re.sub(r"\b(?:and|or|not)\b", " ", raw[:s] + " " + raw[e:], flags=re.IGNORECASE).strip(" -")
        is_standalone_bare = (not is_plural) and (not rest_txt)
        vis_phrase = raw.strip() if (not is_neg and not is_standalone_bare and len(raw.strip()) <= 40) else m.group(1)

        if is_portrait_word:
            alts: tuple[tuple[str, str], ...] = (
                ("visual", vis_phrase),
                ("faces", "Has faces"),
                ("orientation:portrait", "Vertical"),
                ("literal", span_txt),
            )
            default_kind = "faces" if (is_standalone_bare and not semantic_available) else "visual"
        else:
            alts = (
                ("visual", vis_phrase),
                ("orientation:landscape", "Horizontal"),
                ("literal", span_txt),
            )
            default_kind = "orientation:landscape" if (is_standalone_bare and not semantic_available) else "visual"

        chosen = ov if ov else default_kind
        if chosen == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e, alts, True, negated=is_neg), consume=True)
        elif chosen == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e, alts, True), consume=False)
        elif chosen == "faces" and is_portrait_word:
            _add_token(ParsedToken(key, span_txt, "faces", True, "Has faces", s, e, alts, True, negated=is_neg), consume=True)
        elif chosen in ("orientation", "orientation:portrait", "orientation:landscape"):
            if chosen == "orientation:portrait" or (chosen == "orientation" and is_portrait_word):
                _add_token(ParsedToken(key, span_txt, "orientation", "portrait", "Vertical", s, e, alts, True, negated=is_neg), consume=True)
            else:
                _add_token(ParsedToken(key, span_txt, "orientation", "landscape", "Horizontal", s, e, alts, True, negated=is_neg), consume=True)
        else:
            disp_vis = f'"{vis_phrase}"' if not is_neg else m.group(1)
            _add_token(
                ParsedToken(key, span_txt, "visual", m.group(1) if is_neg else vis_phrase, disp_vis, s, e, alts, True, negated=is_neg),
                consume=is_neg,
            )

    # 1i. Standalone 4-digit Year
    for m in re.finditer(r"\b((?:19|20)\d{2})\b", raw):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        yr = int(m.group(1))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "year", yr, span_txt, s, e))

    # --- Pass 2: Catalog Dictionary Matching (Longest phrases first, Collision Priority) ---
    raw_lower = raw.lower()
    all_keys = sorted(
        set(idx.people.keys())
        | set(idx.places.keys())
        | set(idx.tags.keys())
        | set(idx.film_modes.keys())
        | set(idx.lens_models.keys())
        | set(idx.camera_models.keys())
        | set(idx.folders.keys())
        | set(idx.folder_aliases.keys())
        | {k for k in _MONTH_NAME_MAP if k in ov_map},
        key=lambda k: (-len(k), k),
    )
    for dict_key in all_keys:
        if not dict_key or dict_key.lower() not in raw_lower:
            continue
        pat = re.compile(rf"(?<!\w){re.escape(dict_key)}(?!\w)", re.IGNORECASE)
        for m in pat.finditer(raw):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            folder_entry = idx.folders.get(dict_key) or idx.folder_aliases.get(dict_key)
            alts_cands: list[tuple[str, str]] = []
            if dict_key in idx.people:
                alts_cands.append(("person", idx.people[dict_key][1]))
            if dict_key in idx.places:
                alts_cands.append(("place", idx.places[dict_key][3]))
            if dict_key in idx.film_modes:
                alts_cands.append(("film_mode", idx.film_modes[dict_key]))
            if dict_key in idx.lens_models:
                alts_cands.append(("lens_model", idx.lens_models[dict_key]))
            if dict_key in idx.camera_models:
                alts_cands.append(("camera_model", idx.camera_models[dict_key]))
            if folder_entry is not None:
                alts_cands.append(("folder", folder_entry[1]))
            if dict_key in idx.tags:
                alts_cands.append(("tag", idx.tags[dict_key][1]))
            if dict_key in _MONTH_NAME_MAP:
                alts_cands.append(("month", calendar.month_name[_MONTH_NAME_MAP[dict_key]]))

            if not alts_cands:
                continue
            neg_s = _find_negation_prefix(raw, s, consumed_spans)
            is_neg = neg_s is not None
            if neg_s is not None:
                s = neg_s
                span_txt = raw[s:e]
            tok_key = f"not:{dict_key}" if is_neg else dict_key
            ov = _match_override(tok_key, ov_map)
            # Never auto-peel bare Months, Descriptive Tags, or generic/visual-noun folders
            # unless explicitly requested via override.
            folder_auto_ok = (
                folder_entry is not None
                and len(dict_key) >= 3
                and dict_key not in _COMMON_VISUAL_NOUNS
                and dict_key not in _GENERIC_FOLDER_STOPWORDS
            )
            has_auto_entity = (
                any(k in ("person", "place", "film_mode", "lens_model", "camera_model") for k, _ in alts_cands)
                or folder_auto_ok
            )
            if ov == "smart":
                continue
            if not has_auto_entity and ov not in ("month", "tag", "folder"):
                continue

            is_ambig = len(alts_cands) > 1
            if ov == "tag" and dict_key in idx.tags and not has_auto_entity:
                t_val = idx.tags[dict_key]
                tag_alts = (("tag", t_val[1]), ("smart", span_txt), ("literal", span_txt))
                _add_token(ParsedToken(tok_key, span_txt, "tag", t_val, t_val[1], s, e, tag_alts, True, negated=is_neg))
                continue

            chosen_kind = ov if (ov and any(k == ov for k, _ in alts_cands)) else alts_cands[0][0]
            if chosen_kind == "folder" and folder_entry is not None:
                full_alts = tuple(alts_cands + [("smart", span_txt), ("literal", span_txt)])
                is_ambig = True
            else:
                full_alts = tuple(alts_cands + [("literal", span_txt)])

            if ov == "dismissed":
                _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, is_ambig, negated=is_neg), consume=True)
                continue
            if ov == "literal":
                _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, is_ambig), consume=False)
                continue

            if chosen_kind == "person":
                val = idx.people[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "person", val, val[1], s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "place":
                val = idx.places[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "place", val, val[3], s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "film_mode":
                val_f = idx.film_modes[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "film_mode", val_f, val_f, s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "lens_model":
                val_l = idx.lens_models[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "lens_model", val_l, val_l, s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "camera_model":
                val_c = idx.camera_models[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "camera_model", val_c, val_c, s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "folder" and folder_entry is not None:
                _add_token(
                    ParsedToken(
                        tok_key,
                        span_txt,
                        "folder",
                        ("exact", folder_entry[1]),
                        folder_entry[1],
                        s,
                        e,
                        full_alts,
                        is_ambig,
                        negated=is_neg,
                    )
                )
            elif chosen_kind == "tag":
                val = idx.tags[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "tag", val, val[1], s, e, full_alts, is_ambig, negated=is_neg))
            elif chosen_kind == "month":
                m_num = _MONTH_NAME_MAP[dict_key]
                _add_token(ParsedToken(tok_key, span_txt, "month", m_num, calendar.month_name[m_num], s, e, full_alts, is_ambig, negated=is_neg))

    # --- Pass 2a-lens: Unambiguous Distinctive Lens Model Prefix Matching ---
    if idx.lens_models:
        lens_prefixes: dict[str, list[str]] = {}
        for _lk, full_lens in idx.lens_models.items():
            parts = [w.strip() for w in re.split(r"\s+", full_lens) if w.strip()]
            for plen in range(1, len(parts)):
                pref = " ".join(parts[:plen])
                if len(pref) >= 5 and any(any(c.isalpha() for c in t) and any(c.isdigit() for t_c in [t] for c in t_c) for t in parts[:plen]):
                    lst = lens_prefixes.setdefault(pref.lower(), [])
                    if full_lens not in lst:
                        lst.append(full_lens)
        for pref_low in sorted(lens_prefixes.keys(), key=lambda x: (-len(x), x)):
            if pref_low not in raw_lower:
                continue
            cands = lens_prefixes[pref_low]
            if len(cands) != 1:
                continue
            full_lens = cands[0]
            pat = re.compile(rf"(?<!\w){re.escape(pref_low)}(?!\w)", re.IGNORECASE)
            for m in pat.finditer(raw):
                s, e = m.span()
                if _span_overlaps(s, e, consumed_spans):
                    continue
                neg_s = _find_negation_prefix(raw, s, consumed_spans)
                is_neg = neg_s is not None
                if neg_s is not None:
                    s = neg_s
                span_txt = raw[s:e]
                tok_key = f"not:{pref_low}" if is_neg else pref_low
                ov = _match_override(tok_key, ov_map)
                full_alts = (("lens_model", full_lens), ("literal", span_txt))
                if ov == "dismissed":
                    _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, False, negated=is_neg), consume=True)
                elif ov == "literal":
                    _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, False), consume=False)
                else:
                    _add_token(ParsedToken(tok_key, span_txt, "lens_model", full_lens, full_lens, s, e, full_alts, False, negated=is_neg))

    # --- Pass 2a-camera: Distinctive Camera Model Tokens / Sub-phrases (e.g. "Z Flip7", "PowerShot", "A7IV") ---
    if idx.camera_models:
        cam_subtokens: dict[str, list[str]] = {}
        for _ck, full_cam in idx.camera_models.items():
            parts = [w.strip() for w in re.split(r"\s+", full_cam) if w.strip()]
            for w in parts:
                wl = w.lower()
                if wl in idx.camera_models:
                    continue
                has_alpha_digit = any(c.isalpha() for c in w) and any(c.isdigit() for c in w)
                if has_alpha_digit or len(w) >= 5:
                    lst = cam_subtokens.setdefault(wl, [])
                    if w not in lst:
                        lst.append(w)
            for idx_p in range(len(parts) - 1):
                sub = f"{parts[idx_p]} {parts[idx_p + 1]}"
                sub_l = sub.lower()
                if sub_l in idx.camera_models:
                    continue
                has_ad = any(any(c.isalpha() for c in t) and any(c.isdigit() for t_c in [t] for c in t_c) for t in (parts[idx_p], parts[idx_p + 1]))
                if has_ad or len(sub) >= 7:
                    lst = cam_subtokens.setdefault(sub_l, [])
                    if sub not in lst:
                        lst.append(sub)
        for tok_low in sorted(cam_subtokens.keys(), key=lambda x: (-len(x), x)):
            if tok_low not in raw_lower:
                continue
            canon_val = cam_subtokens[tok_low][0]
            pat = re.compile(rf"(?<!\w){re.escape(tok_low)}(?!\w)", re.IGNORECASE)
            for m in pat.finditer(raw):
                s, e = m.span()
                if _span_overlaps(s, e, consumed_spans):
                    continue
                neg_s = _find_negation_prefix(raw, s, consumed_spans)
                is_neg = neg_s is not None
                if neg_s is not None:
                    s = neg_s
                span_txt = raw[s:e]
                tok_key = f"not:{tok_low}" if is_neg else tok_low
                ov = _match_override(tok_key, ov_map)
                full_alts = (("camera_model", canon_val), ("literal", span_txt))
                if ov == "dismissed":
                    _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, False, negated=is_neg), consume=True)
                elif ov == "literal":
                    _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, False), consume=False)
                else:
                    _add_token(ParsedToken(tok_key, span_txt, "camera_model", canon_val, canon_val, s, e, full_alts, False, negated=is_neg))

    # --- Pass 2a: Multi-word Person Name Prefix Matching (prevents "Tu May" splitting into "Tu" + "May Sie") ---
    multi_prefix_people: dict[str, list[tuple[int, str]]] = {}
    for _k, (pid, pname) in idx.people.items():
        parts = [w.strip().lower() for w in re.split(r"\s+", pname) if w.strip()]
        for plen in range(2, len(parts)):
            pref = " ".join(parts[:plen])
            lst = multi_prefix_people.setdefault(pref, [])
            if not any(x[0] == pid for x in lst):
                lst.append((pid, pname))

    for pref in sorted(multi_prefix_people.keys(), key=lambda x: (-len(x), x)):
        if pref not in raw_lower:
            continue
        pat = re.compile(rf"(?<!\w){re.escape(pref)}(?!\w)", re.IGNORECASE)
        for m in pat.finditer(raw):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            neg_s = _find_negation_prefix(raw, s, consumed_spans)
            is_neg = neg_s is not None
            if neg_s is not None:
                s = neg_s
            span_txt = raw[s:e]
            cand_people = multi_prefix_people[pref]
            tok_key = f"not:{pref}" if is_neg else pref
            ov = _match_override(tok_key, ov_map)
            alts_p = [(f"person:{pid}", pname) for pid, pname in cand_people]
            if pref in idx.tags:
                alts_p.append(("tag", idx.tags[pref][1]))
            alts_p.append(("literal", span_txt))
            full_alts = tuple(alts_p)
            is_ambig = (len(cand_people) > 1) or (pref in idx.tags)
            if ov == "dismissed":
                _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, True, negated=is_neg), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            elif ov == "tag" and pref in idx.tags:
                val_t = idx.tags[pref]
                _add_token(ParsedToken(tok_key, span_txt, "tag", val_t, val_t[1], s, e, full_alts, True, negated=is_neg))
            elif ov and ov.startswith("person:"):
                want_pid = int(ov.split(":", 1)[1])
                picked = next(((pid, pn) for pid, pn in cand_people if pid == want_pid), None)
                if picked is not None:
                    _add_token(ParsedToken(tok_key, span_txt, "person", picked, picked[1], s, e, full_alts, True, negated=is_neg))
                    continue
            else:
                best_p = cand_people[0]
                _add_token(ParsedToken(tok_key, span_txt, "person", best_p, best_p[1], s, e, full_alts, is_ambig, negated=is_neg))

    # --- Pass 2b: First-Name Matching Strictly for Confirmed People ---
    for wm in re.finditer(r"\b([A-Za-z][A-Za-z'-]{1,})\b", raw):
        s, e = wm.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = wm.group(0)
        w_low = span_txt.lower()
        if w_low in _CONNECTING_STOPWORDS or w_low in ("not", "and", "or"):
            continue

        cand_people = list(idx.first_name_people.get(w_low, ()))
        if not cand_people:
            continue

        neg_s = _find_negation_prefix(raw, s, consumed_spans)
        is_neg = neg_s is not None
        if neg_s is not None:
            s = neg_s
            span_txt = raw[s:e]
        tok_key = f"not:{w_low}" if is_neg else w_low

        ov = _match_override(tok_key, ov_map)
        alts_p: list[tuple[str, str]] = []
        for pid, pname in cand_people:
            alts_p.append((f"person:{pid}", pname))
        if w_low in idx.tags:
            alts_p.append(("tag", idx.tags[w_low][1]))
        if w_low in idx.places:
            alts_p.append(("place", idx.places[w_low][3]))
        if w_low in _MONTH_NAME_MAP:
            alts_p.append(("month", calendar.month_name[_MONTH_NAME_MAP[w_low]]))
        alts_p.append(("literal", span_txt))
        full_alts = tuple(alts_p)

        if ov == "dismissed":
            _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, True, negated=is_neg), consume=True)
            continue
        if ov == "literal":
            _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            continue
        if ov and ov.startswith("person:"):
            want_pid = int(ov.split(":", 1)[1])
            picked = next(((pid, pn) for pid, pn in cand_people if pid == want_pid), None)
            if picked is not None:
                _add_token(ParsedToken(tok_key, span_txt, "person", picked, picked[1], s, e, full_alts, True, negated=is_neg))
                continue
        if ov == "tag" and w_low in idx.tags:
            val_t = idx.tags[w_low]
            _add_token(ParsedToken(tok_key, span_txt, "tag", val_t, val_t[1], s, e, full_alts, True, negated=is_neg))
            continue
        if ov == "place" and w_low in idx.places:
            val_p = idx.places[w_low]
            _add_token(ParsedToken(tok_key, span_txt, "place", val_p, val_p[3], s, e, full_alts, True, negated=is_neg))
            continue
        if ov == "month" and w_low in _MONTH_NAME_MAP:
            m_num = _MONTH_NAME_MAP[w_low]
            _add_token(ParsedToken(tok_key, span_txt, "month", m_num, calendar.month_name[m_num], s, e, full_alts, True, negated=is_neg))
            continue

        # Multi-person first-name + common visual noun guard: keep literal unless user chooses
        if len(cand_people) > 1 and w_low in _COMMON_VISUAL_NOUNS:
            _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            continue

        best_p = cand_people[0]
        is_ambig = (len(cand_people) > 1) or (w_low in idx.tags) or (w_low in idx.places) or (w_low in _MONTH_NAME_MAP)
        _add_token(ParsedToken(tok_key, span_txt, "person", best_p, best_p[1], s, e, full_alts, bool(is_ambig), negated=is_neg))

    # --- Pass 2b-exif: Unit-anchored EXIF & Megapixel shorthands (after Lens/Camera matching) ---
    def _emit_exif_num(s_pos: int, e_pos: int, knd: str, val: tuple[Any, Any], disp_txt: str) -> None:
        span_txt = raw[s_pos:e_pos]
        tok_key = span_txt.lower()
        ov = _match_override(tok_key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, disp_txt, s_pos, e_pos), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(tok_key, span_txt, "literal", span_txt, span_txt, s_pos, e_pos), consume=False)
        else:
            _add_token(ParsedToken(tok_key, span_txt, knd, val, disp_txt, s_pos, e_pos))

    for m in re.finditer(r"\biso\s*(\d{2,6})\s*(?:-|–|to|\.\.)\s*(\d{2,6})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            v1, v2 = int(m.group(1)), int(m.group(2))
            _emit_exif_num(s, e, "iso", (min(v1, v2), max(v1, v2)), f"ISO {min(v1, v2)}–{max(v1, v2)}")

    for m in re.finditer(r"\biso\s*(>=|<=|>|<|=)?\s*(\d{2,6})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            op_s, v = (m.group(1) or "="), int(m.group(2))
            b = (v + 1, None) if op_s == ">" else (v, None) if op_s == ">=" else (None, max(0, v - 1)) if op_s == "<" else (None, v) if op_s == "<=" else (v, v)
            _emit_exif_num(s, e, "iso", b, f"ISO {'' if op_s == '=' else op_s}{v}")

    for m in re.finditer(r"(?<!\w)f/(\d+(?:\.\d+)?)\s*(?:-|–|to|\.\.)\s*(?:f/)?(\d+(?:\.\d+)?)(?!\w)", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            v1, v2 = float(m.group(1)), float(m.group(2))
            _emit_exif_num(s, e, "aperture", (min(v1, v2), max(v1, v2)), f"f/{min(v1, v2):g}–f/{max(v1, v2):g}")

    for m in re.finditer(r"(>=|<=|>|<)?\s*(?<!\w)f/(\d+(?:\.\d+)?)(?!\w)", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            op_s, v = (m.group(1) or "="), float(m.group(2))
            b = (v + 1e-4, None) if op_s == ">" else (v, None) if op_s == ">=" else (None, max(0.0, v - 1e-4)) if op_s == "<" else (None, v) if op_s == "<=" else (v, v)
            _emit_exif_num(s, e, "aperture", b, f"{'' if op_s == '=' else op_s}f/{v:g}")

    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:-|–|to|\.\.)\s*(\d+(?:\.\d+)?)\s*mm\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            v1, v2 = float(m.group(1)), float(m.group(2))
            _emit_exif_num(s, e, "focal_length", (min(v1, v2), max(v1, v2)), f"{min(v1, v2):g}–{max(v1, v2):g}mm")

    for m in re.finditer(r"(>=|<=|>|<)\s*(\d+(?:\.\d+)?)\s*mm\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            op_s, v = m.group(1), float(m.group(2))
            b = (v + 1e-4, None) if op_s == ">" else (v, None) if op_s == ">=" else (None, max(0.0, v - 1e-4)) if op_s == "<" else (None, v)
            _emit_exif_num(s, e, "focal_length", b, f"{op_s}{v:g}mm")

    for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(?:-|–|to|\.\.)\s*(\d+(?:\.\d+)?)\s*mp\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            v1, v2 = float(m.group(1)), float(m.group(2))
            _emit_exif_num(s, e, "megapixels", (min(v1, v2), max(v1, v2)), f"{min(v1, v2):g}–{max(v1, v2):g}MP")

    for m in re.finditer(r"(>=|<=|>|<)\s*(\d+(?:\.\d+)?)\s*mp\b", raw, re.IGNORECASE):
        s, e = m.span()
        if not _span_overlaps(s, e, consumed_spans):
            op_s, v = m.group(1), float(m.group(2))
            b = (v + 1e-4, None) if op_s == ">" else (v, None) if op_s == ">=" else (None, max(0.0, v - 1e-4)) if op_s == "<" else (None, v)
            _emit_exif_num(s, e, "megapixels", b, f"{op_s}{v:g}MP")

    # --- Pass 2c: Unresolved Negated Visual Concepts ("beach NOT people", "sunset -cars") ---
    for m in re.finditer(r"(?:\bNOT\s+|(?<!\S)-)(?!\s)", raw, re.IGNORECASE):
        ns, ne = m.span()
        if _span_overlaps(ns, ne, consumed_spans):
            continue
        is_dash = raw[ns:ne] == "-"
        tail = raw[ne:]
        if is_dash:
            wm = re.match(r"([^\s]+)", tail)
            if not wm:
                continue
            end_pos = ne + wm.end()
            if _span_overlaps(ne, end_pos, consumed_spans):
                continue
            phrase = wm.group(1).strip()
        else:
            # Take contiguous non-consumed words up to next connector (AND / OR / NOT / -term) or consumed span
            words_end = ne
            for wm in re.finditer(r"[^\s]+", tail):
                ws, we = ne + wm.start(), ne + wm.end()
                wtxt = wm.group(0)
                if _span_overlaps(ws, we, consumed_spans):
                    break
                if wtxt.upper() in ("AND", "OR", "NOT") or (wtxt.startswith("-") and len(wtxt) > 1):
                    break
                words_end = we
            if words_end <= ne:
                continue
            end_pos = words_end
            phrase = raw[ne:end_pos].strip()

        clean_phrase = re.sub(r"^[^\w]+|[^\w]+$", "", phrase)
        if not clean_phrase or clean_phrase.upper() in ("AND", "OR", "NOT"):
            continue
        span_txt = raw[ns:end_pos]
        tok_key = f"not_vis:{clean_phrase.lower()}"
        ov = _match_override(tok_key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(tok_key, span_txt, "dismissed", None, clean_phrase, ns, end_pos, negated=True), consume=True)
        else:
            _add_token(ParsedToken(tok_key, span_txt, "visual_exclude", clean_phrase, clean_phrase, ns, end_pos, negated=True))

    # --- Pass 3: Structured OR Grouping & Residual Extraction ---
    tokens.sort(key=lambda t: t.start)
    active_struct = [
        t for t in tokens
        if t.kind not in ("literal", "dismissed", "visual_exclude") and not t.negated
    ]
    or_groups_idx: list[list[ParsedToken]] = []
    or_connector_spans: list[tuple[int, int]] = []
    or_after_keys: list[str] = []
    i_tok = 0
    while i_tok < len(active_struct):
        grp = [active_struct[i_tok]]
        while i_tok + 1 < len(active_struct):
            t1, t2 = grp[-1], active_struct[i_tok + 1]
            gap = raw[t1.end:t2.start]
            if (
                t1.kind == t2.kind
                and t1.kind in ("person", "place", "media_type", "lens_model", "film_mode", "camera_model", "folder")
                and re.fullmatch(r"\s+or\s+", gap, re.IGNORECASE)
            ):
                or_connector_spans.append((t1.end, t2.start))
                or_after_keys.append(t1.key)
                grp.append(t2)
                i_tok += 1
            else:
                break
        if len(grp) >= 2:
            or_groups_idx.append(grp)
        i_tok += 1

    for os_s, os_e in or_connector_spans:
        consumed_spans.append((os_s, os_e))

    peeled_spans = sorted(
        (t.start, t.end)
        for t in tokens
        if t.kind not in ("literal", "dismissed") and not (t.kind == "visual" and not t.negated)
    )
    all_word_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[^\s]+", raw)]

    # Classify each whitespace-delimited word as either peeled/dismissed, kept literal, or free word
    dismissed_spans = sorted((t.start, t.end) for t in tokens if t.kind == "dismissed")
    blocked_spans = sorted(peeled_spans + dismissed_spans + or_connector_spans)

    free_items: list[tuple[int, int, str, bool]] = []  # (s, e, clean_word, is_free)
    for ws, we, wtxt in all_word_spans:
        if _span_overlaps(ws, we, blocked_spans):
            free_items.append((ws, we, wtxt, False))
        else:
            free_items.append((ws, we, wtxt, True))

    # Determine which indices in free_items are peeled anchors (adjacent stopwords get stripped)
    is_peeled_anchor = [_span_overlaps(ws, we, peeled_spans) for ws, we, _w, _f in free_items]
    strip_indices: set[int] = set()
    # Explicit boolean AND connector is never passed to CLIP
    for idx_w, (ws, we, wtxt, is_free) in enumerate(free_items):
        if is_free and not _span_overlaps(ws, we, kept_literal_spans):
            if wtxt == "AND" or (wtxt.lower() == "and" and peeled_spans):
                strip_indices.add(idx_w)

    if peeled_spans:
        n_items = len(free_items)
        for anchor_idx, anchored in enumerate(is_peeled_anchor):
            if not anchored:
                continue
            # Walk left from anchor while words are connecting stopwords
            j = anchor_idx - 1
            while j >= 0 and free_items[j][3]:
                clean_w = re.sub(r"^[^\w]+|[^\w]+$", "", free_items[j][2]).lower()
                if (clean_w in _CONNECTING_STOPWORDS or clean_w in ("and", "or")) and not _span_overlaps(free_items[j][0], free_items[j][1], kept_literal_spans):
                    strip_indices.add(j)
                    j -= 1
                else:
                    break
            # Walk right from anchor while words are connecting stopwords
            j = anchor_idx + 1
            while j < n_items and free_items[j][3]:
                clean_w = re.sub(r"^[^\w]+|[^\w]+$", "", free_items[j][2]).lower()
                if (clean_w in _CONNECTING_STOPWORDS or clean_w in ("and", "or")) and not _span_overlaps(free_items[j][0], free_items[j][1], kept_literal_spans):
                    strip_indices.add(j)
                    j += 1
                else:
                    break

    residual_words = [
        free_items[i][2].strip()
        for i in range(len(free_items))
        if free_items[i][3] and i not in strip_indices
    ]

    # Split visual OR branches if present (e.g., "cat OR dog", "beach OR mountains")
    visual_or_groups_list: list[tuple[str, ...]] = []
    if any(w.upper() == "OR" for w in residual_words):
        branches: list[str] = []
        cur_branch: list[str] = []
        for w in residual_words:
            if w.upper() == "OR" and cur_branch:
                branches.append(" ".join(cur_branch).strip())
                cur_branch = []
            elif w.upper() != "OR":
                cur_branch.append(w)
        if cur_branch:
            branches.append(" ".join(cur_branch).strip())
        if len(branches) >= 2:
            visual_or_groups_list.append(tuple(branches))
            visual_query = " OR ".join(branches)
        else:
            visual_query = " ".join(w for w in residual_words if w.upper() != "OR").strip()
    else:
        visual_query = " ".join(w for w in residual_words if w).strip()
    literal_fts_query = visual_query

    # Collect optional Descriptive Tag matches within visual_query for one-click "Tag only" menu
    vis_tag_matches: list[tuple[int, str]] = []
    if visual_query and idx.tags:
        visual_lower = visual_query.lower()
        seen_tids: set[int] = set()
        for t_key in sorted(idx.tags.keys(), key=lambda k: (-len(k), k)):
            if not t_key or t_key.lower() not in visual_lower:
                continue
            if re.search(rf"(?<!\w){re.escape(t_key)}(?!\w)", visual_query, re.IGNORECASE):
                tid, tname = idx.tags[t_key]
                if tid not in seen_tids:
                    seen_tids.add(tid)
                    vis_tag_matches.append((int(tid), str(tname)))

    # Aggregate structured constraints in appearance order
    or_member_ids = {id(t) for grp in or_groups_idx for t in grp}
    p_ids: list[int] = []
    ex_p_ids: list[int] = []
    t_ids: list[int] = []
    ex_t_ids: list[int] = []
    locs: list[tuple[str, str, str]] = []
    ex_locs: list[tuple[str, str, str]] = []
    ratings_acc: set[int] = set()
    ex_ratings_acc: set[int] = set()
    flag_flt: int | None = None
    ex_flags_acc: set[int] = set()
    fav_only = False
    ex_fav = False
    best_shots_flag = False
    has_faces_flag = False
    ex_has_faces_flag = False
    media_tp: str | None = None
    ex_media_tps: list[str] = []
    orient_flt: str | None = None
    ex_orients: list[str] = []
    d_year: int | None = None
    d_month: int | None = None
    d_from: int | None = None
    d_to: int | None = None
    md_ranges: list[tuple[str, str]] = []
    ex_md_ranges: list[tuple[str, str]] = []
    ex_date_ranges: list[tuple[int, int]] = []
    dow_acc: set[int] = set()
    lit_phrases: list[str] = []
    ex_lit_phrases: list[str] = []
    ex_vis_queries: list[str] = []
    lenses_acc: list[str] = []
    ex_lenses_acc: list[str] = []
    films_acc: list[str] = []
    ex_films_acc: list[str] = []
    cameras_acc: list[str] = []
    ex_cameras_acc: list[str] = []
    folders_acc: list[tuple[str, str]] = []
    ex_folders_acc: list[tuple[str, str]] = []
    min_iso: int | None = None
    max_iso: int | None = None
    min_aperture: float | None = None
    max_aperture: float | None = None
    min_focal_mm: float | None = None
    max_focal_mm: float | None = None
    min_megapixels: float | None = None
    max_megapixels: float | None = None
    min_sz: int | None = None
    max_sz: int | None = None

    person_or_grps: list[tuple[int, ...]] = []
    place_or_grps: list[tuple[tuple[str, str, str], ...]] = []
    media_or_grps: list[tuple[str, ...]] = []
    lens_or_grps: list[tuple[str, ...]] = []
    film_or_grps: list[tuple[str, ...]] = []
    camera_or_grps: list[tuple[str, ...]] = []
    folder_or_grps: list[tuple[tuple[str, str], ...]] = []
    for grp in or_groups_idx:
        gk = grp[0].kind
        if gk == "person":
            person_or_grps.append(tuple(int(t.value[0]) for t in grp))
        elif gk == "place":
            place_or_grps.append(tuple((str(t.value[0]), str(t.value[1]), str(t.value[2])) for t in grp))
        elif gk == "media_type":
            media_or_grps.append(tuple(str(t.value) for t in grp))
        elif gk == "lens_model":
            lens_or_grps.append(tuple(str(t.value) for t in grp))
        elif gk == "film_mode":
            film_or_grps.append(tuple(str(t.value) for t in grp))
        elif gk == "camera_model":
            camera_or_grps.append(tuple(str(t.value) for t in grp))
        elif gk == "folder":
            folder_or_grps.append(tuple((str(t.value[0]), str(t.value[1])) for t in grp))

    for tok in tokens:
        if tok.kind == "quoted_phrase":
            phrase_val = str(tok.value)
            if tok.negated:
                if phrase_val not in ex_lit_phrases:
                    ex_lit_phrases.append(phrase_val)
            else:
                if phrase_val not in lit_phrases:
                    lit_phrases.append(phrase_val)
        elif tok.kind == "visual_exclude":
            vq_ex = str(tok.value).strip()
            if vq_ex and vq_ex not in ex_vis_queries:
                ex_vis_queries.append(vq_ex)
        elif tok.kind == "file_size":
            lo_b, hi_b = tok.value
            if lo_b is not None:
                min_sz = max(min_sz, int(lo_b)) if min_sz is not None else int(lo_b)
            if hi_b is not None:
                max_sz = min(max_sz, int(hi_b)) if max_sz is not None else int(hi_b)
        elif tok.kind == "person":
            pid = int(tok.value[0])
            if tok.negated:
                if pid not in ex_p_ids:
                    ex_p_ids.append(pid)
            elif id(tok) not in or_member_ids and pid not in p_ids:
                p_ids.append(pid)
        elif tok.kind == "tag":
            tid = int(tok.value[0])
            if tok.negated:
                if tid not in ex_t_ids:
                    ex_t_ids.append(tid)
            elif tid not in t_ids:
                t_ids.append(tid)
        elif tok.kind == "place":
            loc_t = (str(tok.value[0]), str(tok.value[1]), str(tok.value[2]))
            if tok.negated:
                if loc_t not in ex_locs:
                    ex_locs.append(loc_t)
            elif id(tok) not in or_member_ids and loc_t not in locs:
                locs.append(loc_t)
        elif tok.kind == "rating":
            if tok.negated:
                ex_ratings_acc.update(int(r) for r in tok.value)
            else:
                ratings_acc.update(int(r) for r in tok.value)
        elif tok.kind == "flag":
            if tok.negated:
                ex_flags_acc.add(int(tok.value))
            else:
                flag_flt = int(tok.value)
        elif tok.kind == "favourites":
            if tok.negated:
                ex_fav = True
            else:
                fav_only = True
        elif tok.kind == "best_shots":
            best_shots_flag = True
        elif tok.kind == "faces":
            if tok.negated:
                ex_has_faces_flag = True
            else:
                has_faces_flag = True
        elif tok.kind == "visual":
            if tok.negated:
                vq_ex = str(tok.value).strip()
                if vq_ex and vq_ex not in ex_vis_queries:
                    ex_vis_queries.append(vq_ex)
        elif tok.kind == "media_type":
            mt_v = str(tok.value)
            if tok.negated:
                if mt_v not in ex_media_tps:
                    ex_media_tps.append(mt_v)
            elif id(tok) not in or_member_ids:
                media_tp = mt_v
        elif tok.kind == "orientation":
            or_v = str(tok.value)
            if tok.negated:
                if or_v not in ex_orients:
                    ex_orients.append(or_v)
            else:
                orient_flt = or_v
        elif tok.kind == "year":
            d_year = int(tok.value)
        elif tok.kind == "month":
            d_month = int(tok.value)
        elif tok.kind == "month_year":
            d_year, d_month = int(tok.value[0]), int(tok.value[1])
        elif tok.kind == "date_range":
            v0, v1 = tok.value[0], tok.value[1]
            if tok.negated:
                if v0 is not None and v1 is not None:
                    ex_date_ranges.append((int(v0), int(v1)))
            else:
                if v0 is not None:
                    d_from = max(d_from, int(v0)) if d_from is not None else int(v0)
                if v1 is not None:
                    d_to = min(d_to, int(v1)) if d_to is not None else int(v1)
        elif tok.kind == "month_day_range":
            pair = (str(tok.value[0]), str(tok.value[1]))
            if tok.negated:
                if pair not in ex_md_ranges:
                    ex_md_ranges.append(pair)
            elif pair not in md_ranges:
                md_ranges.append(pair)
        elif tok.kind == "day_of_week":
            dow_acc.update(int(d) for d in tok.value)
        elif tok.kind == "lens_model":
            lm_v = str(tok.value)
            if tok.negated:
                if lm_v not in ex_lenses_acc:
                    ex_lenses_acc.append(lm_v)
            elif id(tok) not in or_member_ids and lm_v not in lenses_acc:
                lenses_acc.append(lm_v)
        elif tok.kind == "film_mode":
            fm_v = str(tok.value)
            if tok.negated:
                if fm_v not in ex_films_acc:
                    ex_films_acc.append(fm_v)
            elif id(tok) not in or_member_ids and fm_v not in films_acc:
                films_acc.append(fm_v)
        elif tok.kind == "camera_model":
            cm_v = str(tok.value)
            if tok.negated:
                if cm_v not in ex_cameras_acc:
                    ex_cameras_acc.append(cm_v)
            elif id(tok) not in or_member_ids and cm_v not in cameras_acc:
                cameras_acc.append(cm_v)
        elif tok.kind == "folder" and isinstance(tok.value, tuple) and len(tok.value) >= 2:
            fp = (str(tok.value[0]), str(tok.value[1]))
            if tok.negated:
                if fp not in ex_folders_acc:
                    ex_folders_acc.append(fp)
            elif id(tok) not in or_member_ids and fp not in folders_acc:
                folders_acc.append(fp)
        elif tok.kind == "iso":
            lo_v, hi_v = tok.value
            if lo_v is not None:
                min_iso = max(min_iso, int(lo_v)) if min_iso is not None else int(lo_v)
            if hi_v is not None:
                max_iso = min(max_iso, int(hi_v)) if max_iso is not None else int(hi_v)
        elif tok.kind == "aperture":
            lo_v, hi_v = tok.value
            if lo_v is not None:
                min_aperture = max(min_aperture, float(lo_v)) if min_aperture is not None else float(lo_v)
            if hi_v is not None:
                max_aperture = min(max_aperture, float(hi_v)) if max_aperture is not None else float(hi_v)
        elif tok.kind == "focal_length":
            lo_v, hi_v = tok.value
            if lo_v is not None:
                min_focal_mm = max(min_focal_mm, float(lo_v)) if min_focal_mm is not None else float(lo_v)
            if hi_v is not None:
                max_focal_mm = min(max_focal_mm, float(hi_v)) if max_focal_mm is not None else float(hi_v)
        elif tok.kind == "megapixels":
            lo_v, hi_v = tok.value
            if lo_v is not None:
                min_megapixels = max(min_megapixels, float(lo_v)) if min_megapixels is not None else float(lo_v)
            if hi_v is not None:
                max_megapixels = min(max_megapixels, float(hi_v)) if max_megapixels is not None else float(hi_v)

    return ParsedSearchQuery(
        raw_text=raw,
        text_only=False,
        tokens=tuple(tokens),
        visual_query=visual_query,
        literal_fts_query=literal_fts_query,
        person_ids=tuple(p_ids),
        tag_ids=tuple(t_ids),
        locations=tuple(locs),
        ratings=tuple(sorted(ratings_acc)),
        flag_filter=flag_flt,
        favourites_only=fav_only,
        media_type=media_tp,
        orientation_filter=orient_flt,
        date_year=d_year,
        date_month=d_month,
        date_from=d_from,
        date_to=d_to,
        month_day_ranges=tuple(md_ranges),
        exclude_month_day_ranges=tuple(ex_md_ranges),
        exclude_date_ranges=tuple(ex_date_ranges),
        days_of_week=tuple(sorted(dow_acc)),
        visual_tag_matches=tuple(vis_tag_matches),
        literal_phrases=tuple(lit_phrases),
        exclude_literal_phrases=tuple(ex_lit_phrases),
        exclude_person_ids=tuple(ex_p_ids),
        exclude_tag_ids=tuple(ex_t_ids),
        exclude_places=tuple(ex_locs),
        exclude_media_types=tuple(ex_media_tps),
        exclude_orientations=tuple(ex_orients),
        exclude_flags=tuple(sorted(ex_flags_acc)),
        exclude_favourites=ex_fav,
        exclude_ratings=tuple(sorted(ex_ratings_acc)),
        person_or_groups=tuple(person_or_grps),
        place_or_groups=tuple(place_or_grps),
        media_type_or_groups=tuple(media_or_grps),
        visual_or_groups=tuple(visual_or_groups_list),
        exclude_visual_queries=tuple(ex_vis_queries),
        lens_models=tuple(lenses_acc),
        exclude_lens_models=tuple(ex_lenses_acc),
        lens_or_groups=tuple(lens_or_grps),
        film_modes=tuple(films_acc),
        exclude_film_modes=tuple(ex_films_acc),
        film_mode_or_groups=tuple(film_or_grps),
        camera_models=tuple(cameras_acc),
        exclude_camera_models=tuple(ex_cameras_acc),
        camera_or_groups=tuple(camera_or_grps),
        folder_filters=tuple(folders_acc),
        exclude_folder_filters=tuple(ex_folders_acc),
        folder_or_groups=tuple(folder_or_grps),
        min_iso=min_iso,
        max_iso=max_iso,
        min_aperture=min_aperture,
        max_aperture=max_aperture,
        min_focal_mm=min_focal_mm,
        max_focal_mm=max_focal_mm,
        min_megapixels=min_megapixels,
        max_megapixels=max_megapixels,
        min_size_bytes=min_sz,
        max_size_bytes=max_sz,
        or_after_keys=tuple(or_after_keys),
        best_shots=best_shots_flag,
        has_faces=has_faces_flag,
        exclude_has_faces=ex_has_faces_flag,
    )


def merge_parsed_query_into_spec(
    base_spec: FilterQuerySpec,
    parsed: ParsedSearchQuery,
    *,
    stage1_text: bool = True,
) -> FilterQuerySpec:
    """
    Combine parsed search constraints via AND with `base_spec` without mutating `base_spec`
    or any active UI filter state.
    """
    changes: dict[str, Any] = {}
    if parsed.person_ids:
        merged_p = list(base_spec.person_ids)
        for pid in parsed.person_ids:
            if pid not in merged_p:
                merged_p.append(pid)
        changes["person_ids"] = tuple(merged_p)
        changes["person_boolean_mode"] = "AND"

    if parsed.tag_ids:
        merged_t = list(base_spec.include_tag_ids)
        for tid in parsed.tag_ids:
            if tid not in merged_t:
                merged_t.append(tid)
        changes["include_tag_ids"] = tuple(merged_t)
        changes["tag_boolean_mode"] = "AND"

    if parsed.exclude_tag_ids:
        merged_et = list(getattr(base_spec, "exclude_tag_ids", ()) or ())
        for tid in parsed.exclude_tag_ids:
            if tid not in merged_et:
                merged_et.append(tid)
        changes["exclude_tag_ids"] = tuple(merged_et)

    if parsed.locations:
        merged_l = list(base_spec.locations)
        for loc in parsed.locations:
            if loc not in merged_l:
                merged_l.append(loc)
        changes["locations"] = tuple(merged_l)

    if parsed.ratings:
        if base_spec.ratings:
            inter = tuple(sorted(set(base_spec.ratings) & set(parsed.ratings)))
            changes["ratings"] = inter if inter else (-1,)
        else:
            changes["ratings"] = parsed.ratings

    if parsed.flag_filter is not None:
        changes["flag_filter"] = parsed.flag_filter

    if parsed.favourites_only:
        changes["favourites_only"] = True

    if parsed.best_shots:
        changes["best_shots"] = True
    if getattr(parsed, "has_faces", False):
        changes["has_faces"] = True
    if getattr(parsed, "exclude_has_faces", False):
        changes["exclude_has_faces"] = True

    if parsed.media_type is not None:
        changes["media_type"] = parsed.media_type

    if parsed.orientation_filter is not None:
        changes["orientation_filter"] = parsed.orientation_filter

    if parsed.date_year is not None:
        changes["date_year"] = parsed.date_year
    if parsed.date_month is not None:
        changes["date_month"] = parsed.date_month
    if parsed.date_from is not None:
        lo = max(base_spec.date_from, parsed.date_from) if base_spec.date_from is not None else parsed.date_from
        changes["date_from"] = lo
    if parsed.date_to is not None:
        hi = min(base_spec.date_to, parsed.date_to) if base_spec.date_to is not None else parsed.date_to
        changes["date_to"] = hi
    if parsed.days_of_week:
        base_dow = tuple(getattr(base_spec, "days_of_week", ()) or ())
        if base_dow:
            inter_dow = tuple(sorted(set(base_dow) & set(parsed.days_of_week)))
            changes["days_of_week"] = inter_dow if inter_dow else (-1,)
        else:
            changes["days_of_week"] = parsed.days_of_week

    # v0.30.0 Part 2: Exclusions, OR-groups, literal phrases, and file size bounds
    if parsed.literal_phrases:
        changes["literal_phrases"] = parsed.literal_phrases
    if parsed.exclude_literal_phrases:
        changes["exclude_literal_phrases"] = parsed.exclude_literal_phrases
    if parsed.exclude_person_ids:
        changes["exclude_person_ids"] = parsed.exclude_person_ids
    if parsed.exclude_places:
        changes["exclude_places"] = parsed.exclude_places
    if parsed.exclude_media_types:
        changes["exclude_media_types"] = parsed.exclude_media_types
    if parsed.exclude_orientations:
        changes["exclude_orientations"] = parsed.exclude_orientations
    if parsed.exclude_flags:
        changes["exclude_flags"] = parsed.exclude_flags
    if parsed.exclude_favourites:
        changes["exclude_favourites"] = True
    if parsed.exclude_ratings:
        changes["exclude_ratings"] = parsed.exclude_ratings
    if parsed.person_or_groups:
        changes["person_or_groups"] = parsed.person_or_groups
    if parsed.place_or_groups:
        changes["place_or_groups"] = parsed.place_or_groups
    if parsed.media_type_or_groups:
        changes["media_type_or_groups"] = parsed.media_type_or_groups
    if parsed.lens_models:
        changes["lens_models"] = parsed.lens_models
    if parsed.exclude_lens_models:
        changes["exclude_lens_models"] = parsed.exclude_lens_models
    if parsed.lens_or_groups:
        changes["lens_or_groups"] = parsed.lens_or_groups
    if parsed.film_modes:
        changes["film_modes"] = parsed.film_modes
    if parsed.exclude_film_modes:
        changes["exclude_film_modes"] = parsed.exclude_film_modes
    if parsed.film_mode_or_groups:
        changes["film_mode_or_groups"] = parsed.film_mode_or_groups
    if parsed.camera_models:
        changes["search_camera_models"] = parsed.camera_models
    if parsed.exclude_camera_models:
        changes["exclude_camera_models"] = parsed.exclude_camera_models
    if parsed.camera_or_groups:
        changes["camera_or_groups"] = parsed.camera_or_groups
    if parsed.folder_filters:
        changes["folder_filters"] = parsed.folder_filters
    if parsed.exclude_folder_filters:
        changes["exclude_folder_filters"] = parsed.exclude_folder_filters
    if parsed.folder_or_groups:
        changes["folder_or_groups"] = parsed.folder_or_groups
    for _k in ("month_day_ranges", "exclude_month_day_ranges", "exclude_date_ranges", "min_iso", "max_iso", "min_aperture", "max_aperture", "min_focal_mm", "max_focal_mm", "min_megapixels", "max_megapixels"):
        _v = getattr(parsed, _k, None)
        if _v is not None:
            changes[_k] = _v
    if parsed.min_size_bytes is not None:
        changes["min_size_bytes"] = parsed.min_size_bytes
    if parsed.max_size_bytes is not None:
        changes["max_size_bytes"] = parsed.max_size_bytes

    if stage1_text:
        changes["search_text"] = parsed.literal_fts_query if not parsed.text_only else parsed.raw_text.strip()
    else:
        changes["search_text"] = ""

    return replace(base_spec, **changes)
