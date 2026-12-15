"""
Qt-free indexed timeline & calendar density aggregation queries for catalog.db.

Shared by the consolidated Find -> Date taken calendar heatmap popover (v0.33.0 Part 3)
and the Visual Timeline view (v0.33.0 Part 4).

All timestamp conversions use UTC epoch arithmetic (EPOCH + timedelta) and SQLite
'unixepoch' so pre-1970 negative Unix timestamps never crash on Windows.
"""

from __future__ import annotations

import calendar
import datetime
import math
import os
from collections.abc import Sequence
from typing import Any

EPOCH_UTC = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)

# Plausible calendar year bounds (1900-01-01 00:00:00 UTC .. 2100-12-31 23:59:59 UTC)
_MIN_VALID_TS = int((datetime.datetime(1900, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc) - EPOCH_UTC).total_seconds())
_MAX_VALID_TS = int((datetime.datetime(2100, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc) - EPOCH_UTC).total_seconds())

_TS_EXPR = "CASE WHEN m.date_taken > 100000000000 THEN m.date_taken / 1000.0 ELSE m.date_taken END"


def epoch_to_datetime_utc(epoch: int) -> datetime.datetime:
    """Converts Unix epoch seconds (including negative pre-1970 values) to UTC datetime."""
    return EPOCH_UTC + datetime.timedelta(seconds=int(epoch))


def date_bounds_utc(
    year: int,
    month: int | None = None,
    day: int | None = None,
) -> tuple[int, int]:
    """Computes inclusive [start_epoch, end_epoch] UTC bounds for a year, month, or day."""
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
    return int((start_dt - EPOCH_UTC).total_seconds()), int((end_dt - EPOCH_UTC).total_seconds())


def iso_range_bounds_utc(start_iso: str, end_iso: str) -> tuple[int, int]:
    """Converts inclusive YYYY-MM-DD bounds to UTC [start_epoch, end_epoch]."""
    y1, m1, d1 = (int(p) for p in start_iso.split("-"))
    y2, m2, d2 = (int(p) for p in end_iso.split("-"))
    start_ts, _ = date_bounds_utc(y1, m1, d1)
    _, end_ts = date_bounds_utc(y2, m2, d2)
    if start_ts > end_ts:
        start_ts, _ = date_bounds_utc(y2, m2, d2)
        _, end_ts = date_bounds_utc(y1, m1, d1)
    return start_ts, end_ts


def build_any_year_month_clause(month: int, day: int | None = None) -> tuple[str, list[str]]:
    """Builds a SQLite UTC strftime predicate for cross-year month or month-day filtering."""
    if day is not None:
        return (
            f"({_TS_EXPR} IS NOT NULL AND {_TS_EXPR} != 0 "
            f"AND strftime('%m-%d', {_TS_EXPR}, 'unixepoch') = ?)",
            [f"{int(month):02d}-{int(day):02d}"],
        )
    return (
        f"({_TS_EXPR} IS NOT NULL AND {_TS_EXPR} != 0 "
        f"AND strftime('%m', {_TS_EXPR}, 'unixepoch') = ?)",
        [f"{int(month):02d}"],
    )


def _visibility_where(*, include_private: bool = False) -> str:
    """Shared catalog visibility predicate excluding missing, companions, stacks, excluded, and private."""
    private_clause = "" if include_private else "AND COALESCE(f.is_private, 0) = 0\n"
    return (
        "m.is_missing = 0\n"
        "AND m.live_companion_for_id IS NULL\n"
        "AND m.stack_parent_id IS NULL\n"
        "AND COALESCE(f.monitor_mode, 'always') != 'excluded'\n"
        f"{private_clause}"
        "AND m.date_taken IS NOT NULL\n"
        "AND m.date_taken != 0\n"
        f"AND ({_TS_EXPR}) BETWEEN ? AND ?"
    )


def get_timeline_year_counts(
    repo: Any,
    *,
    include_private: bool = False,
) -> list[tuple[int, int]]:
    """Returns [(year, count), ...] descending for populated years (1900..2100)."""
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    sql = (
        f"SELECT CAST(strftime('%Y', {_TS_EXPR}, 'unixepoch') AS INTEGER) AS yr, "
        f"COUNT(*) AS cnt "
        f"FROM media m "
        f"JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        f"GROUP BY yr "
        f"HAVING cnt > 0 "
        f"ORDER BY yr DESC;"
    )
    rows = conn.execute(sql, (_MIN_VALID_TS, _MAX_VALID_TS)).fetchall()
    return [(int(yr), int(cnt)) for yr, cnt in rows if yr is not None and 1900 <= int(yr) <= 2100 and int(cnt) > 0]


def get_timeline_month_counts(
    repo: Any,
    *,
    year: int | None = None,
    include_private: bool = False,
) -> dict[tuple[int, int], int]:
    """Returns {(year, month): count} for all populated months (or scoped to a single year)."""
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    if year is not None:
        start_ts, end_ts = date_bounds_utc(int(year))
        start_ts = max(start_ts, _MIN_VALID_TS)
        end_ts = min(end_ts, _MAX_VALID_TS)
    else:
        start_ts, end_ts = _MIN_VALID_TS, _MAX_VALID_TS
    sql = (
        f"SELECT CAST(strftime('%Y', {_TS_EXPR}, 'unixepoch') AS INTEGER) AS yr, "
        f"CAST(strftime('%m', {_TS_EXPR}, 'unixepoch') AS INTEGER) AS mo, "
        f"COUNT(*) AS cnt "
        f"FROM media m "
        f"JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        f"GROUP BY yr, mo "
        f"HAVING cnt > 0 "
        f"ORDER BY yr DESC, mo ASC;"
    )
    rows = conn.execute(sql, (start_ts, end_ts)).fetchall()
    result: dict[tuple[int, int], int] = {}
    for yr, mo, cnt in rows:
        if yr is None or mo is None:
            continue
        yi, mi, ci = int(yr), int(mo), int(cnt)
        if 1900 <= yi <= 2100 and 1 <= mi <= 12 and ci > 0:
            result[(yi, mi)] = ci
    return result


def get_timeline_any_year_month_counts(
    repo: Any,
    *,
    include_private: bool = False,
) -> dict[int, int]:
    """Returns {month(1..12): count} aggregated across all populated years."""
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    sql = (
        f"SELECT CAST(strftime('%m', {_TS_EXPR}, 'unixepoch') AS INTEGER) AS mo, "
        f"COUNT(*) AS cnt "
        f"FROM media m "
        f"JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        f"GROUP BY mo "
        f"HAVING cnt > 0 "
        f"ORDER BY mo ASC;"
    )
    rows = conn.execute(sql, (_MIN_VALID_TS, _MAX_VALID_TS)).fetchall()
    return {
        int(mo): int(cnt)
        for mo, cnt in rows
        if mo is not None and 1 <= int(mo) <= 12 and int(cnt) > 0
    }


def get_timeline_daily_counts(
    repo: Any,
    year: int,
    month: int | None = None,
    *,
    include_private: bool = False,
) -> dict[str, int]:
    """Returns {'YYYY-MM-DD': count} for a given month or full calendar year."""
    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    start_ts, end_ts = date_bounds_utc(int(year), int(month) if month is not None else None)
    start_ts = max(start_ts, _MIN_VALID_TS)
    end_ts = min(end_ts, _MAX_VALID_TS)
    sql = (
        f"SELECT strftime('%Y-%m-%d', {_TS_EXPR}, 'unixepoch') AS day_iso, "
        f"COUNT(*) AS cnt "
        f"FROM media m "
        f"JOIN folders f ON m.folder_id = f.id "
        f"WHERE {where} "
        f"GROUP BY day_iso "
        f"HAVING cnt > 0 "
        f"ORDER BY day_iso ASC;"
    )
    rows = conn.execute(sql, (start_ts, end_ts)).fetchall()
    return {str(day_iso): int(cnt) for day_iso, cnt in rows if day_iso and int(cnt) > 0}


def compute_heatmap_level(count: int, max_count: int) -> int:
    """
    Maps a positive item count to a 0..4 heatmap intensity bucket using log scaling
    so a single high-volume burst day does not wash out typical days.
    """
    if count <= 0 or max_count <= 0:
        return 0
    if max_count == 1:
        return 4
    ratio = math.log1p(count) / math.log1p(max_count)
    if ratio <= 0.25:
        return 1
    if ratio <= 0.50:
        return 2
    if ratio <= 0.75:
        return 3
    return 4


def get_timeline_cover_candidates(
    repo: Any,
    *,
    year: int | None = None,
    per_bucket_limit: int = 8,
    include_private: bool = False,
) -> dict[int, list[int]]:
    """
    Returns top cover-photo media_id candidates per populated year (year=None)
    or per populated month 1..12 (year=YYYY). Prefers non-rejected, non-screenshot
    still photos ordered by is_favourite, rating, flag, and recency.
    """
    from src.core.screenshot_detector import screenshot_doc_sql_clause

    conn = repo.engine.catalog_conn()
    where = _visibility_where(include_private=include_private)
    if year is not None:
        start_ts, end_ts = date_bounds_utc(int(year))
        start_ts = max(start_ts, _MIN_VALID_TS)
        end_ts = min(end_ts, _MAX_VALID_TS)
        bucket_expr = f"CAST(strftime('%m', {_TS_EXPR}, 'unixepoch') AS INTEGER)"
        min_b, max_b = 1, 12
    else:
        start_ts, end_ts = _MIN_VALID_TS, _MAX_VALID_TS
        bucket_expr = f"CAST(strftime('%Y', {_TS_EXPR}, 'unixepoch') AS INTEGER)"
        min_b, max_b = 1900, 2100

    scr_clause = screenshot_doc_sql_clause("m")
    limit = max(1, int(per_bucket_limit))
    sql = f"""
        WITH ranked AS (
            SELECT
                {bucket_expr} AS bucket,
                m.id AS media_id,
                COALESCE(m.is_rejected, 0) AS is_rej,
                ROW_NUMBER() OVER (
                    PARTITION BY {bucket_expr}
                    ORDER BY
                        COALESCE(m.is_rejected, 0) ASC,
                        CASE WHEN NOT ({scr_clause}) THEN 0 ELSE 1 END ASC,
                        COALESCE(m.is_video, 0) ASC,
                        COALESCE(m.is_favourite, 0) DESC,
                        COALESCE(m.rating, 0) DESC,
                        COALESCE(m.flag, 0) DESC,
                        {_TS_EXPR} DESC
                ) AS rn
            FROM media m
            JOIN folders f ON m.folder_id = f.id
            WHERE {where}
        )
        SELECT bucket, media_id, is_rej
        FROM ranked
        WHERE rn <= ? AND bucket BETWEEN ? AND ?
        ORDER BY bucket DESC, rn ASC;
    """
    rows = conn.execute(sql, (start_ts, end_ts, limit, min_b, max_b)).fetchall()
    raw_buckets: dict[int, list[tuple[int, int]]] = {}
    for bucket, mid, is_rej in rows:
        if bucket is None or mid is None:
            continue
        raw_buckets.setdefault(int(bucket), []).append((int(mid), int(is_rej or 0)))

    result: dict[int, list[int]] = {}
    for b, items in raw_buckets.items():
        non_rej = [mid for mid, rej in items if rej == 0]
        result[b] = non_rej if non_rej else [mid for mid, _ in items]
    return result


def get_timeline_cover_face_boxes(
    repo: Any,
    media_ids: Sequence[int],
) -> dict[int, list[tuple[float, float, float, float]]]:
    """Returns {media_id: [(rect_x, rect_y, rect_w, rect_h), ...]} for face-aware cover crops."""
    ids = [int(mid) for mid in media_ids if mid is not None]
    if not ids:
        return {}
    conn = repo.engine.catalog_conn()
    out: dict[int, list[tuple[float, float, float, float]]] = {}
    for i in range(0, len(ids), 900):
        chunk = ids[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT media_id, rect_x, rect_y, rect_w, rect_h FROM media_people "
            f"WHERE media_id IN ({ph}) AND rect_w > 0.001;",
            chunk,
        ).fetchall()
        for mid, rx, ry, rw, rh in rows:
            out.setdefault(int(mid), []).append((float(rx), float(ry), float(rw), float(rh)))
    return out


def get_timeline_media_paths(
    repo: Any,
    media_ids: Sequence[int],
) -> dict[int, tuple[str, int]]:
    """Returns {media_id: (full_path, volume_offline)} for local fallback cover decoding."""
    ids = [int(mid) for mid in media_ids if mid is not None]
    if not ids:
        return {}
    conn = repo.engine.catalog_conn()
    out: dict[int, tuple[str, int]] = {}
    for i in range(0, len(ids), 900):
        chunk = ids[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT m.id, f.path, m.filename, COALESCE(f.volume_offline, 0) "
            f"FROM media m JOIN folders f ON m.folder_id = f.id "
            f"WHERE m.id IN ({ph});",
            chunk,
        ).fetchall()
        for mid, fpath, fname, offline in rows:
            out[int(mid)] = (os.path.join(str(fpath), str(fname)), int(offline or 0))
    return out
