"""
On-demand online reverse-geocoding refinement helper (v0.27.0).

Refines coarse offline place names (e.g. 'Kingston upon Thames') into exact
park/landmark/neighbourhood names (e.g. 'Richmond Park, Richmond, England, United Kingdom')
on user request via Komoot Photon / OSM Nominatim, deduplicated on a ~100 m grid in SQLite
and wrapped in a single-step QUndoCommand.

Never imports src.ui.main_window (enforced by test_architecture_boundaries.py).
"""

from __future__ import annotations

import threading
from PySide6.QtCore import QMetaObject, Qt
from PySide6.QtWidgets import QDialog
from src.core.geotag_resolver import resolve_location_query, save_place_to_db
from src.ui.main_window_commands import _BatchGpsMatchUndoCommand, _GeotagUndoCommand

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

# Consolidated geotagging & GPS match handlers

def apply_custom_geotag_label(self, custom_label: str) -> None:
    """Applies a user-chosen custom place label (preserving existing coords or leaving ungeotagged)."""
    target_ids = self.get_active_target_ids()
    clean = str(custom_label or "").strip()
    if not target_ids or not clean:
        return
    geotag_map = self.catalog_repo.get_geotag_map(target_ids)
    keep_lat: float | None = None
    keep_lon: float | None = None
    for mid in target_ids:
        info = geotag_map.get(mid)
        if info and info[0] is not None and info[1] is not None:
            keep_lat, keep_lon = float(info[0]), float(info[1])
            break
    cmd = _GeotagUndoCommand(self, target_ids, keep_lat, keep_lon, clean)
    self.undo_stack.push(cmd)
    self.show_status_message(f"✓ Set custom location '{clean}' on {len(target_ids)} item(s)", 3500)


def apply_geotag_to_selection(self, location_name: str) -> None:
    target_ids = self.get_active_target_ids()
    if not target_ids:
        return
    clean_query = str(location_name or "").strip()
    if not clean_query:
        cmd = _GeotagUndoCommand(self, target_ids, None, None, "")
        self.undo_stack.push(cmd)
        self.show_status_message(f"✓ Cleared geotag on {len(target_ids)} item(s)", 3000)
        return

    bias_lat, bias_lon = self.right_tag_dock.txt_geotag._effective_bias()
    lat, lon, loc_label = resolve_location_query(
        clean_query,
        allow_network=False,
        db_engine=self.engine,
        bias_lat=bias_lat,
        bias_lon=bias_lon,
    )
    if lat is not None and lon is not None:
        cmd = _GeotagUndoCommand(self, target_ids, lat, lon, loc_label)
        self.undo_stack.push(cmd)
        self.show_status_message(f"✓ Tagged location '{loc_label}' on {len(target_ids)} item(s)", 3500)
        return

    import threading
    from src.core.geotag_resolver import search_places_online_status

    gen = int(getattr(self, "_async_geotag_gen", 0)) + 1
    self._async_geotag_gen = gen

    def _bg_resolve() -> None:
        rlat: float | None = None
        rlon: float | None = None
        rlabel = clean_query
        status = "error"
        try:
            hits, status = search_places_online_status(
                clean_query,
                db_engine=self.engine,
                timeout=4.0,
                limit=1,
                bias_lat=bias_lat,
                bias_lon=bias_lon,
            )
            if hits:
                rlat = float(hits[0]["lat"])
                rlon = float(hits[0]["lon"])
                rlabel = str(hits[0].get("formatted_address") or clean_query)
        except Exception:
            status = "error"
        self._pending_async_geotag_result = (
            gen,
            list(target_ids),
            clean_query,
            rlat,
            rlon,
            str(rlabel or ""),
            status,
        )
        QMetaObject.invokeMethod(self, "_finish_async_geotag", Qt.QueuedConnection)

    threading.Thread(target=_bg_resolve, daemon=True).start()


def _finish_async_geotag(self) -> None:
    res = getattr(self, "_pending_async_geotag_result", None)
    if not res:
        return
    self._pending_async_geotag_result = None
    gen, target_ids, clean_query, rlat, rlon, rlabel, status = res
    if gen != getattr(self, "_async_geotag_gen", gen):
        return
    if rlat is not None and rlon is not None:
        final_label = rlabel or clean_query
        cmd = _GeotagUndoCommand(self, target_ids, rlat, rlon, final_label)
        self.undo_stack.push(cmd)
        if self.right_tag_dock.lbl_geotag_status is not None:
            self.right_tag_dock.lbl_geotag_status.setVisible(False)
        self.show_status_message(
            f"✓ Tagged location '{final_label}' on {len(target_ids)} item(s)", 3500
        )
    else:
        self.right_tag_dock.revert_invalid_geotag(clean_query, status=status)
        self.show_status_message(
            f"Location '{clean_query}' not found ({status}) — click the pin icon to set on map",
            4500,
        )


def open_gps_match_dialog(self) -> None:
    """Opens Companion Phone GPS Matching dialog for Grid selection or World Map View."""
    from src.core.gps_matcher import DonorPoint, TargetPhoto
    from src.ui.gps_match_dialog import GpsMatchDialog

    in_map = (
        self._map_view is not None
        and self.central_stack.currentWidget() == self._map_view
    )
    bbox = None
    selected_ids: list[int] = []
    view_ids: list[int] = [int(r.id) for r in getattr(self.catalog_model, "_records", [])][:2500]
    if in_map and self._map_view is not None:
        bbox = (
            float(self._map_view._min_lat),
            float(self._map_view._max_lat),
            float(self._map_view._min_lon),
            float(self._map_view._max_lon),
        )
        cluster_ids = getattr(self, "_selected_ids", [])
        if cluster_ids:
            selected_ids = list(cluster_ids)[:2500]
    else:
        selected_ids = list(self.get_active_target_ids())[:2500]

    def _convert_rows(t_raw: list[dict], d_raw: list[dict]) -> tuple[list[TargetPhoto], list[DonorPoint]]:
        t_list = [
            TargetPhoto(
                media_id=r["id"],
                path=r["path"],
                filename=r["filename"],
                timestamp=r["date_taken"],
                camera_model=r["camera_model"],
            )
            for r in t_raw
        ]
        d_list = [
            DonorPoint(
                media_id=r["id"],
                timestamp=r["date_taken"],
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                location_name=r["location_name"],
                camera_model=r["camera_model"],
                filename=r["filename"],
                path=r.get("path", ""),
                source="catalog",
            )
            for r in d_raw
            if r["lat"] is not None and r["lon"] is not None
        ]
        return t_list, d_list

    def _load_scope(scope_key: str) -> tuple[list[TargetPhoto], list[DonorPoint], str]:
        if scope_key == "map" and bbox is not None:
            t_raw, d_raw, lbl = self.catalog_repo.get_gps_matching_candidates(
                selected_ids=selected_ids,
                bbox=bbox,
            )
        elif scope_key == "selected" and selected_ids:
            t_raw, d_raw, lbl = self.catalog_repo.get_gps_matching_candidates(
                selected_ids=selected_ids,
            )
        elif scope_key == "view" and view_ids:
            t_raw, d_raw, lbl = self.catalog_repo.get_gps_matching_candidates(
                selected_ids=view_ids,
            )
        else:
            return [], [], "Current Scope"
        t_list, d_list = _convert_rows(t_raw, d_raw)
        return t_list, d_list, lbl

    scope_options: list[tuple[str, str]] = []
    if in_map and bbox is not None:
        scope_options.append(("map", "Map Area / Selected Cluster"))
    if len(selected_ids) >= 2:
        scope_options.append(("selected", f"Selected Photos ({len(selected_ids)})"))
    elif len(selected_ids) == 1:
        scope_options.append(("selected", "Selected Photo (1)"))
    if view_ids:
        scope_options.append(("view", f"Current Folder / View ({len(view_ids)})"))

    if not scope_options:
        self.show_status_message(
            "Open a folder or select photos in the Gallery (or zoom into a Map area) to match locations.",
            4000,
        )
        return

    if in_map and bbox is not None:
        initial_scope = "map"
    elif len(selected_ids) >= 2:
        initial_scope = "selected"
    else:
        initial_scope = "view"

    targets, donors, scope_label = _load_scope(initial_scope)

    dlg = GpsMatchDialog(
        targets,
        donors,
        scope_label=scope_label,
        db_engine=self.engine,
        thumb_repo=self.thumb_repo,
        scope_options=scope_options,
        initial_scope=initial_scope,
        scope_loader=_load_scope,
        parent=self,
    )
    if dlg.exec() == QDialog.Accepted:
        chosen = dlg.selected_matches()
        if not chosen:
            return
        shift_sec = dlg.clock_offset_seconds() if dlg.should_shift_timestamps() else 0
        cmd = _BatchGpsMatchUndoCommand(self, chosen, clock_shift_sec=shift_sec)
        if hasattr(self, "undo_stack") and self.undo_stack is not None:
            self.undo_stack.push(cmd)
        else:
            cmd.redo()
        self.show_status_message(
            f"✓ Applied matched GPS locations to {len(chosen)} photo(s) (Ctrl+Z to undo)",
            4500,
        )


def open_adjust_location_dialog(self, *, initial_search: str = "") -> None:
    """Opens interactive map pin adjustment dialog for the active single or group selection."""
    target_ids = self.get_active_target_ids()
    if not target_ids:
        self.show_status_message("Select one or more photos to adjust location", 3000)
        return
    from src.ui.map_view import AdjustLocationDialog

    before_map = self.catalog_repo.get_geotag_map(target_ids)
    init_lat: float | None = None
    init_lon: float | None = None
    init_name = ""
    for mid in target_ids:
        info = before_map.get(mid)
        if not info:
            continue
        lat_val, lon_val, loc_val = info
        if init_lat is None and lat_val is not None and lon_val is not None:
            init_lat = float(lat_val)
            init_lon = float(lon_val)
        loc_txt = str(loc_val or "").strip()
        if loc_txt and not init_name:
            init_name = loc_txt

    ungeotagged_ids = [
        int(mid)
        for mid in target_ids
        if not before_map.get(mid)
        or before_map[mid][0] is None
        or before_map[mid][1] is None
    ]
    dlg = AdjustLocationDialog(
        self,
        db_engine=self.engine,
        initial_lat=init_lat,
        initial_lon=init_lon,
        initial_name=init_name,
        item_count=len(target_ids),
        ungeotagged_count=len(ungeotagged_ids),
        initial_search=initial_search,
    )
    if dlg.exec() == QDialog.Accepted:
        new_lat, new_lon, new_name = dlg.result_geotag()
        apply_ids = (
            ungeotagged_ids
            if (dlg.apply_only_ungeotagged() and ungeotagged_ids)
            else target_ids
        )
        self.apply_adjusted_geotag(apply_ids, new_lat, new_lon, new_name)


def apply_adjusted_geotag(
    self,
    target_ids: Sequence[int],
    lat: float,
    lon: float,
    location_name: str,
) -> None:
    """Applies pin-adjusted coordinates and custom label to single or group selection with undo."""
    ids = [int(mid) for mid in target_ids]
    if not ids:
        return
    final_label = str(location_name or "").strip() or f"{lat:.4f}°, {lon:.4f}°"
    leaf_name = final_label.split(",")[0].strip() or final_label
    save_place_to_db(
        self.engine,
        {
            "name": leaf_name,
            "formatted_address": final_label,
            "lat": float(lat),
            "lon": float(lon),
        },
    )
    cmd = _GeotagUndoCommand(self, ids, float(lat), float(lon), final_label)
    self.undo_stack.push(cmd)
    self._schedule_tag_nav_refresh({"places", "albums"})
    if self.right_tag_dock.lbl_geotag_status is not None:
        self.right_tag_dock.lbl_geotag_status.setVisible(False)
    self.show_status_message(
        f"✓ Updated location '{final_label}' on {len(ids)} item(s)", 3500
    )


def refine_selected_locations_online(self, target_ids: Sequence[int] | None = None) -> None:
    """Refines GPS coordinates of selected photo(s) into exact parks/landmarks via online lookup."""
    from src.ui.geotag_refine_helper import start_refine_locations_online

    ids = list(target_ids) if target_ids is not None else self.get_active_target_ids()
    if not ids:
        self.show_status_message("Select one or more geotagged photos to refine location", 3000)
        return

    def _refresh_after(affected_ids: list[int]) -> None:
        active_ids = self.get_active_target_ids()
        if any(mid in active_ids for mid in affected_ids):
            summary = self.catalog_repo.get_selection_summary(active_ids)
            self.right_tag_dock.bind_selection(active_ids, summary)
        self._schedule_tag_nav_refresh({"places", "albums"})

    self._refine_loc_worker = start_refine_locations_online(
        parent=self,
        db_engine=self.engine,
        catalog_repo=self.catalog_repo,
        undo_stack=self.undo_stack,
        target_ids=ids,
        status_cb=self.show_status_message,
        refresh_cb=_refresh_after,
    )
