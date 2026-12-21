"""
Extracted MainWindow WorldMapView lazy controller & filter synchronization helpers.
Zero imports from src.ui.main_window; map_view / QtWebEngineWidgets imported lazily inside functions only.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer


def _ensure_map_view(mw: Any) -> WorldMapView:
    if mw._map_view is None:
        from src.ui.map_view import WorldMapView

        mw._map_view = WorldMapView(mw.central_stack)
        mw._map_view.bind_repository(mw.catalog_repo, mw.thumb_repo)
        mw._map_view.bind_thumbnail_pool(
            mw.thumbnail_pool,
            is_paused_fn=lambda: bool(getattr(mw, "_workers_paused", False)),
        )
        mw._map_view.close_requested.connect(mw.show_grid_view)
        mw._map_view.filter_to_bbox_requested.connect(mw.on_map_bbox_filter_requested)
        mw._map_view.cluster_selected.connect(mw._on_map_cluster_selected)
        mw._map_view.cluster_open_requested.connect(mw._on_map_cluster_clicked_data)
        mw._map_view.map_background_clicked.connect(mw._on_map_bg_clicked)
        mw._map_view.bbox_changed.connect(mw._on_map_bbox_changed)
        mw._map_view.map_stats_Changed.connect(mw._on_map_stats_changed)
        mw._map_view.open_media_requested.connect(mw.open_single_viewer)
        mw.right_tag_dock.map_location_selected.connect(mw._on_dock_map_location_selected)
        mw._map_view.apply_theme_mode(getattr(mw, "current_theme", "wlpg_aero"))
        mw.central_stack.addWidget(mw._map_view)
    return mw._map_view


def _on_map_stats_changed(
    mw: Any, geotagged_count: int, cluster_count: int, _total_items: int
) -> None:
    if (
        mw._map_view is not None
        and mw.central_stack.currentWidget() == mw._map_view
        and hasattr(mw, "lbl_status_counts")
    ):
        suffix = " (filtered)" if mw._map_view.has_active_map_filters() else ""
        mw.lbl_status_counts.setText(
            f"{geotagged_count:,} geotagged items in {cluster_count:,} clusters{suffix}"
        )


def _on_ribbon_map_filters_changed(
    mw: Any, year: int | None, person_id: int | None, min_rating: int | None
) -> None:
    mv = mw._ensure_map_view()
    mv.set_map_filters(year=year, person_id=person_id, min_rating=min_rating, fit=False)
    total = sum(c.get("count", 0) for c in mv.current_clusters)
    mw._on_map_stats_changed(total, len(mv.current_clusters), total)
    mw.right_tag_dock.set_total_view_count(total)
    mw.right_tag_dock.set_map_clusters(mv.current_clusters)


def _on_ribbon_map_location_chosen(mw: Any, lat: float, lon: float, _label: str) -> None:
    mv = mw._ensure_map_view()
    mv.fly_to(lat, lon, zoom=13)


def _on_ribbon_map_location_search(mw: Any, query: str) -> None:
    mv = mw._ensure_map_view()
    mv.fly_to_place(query, zoom=13)


def _prewarm_map_view_idle(mw: Any) -> None:
    """No-op: WorldMapView initializes on demand when World Map is clicked (avoids 3s post-launch main-thread QWebEngine freeze)."""
    return


def _on_ribbon_map_scope_changed(mw: Any, use_current_view: bool) -> None:
    mw._map_scope_override = bool(use_current_view)
    mv = mw._ensure_map_view()
    if use_current_view:
        ids = mw._get_current_view_scope_ids()
        if hasattr(mw.ribbon, "set_map_scope_ui"):
            mw.ribbon.set_map_scope_ui(True, len(ids))
        mv.set_scope_media_ids(ids, fit=True)
    else:
        if hasattr(mw.ribbon, "set_map_scope_ui"):
            mw.ribbon.set_map_scope_ui(False, 0)
        mv.set_scope_media_ids(None, fit=True)


def show_map_view(mw: Any) -> None:
    mv = mw._ensure_map_view()
    mw.central_stack.setCurrentWidget(mv)
    mw.ribbon.set_active_mode("map")
    mw.left_nav_dock.hide()
    mw.right_tag_dock.hide()
    if hasattr(mw, "bottom_dock") and mw.bottom_dock is not None:
        mw.bottom_dock.hide()
    if hasattr(mw.ribbon, "sync_map_pane_buttons"):
        mw.ribbon.sync_map_pane_buttons(
            mw.left_nav_dock.isVisible(), mw.right_tag_dock.isVisible()
        )
    if hasattr(mw.ribbon, "sync_map_style_button"):
        mw.ribbon.sync_map_style_button(mv.map_style)
    if hasattr(mw.ribbon, "populate_map_filters") and hasattr(mw, "catalog_repo"):
        if mv.is_data_dirty() or not getattr(mw, "_map_filters_populated", False):
            try:
                years = mv.get_cached_geotagged_years() if hasattr(mv, "get_cached_geotagged_years") else mw.catalog_repo.get_geotagged_years()
            except Exception:
                years = []
            try:
                people = mw.catalog_repo.get_people_list()
            except Exception:
                people = []
            mw.ribbon.populate_map_filters(years, people)
            mw._map_filters_populated = True
    if hasattr(mw.ribbon, "set_map_filter_ui"):
        mw.ribbon.set_map_filter_ui(*mv.active_map_filters)

    # Scope World Map automatically to active Folder / Album / Smart Album / Search when filtered,
    # unless user explicitly toggled Entire Library via the Map Scope button.
    override = getattr(mw, "_map_scope_override", None)
    use_current_view = mw._has_active_grid_scope_filter() if override is None else bool(override)
    scope_ids = mw._get_current_view_scope_ids() if use_current_view else None
    if hasattr(mw.ribbon, "set_map_scope_ui"):
        mw.ribbon.set_map_scope_ui(use_current_view, len(scope_ids or []))
    if scope_ids is not None or mv._scope_media_ids is not None:
        mv.set_scope_media_ids(scope_ids, fit=True)

    if not getattr(mw, "_map_view_initialized", False):
        mw._map_view_initialized = True
        if scope_ids is None:
            if getattr(mv, "web_view", None) is not None and hasattr(mv, "refresh_overview_async"):
                mv.refresh_overview_async(fit=True)
            else:
                mv.fit_to_photos()
    elif mv.is_data_dirty() and scope_ids is None:
        if getattr(mv, "web_view", None) is not None and hasattr(mv, "refresh_overview_async"):
            mv.refresh_overview_async(fit=False)
        else:
            mv.refresh_current_viewport()
    if getattr(mv, "_web_loaded", False) and getattr(mv, "web_view", None) is not None:
        QTimer.singleShot(60, mv.safe_invalidate_map_size)
    total = sum(c.get("count", 0) for c in mv.current_clusters)
    mw._on_map_stats_changed(total, len(mv.current_clusters), total)
    mw.right_tag_dock.set_total_view_count(total)
    mw.right_tag_dock.set_map_clusters(mv.current_clusters)
    if not mw._is_navigating_history:
        mw._push_nav_state({"view": "map"})


def _apply_active_map_filters_to_grid(mw: Any) -> bool:
    """Carry active Map Ribbon filters (year, person, rating) into Grid and SearchScopeBar."""
    mv = mw._map_view
    if mv is None or not mv.has_active_map_filters():
        return False
    year, person_id, min_rating = mv.active_map_filters
    ratings: tuple[int, ...] = ()
    if min_rating == 0:
        ratings = (0,)
    elif min_rating is not None:
        ratings = tuple(range(min_rating, 6))
    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
        mw.left_nav_dock.restore_filter_state(
            {
                "date_year": year,
                "person_ids": (person_id,) if person_id is not None else (),
                "ratings": ratings,
            }
        )
    if hasattr(mw, "grid_view") and mw.grid_view is not None:
        mw.grid_view.set_person_header(person_id)
    if person_id is None and hasattr(mw, "card_delegate") and mw.card_delegate is not None:
        mw.card_delegate.set_face_crop_person_id(None)
    return True


def on_map_bbox_filter_requested(
    mw: Any, min_lat: float, max_lat: float, min_lon: float, max_lon: float
) -> None:
    mw._active_bbox = (min_lat, max_lat, min_lon, max_lon)
    mw._active_map_media_ids = None
    mw._active_map_location_label = f"Map Area ({min_lat:.1f}°, {min_lon:.1f}° to {max_lat:.1f}°, {max_lon:.1f}°)"
    mw.ribbon.set_scope_label(
        f"Map Area ({min_lat:.1f}°..{max_lat:.1f}°, {min_lon:.1f}°..{max_lon:.1f}°)"
    )
    has_map_filters = mw._apply_active_map_filters_to_grid()
    mw.show_grid_view()
    if has_map_filters:
        mw._update_scope_bar_visibility()
    mw.rebuild_and_run_query()
    if not mw._is_navigating_history:
        mw._push_nav_state({
            "view": "grid_map_bbox",
            "bbox": mw._active_bbox,
            "location_label": mw._active_map_location_label,
            "filter": mw.left_nav_dock.current_filter_state(),
        })


def _on_map_cluster_selected(mw: Any, media_ids: list[int], label: str = "") -> None:
    if not media_ids:
        return
    # If huge cluster selection, avoid heavy synchronous full tag dock extraction on UI thread
    if len(media_ids) > 1000:
        mw._selected_ids = [int(x) for x in media_ids[:1000]]
        mw._lead_selected_id = mw._selected_ids[0]
        lead_detail = mw.catalog_repo.get_media_detail(mw._lead_selected_id)
        summary = {
            "count": len(media_ids),
            "lead": lead_detail,
            "total_size": 0,
            "common_rating": None,
            "common_flag": None,
            "tags": [],
            "people": [],
        }
        mw.right_tag_dock.bind_selection(mw._selected_ids, summary)
    else:
        from src.ui.async_ui_workers import bind_selection_summary_async

        mw._selected_ids = [int(x) for x in media_ids]
        mw._lead_selected_id = mw._selected_ids[0]
        bind_selection_summary_async(mw, mw._selected_ids)
    from src.ui.exiftool_enrichment_helper import (
        cancel_exiftool_enrichment,
        schedule_exiftool_enrichment,
    )
    if len(mw._selected_ids) == 1:
        schedule_exiftool_enrichment(mw, mw._selected_ids[0])
    else:
        cancel_exiftool_enrichment(mw)


def _on_map_bg_clicked(mw: Any) -> None:
    mw._selected_ids = []
    mw._lead_selected_id = None
    mw.right_tag_dock.bind_selection([], {"count": 0})
    if mw._map_view is not None:
        total = sum(c.get("count", 0) for c in mw._map_view.current_clusters)
        mw.right_tag_dock.set_total_view_count(total)


def _on_map_bbox_changed(
    mw: Any, min_lat: float, max_lat: float, min_lon: float, max_lon: float
) -> None:
    if mw._map_view is not None:
        clusters = mw._map_view.current_clusters
        total = sum(c.get("count", 0) for c in clusters)
        mw.right_tag_dock.set_total_view_count(total)
        mw.right_tag_dock.set_map_clusters(clusters)


def _on_dock_map_location_selected(
    mw: Any, media_ids: list[int], label: str, lat: float, lon: float
) -> None:
    mw._on_map_cluster_selected(media_ids, label)
    if mw._map_view is not None:
        mw._map_view.fly_to(lat, lon, zoom=13)


def _on_map_cluster_clicked(mw: Any, media_ids: list[int]) -> None:
    if not media_ids:
        return
    if len(media_ids) == 1:
        mw.open_single_viewer(int(media_ids[0]))
    else:
        mw.filter_gallery_to_map_selection(media_ids)


def _on_map_cluster_clicked_data(mw: Any, media_ids: list[int], label: str = "") -> None:
    if not media_ids:
        return
    if len(media_ids) == 1:
        mw.open_single_viewer(int(media_ids[0]))
    else:
        loc_label = label or f"{len(media_ids)} items"
        mw.filter_gallery_to_map_selection(media_ids, loc_label)


def filter_gallery_to_map_selection(
    mw: Any, media_ids: list[int], location_label: str = ""
) -> None:
    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
        mw.left_nav_dock.clear_all_filters(emit_signal=False)
    mw._search_text = ""
    if hasattr(mw, "scope_bar"):
        mw.scope_bar.clear_search_input()
    if hasattr(mw, "_hybrid_search"):
        mw._hybrid_search.reset()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "search_input") and mw.ribbon.search_input is not None:
        mw.ribbon.search_input.clear()
    mw._active_tag_ids = []
    mw._active_person_ids = []
    mw._active_date_filter = None
    mw._active_rating_filter = 0
    mw._active_flag_filter = False
    has_map_filters = mw._apply_active_map_filters_to_grid()

    mw._active_map_media_ids = list(media_ids)
    mw._active_bbox = None
    count = len(media_ids)
    display_label = (
        f"📍 {location_label} ({count} items)"
        if location_label and f"{count}" not in location_label
        else f"📍 {location_label or f'{count} items'}"
    )
    mw._active_map_location_label = display_label
    mw.ribbon.set_scope_label(display_label)
    mw.show_grid_view()
    if has_map_filters:
        mw._update_scope_bar_visibility()
    mw.rebuild_and_run_query()
    if not mw._is_navigating_history:
        mw._push_nav_state({
            "view": "grid_map_selection",
            "media_ids": list(media_ids),
            "location_label": display_label,
            "filter": mw.left_nav_dock.current_filter_state(),
        })
