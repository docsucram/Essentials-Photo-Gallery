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
})


@dataclass(frozen=True, slots=True)
class CatalogEntityIndex:
    """In-memory lowercase lookup dictionaries built from catalog.db entities."""

    people: dict[str, tuple[int, str]]
    places: dict[str, tuple[str, str, str, str]]
    tags: dict[str, tuple[int, str]]
    first_name_people: dict[str, tuple[tuple[int, str], ...]] = field(default_factory=dict)
    tag_word_matches: dict[str, tuple[tuple[int, str], ...]] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> CatalogEntityIndex:
        return cls(people={}, places={}, tags={}, first_name_people={}, tag_word_matches={})


@dataclass(frozen=True, slots=True)
class ParsedToken:
    """One interpreted structured span or overridden literal token in a query."""

    key: str
    raw_text: str
    kind: str  # person | place | tag | rating | flag | favourites | media_type | orientation | year | month | month_year | date_range | literal | dismissed
    value: Any
    display: str
    start: int
    end: int
    alternatives: tuple[tuple[str, str], ...] = ()
    ambiguous: bool = False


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
    days_of_week: tuple[int, ...] = ()
    visual_tag_matches: tuple[tuple[int, str], ...] = ()

    @property
    def has_structured_tokens(self) -> bool:
        return any(t.kind not in ("literal", "dismissed") for t in self.tokens)


def build_catalog_entity_index(repo: CatalogRepository | None) -> CatalogEntityIndex:
    """Load confirmed People, Places, and Descriptive Tags from CatalogRepository."""
    if repo is None:
        return CatalogEntityIndex.empty()
    try:
        conn = repo.engine.catalog_conn()
        people: dict[str, tuple[int, str]] = {}
        first_fn_map: dict[str, list[tuple[int, str]]] = {}
        for row in conn.execute(
            "SELECT p.id, p.name, COALESCE(p.confirmed_count, 0) AS cnt FROM people p "
            "WHERE COALESCE(p.confirmed_count, 0) > 0 "
            "OR EXISTS (SELECT 1 FROM media_people mp WHERE mp.person_id = p.id AND mp.state = 1) "
            "ORDER BY cnt DESC, p.name ASC;"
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
        return CatalogEntityIndex(
            people=people,
            places=places,
            tags=tags,
            first_name_people={k: tuple(v) for k, v in first_fn_map.items()},
            tag_word_matches={},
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
    """Return local-time unix epoch bounds covering start_d 00:00:00 through end_d 23:59:59."""
    t0 = int(datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0).timestamp())
    t1 = int(datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59).timestamp())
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


def parse_hybrid_query(
    raw_text: str,
    entity_index: CatalogEntityIndex | None = None,
    overrides: Mapping[str, str] | None = None,
    text_only: bool = False,
    *,
    today: date | None = None,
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
        elif tok.kind == "literal":
            consumed_spans.append((tok.start, tok.end))
            kept_literal_spans.append((tok.start, tok.end))

    # --- Pass 1: Context-gated multi-word & deterministic rules ---
    # 1a. Year range (e.g. "2021-2024", "2021 to 2024")
    for m in re.finditer(r"\b((?:19|20)\d{2})\s*(?:-|–|to)\s*((?:19|20)\d{2})\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        y1, y2 = int(m.group(1)), int(m.group(2))
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, span_txt, s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "date_range", _year_ts_bounds(y1, y2), f"{min(y1, y2)}–{max(y1, y2)}", s, e))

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

    # 1e. Relative date phrases
    rel_patterns: tuple[tuple[str, str], ...] = (
        (r"\blast\s+month\b", "last_month"),
        (r"\bthis\s+month\b", "this_month"),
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

    # 1f. Ratings
    rating_patterns: tuple[tuple[str, bool], ...] = (
        (r">=\s*([1-5])\s*stars?", True),
        (r"([1-5])\s*\+\s*stars?", True),
        (r"\brated\s*(?:at\s+least\s+)?([1-5])\s*\+", True),
        (r"\brated\s+([1-5])(?:\s*stars?)?\b", False),
        (r"\b([1-5])\s*stars?\b", False),
    )
    for pat, is_min in rating_patterns:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            n_val = int(m.group(1))
            r_tuple = tuple(range(n_val, 6)) if is_min else (n_val,)
            disp = f"★ {n_val}+" if is_min else f"★ {n_val}"
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
            else:
                _add_token(ParsedToken(key, span_txt, "rating", r_tuple, disp, s, e))

    for m in re.finditer(r"\bunrated\b", raw, re.IGNORECASE):
        s, e = m.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = m.group(0)
        key = span_txt.lower()
        ov = _match_override(key, ov_map)
        if ov == "dismissed":
            _add_token(ParsedToken(key, span_txt, "dismissed", None, "Unrated", s, e), consume=True)
        elif ov == "literal":
            _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
        else:
            _add_token(ParsedToken(key, span_txt, "rating", (0,), "Unrated", s, e))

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
            span_txt = m.group(0)
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
            else:
                _add_token(ParsedToken(key, span_txt, knd, val, disp, s, e))

    # 1h. Media types & Orientation
    media_rules: tuple[tuple[str, str, str, str], ...] = (
        (r"\b(?:videos?|movies?|clips?)\b", "media_type", "video", "Videos"),
        (r"\braws?\b", "media_type", "raw", "RAW"),
        (r"\bscreenshots?\b", "media_type", "screenshots", "Screenshots"),
        (r"\b(?:documents?|docs?|receipts?)\b", "media_type", "documents", "Documents"),
        (r"\bpanoramas?\b", "orientation", "panorama", "Panorama"),
        (r"\bportrait\b", "orientation", "portrait", "Portrait"),
        (r"\blandscape\b", "orientation", "landscape", "Landscape"),
    )
    for pat, knd, val, disp in media_rules:
        for m in re.finditer(pat, raw, re.IGNORECASE):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            key = span_txt.lower()
            ov = _match_override(key, ov_map)
            if ov == "dismissed":
                _add_token(ParsedToken(key, span_txt, "dismissed", None, disp, s, e), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(key, span_txt, "literal", span_txt, span_txt, s, e), consume=False)
            else:
                _add_token(ParsedToken(key, span_txt, knd, val, disp, s, e))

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
    all_keys = sorted(
        set(idx.people.keys()) | set(idx.places.keys()) | set(idx.tags.keys()) | {k for k in _MONTH_NAME_MAP if k in ov_map},
        key=lambda k: (-len(k), k),
    )
    for dict_key in all_keys:
        if not dict_key:
            continue
        pat = re.compile(rf"(?<!\w){re.escape(dict_key)}(?!\w)", re.IGNORECASE)
        for m in pat.finditer(raw):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            alts_cands: list[tuple[str, str]] = []
            if dict_key in idx.people:
                alts_cands.append(("person", idx.people[dict_key][1]))
            if dict_key in idx.places:
                alts_cands.append(("place", idx.places[dict_key][3]))
            if dict_key in idx.tags:
                alts_cands.append(("tag", idx.tags[dict_key][1]))
            if dict_key in _MONTH_NAME_MAP:
                alts_cands.append(("month", calendar.month_name[_MONTH_NAME_MAP[dict_key]]))

            if not alts_cands:
                continue
            ov = _match_override(dict_key, ov_map)
            # Never auto-peel bare Months OR Descriptive Tags unless explicitly requested via override;
            # unambiguous People and Places still auto-peel cleanly.
            has_auto_entity = any(k in ("person", "place") for k, _ in alts_cands)
            if ov == "smart":
                continue
            if not has_auto_entity and ov not in ("month", "tag"):
                continue

            is_ambig = len(alts_cands) > 1
            if chosen_tag_only := (ov == "tag" and dict_key in idx.tags and not has_auto_entity):
                t_val = idx.tags[dict_key]
                tag_alts = (("tag", t_val[1]), ("smart", span_txt), ("literal", span_txt))
                _add_token(ParsedToken(dict_key, span_txt, "tag", t_val, t_val[1], s, e, tag_alts, True))
                continue

            full_alts = tuple(alts_cands + [("literal", span_txt)])

            if ov == "dismissed":
                _add_token(ParsedToken(dict_key, span_txt, "dismissed", None, span_txt, s, e, full_alts, is_ambig), consume=True)
                continue
            if ov == "literal":
                _add_token(ParsedToken(dict_key, span_txt, "literal", span_txt, span_txt, s, e, full_alts, is_ambig), consume=False)
                continue

            chosen_kind = ov if (ov and any(k == ov for k, _ in alts_cands)) else alts_cands[0][0]
            if chosen_kind == "person":
                val = idx.people[dict_key]
                _add_token(ParsedToken(dict_key, span_txt, "person", val, val[1], s, e, full_alts, is_ambig))
            elif chosen_kind == "place":
                val = idx.places[dict_key]
                _add_token(ParsedToken(dict_key, span_txt, "place", val, val[3], s, e, full_alts, is_ambig))
            elif chosen_kind == "tag":
                val = idx.tags[dict_key]
                _add_token(ParsedToken(dict_key, span_txt, "tag", val, val[1], s, e, full_alts, is_ambig))
            elif chosen_kind == "month":
                m_num = _MONTH_NAME_MAP[dict_key]
                _add_token(ParsedToken(dict_key, span_txt, "month", m_num, calendar.month_name[m_num], s, e, full_alts, is_ambig))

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
        pat = re.compile(rf"(?<!\w){re.escape(pref)}(?!\w)", re.IGNORECASE)
        for m in pat.finditer(raw):
            s, e = m.span()
            if _span_overlaps(s, e, consumed_spans):
                continue
            span_txt = m.group(0)
            cand_people = multi_prefix_people[pref]
            ov = _match_override(pref, ov_map)
            alts_p = [(f"person:{pid}", pname) for pid, pname in cand_people]
            alts_p.append(("literal", span_txt))
            full_alts = tuple(alts_p)
            is_ambig = len(cand_people) > 1
            if ov == "dismissed":
                _add_token(ParsedToken(pref, span_txt, "dismissed", None, span_txt, s, e, full_alts, True), consume=True)
            elif ov == "literal":
                _add_token(ParsedToken(pref, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            elif ov and ov.startswith("person:"):
                want_pid = int(ov.split(":", 1)[1])
                picked = next(((pid, pn) for pid, pn in cand_people if pid == want_pid), None)
                if picked is not None:
                    _add_token(ParsedToken(pref, span_txt, "person", picked, picked[1], s, e, full_alts, True))
                    continue
            else:
                best_p = cand_people[0]
                _add_token(ParsedToken(pref, span_txt, "person", best_p, best_p[1], s, e, full_alts, is_ambig))

    # --- Pass 2b: First-Name Matching Strictly for Confirmed People ---
    for wm in re.finditer(r"\b([A-Za-z][A-Za-z'-]{1,})\b", raw):
        s, e = wm.span()
        if _span_overlaps(s, e, consumed_spans):
            continue
        span_txt = wm.group(0)
        w_low = span_txt.lower()
        if w_low in _CONNECTING_STOPWORDS:
            continue

        cand_people = list(idx.first_name_people.get(w_low, ()))
        if not cand_people:
            continue

        ov = _match_override(w_low, ov_map)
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
            _add_token(ParsedToken(w_low, span_txt, "dismissed", None, span_txt, s, e, full_alts, True), consume=True)
            continue
        if ov == "literal":
            _add_token(ParsedToken(w_low, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            continue
        if ov and ov.startswith("person:"):
            want_pid = int(ov.split(":", 1)[1])
            picked = next(((pid, pn) for pid, pn in cand_people if pid == want_pid), None)
            if picked is not None:
                _add_token(ParsedToken(w_low, span_txt, "person", picked, picked[1], s, e, full_alts, True))
                continue
        if ov == "tag" and w_low in idx.tags:
            val_t = idx.tags[w_low]
            _add_token(ParsedToken(w_low, span_txt, "tag", val_t, val_t[1], s, e, full_alts, True))
            continue
        if ov == "place" and w_low in idx.places:
            val_p = idx.places[w_low]
            _add_token(ParsedToken(w_low, span_txt, "place", val_p, val_p[3], s, e, full_alts, True))
            continue
        if ov == "month" and w_low in _MONTH_NAME_MAP:
            m_num = _MONTH_NAME_MAP[w_low]
            _add_token(ParsedToken(w_low, span_txt, "month", m_num, calendar.month_name[m_num], s, e, full_alts, True))
            continue

        # Multi-person first-name + common visual noun guard: keep literal unless user chooses
        if len(cand_people) > 1 and w_low in _COMMON_VISUAL_NOUNS:
            _add_token(ParsedToken(w_low, span_txt, "literal", span_txt, span_txt, s, e, full_alts, True), consume=False)
            continue

        best_p = cand_people[0]
        is_ambig = (len(cand_people) > 1) or (w_low in idx.tags) or (w_low in idx.places) or (w_low in _MONTH_NAME_MAP)
        _add_token(ParsedToken(w_low, span_txt, "person", best_p, best_p[1], s, e, full_alts, bool(is_ambig)))

    # --- Pass 3: Residual Extraction (strip stopwords ONLY when adjacent to peeled tokens) ---
    peeled_spans = sorted((t.start, t.end) for t in tokens if t.kind not in ("literal", "dismissed"))
    all_word_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[^\s]+", raw)]

    # Classify each whitespace-delimited word as either peeled/dismissed, kept literal, or free word
    dismissed_spans = sorted((t.start, t.end) for t in tokens if t.kind == "dismissed")
    blocked_spans = sorted(peeled_spans + dismissed_spans)

    free_items: list[tuple[int, int, str, bool]] = []  # (s, e, clean_word, is_free)
    for ws, we, wtxt in all_word_spans:
        if _span_overlaps(ws, we, blocked_spans):
            # Mark gap item as non-free sentinel representing a peeled/dismissed anchor
            is_peeled = _span_overlaps(ws, we, peeled_spans)
            free_items.append((ws, we, wtxt, False if is_peeled else False))
        else:
            free_items.append((ws, we, wtxt, True))

    # Determine which indices in free_items are peeled anchors (adjacent stopwords get stripped)
    is_peeled_anchor = [_span_overlaps(ws, we, peeled_spans) for ws, we, _w, _f in free_items]
    strip_indices: set[int] = set()
    if peeled_spans:
        n_items = len(free_items)
        for anchor_idx, anchored in enumerate(is_peeled_anchor):
            if not anchored:
                continue
            # Walk left from anchor while words are connecting stopwords
            j = anchor_idx - 1
            while j >= 0 and free_items[j][3]:
                clean_w = re.sub(r"^[^\w]+|[^\w]+$", "", free_items[j][2]).lower()
                if clean_w in _CONNECTING_STOPWORDS and not _span_overlaps(free_items[j][0], free_items[j][1], kept_literal_spans):
                    strip_indices.add(j)
                    j -= 1
                else:
                    break
            # Walk right from anchor while words are connecting stopwords
            j = anchor_idx + 1
            while j < n_items and free_items[j][3]:
                clean_w = re.sub(r"^[^\w]+|[^\w]+$", "", free_items[j][2]).lower()
                if clean_w in _CONNECTING_STOPWORDS and not _span_overlaps(free_items[j][0], free_items[j][1], kept_literal_spans):
                    strip_indices.add(j)
                    j += 1
                else:
                    break

    residual_words = [
        free_items[i][2].strip()
        for i in range(len(free_items))
        if free_items[i][3] and i not in strip_indices
    ]
    visual_query = " ".join(w for w in residual_words if w).strip()
    literal_fts_query = visual_query

    # Collect optional Descriptive Tag matches within visual_query for one-click "Tag only" menu
    vis_tag_matches: list[tuple[int, str]] = []
    if visual_query and idx.tags:
        seen_tids: set[int] = set()
        for t_key in sorted(idx.tags.keys(), key=lambda k: (-len(k), k)):
            if not t_key:
                continue
            if re.search(rf"(?<!\w){re.escape(t_key)}(?!\w)", visual_query, re.IGNORECASE):
                tid, tname = idx.tags[t_key]
                if tid not in seen_tids:
                    seen_tids.add(tid)
                    vis_tag_matches.append((int(tid), str(tname)))

    # Aggregate structured constraints in appearance order
    tokens.sort(key=lambda t: t.start)
    p_ids: list[int] = []
    t_ids: list[int] = []
    locs: list[tuple[str, str, str]] = []
    ratings_acc: set[int] = set()
    flag_flt: int | None = None
    fav_only = False
    media_tp: str | None = None
    orient_flt: str | None = None
    d_year: int | None = None
    d_month: int | None = None
    d_from: int | None = None
    d_to: int | None = None
    dow_acc: set[int] = set()

    for tok in tokens:
        if tok.kind == "person":
            pid = int(tok.value[0])
            if pid not in p_ids:
                p_ids.append(pid)
        elif tok.kind == "tag":
            tid = int(tok.value[0])
            if tid not in t_ids:
                t_ids.append(tid)
        elif tok.kind == "place":
            loc_t = (str(tok.value[0]), str(tok.value[1]), str(tok.value[2]))
            if loc_t not in locs:
                locs.append(loc_t)
        elif tok.kind == "rating":
            ratings_acc.update(int(r) for r in tok.value)
        elif tok.kind == "flag":
            flag_flt = int(tok.value)
        elif tok.kind == "favourites":
            fav_only = True
        elif tok.kind == "media_type":
            media_tp = str(tok.value)
        elif tok.kind == "orientation":
            orient_flt = str(tok.value)
        elif tok.kind == "year":
            d_year = int(tok.value)
        elif tok.kind == "month":
            d_month = int(tok.value)
        elif tok.kind == "month_year":
            d_year, d_month = int(tok.value[0]), int(tok.value[1])
        elif tok.kind == "date_range":
            d_from, d_to = int(tok.value[0]), int(tok.value[1])
        elif tok.kind == "day_of_week":
            dow_acc.update(int(d) for d in tok.value)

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
        days_of_week=tuple(sorted(dow_acc)),
        visual_tag_matches=tuple(vis_tag_matches),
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

    if parsed.media_type is not None:
        changes["media_type"] = parsed.media_type

    if parsed.orientation_filter is not None:
        changes["orientation_filter"] = parsed.orientation_filter

    if parsed.date_year is not None:
        changes["date_year"] = parsed.date_year
    if parsed.date_month is not None:
        changes["date_month"] = parsed.date_month
    if parsed.date_from is not None and parsed.date_to is not None:
        lo = max(base_spec.date_from, parsed.date_from) if base_spec.date_from is not None else parsed.date_from
        hi = min(base_spec.date_to, parsed.date_to) if base_spec.date_to is not None else parsed.date_to
        changes["date_from"] = lo
        changes["date_to"] = hi
    if parsed.days_of_week:
        base_dow = tuple(getattr(base_spec, "days_of_week", ()) or ())
        if base_dow:
            inter_dow = tuple(sorted(set(base_dow) & set(parsed.days_of_week)))
            changes["days_of_week"] = inter_dow if inter_dow else (-1,)
        else:
            changes["days_of_week"] = parsed.days_of_week

    if stage1_text:
        changes["search_text"] = parsed.literal_fts_query if not parsed.text_only else parsed.raw_text.strip()
    else:
        changes["search_text"] = ""

    return replace(base_spec, **changes)
