"""
Qt-free date repair, filename/folder date parsing, batch date planning, and suspect date detection.
"""

from __future__ import annotations

import calendar
import datetime
from pathlib import Path
import re
import time
from typing import Any, Mapping, Sequence

# 1980-01-01 00:00:00 UTC
PRE_1980_CUTOFF_TS = 315_532_800

# Facebook-style numeric IDs such as n502123069_149532_6269 or 10494840_10204460385416653_12345_n
_FB_NUMERIC_ID_RE = re.compile(r"^(?:n?\d{6,}_\d{5,}(?:_\d+)*(?:_[a-z])?)$", re.IGNORECASE)

# 1a. Natural "at" phrasing (WhatsApp Desktop/Web & macOS):
#     YYYY-MM-DD at HH.MM.SS [AM/PM] or YYYY-MM-DD at H.MM.SS PM
_AT_DT_RE = re.compile(
    r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})\s+at\s+(\d{1,2})[.:_-](\d{2})[.:_-](\d{2})(?:\s*(AM|PM))?(?!\d)",
    re.IGNORECASE,
)

# 1b. Year-first delimited date + delimited or compact time:
#     YYYY-MM-DD HH.MM.SS, YYYY-MM-DD HH-MM-SS, YYYY_MM_DD_HH_MM_SS, YYYY-MM-DDTHH-MM-SS,
#     Screenshot 2024-03-15 142210, signal-2023-05-14-182210, photo_2023-05-14_18-22-10
_SEPARATED_DT_RE = re.compile(
    r"(?<!\d)(\d{4})[-_.](\d{2})[-_.](\d{2})[\s_T.-](\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2})(?!\d)"
)

# 1c. Compact YYYYMMDD + delimited or compact time (with optional trailing milliseconds):
#     20210814_153022, IMG_20210814_153022, PXL_20210814_153022123, 20230514T182210, WP_20140719_14_22_10_Pro
_COMPACT_DT_RE = re.compile(
    r"(?<!\d)(\d{4})(\d{2})(\d{2})[-_T\s](\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2})(?:\d{3})?(?!\d)"
)

# 1d. 14 contiguous digits (camera prefix or standalone boundary):
#     IMG20210814153022, VID20210814153022, 20210814153022
_CONTIGUOUS_14_DT_RE = re.compile(
    r"(?<!\d)(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?!\d)"
)

# 2a. Compact 8-digit DDMMYYYY/MMDDYYYY + required 6-digit time (delimited or compact):
#     capture_03052009_221630, 03052009-221630, 03052009_22-16-30
_COMPACT_DMY_DT_RE = re.compile(
    r"(?<!\d)(\d{2})(\d{2})(\d{4})[-_T\s](\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2})(?!\d)"
)

# 2b. Delimited DD-MM-YYYY / DD_MM_YYYY / DD.MM.YYYY with optional time
_DELIM_DMY_DT_RE = re.compile(
    r"(?<!\d)(\d{2})([-_.])(\d{2})\2(\d{4})(?:[\s_T.-](\d{2})[-_.:]?(\d{2})[-_.:]?(\d{2}))?(?!\d)"
)

# 3a. IMG-YYYYMMDD-WAxxxx / VID-YYYYMMDD-WAxxxx / WP_YYYYMMDD_001
_WA_OR_WP_DATE_RE = re.compile(
    r"(?:^|[^0-9A-Za-z])(?:(?:IMG|VID)[-_](\d{4})(\d{2})(\d{2})[-_]WA\d+|WP[-_](\d{4})(\d{2})(\d{2})(?:[-_]\d+)?)(?:[^0-9]|$)",
    re.IGNORECASE,
)

# 3b. Year-first delimited date-only: YYYY-MM-DD / YYYY_MM_DD / YYYY.MM.DD
_YMD_DATE_ONLY_RE = re.compile(
    r"(?<!\d)(\d{4})([-_.])(\d{2})\2(\d{2})(?!\d)"
)

# 3c. Strictly prefixed FB_IMG_<13-digit-epoch-ms>
_FB_EPOCH_MS_RE = re.compile(
    r"(?:^|[^0-9A-Za-z])FB_IMG_(\d{13})(?!\d)",
    re.IGNORECASE,
)


def _current_utc_year(now_ts: int | None = None) -> int:
    if now_ts is not None:
        return time.gmtime(int(now_ts)).tm_year
    return datetime.datetime.now(datetime.timezone.utc).year


def _naive_utc_ts(y: int, m: int, d: int, hh: int = 12, mi: int = 0, ss: int = 0) -> int | None:
    max_year = _current_utc_year() + 1
    if not (1970 <= y <= max_year and 1 <= m <= 12 and 1 <= d <= 31 and 0 <= hh <= 23 and 0 <= mi <= 59 and 0 <= ss <= 59):
        return None
    try:
        dt = datetime.datetime(y, m, d, hh, mi, ss)
    except ValueError:
        return None
    return int(calendar.timegm(dt.timetuple()))


def _resolve_dmy_or_mdy(p1: int, p2: int, *, day_first: bool) -> tuple[int, int] | None:
    """Disambiguates (p1, p2) into (month, day)."""
    if p1 > 12 and 1 <= p2 <= 12:
        return p2, p1
    if p2 > 12 and 1 <= p1 <= 12:
        return p1, p2
    if 1 <= p1 <= 12 and 1 <= p2 <= 12:
        return (p2, p1) if day_first else (p1, p2)
    return None


def parse_date_from_filename(filename: str, *, day_first: bool = True) -> int | None:
    """
    Parses capture timestamps from common camera/WhatsApp/screenshot filenames
    when EXIF is absent (returning naive UTC calendar seconds matching media_metadata.py).
    Strictly returns None for random numeric IDs (e.g. Facebook IDs).
    """
    if not filename:
        return None
    stem = Path(str(filename)).stem.strip()
    if not stem or _FB_NUMERIC_ID_RE.match(stem):
        return None

    # 1a. Natural "at" phrasing (24h & 12h AM/PM)
    m_at = _AT_DT_RE.search(stem)
    if m_at:
        y, mo, d, hh, mi, ss = (int(g) for g in m_at.groups()[:6])
        ampm = (m_at.group(7) or "").upper()
        if ampm:
            if not (1 <= hh <= 12):
                hh = -1
            elif ampm == "AM":
                hh = 0 if hh == 12 else hh
            elif ampm == "PM":
                hh = 12 if hh == 12 else hh + 12
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    # 1b. Year-first delimited date + delimited/compact time
    m_sep = _SEPARATED_DT_RE.search(stem)
    if m_sep:
        y, mo, d, hh, mi, ss = (int(g) for g in m_sep.groups())
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    # 1c. Compact YYYYMMDD + time (with optional ms)
    m_cmp = _COMPACT_DT_RE.search(stem)
    if m_cmp:
        y, mo, d, hh, mi, ss = (int(g) for g in m_cmp.groups())
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    # 1d. 14 contiguous digits (camera prefix or standalone boundary)
    m_14 = _CONTIGUOUS_14_DT_RE.search(stem)
    if m_14:
        y, mo, d, hh, mi, ss = (int(g) for g in m_14.groups())
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    # 2a. Compact 8-digit DMY/MDY + required 6-digit time
    m_dmy_cmp = _COMPACT_DMY_DT_RE.search(stem)
    if m_dmy_cmp:
        p1, p2, y, hh, mi, ss = (int(g) for g in m_dmy_cmp.groups())
        md = _resolve_dmy_or_mdy(p1, p2, day_first=day_first)
        if md is not None:
            ts = _naive_utc_ts(y, md[0], md[1], hh, mi, ss)
            if ts is not None:
                return ts

    # 2b. Delimited DD-MM-YYYY / DD_MM_YYYY / DD.MM.YYYY with optional time
    m_dmy_del = _DELIM_DMY_DT_RE.search(stem)
    if m_dmy_del:
        p1 = int(m_dmy_del.group(1))
        p2 = int(m_dmy_del.group(3))
        y = int(m_dmy_del.group(4))
        hh = int(m_dmy_del.group(5)) if m_dmy_del.group(5) is not None else 12
        mi = int(m_dmy_del.group(6)) if m_dmy_del.group(6) is not None else 0
        ss = int(m_dmy_del.group(7)) if m_dmy_del.group(7) is not None else 0
        md = _resolve_dmy_or_mdy(p1, p2, day_first=day_first)
        if md is not None:
            ts = _naive_utc_ts(y, md[0], md[1], hh, mi, ss)
            if ts is not None:
                return ts

    # 3a. IMG-YYYYMMDD-WAxxxx / VID-YYYYMMDD-WAxxxx / WP_YYYYMMDD_001
    m_wa = _WA_OR_WP_DATE_RE.search(stem)
    if m_wa:
        groups = [g for g in m_wa.groups() if g is not None]
        if len(groups) == 3:
            y, mo, d = (int(g) for g in groups)
            ts = _naive_utc_ts(y, mo, d, 12, 0, 0)
            if ts is not None:
                return ts

    # 3b. Delimited YYYY-MM-DD date-only
    m_ymd = _YMD_DATE_ONLY_RE.search(stem)
    if m_ymd:
        y = int(m_ymd.group(1))
        mo = int(m_ymd.group(3))
        d = int(m_ymd.group(4))
        ts = _naive_utc_ts(y, mo, d, 12, 0, 0)
        if ts is not None:
            return ts

    # 3c. Strictly prefixed FB_IMG_<13-digit-epoch-ms>
    m_fb = _FB_EPOCH_MS_RE.search(stem)
    if m_fb:
        from src.utils.runtime_helpers import safe_fromtimestamp

        ms = int(m_fb.group(1))
        dt = safe_fromtimestamp(ms / 1000.0, utc=True)
        if dt is not None and 2000 <= dt.year <= _current_utc_year() + 1:
            return _naive_utc_ts(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)

    return None


def parse_folder_date_parts(folder_name: str) -> tuple[int, int, int, str] | None:
    """Extracts (year, month, day, display_label) from a folder name."""
    name = (folder_name or "").strip()
    if not name:
        return None
    m_ymd = re.search(r"(?<!\d)(1[789]\d{2}|2[01]\d{2})[_-](\d{2})[_-](\d{2})(?!\d)", name)
    if m_ymd:
        y, m, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        try:
            dt = datetime.date(y, m, d)
            return y, m, d, dt.strftime("%d %B %Y").lstrip("0")
        except ValueError:
            pass
    m_ym = re.search(r"(?<!\d)(1[789]\d{2}|2[01]\d{2})[_-](\d{2})(?!\d)", name)
    if m_ym:
        y, m = int(m_ym.group(1)), int(m_ym.group(2))
        if 1 <= m <= 12:
            return y, m, 1, datetime.date(y, m, 1).strftime("%B %Y")
    m_y = re.match(r"^(1[789]\d{2}|2[01]\d{2})(?!\d)", name)
    if m_y:
        y = int(m_y.group(1))
        return y, 1, 1, str(y)
    return None


def parse_date_from_folder_name(folder_name: str) -> tuple[int, str] | None:
    """
    Extracts (unix_ts_noon, display_label) from folder names like:
    '2014_07_19 Trip' -> (ts, '19 July 2014')
    '2014_07 Farnborough Air Show' -> (ts, 'July 2014')
    '2012-12 Christmas' -> (ts, 'December 2012')
    '2012 Holiday' -> (ts, '2012')
    """
    parts = parse_folder_date_parts(folder_name)
    if parts is None:
        return None
    y, m, d, label = parts
    ts = int(calendar.timegm(datetime.datetime(y, m, d, 12, 0, 0).timetuple()))
    return ts, label


def extract_folder_year(folder_name: str, *, max_year: int | None = None) -> int | None:
    """Returns leading 4-digit year (1990 <= fy <= current_year) if folder_name starts with one."""
    name = (folder_name or "").strip()
    if not name:
        return None
    m = re.match(r"^(19\d{2}|20\d{2})(?!\d)", name)
    if not m:
        return None
    fy = int(m.group(1))
    curr_yr = max_year if max_year is not None else _current_utc_year()
    if 1990 <= fy <= curr_yr:
        return fy
    return None


def compute_batch_date_plan(
    items: Sequence[Mapping[str, Any]],
    *,
    mode: str,
    delta_sec: int = 0,
    exact_ts: int | None = None,
    increment_sec: int = 0,
) -> list[dict[str, Any]]:
    """
    Computes a per-item date update plan for modes:
    'shift', 'exact', 'filename', 'folder', 'lock_mtime', 'lock_ctime'.
    """
    plan: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        media_id = int(item.get("media_id", item.get("id", 0)))
        filename = str(item.get("filename") or "")
        raw_dt = item.get("date_taken")
        has_dt = raw_dt is not None and int(raw_dt or 0) != 0
        raw_mtime = int(item.get("mtime") or 0)
        old_ts: int | None = int(raw_dt) if has_dt else (raw_mtime if raw_mtime > 0 else None)
        old_source = "EXIF" if has_dt else ("File modified" if raw_mtime > 0 else "None")

        new_ts: int | None = None
        if mode == "shift":
            eff = int(raw_dt) if has_dt else raw_mtime
            if eff > 0 or has_dt:
                new_ts = eff + int(delta_sec)
        elif mode == "exact":
            if exact_ts is not None:
                new_ts = int(exact_ts) + idx * int(increment_sec)
        elif mode == "filename":
            new_ts = parse_date_from_filename(filename)
        elif mode == "folder":
            folder_name = str(item.get("folder_name") or "")
            if not folder_name and item.get("folder_path"):
                folder_name = Path(str(item["folder_path"])).name
            parsed = parse_date_from_folder_name(folder_name)
            if parsed is not None:
                new_ts = parsed[0] + idx * int(increment_sec)
        elif mode == "lock_mtime":
            if raw_mtime > 0:
                new_ts = raw_mtime
        elif mode == "lock_ctime":
            raw_ctime = item.get("ctime")
            if raw_ctime is not None and int(raw_ctime or 0) > 0:
                new_ts = int(raw_ctime)

        plan.append(
            {
                "media_id": media_id,
                "filename": filename,
                "old_ts": old_ts,
                "old_source": old_source,
                "new_ts": new_ts,
                "status": "update" if new_ts is not None else "skip",
            }
        )
    return plan


def is_suspect_date_record(
    date_taken: int | None,
    mtime: int | None,
    folder_name: str,
    *,
    now_ts: int,
) -> bool:
    """
    Flags:
    (a) future timestamps (effective_ts > now_ts + 86400),
    (b) epoch-zero / pre-1980 timestamps (effective_ts < 315532800),
    (c) folder-year mismatch where folder_name starts with 1990..current_year and abs(eff_year - fy) >= 2.
    """
    has_dt = date_taken is not None and int(date_taken or 0) != 0
    eff = int(date_taken) if has_dt else int(mtime or 0)
    if eff > int(now_ts) + 86400:
        return True
    if eff < PRE_1980_CUTOFF_TS:
        return True
    fy = extract_folder_year(folder_name, max_year=_current_utc_year(now_ts))
    if fy is not None:
        try:
            eff_year = time.gmtime(eff).tm_year
        except (OSError, OverflowError, ValueError):
            return True
        if abs(eff_year - fy) >= 2:
            return True
    return False


def apply_date_audit_filter_sql(
    audit_mode: str,
    conn: Any,
    where_clauses: list[str],
    params: list[Any],
    *,
    now_ts: int | None = None,
) -> None:
    """Appends SQL WHERE clauses for 'missing_date_taken' or 'suspect_dates'."""
    if audit_mode == "missing_date_taken":
        where_clauses.append("(m.date_taken IS NULL OR m.date_taken = 0)")
        return
    if audit_mode != "suspect_dates":
        return

    cur_now = int(time.time()) if now_ts is None else int(now_ts)
    max_yr = _current_utc_year(cur_now)
    eff_expr = "CASE WHEN m.date_taken IS NOT NULL AND m.date_taken != 0 THEN m.date_taken ELSE COALESCE(m.mtime, 0) END"
    or_parts: list[str] = [f"({eff_expr} > ?)", f"({eff_expr} < ?)"]
    params.extend([cur_now + 86400, PRE_1980_CUTOFF_TS])

    by_year: dict[int, list[int]] = {}
    for fid, fname in conn.execute("SELECT id, name FROM folders").fetchall():
        fy = extract_folder_year(str(fname or ""), max_year=max_yr)
        if fy is not None:
            by_year.setdefault(fy, []).append(int(fid))

    for fy, fids in by_year.items():
        lo_ts = int(calendar.timegm(datetime.datetime(fy - 1, 1, 1, 0, 0, 0).timetuple()))
        hi_ts = int(calendar.timegm(datetime.datetime(fy + 2, 1, 1, 0, 0, 0).timetuple()))
        for idx in range(0, len(fids), 900):
            chunk = fids[idx : idx + 900]
            ph = ",".join("?" for _ in chunk)
            or_parts.append(f"(m.folder_id IN ({ph}) AND ({eff_expr} < ? OR {eff_expr} >= ?))")
            params.extend([*chunk, lo_ts, hi_ts])

    where_clauses.append(f"({' OR '.join(or_parts)})")


def exec_set_date_taken_batch(
    engine: Any,
    id_to_ts: Mapping[int, int],
    dirty_sql: str,
) -> int:
    """Batch-updates date_taken for multiple media IDs in a single transaction."""
    if not id_to_ts:
        return 0
    with engine.write_lock:
        conn = engine.catalog_conn()
        conn.executemany(
            f"UPDATE media SET date_taken = ?, {dirty_sql} WHERE id = ?;",
            [(int(ts), int(mid)) for mid, ts in id_to_ts.items()],
        )
        conn.commit()
    return len(id_to_ts)
