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

# YYYY-MM-DD HH.MM.SS / YYYY-MM-DD HH-MM-SS / YYYY_MM_DD_HH_MM_SS / Screenshot_YYYY-MM-DD-HH-MM-SS
_SEPARATED_DT_RE = re.compile(
    r"(?:^|[^0-9])(\d{4})[-_](\d{2})[-_](\d{2})[\s_T.-](\d{2})[-_.](\d{2})[-_.](\d{2})(?:[^0-9]|$)"
)

# IMG_YYYYMMDD_HHMMSS / VID_YYYYMMDD_HHMMSS / PXL_YYYYMMDD_HHMMSS / Screenshot_YYYYMMDD-HHMMSS
_COMPACT_DT_RE = re.compile(
    r"(?:^|[^0-9])(\d{4})(\d{2})(\d{2})[-_T](\d{2})(\d{2})(\d{2})(?:[^0-9]|$)"
)

# IMG-YYYYMMDD-WAxxxx / VID-YYYYMMDD-WAxxxx (WhatsApp)
_WHATSAPP_DT_RE = re.compile(
    r"(?:^|[^0-9A-Za-z])(?:IMG|VID)[-_](\d{4})(\d{2})(\d{2})[-_]WA\d+",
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


def parse_date_from_filename(filename: str) -> int | None:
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

    m_sep = _SEPARATED_DT_RE.search(stem)
    if m_sep:
        y, mo, d, hh, mi, ss = (int(g) for g in m_sep.groups())
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    m_cmp = _COMPACT_DT_RE.search(stem)
    if m_cmp:
        y, mo, d, hh, mi, ss = (int(g) for g in m_cmp.groups())
        ts = _naive_utc_ts(y, mo, d, hh, mi, ss)
        if ts is not None:
            return ts

    m_wa = _WHATSAPP_DT_RE.search(stem)
    if m_wa:
        y, mo, d = (int(g) for g in m_wa.groups())
        ts = _naive_utc_ts(y, mo, d, 12, 0, 0)
        if ts is not None:
            return ts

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
