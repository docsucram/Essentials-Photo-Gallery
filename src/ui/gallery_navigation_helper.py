"""Helper for 'Go to Folder in Gallery' context-menu action and navigation."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu


def _resolve_media_folder_id(mw: Any, media_id: int) -> int | None:
    """Resolve the catalog folder_id for a media_id from model cache or DB."""
    if hasattr(mw, "catalog_model") and mw.catalog_model is not None:
        idx = mw.catalog_model.record_index_for_id(int(media_id))
        if idx is not None and 0 <= idx < len(mw.catalog_model._records):
            fid = getattr(mw.catalog_model._records[idx], "folder_id", None)
            if fid is not None:
                return int(fid)
    try:
        detail = mw.catalog_repo.get_media_detail(int(media_id))
        fid = detail.get("folder_id") if detail else None
        return int(fid) if fid is not None else None
    except Exception:
        return None


def _has_conflicting_grid_filters(mw: Any, state: dict[str, Any]) -> bool:
    """Return True if any non-folder filter or multi-folder scope is active."""
    if (mw._search_text or "").strip():
        return True
    if any(
        getattr(mw, attr, None)
        for attr in (
            "_active_bbox",
            "_active_subject_ids",
            "_active_map_media_ids",
            "_active_special_people_filter",
            "_active_date_range",
            "_favourites_only",
            "_active_last_import",
        )
    ):
        return True
    folder_ids = state.get("folder_ids") or ()
    if len(folder_ids) > 1:
        return True
    for key in (
        "person_ids",
        "album_id",
        "album_ids",
        "smart_album_id",
        "smart_album_ids",
        "smart_album_rules",
        "include_tag_ids",
        "exclude_tag_ids",
        "untagged_only",
        "date_year",
        "dates",
        "date_from",
        "date_to",
        "location_country",
        "location_state",
        "location_city",
        "locations",
        "ratings",
        "flagged_only",
        "flag_filter",
        "edited_only",
        "edited_filter",
        "favourites_only",
        "color_ids",
        "camera_model",
        "camera_models",
        "lens_model",
        "iso_bucket",
        "focal_bucket",
        "aperture_bucket",
        "bbox",
    ):
        if state.get(key):
            return True
    if state.get("media_type", "all") != "all":
        return True
    if state.get("orientation_filter", "all") != "all":
        return True
    return False


def can_go_to_folder_in_gallery(mw: Any, media_id: int | None) -> bool:
    """Return True unless already in Grid View showing that exact single folder unfiltered."""
    if media_id is None:
        return False
    folder_id = _resolve_media_folder_id(mw, int(media_id))
    if folder_id is None:
        return False
    if hasattr(mw, "central_stack") and hasattr(mw, "grid_view"):
        if mw.central_stack.currentWidget() != mw.grid_view:
            return True
    if not hasattr(mw, "left_nav_dock") or mw.left_nav_dock is None:
        return True
    state = mw.left_nav_dock.current_filter_state()
    if state.get("folder_id") != folder_id:
        return True
    if _has_conflicting_grid_filters(mw, state):
        return True
    return False


def go_to_folder_in_gallery(mw: Any, media_id: int) -> bool:
    """Clear conflicting filters, switch to Grid View on the photo's folder, and select it."""
    folder_id = _resolve_media_folder_id(mw, int(media_id))
    if folder_id is None:
        return False

    # Clear transient viewer / return-target state so show_grid_view lands on grid_view.
    mw._prev_central_widget = None
    mw.viewer_nav_media_ids = None

    # Clear conflicting MainWindow-level filters and search text.
    mw._search_text = ""
    mw._active_bbox = None
    mw._active_subject_ids = None
    mw._active_subject_label = ""
    mw._active_map_media_ids = None
    mw._active_map_location_label = None
    mw._active_special_people_filter = None
    mw._active_special_people_label = None
    mw._active_date_range = None
    mw._active_date_label = None
    mw._favourites_only = False
    mw._active_last_import = False
    if hasattr(mw, "scope_bar") and mw.scope_bar is not None:
        mw.scope_bar.clear_search_input()
    if hasattr(mw, "ribbon") and getattr(mw.ribbon, "search_input", None) is not None:
        mw.ribbon.search_input.clear()

    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
        mw.left_nav_dock.clear_all_filters(emit_signal=False)
        mw.left_nav_dock.select_folder(folder_id)

    if hasattr(mw, "central_stack") and hasattr(mw, "grid_view"):
        if mw.central_stack.currentWidget() != mw.grid_view:
            mw.show_grid_view()

    mw._scroll_to_top_pending = False
    if hasattr(mw, "grid_view") and mw.grid_view is not None:
        mw.grid_view.set_selected_media_ids([int(media_id)], scroll_lead=True)
        mw.grid_view.setFocus()
    return True


def open_file_location_or_fallback(main_win: Any, media_id: int | None, file_path: Any) -> None:
    """Open file location via MainWindow or OS file manager fallback."""
    if hasattr(main_win, "open_file_location_for_media") and media_id is not None:
        main_win.open_file_location_for_media(media_id)
    elif file_path:
        import os
        import subprocess
        import sys
        from pathlib import Path

        p = Path(file_path)
        if sys.platform == "win32":
            subprocess.Popen(f'explorer.exe /select,"{os.path.normpath(str(p.resolve()))}"')
        else:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.parent)))


def add_go_to_folder_action(
    menu: QMenu,
    main_win: Any,
    media_id: int | None,
    icon_fn: Callable[[str, int], QIcon],
) -> QAction | None:
    """Add 'Go to Folder in Gallery' to a photo/video context menu for cataloged items."""
    if media_id is None or not hasattr(main_win, "go_to_folder_in_gallery"):
        return None
    act = menu.addAction(icon_fn("go_to_folder", 16), "Go to Folder in Gallery")
    enabled = True
    if hasattr(main_win, "can_go_to_folder_in_gallery"):
        enabled = bool(main_win.can_go_to_folder_in_gallery(int(media_id)))
    act.setEnabled(enabled)
    mid = int(media_id)
    act.triggered.connect(lambda: main_win.go_to_folder_in_gallery(mid))
    return act


def resolve_viewer_step_target(mw: Any, curr_id: int, delta: int) -> int | None:
    """Resolve the next media_id for SingleMediaViewer Next/Prev navigation."""
    nav_ids = getattr(mw, "viewer_nav_media_ids", None)
    if nav_ids:
        pos = nav_ids.index(int(curr_id)) if int(curr_id) in nav_ids else 0
        return int(nav_ids[(pos + delta) % len(nav_ids)])

    records = mw.catalog_model._records
    pos = mw.catalog_model.record_index_for_id(curr_id) if records else None
    if pos is None:
        try:
            det = mw.catalog_repo.get_media_detail(curr_id)
            fid = det.get("folder_id")
            if fid is not None and hasattr(mw.left_nav_dock, "select_folder"):
                mw.left_nav_dock.select_folder(int(fid))
            else:
                mw.left_nav_dock.clear_all_filters()
            records = mw.rebuild_and_run_query()
            pos = mw.catalog_model.record_index_for_id(curr_id)
        except Exception:
            pos = None
    if not records or pos is None:
        return None
    return int(records[(pos + delta) % len(records)].id)
