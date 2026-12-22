"""Lightweight batched SQL query for BottomFilmstripDock override records."""

from __future__ import annotations

import sqlite3
from typing import Any, Sequence


def fetch_filmstrip_records_by_ids(
    conn: sqlite3.Connection,
    media_ids: Sequence[int],
    record_cls: type[Any],
) -> list[Any]:
    """Batch-fetches lightweight MediaItemRecord rows in exact requested order."""
    ids = [int(m) for m in media_ids]
    if not ids:
        return []
    by_id: dict[int, Any] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT m.id, m.folder_id, m.filename, m.size, m.mtime, m.date_taken,
                   m.rating, m.flag, COALESCE(m.is_rejected, 0) AS is_rejected,
                   m.width, m.height, m.orientation, m.is_video,
                   COALESCE(m.caption, '') AS caption,
                   COALESCE(f.volume_offline, 0) AS is_offline,
                   COALESCE(m.is_favourite, 0) AS is_favourite,
                   COALESCE(m.is_live_photo, 0) AS is_live_photo
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.id IN ({ph});
            """,
            chunk,
        ).fetchall()
        for r in rows:
            mid = int(r["id"])
            eff_flag = -1 if int(r["is_rejected"] or 0) else int(r["flag"] or 0)
            eff_dt = int(r["date_taken"]) if r["date_taken"] is not None else int(r["mtime"] or 0)
            by_id[mid] = record_cls(
                id=mid,
                folder_id=int(r["folder_id"]),
                filename=str(r["filename"] or ""),
                size=int(r["size"] or 0),
                mtime=int(r["mtime"] or 0),
                date_taken=eff_dt,
                rating=int(r["rating"] or 0),
                flag=eff_flag,
                width=int(r["width"] or 0),
                height=int(r["height"] or 0),
                orientation=int(r["orientation"] or 1),
                is_video=int(r["is_video"] or 0),
                caption=str(r["caption"] or ""),
                group_key="",
                is_live_photo=int(r["is_live_photo"] or 0),
                is_offline=int(r["is_offline"] or 0),
                is_favourite=int(r["is_favourite"] or 0),
            )
    return [by_id[mid] for mid in ids if mid in by_id]


def compute_restricted_person_ids(
    conn: sqlite3.Connection,
    hidden_fids: Sequence[int],
    priv_clause: str,
) -> frozenset[int]:
    """Returns person IDs appearing ONLY in private/excluded folders using indexed EXISTS."""
    candidate_pids: set[int] = set()
    hidden_list = sorted({int(f) for f in hidden_fids})
    for i in range(0, len(hidden_list), 900):
        chunk = hidden_list[i : i + 900]
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT DISTINCT mp.person_id FROM media m JOIN media_people mp ON mp.media_id = m.id "
            f"WHERE m.folder_id IN ({ph}) AND mp.state = 1 AND mp.person_id IS NOT NULL;",
            chunk,
        ).fetchall()
        for (pid,) in rows:
            candidate_pids.add(int(pid))
    if not candidate_pids:
        return frozenset()
    visible_pids: set[int] = set()
    if len(hidden_list) <= 900:
        hidden_ph = ",".join("?" for _ in hidden_list)
        vis_sql = (
            f"SELECT EXISTS(SELECT 1 FROM media_people mp JOIN media m ON m.id = mp.media_id "
            f"WHERE mp.person_id = ? AND mp.state = 1 AND m.is_missing = 0 AND m.folder_id NOT IN ({hidden_ph}));"
        )
        for cpid in candidate_pids:
            if conn.execute(vis_sql, (cpid, *hidden_list)).fetchone()[0]:
                visible_pids.add(cpid)
    else:
        vis_sql = (
            f"SELECT EXISTS(SELECT 1 FROM media_people mp JOIN media m ON m.id = mp.media_id "
            f"JOIN folders f ON f.id = m.folder_id "
            f"WHERE mp.person_id = ? AND mp.state = 1 AND m.is_missing = 0 AND {priv_clause});"
        )
        for cpid in candidate_pids:
            if conn.execute(vis_sql, (cpid,)).fetchone()[0]:
                visible_pids.add(cpid)
    return frozenset(candidate_pids - visible_pids)

