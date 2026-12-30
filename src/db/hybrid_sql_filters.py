"""
SQL WHERE-clause builder for v0.30.0 Hybrid Search v2 extensions.

Handles structured exclusions (`NOT`), structured `OR` groups, exact quoted
literal phrases, open-ended `date_from`/`date_to` bounds, and byte-level
file size bounds while keeping `src/db/repository.py` concise.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import calendar
import re
from typing import Any, Sequence


@dataclass(frozen=True, slots=True)
class HybridFilterSpecMixin:
    """v0.30.0 Part 2 hybrid search filter fields mixed into FilterQuerySpec."""

    literal_phrases: tuple[str, ...] = ()
    exclude_literal_phrases: tuple[str, ...] = ()
    exclude_person_ids: tuple[int, ...] = ()
    exclude_places: tuple[tuple[str, str, str], ...] = ()
    exclude_media_types: tuple[str, ...] = ()
    exclude_orientations: tuple[str, ...] = ()
    exclude_flags: tuple[int, ...] = ()
    exclude_favourites: bool = False
    exclude_ratings: tuple[int, ...] = ()
    person_or_groups: tuple[tuple[int, ...], ...] = ()
    place_or_groups: tuple[tuple[tuple[str, str, str], ...], ...] = ()
    media_type_or_groups: tuple[tuple[str, ...], ...] = ()
    lens_models: tuple[str, ...] = ()
    exclude_lens_models: tuple[str, ...] = ()
    lens_or_groups: tuple[tuple[str, ...], ...] = ()
    film_modes: tuple[str, ...] = ()
    exclude_film_modes: tuple[str, ...] = ()
    film_mode_or_groups: tuple[tuple[str, ...], ...] = ()
    search_camera_models: tuple[str, ...] = ()
    exclude_camera_models: tuple[str, ...] = ()
    camera_or_groups: tuple[tuple[str, ...], ...] = ()
    folder_filters: tuple[tuple[str, str], ...] = ()
    exclude_folder_filters: tuple[tuple[str, str], ...] = ()
    folder_or_groups: tuple[tuple[tuple[str, str], ...], ...] = ()
    lens_filter: str | None = None
    film_mode_filter: str | None = None
    month_day_ranges: tuple[tuple[str, str], ...] = ()
    exclude_month_day_ranges: tuple[tuple[str, str], ...] = ()
    exclude_date_ranges: tuple[tuple[int, int], ...] = ()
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
    best_shots: bool = False
    has_faces: bool = False
    exclude_has_faces: bool = False

_UK_ALIASES_MAP: dict[str, tuple[str, str]] = {
    "England": ("ENG", "ENGLAND"),
    "Wales": ("WLS", "WALES"),
    "Scotland": ("SCT", "SCOTLAND"),
    "Northern Ireland": ("NIR", "NORTHERN IRELAND"),
}


def _place_tuple_clause(
    loc_c: str,
    loc_s: str,
    loc_ci: str,
    params: list[Any],
) -> str | None:
    sub: list[str] = []
    if loc_c:
        sub.append("TRIM(COALESCE(m.location_country, '')) = ?")
        params.append(loc_c)
    if loc_s:
        if loc_c in ("United Kingdom", "GB", "UK") and loc_s in _UK_ALIASES_MAP:
            sub.append("UPPER(TRIM(COALESCE(m.location_state, ''))) IN (?, ?)")
            params.extend(_UK_ALIASES_MAP[loc_s])
        else:
            sub.append("TRIM(COALESCE(m.location_state, '')) = ?")
            params.append(loc_s)
    if loc_ci:
        sub.append("TRIM(COALESCE(m.location_city, '')) = ?")
        params.append(loc_ci)
    return f"({' AND '.join(sub)})" if sub else None


def _media_type_clause(
    mt: str,
    spec: Any,
    raw_extensions: Sequence[str],
) -> str | None:
    if mt == "image":
        raw_cl = " OR ".join(f"m.filename LIKE '%.{ext}'" for ext in raw_extensions)
        return f"(m.is_video = 0 AND NOT ({raw_cl}))"
    if mt == "video":
        return "m.is_video = 1"
    if mt == "raw":
        raw_cl = " OR ".join(f"m.filename LIKE '%.{ext}'" for ext in raw_extensions)
        return f"(m.is_video = 0 AND ({raw_cl}))"
    if mt == "motion":
        return "(m.is_video = 0 AND COALESCE(m.is_live_photo, 0) = 1)"
    if mt == "hdr":
        return "(m.is_video = 0 AND COALESCE(m.is_hdr, 0) = 1)"
    if mt in ("docs_screenshots", "documents", "screenshots"):
        from src.core.screenshot_detector import screenshot_doc_sql_clause

        mt_mode = "all" if mt == "docs_screenshots" else mt
        return screenshot_doc_sql_clause(
            "m",
            include=True,
            mode=mt_mode,
            pixel_media_ids=getattr(spec, "screenshot_pixel_ids", ()),
            extra_media_ids=getattr(spec, "screenshot_boost_ids", ()),
            doc_boost_ids=getattr(spec, "doc_boost_ids", ()),
            screenshot_boost_ids=getattr(spec, "screenshot_only_boost_ids", ()),
        )
    return None


def _camera_match_clause(val: str, params: list[Any]) -> str:
    """Match m.camera_model, m.camera_make, or formatted 'Make Model' case-insensitively."""
    s = str(val).strip()
    params.extend([s, s, s])
    return (
        "(LOWER(TRIM(COALESCE(m.camera_model, ''))) = LOWER(TRIM(?)) "
        "OR LOWER(TRIM(COALESCE(m.camera_make, ''))) = LOWER(TRIM(?)) "
        "OR INSTR(LOWER(TRIM(COALESCE(m.camera_make, '') || ' ' || COALESCE(m.camera_model, ''))), LOWER(TRIM(?))) > 0)"
    )


def _folder_name_clause(mode: str, val: str, params: list[Any]) -> str | None:
    """Match a photo's direct leaf folder name (never ancestor paths or subfolders)."""
    s = str(val or "").strip()
    if not s:
        return None
    if mode == "exact":
        params.append(s)
        return "m.folder_id IN (SELECT _f.id FROM folders _f WHERE LOWER(TRIM(COALESCE(_f.name, ''))) = LOWER(TRIM(?)))"
    params.append(f"%{_escape_like_term(s.lower())}%")
    return "m.folder_id IN (SELECT _f.id FROM folders _f WHERE LOWER(COALESCE(_f.name, '')) LIKE ? ESCAPE '\\')"


def _escape_like_term(val: str) -> str:
    """Escape SQL LIKE wildcards using backslash as escape character."""
    return val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _phrase_match_clause(phrase: str, params: list[Any]) -> str:
    like_pat = f"%{_escape_like_term(phrase.lower())}%"
    params.extend([like_pat] * 14)
    return (
        "(LOWER(COALESCE(m.filename, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.caption, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.ocr_text, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.location_name, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.location_city, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.location_state, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.location_country, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(TRIM(COALESCE(m.camera_make, '') || ' ' || COALESCE(m.camera_model, ''))) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.lens_model, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.film_mode, '')) LIKE ? ESCAPE '\\' "
        "OR LOWER(COALESCE(m.author, '')) LIKE ? ESCAPE '\\' "
        "OR EXISTS (SELECT 1 FROM folders _f WHERE _f.id = m.folder_id AND LOWER(COALESCE(_f.name, '')) LIKE ? ESCAPE '\\') "
        "OR EXISTS (SELECT 1 FROM media_tags mt JOIN tags t ON t.id = mt.tag_id "
        "WHERE mt.media_id = m.id AND LOWER(t.name) LIKE ? ESCAPE '\\') "
        "OR EXISTS (SELECT 1 FROM media_people mp JOIN people p ON mp.person_id = p.id "
        "WHERE mp.media_id = m.id AND mp.state = 1 AND LOWER(p.name) LIKE ? ESCAPE '\\'))"
    )


def build_literal_term_sql(term: str, *, fts_query: str | None = None) -> tuple[str, list[Any]]:
    """Build SQL predicate for one literal search term across all indexed human-readable metadata."""
    like_val = f"%{_escape_like_term(term)}%"
    if fts_query:
        ocr_pred = "m.id IN (SELECT media_id FROM media_ocr_fts WHERE media_ocr_fts MATCH ?)"
        ocr_param: Any = fts_query
    else:
        ocr_pred = "COALESCE(m.ocr_text, '') LIKE ? ESCAPE '\\' COLLATE NOCASE"
        ocr_param = like_val
    atom = (
        "(m.filename LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR m.caption LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR m.location_name LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.location_city, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.location_state, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.location_country, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR (COALESCE(m.camera_make, '') || ' ' || COALESCE(m.camera_model, '')) LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.lens_model, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.film_mode, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR COALESCE(m.author, '') LIKE ? ESCAPE '\\' COLLATE NOCASE "
        "OR m.folder_id IN (SELECT _f.id FROM folders _f WHERE COALESCE(_f.name, '') LIKE ? ESCAPE '\\' COLLATE NOCASE) "
        f"OR {ocr_pred} "
        "OR m.id IN (SELECT mt.media_id FROM media_tags mt JOIN tags t ON mt.tag_id = t.id "
        "WHERE t.name LIKE ? ESCAPE '\\' COLLATE NOCASE) "
        "OR m.id IN (SELECT mp.media_id FROM media_people mp JOIN people p ON mp.person_id = p.id "
        "WHERE mp.state = 1 AND p.name LIKE ? ESCAPE '\\' COLLATE NOCASE))"
    )
    p_list = [like_val] * 11 + [ocr_param, like_val, like_val]
    return atom, p_list


def append_hybrid_sql_filters(
    spec: Any,
    where_clauses: list[str],
    params: list[Any],
    raw_extensions: Sequence[str],
) -> None:
    """Append v0.30.0 Part 2 hybrid search filters to `where_clauses` and `params`."""
    # Open-ended date bounds (e.g. "before 2020", "after 2023")
    d_from = getattr(spec, "date_from", None)
    d_to = getattr(spec, "date_to", None)
    if d_from is not None and d_to is None:
        where_clauses.append("(COALESCE(m.date_taken, m.mtime, 0) != 0 AND COALESCE(m.date_taken, m.mtime, 0) >= ?)")
        params.append(int(d_from))
    elif d_to is not None and d_from is None:
        where_clauses.append("(COALESCE(m.date_taken, m.mtime, 0) != 0 AND COALESCE(m.date_taken, m.mtime, 0) <= ?)")
        params.append(int(d_to))

    # File size bounds (bytes)
    min_sz = getattr(spec, "min_size_bytes", None)
    max_sz = getattr(spec, "max_size_bytes", None)
    if min_sz is not None:
        where_clauses.append("COALESCE(m.size, 0) >= ?")
        params.append(int(min_sz))
    if max_sz is not None:
        where_clauses.append("COALESCE(m.size, 0) <= ?")
        params.append(int(max_sz))

    # Structured exclusions
    ex_people = tuple(getattr(spec, "exclude_person_ids", ()) or ())
    if ex_people:
        ph = ",".join("?" for _ in ex_people)
        where_clauses.append(
            f"NOT EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND mp.person_id IN ({ph}) AND mp.state = 1)"
        )
        params.extend(int(p) for p in ex_people)

    for loc_c, loc_s, loc_ci in getattr(spec, "exclude_places", ()) or ():
        cl = _place_tuple_clause(
            (loc_c or "").strip(),
            (loc_s or "").strip(),
            (loc_ci or "").strip(),
            params,
        )
        if cl:
            where_clauses.append(f"NOT {cl}")

    for mt in getattr(spec, "exclude_media_types", ()) or ():
        cl = _media_type_clause(str(mt), spec, raw_extensions)
        if cl:
            where_clauses.append(f"NOT {cl}")

    dims_ok = "(COALESCE(m.width, 0) > 0 AND COALESCE(m.height, 0) > 0)"
    for ori in getattr(spec, "exclude_orientations", ()) or ():
        if ori == "landscape":
            where_clauses.append(f"({dims_ok} AND NOT (m.width > m.height))")
        elif ori == "portrait":
            where_clauses.append(f"({dims_ok} AND NOT (m.height > m.width))")
        elif ori == "panorama":
            where_clauses.append(f"({dims_ok} AND NOT (CAST(m.width AS REAL) >= CAST(m.height AS REAL) * 2.0))")

    if getattr(spec, "has_faces", False):
        where_clauses.append(
            "EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND COALESCE(mp.state, 0) IN (0, 1))"
        )
    if getattr(spec, "exclude_has_faces", False):
        where_clauses.append(
            "NOT EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND COALESCE(mp.state, 0) IN (0, 1))"
        )

    for fl in getattr(spec, "exclude_flags", ()) or ():
        if int(fl) == -1:
            where_clauses.append("COALESCE(m.is_rejected, 0) = 0")
        elif int(fl) == 1:
            where_clauses.append("COALESCE(m.flag, 0) != 1")
        elif int(fl) == 0:
            where_clauses.append("(COALESCE(m.flag, 0) != 0 OR COALESCE(m.is_rejected, 0) != 0)")

    if getattr(spec, "exclude_favourites", False):
        where_clauses.append("COALESCE(m.is_favourite, 0) = 0")

    ex_ratings = tuple(getattr(spec, "exclude_ratings", ()) or ())
    if ex_ratings:
        ph = ",".join("?" for _ in ex_ratings)
        where_clauses.append(f"COALESCE(m.rating, 0) NOT IN ({ph})")
        params.extend(int(r) for r in ex_ratings)

    # Structured OR groups
    for grp in getattr(spec, "person_or_groups", ()) or ():
        if grp:
            ph = ",".join("?" for _ in grp)
            where_clauses.append(
                f"EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND mp.person_id IN ({ph}) AND mp.state = 1)"
            )
            params.extend(int(p) for p in grp)

    for grp in getattr(spec, "place_or_groups", ()) or ():
        or_parts: list[str] = []
        for loc_c, loc_s, loc_ci in grp:
            cl = _place_tuple_clause(
                (loc_c or "").strip(),
                (loc_s or "").strip(),
                (loc_ci or "").strip(),
                params,
            )
            if cl:
                or_parts.append(cl)
        if or_parts:
            where_clauses.append(f"({' OR '.join(or_parts)})")

    for grp in getattr(spec, "media_type_or_groups", ()) or ():
        or_parts = []
        for mt in grp:
            cl = _media_type_clause(str(mt), spec, raw_extensions)
            if cl:
                or_parts.append(cl)
        if or_parts:
            where_clauses.append(f"({' OR '.join(or_parts)})")

    # Exact quoted literal phrases (AND-ed) and negated quoted phrases
    for ph_txt in getattr(spec, "literal_phrases", ()) or ():
        s = str(ph_txt).strip()
        if s:
            where_clauses.append(_phrase_match_clause(s, params))

    for ph_txt in getattr(spec, "exclude_literal_phrases", ()) or ():
        s = str(ph_txt).strip()
        if s:
            where_clauses.append(f"NOT {_phrase_match_clause(s, params)}")

    # v0.30.0 Part 3: Lens & Film / Profile facet and hybrid search filters
    lf = str(getattr(spec, "lens_filter", "") or "").strip()
    if lf:
        where_clauses.append("LOWER(TRIM(COALESCE(m.lens_model, ''))) = LOWER(TRIM(?))")
        params.append(lf)

    ff = str(getattr(spec, "film_mode_filter", "") or "").strip()
    if ff:
        where_clauses.append("LOWER(TRIM(COALESCE(m.film_mode, ''))) = LOWER(TRIM(?))")
        params.append(ff)

    for lm in getattr(spec, "lens_models", ()) or ():
        s = str(lm).strip()
        if s:
            where_clauses.append("LOWER(TRIM(COALESCE(m.lens_model, ''))) = LOWER(TRIM(?))")
            params.append(s)

    for lm in getattr(spec, "exclude_lens_models", ()) or ():
        s = str(lm).strip()
        if s:
            where_clauses.append("LOWER(TRIM(COALESCE(m.lens_model, ''))) != LOWER(TRIM(?))")
            params.append(s)

    for grp in getattr(spec, "lens_or_groups", ()) or ():
        vals = [str(v).strip() for v in grp if str(v).strip()]
        if vals:
            ph = ",".join("LOWER(TRIM(?))" for _ in vals)
            where_clauses.append(f"LOWER(TRIM(COALESCE(m.lens_model, ''))) IN ({ph})")
            params.extend(vals)

    for fm in getattr(spec, "film_modes", ()) or ():
        s = str(fm).strip()
        if s:
            where_clauses.append("LOWER(TRIM(COALESCE(m.film_mode, ''))) = LOWER(TRIM(?))")
            params.append(s)

    for fm in getattr(spec, "exclude_film_modes", ()) or ():
        s = str(fm).strip()
        if s:
            where_clauses.append("LOWER(TRIM(COALESCE(m.film_mode, ''))) != LOWER(TRIM(?))")
            params.append(s)

    for grp in getattr(spec, "film_mode_or_groups", ()) or ():
        vals = [str(v).strip() for v in grp if str(v).strip()]
        if vals:
            ph = ",".join("LOWER(TRIM(?))" for _ in vals)
            where_clauses.append(f"LOWER(TRIM(COALESCE(m.film_mode, ''))) IN ({ph})")
            params.extend(vals)

    for cm in getattr(spec, "search_camera_models", ()) or ():
        s = str(cm).strip()
        if s:
            where_clauses.append(_camera_match_clause(s, params))

    for cm in getattr(spec, "exclude_camera_models", ()) or ():
        s = str(cm).strip()
        if s:
            where_clauses.append(f"NOT {_camera_match_clause(s, params)}")

    for grp in getattr(spec, "camera_or_groups", ()) or ():
        vals = [str(v).strip() for v in grp if str(v).strip()]
        if vals:
            sub = " OR ".join(_camera_match_clause(v, params) for v in vals)
            where_clauses.append(f"({sub})")

    for mode, fval in getattr(spec, "folder_filters", ()) or ():
        cl = _folder_name_clause(str(mode), str(fval), params)
        if cl:
            where_clauses.append(cl)

    for mode, fval in getattr(spec, "exclude_folder_filters", ()) or ():
        cl = _folder_name_clause(str(mode), str(fval), params)
        if cl:
            where_clauses.append(f"NOT ({cl})")

    for grp in getattr(spec, "folder_or_groups", ()) or ():
        or_parts = []
        for mode, fval in grp:
            cl = _folder_name_clause(str(mode), str(fval), params)
            if cl:
                or_parts.append(cl)
        if or_parts:
            where_clauses.append(f"({' OR '.join(or_parts)})")

    # Unit-anchored EXIF & Megapixel numeric bounds
    min_iso, max_iso = getattr(spec, "min_iso", None), getattr(spec, "max_iso", None)
    if min_iso is not None or max_iso is not None:
        where_clauses.append("m.iso IS NOT NULL AND m.iso > 0")
        if min_iso is not None:
            where_clauses.append("m.iso >= ?")
            params.append(int(min_iso))
        if max_iso is not None:
            where_clauses.append("m.iso <= ?")
            params.append(int(max_iso))

    min_ap, max_ap = getattr(spec, "min_aperture", None), getattr(spec, "max_aperture", None)
    if min_ap is not None or max_ap is not None:
        where_clauses.append("m.f_number IS NOT NULL AND m.f_number > 0")
        if min_ap is not None:
            where_clauses.append("m.f_number >= ?")
            params.append(float(min_ap))
        if max_ap is not None:
            where_clauses.append("m.f_number <= ?")
            params.append(float(max_ap))

    min_fl, max_fl = getattr(spec, "min_focal_mm", None), getattr(spec, "max_focal_mm", None)
    if min_fl is not None or max_fl is not None:
        fl_expr = "COALESCE(m.focal_length_35mm, m.focal_length)"
        where_clauses.append(f"({fl_expr} IS NOT NULL AND {fl_expr} > 0)")
        if min_fl is not None:
            where_clauses.append(f"{fl_expr} >= ?")
            params.append(float(min_fl))
        if max_fl is not None:
            where_clauses.append(f"{fl_expr} <= ?")
            params.append(float(max_fl))

    min_mp, max_mp = getattr(spec, "min_megapixels", None), getattr(spec, "max_megapixels", None)
    if min_mp is not None or max_mp is not None:
        mp_expr = "((CAST(COALESCE(m.width, 0) AS REAL) * CAST(COALESCE(m.height, 0) AS REAL)) / 1000000.0)"
        where_clauses.append("COALESCE(m.width, 0) > 0 AND COALESCE(m.height, 0) > 0")
        if min_mp is not None:
            where_clauses.append(f"{mp_expr} >= ?")
            params.append(float(min_mp))
        if max_mp is not None:
            where_clauses.append(f"{mp_expr} <= ?")
            params.append(float(max_mp))

    # Yearless month-day ranges & negated calendar date ranges
    ts_expr = "COALESCE(m.date_taken, m.mtime, 0)"
    md_expr = f"strftime('%m-%d', {ts_expr}, 'unixepoch')"
    for s_md, e_md in getattr(spec, "month_day_ranges", ()) or ():
        if s_md == e_md:
            where_clauses.append(f"({ts_expr} != 0 AND {md_expr} = ?)")
            params.append(str(s_md))
        elif s_md <= e_md:
            where_clauses.append(f"({ts_expr} != 0 AND {md_expr} BETWEEN ? AND ?)")
            params.extend([str(s_md), str(e_md)])
        else:
            where_clauses.append(f"({ts_expr} != 0 AND ({md_expr} >= ? OR {md_expr} <= ?))")
            params.extend([str(s_md), str(e_md)])

    for s_md, e_md in getattr(spec, "exclude_month_day_ranges", ()) or ():
        if s_md == e_md:
            where_clauses.append(f"NOT ({ts_expr} != 0 AND {md_expr} = ?)")
            params.append(str(s_md))
        elif s_md <= e_md:
            where_clauses.append(f"NOT ({ts_expr} != 0 AND {md_expr} BETWEEN ? AND ?)")
            params.extend([str(s_md), str(e_md)])
        else:
            where_clauses.append(f"NOT ({ts_expr} != 0 AND ({md_expr} >= ? OR {md_expr} <= ?))")
            params.extend([str(s_md), str(e_md)])

    for t0, t1 in getattr(spec, "exclude_date_ranges", ()) or ():
        where_clauses.append(f"NOT ({ts_expr} BETWEEN ? AND ?)")
        params.extend([int(t0), int(t1)])


def compile_smart_text_column_rule(
    alias: str,
    col: str,
    op: str,
    val_str: str,
) -> tuple[str, list[Any]] | None:
    """Compile Smart Album text/equality/emptiness rule for a media column (e.g. lens_model, film_mode)."""
    if op == "is_empty":
        return f"COALESCE(TRIM({alias}.{col}), '') = ''", []
    if op == "is_not_empty":
        return f"COALESCE(TRIM({alias}.{col}), '') != ''", []
    if not val_str:
        return None
    if op in ("equals", "eq", "is"):
        return f"LOWER(TRIM(COALESCE({alias}.{col}, ''))) = LOWER(?)", [val_str]
    if op in ("not_contains", "excludes"):
        return f"LOWER(COALESCE({alias}.{col}, '')) NOT LIKE LOWER(?) ESCAPE '\\'", [f"%{_escape_like_term(val_str)}%"]
    return f"LOWER(COALESCE({alias}.{col}, '')) LIKE LOWER(?) ESCAPE '\\'", [f"%{_escape_like_term(val_str)}%"]


def get_distinct_film_modes_db(conn: Any, priv_clause: str, limit: int = 200) -> list[str]:
    """Return distinct non-empty film_mode strings for Smart Album autocomplete."""
    rows = conn.execute(
        f"SELECT DISTINCT TRIM(m.film_mode) AS fm FROM media m "
        f"JOIN folders f ON f.id = m.folder_id "
        f"WHERE COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL "
        f"AND {priv_clause} AND TRIM(COALESCE(m.film_mode, '')) != '' "
        f"ORDER BY fm COLLATE NOCASE ASC LIMIT ?;",
        (int(limit),),
    ).fetchall()
    return [str(r[0]) for r in rows if str(r[0] or "").strip()]


def query_lens_counts_db(conn: Any, priv_clause: str) -> list[tuple[str, int]]:
    """Return `[(lens_model, count), ...]` sorted alphabetically for non-empty lenses."""
    rows = conn.execute(
        f"SELECT TRIM(m.lens_model) AS lens, COUNT(*) AS cnt "
        f"FROM media m JOIN folders f ON f.id = m.folder_id "
        f"WHERE COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL "
        f"AND {priv_clause} AND TRIM(COALESCE(m.lens_model, '')) != '' "
        f"GROUP BY LOWER(TRIM(m.lens_model)) ORDER BY lens COLLATE NOCASE ASC;"
    ).fetchall()
    return [(str(r[0]), int(r[1])) for r in rows if str(r[0] or "").strip()]


def query_film_mode_counts_db(conn: Any, priv_clause: str) -> list[tuple[str, int]]:
    """Return `[(film_mode, count), ...]` sorted alphabetically for non-empty film modes."""
    rows = conn.execute(
        f"SELECT TRIM(m.film_mode) AS fm, COUNT(*) AS cnt "
        f"FROM media m JOIN folders f ON f.id = m.folder_id "
        f"WHERE COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL "
        f"AND {priv_clause} AND TRIM(COALESCE(m.film_mode, '')) != '' "
        f"GROUP BY LOWER(TRIM(m.film_mode)) ORDER BY fm COLLATE NOCASE ASC;"
    ).fetchall()
    return [(str(r[0]), int(r[1])) for r in rows if str(r[0] or "").strip()]


def has_any_film_mode_db(conn: Any, priv_clause: str) -> bool:
    """Fast EXISTS-style check for at least one non-empty film_mode row."""
    row = conn.execute(
        f"SELECT 1 FROM media m JOIN folders f ON f.id = m.folder_id "
        f"WHERE m.film_mode IS NOT NULL AND m.film_mode != '' "
        f"AND COALESCE(m.is_missing, 0) = 0 AND m.live_companion_for_id IS NULL "
        f"AND {priv_clause} LIMIT 1;"
    ).fetchone()
    return row is not None


def get_cached_has_any_film_mode(repo: Any) -> bool:
    """Return cached `has_any_film_mode` boolean stored on `repo`."""
    cached = getattr(repo, "_has_any_film_mode_cache", None)
    if cached is not None:
        return bool(cached)
    res = has_any_film_mode_db(repo.engine.catalog_conn(), repo._private_folder_clause("f"))
    repo._has_any_film_mode_cache = res
    return res


def _resolve_relative_date_bounds(preset: str) -> tuple[int, int] | None:
    """Return inclusive local-calendar (start_ts, end_ts) for a relative date preset."""
    key = str(preset or "").strip().lower()
    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    one_sec = timedelta(seconds=1)
    if key == "today":
        s, e = today_start, today_start + timedelta(days=1) - one_sec
    elif key == "yesterday":
        s, e = today_start - timedelta(days=1), today_start - one_sec
    elif key == "this_week":
        s = today_start - timedelta(days=today_start.weekday())
        e = s + timedelta(days=7) - one_sec
    elif key == "last_7_days":
        s = today_start - timedelta(days=6)
        e = today_start + timedelta(days=1) - one_sec
    elif key == "last_30_days":
        s = today_start - timedelta(days=29)
        e = today_start + timedelta(days=1) - one_sec
    elif key == "last_90_days":
        s = today_start - timedelta(days=89)
        e = today_start + timedelta(days=1) - one_sec
    elif key == "this_month":
        last_day = calendar.monthrange(now.year, now.month)[1]
        s = today_start.replace(day=1)
        e = today_start.replace(day=last_day, hour=23, minute=59, second=59)
    elif key == "last_month":
        mo = now.month - 1 if now.month > 1 else 12
        yr = now.year if now.month > 1 else now.year - 1
        last_day = calendar.monthrange(yr, mo)[1]
        s = datetime(yr, mo, 1, 0, 0, 0)
        e = datetime(yr, mo, last_day, 23, 59, 59)
    elif key == "this_year":
        s = datetime(now.year, 1, 1, 0, 0, 0)
        e = datetime(now.year, 12, 31, 23, 59, 59)
    elif key == "last_year":
        s = datetime(now.year - 1, 1, 1, 0, 0, 0)
        e = datetime(now.year - 1, 12, 31, 23, 59, 59)
    else:
        return None
    return int(s.timestamp()), int(e.timestamp())


def compile_smart_date_rule(
    raw_field: str,
    op: str,
    val: Any,
    val_str: str,
    alias: str = "m",
    year_compiler: Any = None,
) -> tuple[str, list[Any]] | None:
    """Compile Smart Album ``date_taken``, ``date_added``, or ``date_modified`` rule into SQL."""
    is_modified = raw_field in ("date_modified", "mtime")
    is_added = raw_field in ("date_added", "added_at")
    if is_added:
        ts_expr = f"COALESCE({alias}.added_at, {alias}.mtime, 0)"
    elif is_modified:
        ts_expr = f"COALESCE({alias}.mtime, 0)"
    else:
        ts_expr = f"COALESCE({alias}.date_taken, {alias}.mtime, 0)"
    has_dt = f"({ts_expr} != 0)"
    d_expr = (
        f"date({ts_expr}, 'unixepoch', 'localtime')"
        if (is_added or is_modified)
        else f"date({ts_expr}, 'unixepoch')"
    )

    if op == "in_relative":
        bounds = _resolve_relative_date_bounds(val_str)
        if bounds is None:
            return None
        return f"({has_dt} AND {ts_expr} BETWEEN ? AND ?)", [bounds[0], bounds[1]]

    if op == "between":
        if isinstance(val, (list, tuple)) and len(val) >= 2:
            d1, d2 = str(val[0]).strip(), str(val[1]).strip()
        else:
            parts = [p.strip() for p in re.split(r"\s*(?:to|\.\.|,)\s*", val_str) if p.strip()]
            if len(parts) < 2:
                return None
            d1, d2 = parts[0], parts[1]
        if not d1 or not d2:
            return None
        return f"({has_dt} AND {d_expr} BETWEEN ? AND ?)", [min(d1, d2), max(d1, d2)]

    if not val_str:
        return None
    if not is_modified and not is_added and year_compiler is not None and re.fullmatch(r"\d{4}", val_str):
        return year_compiler({"field": "year", "op": op, "value": int(val_str)}, alias=alias)
    if op in ("gte", ">=", "after"):
        return f"({has_dt} AND {d_expr} >= ?)", [val_str]
    if op in ("lte", "<=", "before"):
        return f"({has_dt} AND {d_expr} <= ?)", [val_str]
    if op in ("neq", "!=", "is_not"):
        return f"({has_dt} AND {d_expr} != ?)", [val_str]
    return f"({has_dt} AND {d_expr} = ?)", [val_str]


def compile_smart_album_rule(
    op: str,
    val: Any,
    val_str: str,
    alias: str = "m",
) -> tuple[str, list[Any]] | None:
    """Compile Smart Album ``album`` rule into SQL against ``album_items`` / ``albums``."""
    if op == "is_empty":
        return f"NOT EXISTS (SELECT 1 FROM album_items ai WHERE ai.media_id = {alias}.id)", []
    if op == "is_not_empty":
        return f"EXISTS (SELECT 1 FROM album_items ai WHERE ai.media_id = {alias}.id)", []
    if not val_str:
        return None
    if isinstance(val, int) and not isinstance(val, bool):
        sub = f"SELECT 1 FROM album_items ai WHERE ai.media_id = {alias}.id AND ai.album_id = ?"
        param: Any = int(val)
    else:
        sub = (
            f"SELECT 1 FROM album_items ai JOIN albums a ON a.id = ai.album_id "
            f"WHERE ai.media_id = {alias}.id AND LOWER(a.name) = LOWER(?)"
        )
        param = val_str
    if op in ("not_in_album", "excludes", "not_includes"):
        return f"NOT EXISTS ({sub})", [param]
    return f"EXISTS ({sub})", [param]
