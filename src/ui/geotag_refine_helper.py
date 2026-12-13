"""
On-demand online reverse-geocoding refinement helper (v0.27.0).

Refines coarse offline place names (e.g. 'Kingston upon Thames') into exact
park/landmark/neighbourhood names (e.g. 'Richmond Park, Richmond, England, United Kingdom')
on user request via Komoot Photon / OSM Nominatim, deduplicated on a ~100 m grid in SQLite
and wrapped in a single-step QUndoCommand.

Never imports src.ui.main_window (enforced by test_architecture_boundaries.py).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QUndoCommand

from src.core.geotag_resolver import resolve_location_hierarchy, reverse_geocode_online

logger = logging.getLogger(__name__)


class RefineLocationsUndoCommand(QUndoCommand):
    """Single-step undoable batch update of refined location labels & Place hierarchy."""

    def __init__(
        self,
        db_engine: Any,
        old_rows: dict[int, tuple[float | None, float | None, str | None, str | None, str | None, str | None]],
        new_rows: dict[int, tuple[float | None, float | None, str, str | None, str | None, str | None]],
        on_applied: Callable[[list[int]], None] | None = None,
    ) -> None:
        super().__init__(f"Refine location ({len(new_rows)} item{'s' if len(new_rows) != 1 else ''})")
        self._engine = db_engine
        self._old_rows = dict(old_rows)
        self._new_rows = dict(new_rows)
        self._on_applied = on_applied

    def _apply_map(
        self,
        row_map: dict[int, tuple[float | None, float | None, str | None, str | None, str | None, str | None]],
    ) -> None:
        if not row_map or self._engine is None:
            return
        params = [
            (lat, lon, loc_name, country, state, city, int(mid))
            for mid, (lat, lon, loc_name, country, state, city) in row_map.items()
        ]
        from src.db.connection import SET_DIRTY_IF_WRITABLE_SQL

        with self._engine.write_lock:
            conn = self._engine.catalog_conn()
            conn.executemany(
                f"""
                UPDATE media
                SET lat = ?,
                    lon = ?,
                    location_name = ?,
                    location_country = ?,
                    location_state = ?,
                    location_city = ?,
                    {SET_DIRTY_IF_WRITABLE_SQL}
                WHERE id = ?;
                """,
                params,
            )
            conn.commit()
        if self._on_applied is not None:
            self._on_applied([int(mid) for mid in row_map])

    def redo(self) -> None:
        self._apply_map(self._new_rows)  # type: ignore[arg-type]

    def undo(self) -> None:
        self._apply_map(self._old_rows)


class _RefineLocationWorker(QThread):
    """Background worker refining selected GPS coordinates via ~100 m cached online lookup."""

    progress = Signal(int, int)
    completed = Signal(dict, int, str)  # {mid: place_dict}, network_calls, last_status

    def __init__(
        self,
        targets: list[tuple[int, float, float]],
        db_engine: Any,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._targets = list(targets)
        self._engine = db_engine
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        refined: dict[int, dict[str, Any]] = {}
        mem_grid: dict[tuple[int, int], tuple[dict[str, Any] | None, str]] = {}
        net_calls = 0
        last_status = "empty"
        total = len(self._targets)

        for idx, (mid, lat, lon) in enumerate(self._targets, 1):
            if self._cancelled:
                break
            gkey = (int(round(lat * 1000.0)), int(round(lon * 1000.0)))
            if gkey in mem_grid:
                place, status = mem_grid[gkey]
            else:
                place, status = reverse_geocode_online(lat, lon, db_engine=self._engine, timeout=4.0)
                mem_grid[gkey] = (place, status)
                if status in ("ok", "empty", "offline", "error"):
                    net_calls += 1
            if place is not None:
                refined[int(mid)] = place
            last_status = status
            self.progress.emit(idx, total)

        self.completed.emit(refined, net_calls, last_status)


def start_refine_locations_online(
    *,
    parent: QObject,
    db_engine: Any,
    catalog_repo: Any,
    undo_stack: Any,
    target_ids: Sequence[int],
    status_cb: Callable[[str, int], None],
    refresh_cb: Callable[[list[int]], None],
) -> _RefineLocationWorker | None:
    """
    Launch background online reverse-geocode refinement for `target_ids` that have GPS.
    Returns the started worker (caller should keep a reference until `finished`).
    """
    ids = [int(mid) for mid in target_ids]
    if not ids or db_engine is None or catalog_repo is None:
        return None

    geotag_map = catalog_repo.get_geotag_map(ids)
    gps_targets: list[tuple[int, float, float]] = []
    for mid in ids:
        entry = geotag_map.get(mid)
        if not entry:
            continue
        lat, lon, _loc = entry
        if lat is not None and lon is not None:
            gps_targets.append((mid, float(lat), float(lon)))

    if not gps_targets:
        status_cb("Selected item(s) have no GPS coordinates to refine", 3500)
        return None

    status_cb(f"Refining location for {len(gps_targets)} photo(s)...", 0)
    worker = _RefineLocationWorker(gps_targets, db_engine, parent=parent)

    def _on_done(refined: dict[int, dict[str, Any]], net_calls: int, last_status: str) -> None:
        if not refined:
            if last_status == "offline":
                status_cb("Offline — could not refine location online", 4000)
            elif last_status == "error":
                status_cb("Online location lookup failed", 4000)
            else:
                status_cb("No more specific place name found online", 3500)
            return

        # Snapshot full old columns for exact undo
        mids_list = list(refined.keys())
        placeholders = ",".join("?" for _ in mids_list)
        old_rows: dict[int, tuple[float | None, float | None, str | None, str | None, str | None, str | None]] = {}
        try:
            conn = db_engine.catalog_conn()
            for r in conn.execute(
                f"SELECT id, lat, lon, location_name, location_country, location_state, location_city FROM media WHERE id IN ({placeholders});",
                mids_list,
            ).fetchall():
                old_rows[int(r["id"])] = (
                    r["lat"],
                    r["lon"],
                    r["location_name"],
                    r["location_country"],
                    r["location_state"],
                    r["location_city"],
                )
        except Exception as exc:
            logger.debug("Failed snapshotting old geotag rows: %s", exc)

        new_rows: dict[int, tuple[float | None, float | None, str, str | None, str | None, str | None]] = {}
        for mid, place in refined.items():
            old = old_rows.get(mid)
            lat = old[0] if old else place.get("lat")
            lon = old[1] if old else place.get("lon")
            fmt = str(place.get("formatted_address") or place.get("name") or "").strip()
            if not fmt:
                continue
            country = str(place.get("country") or "").strip() or None
            state = str(place.get("state") or place.get("admin1") or "").strip() or None
            city = str(place.get("city") or place.get("name") or "").strip() or None
            if not country and not state and not city:
                country, state, city, _ = resolve_location_hierarchy(lat, lon, fmt, db_engine=db_engine)
            new_rows[mid] = (lat, lon, fmt, country, state, city)

        if not new_rows:
            status_cb("No location changes applied", 3000)
            return

        cmd = RefineLocationsUndoCommand(db_engine, old_rows, new_rows, on_applied=refresh_cb)
        undo_stack.push(cmd)
        sample_label = next(iter(new_rows.values()))[2]
        if len(new_rows) == 1:
            status_cb(f"✓ Refined location to '{sample_label}'", 4000)
        else:
            api_note = f" ({net_calls} online lookup{'s' if net_calls != 1 else ''})" if net_calls else " (cached)"
            status_cb(f"✓ Refined location on {len(new_rows)} items{api_note}", 4000)

    worker.completed.connect(_on_done)
    worker.finished.connect(worker.deleteLater)
    worker.start()
    return worker
