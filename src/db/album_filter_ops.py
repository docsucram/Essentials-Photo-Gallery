"""
SQL filter builder for single and multi-selected Static Albums & Smart Albums (v0.27.0).

Supports selecting multiple albums / smart albums simultaneously in `LeftNavigationDock`
by unioning (`OR`) media matched by each selected static album or smart album rule tree.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def build_album_filter_sql(
    conn: Any,
    spec: Any,
    compile_smart_album_where_fn: Callable[[Any], tuple[str, list[Any]]],
) -> tuple[list[str], list[Any]]:
    """
    Return `(where_clauses, params)` matching the union of all selected static and
    smart albums in *spec*.
    """
    eff_album_ids = [int(x) for x in (getattr(spec, "album_ids", ()) or ())]
    if not eff_album_ids and getattr(spec, "album_id", None) is not None:
        eff_album_ids = [int(spec.album_id)]

    eff_smart_ids = [int(x) for x in (getattr(spec, "smart_album_ids", ()) or ())]
    if not eff_smart_ids and getattr(spec, "smart_album_id", None) is not None:
        eff_smart_ids = [int(spec.smart_album_id)]

    union_clauses: list[str] = []
    union_params: list[Any] = []

    if eff_album_ids:
        placeholders = ",".join("?" for _ in eff_album_ids)
        union_clauses.append(
            f"m.id IN (SELECT ai.media_id FROM album_items ai WHERE ai.album_id IN ({placeholders}))"
        )
        union_params.extend(eff_album_ids)

    sa_rules_raw = getattr(spec, "smart_album_rules", None)
    if eff_smart_ids:
        placeholders = ",".join("?" for _ in eff_smart_ids)
        rows = conn.execute(
            f"SELECT id, rules_json FROM smart_albums WHERE id IN ({placeholders});",
            eff_smart_ids,
        ).fetchall()
        rules_by_id = {int(r[0]): r[1] for r in rows}
        for sid in eff_smart_ids:
            raw_json = rules_by_id.get(sid)
            if raw_json is None and sid == getattr(spec, "smart_album_id", None):
                raw_json = sa_rules_raw
            if not raw_json:
                continue
            sa_sql, sa_params = compile_smart_album_where_fn(raw_json)
            if sa_sql:
                union_clauses.append(f"({sa_sql})")
                union_params.extend(sa_params)
    elif sa_rules_raw:
        sa_sql, sa_params = compile_smart_album_where_fn(sa_rules_raw)
        if sa_sql:
            union_clauses.append(f"({sa_sql})")
            union_params.extend(sa_params)

    if union_clauses:
        if len(union_clauses) == 1:
            return [union_clauses[0]], union_params
        return [f"({' OR '.join(union_clauses)})"], union_params

    if eff_smart_ids:
        return ["1 = 0"], []
    return [], []
