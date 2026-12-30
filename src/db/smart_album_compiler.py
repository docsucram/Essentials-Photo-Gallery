"""
Pure SQL compiler for Boolean Smart Album rules across 17+ catalog dimensions.
Strictly Qt-free and cv2-free; zero imports from src.db.repository.
"""

from __future__ import annotations

import calendar
import datetime
import json
import re
from typing import Any


RAW_EXTENSIONS: tuple[str, ...] = (
    "raf", "cr2", "cr3", "crw", "nef", "nrw", "arw", "dng", "orf", "ori", "rw2", "rwl", "raw",
    "pef", "srw", "3fr", "mrw", "sr2", "srf", "x3f", "erf", "kdc", "dcr", "mos", "mef", "iiq", "gpr"
)

_EPOCH_UTC = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


def _epoch_to_datetime_utc(epoch: int) -> datetime.datetime:
    """Converts Unix epoch seconds (including negative pre-1970 timestamps on Windows) to UTC datetime."""
    return _EPOCH_UTC + datetime.timedelta(seconds=int(epoch))


def _compute_date_bounds_utc(
    year: int, month: int | None = None, day: int | None = None
) -> tuple[int, int]:
    """Computes inclusive [start_epoch, end_epoch] UTC bounds for indexed date_taken filtering."""
    if month is None:
        start_dt = datetime.datetime(year, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
        end_dt = datetime.datetime(year, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc)
    elif day is None:
        last_day = calendar.monthrange(year, month)[1]
        start_dt = datetime.datetime(year, month, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
        end_dt = datetime.datetime(year, month, last_day, 23, 59, 59, tzinfo=datetime.timezone.utc)
    else:
        start_dt = datetime.datetime(year, month, day, 0, 0, 0, tzinfo=datetime.timezone.utc)
        end_dt = datetime.datetime(year, month, day, 23, 59, 59, tzinfo=datetime.timezone.utc)
    return int((start_dt - _EPOCH_UTC).total_seconds()), int((end_dt - _EPOCH_UTC).total_seconds())


def _escape_like_term(val: str) -> str:
    """Escape SQL LIKE wildcards using backslash as escape character."""
    return val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_numeric_pair(val: Any) -> tuple[float, float] | None:
    """Parse a two-value range from list/tuple, dict, or comma/dash/range string."""
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        try:
            a, b = float(val[0]), float(val[1])
            return (min(a, b), max(a, b))
        except (TypeError, ValueError):
            return None
    if isinstance(val, dict):
        s_v = val.get("start", val.get("min"))
        e_v = val.get("end", val.get("max"))
        if s_v is not None and e_v is not None:
            try:
                a, b = float(s_v), float(e_v)
                return (min(a, b), max(a, b))
            except (TypeError, ValueError):
                return None
    txt = str(val or "").strip()
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:-|to|\.\.|,)\s*(-?\d+(?:\.\d+)?)\s*$", txt, re.I)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return (min(a, b), max(a, b))
    return None


def _parse_month_number(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, int) or str(val).strip().isdigit():
        num = int(str(val).strip())
        return num if 1 <= num <= 12 else None
    s = str(val).strip().lower()
    for m_idx in range(1, 13):
        if calendar.month_name[m_idx].lower() == s or calendar.month_abbr[m_idx].lower() == s:
            return m_idx
    return None


def _compile_numeric_expr_rule(
    expr: str, op: str, val: Any, scale: float = 1.0
) -> tuple[str, list[Any]] | None:
    """Shared compiler for numeric range dimensions (file_size_mb, megapixels)."""
    if op == "between":
        s_val = str(val or "").strip()
        o_lo, o_hi = s_val.startswith("<="), s_val.endswith("+")
        pair = _parse_numeric_pair(s_val.removeprefix("<=").rstrip("+") if (o_lo or o_hi) else val)
        if not pair:
            return None
        if o_lo or o_hi:
            return ("(1=1)", []) if (o_lo and o_hi) else ((f"({expr} <= ?)", [pair[1] * scale]) if o_lo else (f"({expr} >= ?)", [pair[0] * scale]))
        return f"({expr} BETWEEN ? AND ?)", [pair[0] * scale, pair[1] * scale]
    try:
        num = float(val) * scale
    except (TypeError, ValueError):
        return None
    if op in ("gte", ">="):
        return f"({expr} >= ?)", [num]
    if op in ("lte", "<="):
        return f"({expr} <= ?)", [num]
    if op in ("eq", "="):
        return f"({expr} = ?)", [num]
    return None


def _compile_single_smart_rule(
    rule: dict[str, Any], alias: str = "m"
) -> tuple[str, list[Any]] | None:
    """Compile a single {field, op, value} Smart Album rule row into parameterized SQL."""
    raw_field = str(rule.get("field") or "").strip().lower()
    op = str(rule.get("op") or "").strip().lower()
    val = rule.get("value")
    val_str = "" if val is None else str(val).strip()

    # 1. People (confirmed faces state = 1)
    if raw_field in ("people", "person"):
        if op == "is_empty":
            return f"NOT EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = {alias}.id AND mp.state = 1)", []
        if op == "is_not_empty":
            return f"EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = {alias}.id AND mp.state = 1)", []
        if not val_str:
            return None
        if isinstance(val, int) and not isinstance(val, bool):
            pred = "mp.person_id = ?"
            param: Any = int(val)
        else:
            pred = "LOWER(p.name) = LOWER(?)"
            param = val_str
        sub = (
            f"SELECT 1 FROM media_people mp JOIN people p ON p.id = mp.person_id "
            f"WHERE mp.media_id = {alias}.id AND mp.state = 1 AND {pred}"
        )
        if op in ("excludes", "not_includes", "does_not_include"):
            return f"NOT EXISTS ({sub})", [param]
        return f"EXISTS ({sub})", [param]

    # 2. Descriptive Tags (with tag_closure hierarchy)
    if raw_field in ("tag", "tags", "descriptive_tag"):
        if op == "is_empty":
            return f"NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = {alias}.id)", []
        if op == "is_not_empty":
            return f"EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = {alias}.id)", []
        if not val_str:
            return None
        sub = (
            f"SELECT 1 FROM media_tags mt "
            f"JOIN tag_closure tc ON tc.descendant_id = mt.tag_id "
            f"JOIN tags t ON t.id = tc.ancestor_id "
            f"WHERE mt.media_id = {alias}.id "
            f"AND (LOWER(t.name) = LOWER(?) OR LOWER(t.full_path) = LOWER(?))"
        )
        if op in ("excludes", "not_includes", "does_not_include"):
            return f"NOT EXISTS ({sub})", [val_str, val_str]
        return f"EXISTS ({sub})", [val_str, val_str]

    # 3. Geotag / Place
    if raw_field in ("place", "geotag", "location"):
        if op == "has_gps":
            return f"({alias}.lat IS NOT NULL AND {alias}.lon IS NOT NULL)", []
        if op == "no_gps":
            return f"({alias}.lat IS NULL OR {alias}.lon IS NULL)", []
        if not val_str:
            return None
        pat = f"%{_escape_like_term(val_str.lower())}%"
        loc_sql = (
            f"(LOWER(COALESCE({alias}.location_name, '')) LIKE ? ESCAPE '\\' "
            f"OR LOWER(COALESCE({alias}.location_country, '')) LIKE ? ESCAPE '\\' "
            f"OR LOWER(COALESCE({alias}.location_state, '')) LIKE ? ESCAPE '\\' "
            f"OR LOWER(COALESCE({alias}.location_city, '')) LIKE ? ESCAPE '\\')"
        )
        if op in ("not_contains", "excludes"):
            return f"NOT {loc_sql}", [pat, pat, pat, pat]
        return loc_sql, [pat, pat, pat, pat]

    # 4. Time of Day
    if raw_field in ("time_of_day", "time_taken"):
        has_dt = f"({alias}.date_taken IS NOT NULL AND {alias}.date_taken != 0)"
        hr_expr = f"CAST(strftime('%H', {alias}.date_taken, 'unixepoch') AS INTEGER)"
        if op == "between_hours":
            hours_txt = val_str
            m_hm = re.match(r"^\s*(\d{1,2})(?::\d{2})?\s*-\s*(\d{1,2})(?::\d{2})?\s*$", hours_txt)
            if m_hm:
                h1, h2 = int(m_hm.group(1)), int(m_hm.group(2))
            else:
                pair = _parse_numeric_pair(val)
                if not pair:
                    return None
                h1, h2 = int(pair[0]), int(pair[1])
            h1 = max(0, min(23, h1))
            h2 = max(0, min(23, h2))
            if h1 <= h2:
                return f"({has_dt} AND {hr_expr} BETWEEN ? AND ?)", [h1, h2]
            return f"({has_dt} AND ({hr_expr} >= ? OR {hr_expr} <= ?))", [h1, h2]
        preset = val_str.lower()
        if "morning" in preset:
            return f"({has_dt} AND {hr_expr} BETWEEN 5 AND 11)", []
        if "afternoon" in preset:
            return f"({has_dt} AND {hr_expr} BETWEEN 12 AND 16)", []
        if "evening" in preset:
            return f"({has_dt} AND {hr_expr} BETWEEN 17 AND 20)", []
        if "night" in preset:
            return f"({has_dt} AND ({hr_expr} >= 21 OR {hr_expr} <= 4))", []
        return None

    eff_dt = f"COALESCE({alias}.date_taken, {alias}.mtime, 0)"
    # 5. On This Day
    if raw_field == "on_this_day":
        sql = f"({eff_dt} != 0 AND strftime('%m-%d', {eff_dt}, 'unixepoch') = strftime('%m-%d', 'now', 'localtime'))"
        return ("NOT " + sql if op in ("is_not", "neq") else sql), []

    # 6. Year
    if raw_field == "year":
        if op == "between":
            pair = _parse_numeric_pair(val)
            if not pair:
                return None
            y1, y2 = int(pair[0]), int(pair[1])
            s_ts, _ = _compute_date_bounds_utc(y1)
            _, e_ts = _compute_date_bounds_utc(y2)
            return f"({eff_dt} BETWEEN ? AND ?)", [s_ts, e_ts]
        try:
            yr = int(val_str)
        except ValueError:
            return None
        s_ts, e_ts = _compute_date_bounds_utc(yr)
        if op in ("neq", "!=", "is_not"):
            return f"({eff_dt} = 0 OR {eff_dt} NOT BETWEEN ? AND ?)", [s_ts, e_ts]
        if op in ("gte", ">="):
            return f"({eff_dt} >= ?)", [s_ts]
        if op in ("lte", "<="):
            return f"({eff_dt} != 0 AND {eff_dt} <= ?)", [e_ts]
        return f"({eff_dt} BETWEEN ? AND ?)", [s_ts, e_ts]

    # 7. Month
    if raw_field == "month":
        m_num = _parse_month_number(val)
        if m_num is None:
            return None
        has_dt = f"({eff_dt} != 0)"
        m_expr = f"CAST(strftime('%m', {eff_dt}, 'unixepoch') AS INTEGER)"
        if op in ("neq", "!=", "is_not"):
            return f"({has_dt} AND {m_expr} != ?)", [m_num]
        return f"({has_dt} AND {m_expr} = ?)", [m_num]

    # 8. Date Taken, Date Added & Date Modified (relative presets + YYYY-MM-DD exact/range)
    if raw_field in ("date_taken", "date", "date_added", "added_at", "date_modified", "mtime"):
        from src.db.hybrid_sql_filters import compile_smart_date_rule
        return compile_smart_date_rule(raw_field, op, val, val_str, alias=alias, year_compiler=_compile_single_smart_rule)

    # 8b. Static Album membership
    if raw_field in ("album", "albums"):
        from src.db.hybrid_sql_filters import compile_smart_album_rule
        return compile_smart_album_rule(op, val, val_str, alias=alias)

    # 9. Camera (Make / Model)
    if raw_field == "camera":
        if op == "is_empty":
            return f"(COALESCE(TRIM({alias}.camera_make), '') = '' AND COALESCE(TRIM({alias}.camera_model), '') = '')", []
        if op == "is_not_empty":
            return f"(COALESCE(TRIM({alias}.camera_make), '') != '' OR COALESCE(TRIM({alias}.camera_model), '') != '')", []
        if not val_str:
            return None
        cam_expr = f"LOWER(TRIM(COALESCE({alias}.camera_make, '') || ' ' || COALESCE({alias}.camera_model, '')))"
        if op in ("equals", "eq", "is"):
            return f"(LOWER(COALESCE({alias}.camera_model, '')) = LOWER(?) OR {cam_expr} = LOWER(?))", [val_str, val_str]
        pat = f"%{_escape_like_term(val_str.lower())}%"
        if op in ("not_contains", "excludes"):
            return f"({cam_expr} NOT LIKE ? ESCAPE '\\')", [pat]
        return f"({cam_expr} LIKE ? ESCAPE '\\')", [pat]

    # 10. Rating (0 = Unrated, 1..5 = Stars)
    if raw_field == "rating":
        if val_str.lower() == "unrated":
            r_num = 0
        else:
            m_r = re.search(r"-?\d+", val_str)
            if not m_r:
                return None
            r_num = int(m_r.group(0))
        r_expr = f"COALESCE({alias}.rating, 0)"
        if op in ("gte", ">="):
            return f"({r_expr} >= ?)", [r_num]
        if op in ("lte", "<="):
            return f"({r_expr} <= ?)", [r_num]
        if op in ("neq", "!=", "is_not"):
            return f"({r_expr} != ?)", [r_num]
        return f"({r_expr} = ?)", [r_num]

    # 11. Flag
    if raw_field in ("flag", "flagged"):
        if op == "is_rejected" or (op in ("eq", "is") and val_str.lower() in ("-1", "rejected")):
            return f"COALESCE({alias}.is_rejected, 0) = 1", []
        if op == "is_unflagged" or (op in ("eq", "is") and val_str.lower() in ("0", "false", "unflagged", "no")):
            return f"(COALESCE({alias}.flag, 0) = 0 AND COALESCE({alias}.is_rejected, 0) = 0)", []
        return f"COALESCE({alias}.flag, 0) = 1", []

    # 12. Media Type / Screenshots & Docs
    if raw_field in ("screenshot_doc", "screenshots", "is_screenshot") or (
        raw_field == "media_type"
        and val_str.lower() in ("screenshots", "screenshot", "documents", "document", "docs_screenshots", "screenshot_doc", "hide_screenshots")
    ):
        from src.core.screenshot_detector import compile_screenshot_doc_rule_sql
        return compile_screenshot_doc_rule_sql(alias, op, val_str)
    if raw_field == "media_type":
        mt = val_str.lower()
        neg = op in ("is_not", "neq", "!=")
        if mt in ("video", "videos"):
            return (f"{alias}.is_video = 0" if neg else f"{alias}.is_video = 1"), []
        if mt == "raw":
            raw_set = ",".join(f"'{e}'" for e in RAW_EXTENSIONS)
            sql = f"({alias}.is_video = 0 AND LOWER(LTRIM(COALESCE({alias}.ext, ''), '.')) IN ({raw_set}))"
            return (f"NOT {sql}" if neg else sql), []
        if mt == "hdr":
            sql = f"({alias}.is_video = 0 AND COALESCE({alias}.is_hdr, 0) = 1)"
            return (f"NOT {sql}" if neg else sql), []
        if mt in ("motion", "live"):
            sql = f"({alias}.is_video = 0 AND COALESCE({alias}.is_live_photo, 0) = 1)"
            return (f"NOT {sql}" if neg else sql), []
        raw_set = ",".join(f"'{e}'" for e in RAW_EXTENSIONS)
        photo_sql = f"({alias}.is_video = 0 AND LOWER(LTRIM(COALESCE({alias}.ext, ''), '.')) NOT IN ({raw_set}))"
        return (f"NOT {photo_sql}" if neg else photo_sql), []

    # 13. File Extension
    if raw_field in ("file_ext", "ext", "file_type"):
        ext_norm = val_str.lower().lstrip(".")
        if not ext_norm:
            return None
        if ext_norm == "raw":
            raw_set = ",".join(f"'{e}'" for e in RAW_EXTENSIONS)
            sql = f"LOWER(LTRIM(COALESCE({alias}.ext, ''), '.')) IN ({raw_set})"
            return (f"NOT ({sql})" if op in ("is_not", "neq", "!=") else sql), []
        if op in ("is_not", "neq", "!="):
            return f"LOWER(LTRIM(COALESCE({alias}.ext, ''), '.')) != ?", [ext_norm]
        return f"LOWER(LTRIM(COALESCE({alias}.ext, ''), '.')) = ?", [ext_norm]

    # 14. Orientation
    if raw_field == "orientation":
        ori = val_str.lower()
        dims_ok = f"(COALESCE({alias}.width, 0) > 0 AND COALESCE({alias}.height, 0) > 0)"
        neg = op in ("is_not", "neq", "!=")
        if "portrait" in ori:
            cond = f"{alias}.height > {alias}.width"
        elif "square" in ori:
            cond = f"{alias}.width = {alias}.height"
        else:
            cond = f"{alias}.width > {alias}.height"
        sql = f"({dims_ok} AND NOT ({cond}))" if neg else f"({dims_ok} AND {cond})"
        return sql, []

    # 15. File Size (MB)
    if raw_field in ("file_size_mb", "file_size", "size_mb"):
        return _compile_numeric_expr_rule(f"COALESCE({alias}.size, 0)", op, val, scale=1024.0 * 1024.0)

    # 16. Megapixels
    if raw_field == "megapixels":
        mp_expr = f"((CAST(COALESCE({alias}.width, 0) AS REAL) * CAST(COALESCE({alias}.height, 0) AS REAL)) / 1000000.0)"
        return _compile_numeric_expr_rule(mp_expr, op, val, scale=1.0)

    # 16b. EXIF ISO / Focal Length / Aperture / Lens
    if raw_field == "iso":
        res = _compile_numeric_expr_rule(f"CAST({alias}.iso AS REAL)", op, val, scale=1.0)
        return (f"({alias}.iso IS NOT NULL AND {alias}.iso > 0 AND {res[0]})", res[1]) if res else None
    if raw_field == "focal_length":
        fl_sa = f"COALESCE({alias}.focal_length_35mm, {alias}.focal_length)"
        res = _compile_numeric_expr_rule(f"CAST({fl_sa} AS REAL)", op, val, scale=1.0)
        return (f"({fl_sa} IS NOT NULL AND {fl_sa} > 0 AND {res[0]})", res[1]) if res else None
    if raw_field in ("aperture", "f_number"):
        res = _compile_numeric_expr_rule(f"CAST({alias}.f_number AS REAL)", op, val, scale=1.0)
        return (f"({alias}.f_number IS NOT NULL AND {alias}.f_number > 0 AND {res[0]})", res[1]) if res else None
    if raw_field in ("lens", "lens_model", "film_mode", "film_sim", "film_profile"):
        from src.db.hybrid_sql_filters import compile_smart_text_column_rule
        col = "lens_model" if raw_field in ("lens", "lens_model") else "film_mode"
        return compile_smart_text_column_rule(alias, col, op, val_str)

    # 17. Folder (recursive subtree by ID, leaf folder name match, or folder name/path match)
    if raw_field == "folder":
        if not val_str:
            return None
        neg = op in ("not_in_folder", "excludes", "is_not", "not_equals", "not_contains")
        if isinstance(val, int) or val_str.isdigit():
            fid = int(val_str)
            sub = (
                f"{alias}.folder_id IN ("
                "WITH RECURSIVE subfolder_tree(id) AS ("
                "SELECT ? UNION ALL "
                "SELECT f.id FROM folders f JOIN subfolder_tree st ON f.parent_id = st.id"
                ") SELECT id FROM subfolder_tree)"
            )
            return (f"NOT ({sub})" if neg else sub), [fid]
        if op in ("equals", "eq", "is", "not_equals", "is_not"):
            sub = (
                f"{alias}.folder_id IN ("
                "SELECT id FROM folders WHERE LOWER(TRIM(COALESCE(name, ''))) = LOWER(TRIM(?)))"
            )
            return (f"NOT ({sub})" if neg else sub), [val_str]
        if op in ("contains", "not_contains"):
            pat = f"%{_escape_like_term(val_str.lower())}%"
            sub = (
                f"{alias}.folder_id IN ("
                "SELECT id FROM folders WHERE LOWER(COALESCE(name, '')) LIKE ? ESCAPE '\\')"
            )
            return (f"NOT ({sub})" if neg else sub), [pat]
        pat = f"%{_escape_like_term(val_str.lower())}%"
        sub = (
            f"{alias}.folder_id IN ("
            "WITH RECURSIVE subfolder_tree(id) AS ("
            "SELECT id FROM folders WHERE LOWER(name) LIKE ? ESCAPE '\\' OR LOWER(path) LIKE ? ESCAPE '\\' "
            "UNION ALL "
            "SELECT f.id FROM folders f JOIN subfolder_tree st ON f.parent_id = st.id"
            ") SELECT id FROM subfolder_tree)"
        )
        return (f"NOT ({sub})" if neg else sub), [pat, pat]

    # 18. Caption / Filename
    if raw_field in ("caption", "filename", "caption_filename"):
        if raw_field == "caption":
            cols = [f"COALESCE({alias}.caption, '')"]
        elif raw_field == "filename":
            cols = [f"COALESCE({alias}.filename, '')"]
        else:
            cols = [f"COALESCE({alias}.caption, '')", f"COALESCE({alias}.filename, '')"]

        if op == "is_empty":
            return "(" + " AND ".join(f"TRIM({c}) = ''" for c in cols) + ")", []
        if op == "is_not_empty":
            return "(" + " OR ".join(f"TRIM({c}) != ''" for c in cols) + ")", []
        if not val_str:
            return None
        pat = f"%{_escape_like_term(val_str.lower())}%"
        likes = [f"LOWER({c}) LIKE ? ESCAPE '\\'" for c in cols]
        joined = "(" + " OR ".join(likes) + ")"
        params = [pat] * len(cols)
        if op in ("not_contains", "excludes"):
            return f"NOT {joined}", params
        return joined, params

    # 19. Camera Manufacturer (camera_make)
    if raw_field in ("camera_make", "camera_manufacturer", "make"):
        if op == "is_empty":
            return f"COALESCE(TRIM({alias}.camera_make), '') = ''", []
        if op == "is_not_empty":
            return f"COALESCE(TRIM({alias}.camera_make), '') != ''", []
        if not val_str:
            return None
        make_expr = f"LOWER(TRIM(COALESCE({alias}.camera_make, '')))"
        if op in ("equals", "eq", "is"):
            return f"{make_expr} = LOWER(?)", [val_str]
        pat = f"%{_escape_like_term(val_str.lower())}%"
        if op in ("not_contains", "excludes"):
            return f"({make_expr} NOT LIKE ? ESCAPE '\\')", [pat]
        return f"({make_expr} LIKE ? ESCAPE '\\')", [pat]

    # 19b. OCR Text (Text in Photo)
    if raw_field in ("ocr_text", "ocr", "text_in_photo"):
        if op == "is_empty":
            return f"TRIM(COALESCE({alias}.ocr_text, '')) = ''", []
        if op == "is_not_empty":
            return f"TRIM(COALESCE({alias}.ocr_text, '')) != ''", []
        if not val_str:
            return None
        pat = f"%{_escape_like_term(val_str.lower())}%"
        sql = f"LOWER(COALESCE({alias}.ocr_text, '')) LIKE ? ESCAPE '\\'"
        if op in ("not_contains", "excludes"):
            return f"NOT ({sql})", [pat]
        return sql, [pat]

    # 20. Number of Detected Faces (confirmed state=1 or unconfirmed suggestion state=0, excluding rejected state=2)
    if raw_field in ("face_count", "detected_faces"):
        face_cnt_expr = (
            f"(SELECT COUNT(*) FROM media_people mp "
            f"WHERE mp.media_id = {alias}.id AND COALESCE(mp.state, 0) IN (0, 1))"
        )
        if op == "between":
            pair = _parse_numeric_pair(val)
            if not pair:
                return None
            lo_f, hi_f = int(min(pair[0], pair[1])), int(max(pair[0], pair[1]))
            return f"({face_cnt_expr} BETWEEN ? AND ?)", [max(0, lo_f), max(0, hi_f)]
        m_fc = re.search(r"-?\d+", val_str)
        if not m_fc:
            return None
        fc_num = max(0, int(m_fc.group(0)))
        if op in ("gte", ">=", "at_least"):
            return f"({face_cnt_expr} >= ?)", [fc_num]
        if op in ("lte", "<=", "at_most"):
            return f"({face_cnt_expr} <= ?)", [fc_num]
        if op in ("neq", "!=", "is_not"):
            return f"({face_cnt_expr} != ?)", [fc_num]
        return f"({face_cnt_expr} = ?)", [fc_num]

    # 21. Favourite (♥)
    if raw_field in ("favourite", "favorite", "is_favourite", "is_favorite"):
        if op in ("is_not_favourite", "is_not_favorite", "is_not", "neq", "!=", "false", "no"):
            want_fav = False
        elif op in ("is_favourite", "is_favorite", "is", "eq", "=", "true", "yes", ""):
            want_fav = True
        else:
            want_fav = val_str.lower() in ("1", "true", "yes", "favourite", "favorite", "")
        if val_str.lower() in ("0", "false", "no"):
            want_fav = not want_fav
        return f"COALESCE({alias}.is_favourite, 0) = ?", [1 if want_fav else 0]

    # 22. Rejected Culling Flag
    if raw_field in ("rejected", "is_rejected"):
        if op in ("is_not_rejected", "is_not", "neq", "!=", "false", "no"):
            want_rej = False
        elif op in ("is_rejected", "is", "eq", "=", "true", "yes", ""):
            want_rej = True
        else:
            want_rej = val_str.lower() in ("1", "true", "yes", "rejected", "")
        if val_str.lower() in ("0", "false", "no"):
            want_rej = not want_rej
        return f"COALESCE({alias}.is_rejected, 0) = ?", [1 if want_rej else 0]

    # 23. Semantic Subject / AI Natural-Language Search (MobileCLIP-S1)
    if raw_field in ("semantic_subject", "subject", "semantic", "ai_subject"):
        q = val_str.strip()
        if not q:
            return None
        negate = op in ("not_matches", "is_not", "not_contains", "neq", "!=")
        matched_ids = _resolve_smart_album_semantic_ids(q)
        if not matched_ids:
            return ("1 = 1", []) if negate else ("1 = 0", [])
        id_csv = ",".join(str(int(mid)) for mid in matched_ids)
        if negate:
            return f"{alias}.id NOT IN ({id_csv})", []
        return f"{alias}.id IN ({id_csv})", []

    return None


_SMART_ALBUM_SEMANTIC_PROVIDER: tuple[Any, Any] = (None, None)
_SMART_ALBUM_TEXT_VEC_CACHE: dict[str, Any] = {}


def set_smart_album_semantic_provider(semantic_repo: Any, semantic_engine: Any) -> None:
    """Register the active (SemanticVectorRepository, SemanticEngine) for Smart Album rules."""
    global _SMART_ALBUM_SEMANTIC_PROVIDER
    _SMART_ALBUM_SEMANTIC_PROVIDER = (semantic_repo, semantic_engine)
    _SMART_ALBUM_TEXT_VEC_CACHE.clear()


def _resolve_smart_album_semantic_ids(query_text: str, limit: int = 5000) -> list[int]:
    """
    Resolve a Smart Album `semantic_subject` query (either one of the 12 built-in
    Subject presets or any natural-language phrase) into matching `media_id`s.
    """
    sem_repo, sem_engine = _SMART_ALBUM_SEMANTIC_PROVIDER
    q = str(query_text or "").strip()
    if not q or sem_repo is None or sem_engine is None:
        return []
    try:
        from src.core.semantic_engine import SUBJECT_PRESETS

        q_low = q.lower()
        preset_key: str | None = None
        preset_thr: float = 0.145
        for key, label, _prompts, thr in SUBJECT_PRESETS:
            if q_low == key.lower() or q_low == label.lower():
                preset_key = key
                preset_thr = float(thr)
                break

        q_vec = None
        if preset_key is not None:
            subj_vecs = sem_repo.get_subject_vectors() or {}
            q_vec = subj_vecs.get(preset_key)
            if q_vec is None and hasattr(sem_engine, "is_available") and sem_engine.is_available():
                subj_vecs = sem_engine.ensure_subject_vectors(sem_repo) or {}
                q_vec = subj_vecs.get(preset_key)
        else:
            q_vec = _SMART_ALBUM_TEXT_VEC_CACHE.get(q_low)
            if q_vec is None and hasattr(sem_engine, "is_available") and sem_engine.is_available():
                q_vec = sem_engine.encode_text(q)
                if q_vec is not None:
                    if len(_SMART_ALBUM_TEXT_VEC_CACHE) >= 64:
                        _SMART_ALBUM_TEXT_VEC_CACHE.clear()
                    _SMART_ALBUM_TEXT_VEC_CACHE[q_low] = q_vec

        if q_vec is None:
            return []

        hits = sem_engine.query_by_vector(
            sem_repo,
            q_vec,
            threshold=preset_thr,
            limit=int(limit),
        )
        return [int(mid) for mid, _score in hits]
    except Exception:
        return []


def compile_smart_album_where(
    rules_dict: dict[str, Any] | str, alias: str = "m"
) -> tuple[str, list[Any]]:
    """
    Compile a Boolean Smart Album rule tree into parameterized SQL WHERE SQL.

    Supports ``match_mode`` ("all" | "any") over ``rules`` rows across all 17+
    grouping dimensions (people, tag, place, time_of_day, date_taken, year, month,
    on_this_day, camera, rating, flag, media_type, file_ext, orientation,
    file_size_mb, megapixels, folder, caption/filename).
    """
    if isinstance(rules_dict, str):
        try:
            parsed = json.loads(rules_dict)
        except Exception:
            return "1 = 1", []
    else:
        parsed = rules_dict or {}

    match_mode = str(parsed.get("match_mode") or "all").strip().lower()
    raw_rules = parsed.get("rules") or []

    compiled_sql: list[str] = []
    params: list[Any] = []
    for r in raw_rules:
        if not isinstance(r, dict):
            continue
        res = _compile_single_smart_rule(r, alias=alias)
        if res is not None:
            sql_part, p_part = res
            compiled_sql.append(f"({sql_part})")
            params.extend(p_part)

    if not compiled_sql:
        return ("1 = 0" if raw_rules else "1 = 1"), []

    combiner = " OR " if match_mode == "any" else " AND "
    return combiner.join(compiled_sql), params
