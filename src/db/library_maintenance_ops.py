"""
Qt-free, cv2-free Library Maintenance ("Fix My Library") built-in Smart Album queries.

Defines the 6 read-only catalog health views shown inside AlbumsView without
cluttering the left navigation sidebar, along with SQL predicates shared between
summary counts and CatalogRepository.query_media_records().
"""

from __future__ import annotations

import sqlite3
from typing import Any

MAINTENANCE_SMART_ALBUMS: tuple[dict[str, str], ...] = (
    {
        "key": "ungeotagged",
        "name": "Ungeotagged Photos",
        "description": "Items with no GPS coordinates or location name recorded.",
        "predicate": (
            "(m.lat IS NULL OR m.lon IS NULL OR (ABS(m.lat) < 1e-5 AND ABS(m.lon) < 1e-5)) "
            "AND COALESCE(TRIM(m.location_name), '') = ''"
        ),
        "allow_missing": "0",
    },
    {
        "key": "missing_date",
        "name": "Missing Capture Date",
        "description": "Items without an EXIF capture date (date_taken is unset or zero).",
        "predicate": "(m.date_taken IS NULL OR m.date_taken = 0)",
        "allow_missing": "0",
    },
    {
        "key": "unrated",
        "name": "Unrated",
        "description": "Items that have not yet been given a star rating.",
        "predicate": "COALESCE(m.rating, 0) = 0",
        "allow_missing": "0",
    },
    {
        "key": "untagged",
        "name": "Untagged",
        "description": "Items that have no descriptive tags assigned.",
        "predicate": "NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id)",
        "allow_missing": "0",
    },
    {
        "key": "untagged_people",
        "name": "Untagged People",
        "description": "Items containing detected faces that are not yet confirmed or named.",
        "predicate": "EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND mp.state = 0)",
        "allow_missing": "0",
    },
    {
        "key": "offline_missing",
        "name": "Offline / Missing Files",
        "description": "Items marked missing on disk or located inside an offline folder or volume.",
        "predicate": "(COALESCE(m.is_missing, 0) = 1 OR COALESCE(f.volume_offline, 0) = 1)",
        "allow_missing": "1",
    },
)

MAINTENANCE_KEYS: frozenset[str] = frozenset(item["key"] for item in MAINTENANCE_SMART_ALBUMS)
_MAINTENANCE_BY_KEY: dict[str, dict[str, str]] = {item["key"]: item for item in MAINTENANCE_SMART_ALBUMS}


def get_maintenance_album_spec(key: str | None) -> dict[str, str] | None:
    """Return the built-in maintenance view definition for ``key``, or None."""
    if not key:
        return None
    norm = str(key).strip().lower()
    if norm.startswith("maintenance:"):
        norm = norm.split(":", 1)[1].strip()
    return _MAINTENANCE_BY_KEY.get(norm)


def normalize_maintenance_key(key: str | None) -> str | None:
    """Normalize a raw key (with or without 'maintenance:' prefix) to a known key or None."""
    spec = get_maintenance_album_spec(key)
    return spec["key"] if spec is not None else None


def build_maintenance_filter_clause(
    maintenance_filter: str,
    *,
    alias: str = "m",
    folder_alias: str = "f",
) -> tuple[str, bool]:
    """
    Build the SQL predicate and ``allow_missing_media`` flag for a maintenance view key.

    When ``allow_missing_media`` is True (only ``"offline_missing"``), callers must
    skip the default ``COALESCE(m.is_missing, 0) = 0`` catalog guard.
    """
    spec = get_maintenance_album_spec(maintenance_filter)
    if spec is None:
        return ("", False)
    key = spec["key"]
    a = alias
    fa = folder_alias
    online_guard = (
        f"NOT EXISTS (SELECT 1 FROM folders {fa}_om "
        f"WHERE {fa}_om.id = {a}.folder_id AND COALESCE({fa}_om.volume_offline, 0) = 1)"
    )
    if key == "ungeotagged":
        return (
            f"((({a}.lat IS NULL OR {a}.lon IS NULL OR (ABS({a}.lat) < 1e-5 AND ABS({a}.lon) < 1e-5)) "
            f"AND COALESCE(TRIM({a}.location_name), '') = '') AND {online_guard})",
            False,
        )
    if key == "missing_date":
        return (f"(({a}.date_taken IS NULL OR {a}.date_taken = 0) AND {online_guard})", False)
    if key == "unrated":
        return (f"(COALESCE({a}.rating, 0) = 0 AND {online_guard})", False)
    if key == "untagged":
        return (f"(NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = {a}.id) AND {online_guard})", False)
    if key == "untagged_people":
        return (
            f"(EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = {a}.id AND mp.state = 0) AND {online_guard})",
            False,
        )
    if key == "offline_missing":
        return (
            f"(COALESCE({a}.is_missing, 0) = 1 OR EXISTS ("
            f"SELECT 1 FROM folders {fa}_om WHERE {fa}_om.id = {a}.folder_id "
            f"AND COALESCE({fa}_om.volume_offline, 0) = 1))",
            True,
        )
    return ("", False)


def get_library_maintenance_summaries(
    conn: sqlite3.Connection,
    *,
    include_private: bool = False,
) -> list[dict[str, Any]]:
    """
    Compute live counts and up to 3 preview cover media_ids for each of the
    6 built-in Library Maintenance smart views.
    """
    vis_clauses = [
        "COALESCE(f.monitor_mode, 'always') != 'excluded'",
        "m.live_companion_for_id IS NULL",
        "(m.stack_parent_id IS NULL OR m.stack_parent_id = m.id)",
    ]
    if not include_private:
        vis_clauses.append("COALESCE(f.is_private, 0) = 0")
    vis_sql = " AND ".join(vis_clauses)
    present_sql = f"{vis_sql} AND COALESCE(m.is_missing, 0) = 0 AND COALESCE(f.volume_offline, 0) = 0"

    # Batch the 3 single-table present-item counts in one scan.
    agg_row = conn.execute(
        f"""
        SELECT
            SUM(CASE WHEN (m.lat IS NULL OR m.lon IS NULL OR (ABS(m.lat) < 1e-5 AND ABS(m.lon) < 1e-5))
                          AND COALESCE(TRIM(m.location_name), '') = '' THEN 1 ELSE 0 END),
            SUM(CASE WHEN m.date_taken IS NULL OR m.date_taken = 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN COALESCE(m.rating, 0) = 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM media_tags mt WHERE mt.media_id = m.id) THEN 1 ELSE 0 END),
            SUM(CASE WHEN EXISTS (SELECT 1 FROM media_people mp WHERE mp.media_id = m.id AND mp.state = 0) THEN 1 ELSE 0 END)
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE {present_sql};
        """
    ).fetchone()

    counts: dict[str, int] = {
        "ungeotagged": int((agg_row[0] if agg_row else 0) or 0),
        "missing_date": int((agg_row[1] if agg_row else 0) or 0),
        "unrated": int((agg_row[2] if agg_row else 0) or 0),
        "untagged": int((agg_row[3] if agg_row else 0) or 0),
        "untagged_people": int((agg_row[4] if agg_row else 0) or 0),
    }

    offline_row = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM media m
        JOIN folders f ON f.id = m.folder_id
        WHERE {vis_sql}
          AND (COALESCE(m.is_missing, 0) = 1 OR COALESCE(f.volume_offline, 0) = 1);
        """
    ).fetchone()
    counts["offline_missing"] = int((offline_row[0] if offline_row else 0) or 0)

    summaries: list[dict[str, Any]] = []
    for item in MAINTENANCE_SMART_ALBUMS:
        key = item["key"]
        item_count = counts.get(key, 0)
        preview_ids: list[int] = []
        if item_count > 0:
            base_where = vis_sql if item["allow_missing"] == "1" else present_sql
            pred = item["predicate"]
            rows = conn.execute(
                f"""
                SELECT m.id
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE {base_where} AND {pred}
                ORDER BY
                    COALESCE(m.is_rejected, 0) ASC,
                    COALESCE(m.date_taken, m.mtime, 0) DESC,
                    m.id DESC
                LIMIT 3;
                """
            ).fetchall()
            preview_ids = [int(r[0]) for r in rows]
        summaries.append(
            {
                "key": key,
                "name": item["name"],
                "item_count": item_count,
                "preview_media_ids": preview_ids,
                "description": item["description"],
            }
        )
    return summaries
