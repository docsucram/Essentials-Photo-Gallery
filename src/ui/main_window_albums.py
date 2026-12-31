"""
Static & Smart Album handlers extracted from src/ui/main_window.py.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QInputDialog, QLabel, QMessageBox, QVBoxLayout


def _refresh_albums_ui(mw: Any) -> None:
    if hasattr(mw, "left_nav_dock"):
        mw.left_nav_dock.refresh_albums_only(mw.catalog_repo)
    av = getattr(mw, "_albums_view", None)
    if av is not None:
        av.refresh()
        mw._update_status_counts()

def add_media_to_album(mw: Any, album_id: int, media_ids: Sequence[int]) -> int:
    """Add ``media_ids`` into Static Album ``album_id`` and refresh UI."""
    mids = [int(m) for m in media_ids]
    if not mids:
        return 0
    added = mw.catalog_repo.add_media_to_album(int(album_id), mids)
    mw._refresh_albums_ui()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"Added {len(mids)} item(s) to album.")
    return added

def create_album_from_media(mw: Any, media_ids: Sequence[int]) -> int | None:
    """Prompt for an Album name, create it, and add ``media_ids`` to it."""
    mids = [int(m) for m in media_ids]
    name, ok = QInputDialog.getText(mw, "New Album", "Album name:")
    if not ok or not name.strip():
        return None
    try:
        aid = mw.catalog_repo.create_album(name.strip())
    except Exception as exc:
        QMessageBox.warning(mw, "New Album", f"Could not create album: {exc}")
        return None
    if mids:
        mw.catalog_repo.add_media_to_album(aid, mids)
    mw._refresh_albums_ui()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"Created album '{name.strip()}' with {len(mids)} item(s).")
    return aid

def save_group_as_album(mw: Any, group_title: str, media_ids: list[int]) -> int | None:
    """One-click Save Trip / Event (or any Grid group) as a virtual Album."""
    if not media_ids:
        return None
    from PySide6.QtWidgets import QInputDialog

    default_name = str(group_title or "New Trip").strip()
    name, ok = QInputDialog.getText(
        mw,
        "Save as Album",
        f"Album name for {len(media_ids):,} item(s):",
        text=default_name,
    )
    if not ok or not name.strip():
        return None
    try:
        aid = mw.catalog_repo.create_album(name.strip())
    except Exception as exc:
        QMessageBox.warning(mw, "Save as Album", f"Could not create album: {exc}")
        return None
    mw.catalog_repo.add_media_to_album(aid, media_ids)
    mw._refresh_albums_ui()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(
            f"✓ Saved album '{name.strip()}' with {len(media_ids):,} item(s).", 4000
        )
    return aid

def remove_media_from_album(mw: Any, album_id: int, media_ids: Sequence[int]) -> int:
    """Remove ``media_ids`` from Static Album ``album_id`` (non-destructive)."""
    mids = [int(m) for m in media_ids]
    if not mids:
        return 0
    removed = mw.catalog_repo.remove_media_from_album(int(album_id), mids)
    mw._refresh_albums_ui()
    if mw.left_nav_dock.active_album_id() == int(album_id):
        mw.rebuild_and_run_query()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message(f"Removed {removed} item(s) from album.")
    return removed

def set_album_cover(mw: Any, album_id: int, media_id: int) -> None:
    """Sets ``media_id`` as the cover photo for Static Album ``album_id`` and refreshes UI."""
    mw.catalog_repo.set_album_cover(int(album_id), int(media_id))
    mw._refresh_albums_ui()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message("Updated album cover.")

def set_smart_album_cover(mw: Any, smart_album_id: int, media_id: int) -> None:
    """Sets ``media_id`` as the cover photo for Smart Album ``smart_album_id`` and refreshes UI."""
    mw.catalog_repo.set_smart_album_cover(int(smart_album_id), int(media_id))
    mw._refresh_albums_ui()
    if hasattr(mw, "show_status_message"):
        mw.show_status_message("Updated smart album cover.")

def _open_cover_picker_dialog(
    mw: Any, title: str, candidates: list[dict[str, Any]], on_picked: Any
) -> None:
    from PySide6.QtWidgets import QDialogButtonBox, QListWidget, QListWidgetItem
    dlg = QDialog(mw)
    dlg.setWindowTitle(title)
    dlg.resize(560, 420)
    vbox = QVBoxLayout(dlg)
    lbl = QLabel("Double-click a photo or select one and click OK to set as cover:", dlg)
    vbox.addWidget(lbl)

    list_w = QListWidget(dlg)
    list_w.setViewMode(QListWidget.ViewMode.IconMode)
    list_w.setResizeMode(QListWidget.ResizeMode.Adjust)
    list_w.setIconSize(QSize(112, 112))
    list_w.setGridSize(QSize(130, 144))
    list_w.setSpacing(8)
    list_w.setMovement(QListWidget.Movement.Static)

    from src.db.repository import ThumbnailRepository
    thumb_repo = ThumbnailRepository(mw.engine)
    for cand in candidates[:120]:
        mid = int(cand["id"])
        item = QListWidgetItem(cand["filename"])
        item.setData(Qt.ItemDataRole.UserRole, mid)
        blob = thumb_repo.get_thumbnail_blob(mid)
        if blob:
            pm = QPixmap()
            if pm.loadFromData(blob):
                item.setIcon(QIcon(pm.scaled(112, 112, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
        if cand.get("is_cover"):
            item.setToolTip("Current album cover")
            list_w.setCurrentItem(item)
        list_w.addItem(item)

    def _pick(it: QListWidgetItem) -> None:
        mid = it.data(Qt.ItemDataRole.UserRole)
        if mid is not None:
            on_picked(int(mid))
            dlg.accept()

    list_w.itemDoubleClicked.connect(_pick)
    vbox.addWidget(list_w, 1)

    btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
    btns.accepted.connect(lambda: _pick(list_w.currentItem()) if list_w.currentItem() else dlg.reject())
    btns.rejected.connect(dlg.reject)
    vbox.addWidget(btns)
    dlg.exec()

def _on_set_album_cover_requested(mw: Any, album_id: int, album_name: str) -> None:
    """Opens a thumbnail picker dialog to choose a cover photo for an album."""
    candidates = mw.catalog_repo.get_album_cover_candidates(int(album_id))
    if not candidates:
        QMessageBox.information(mw, "Set Album Cover", f"Album '{album_name}' has no photos.")
        return
    mw._open_cover_picker_dialog(
        f"Set Album Cover — {album_name}",
        candidates,
        lambda mid: mw.set_album_cover(int(album_id), mid),
    )

def _on_set_smart_album_cover_requested(mw: Any, smart_album_id: int, album_name: str) -> None:
    """Opens a thumbnail picker dialog to choose a cover photo for a Smart Album."""
    candidates = mw.catalog_repo.get_smart_album_cover_candidates(int(smart_album_id))
    if not candidates:
        QMessageBox.information(mw, "Set Album Cover", f"Smart Album '{album_name}' has no photos.")
        return
    mw._open_cover_picker_dialog(
        f"Set Album Cover — {album_name}",
        candidates,
        lambda mid: mw.set_smart_album_cover(int(smart_album_id), mid),
    )

def _on_new_album_requested(mw: Any) -> None:
    selected = mw.grid_view.selected_media_ids() if hasattr(mw, "grid_view") else []
    mw.create_album_from_media(selected)

def _on_rename_album_requested(mw: Any, album_id: int, current_name: str) -> None:
    new_name, ok = QInputDialog.getText(
        mw, "Rename Album", "Album name:", text=current_name
    )
    if not ok or not new_name.strip() or new_name.strip() == current_name:
        return
    try:
        mw.catalog_repo.rename_album(int(album_id), new_name.strip())
    except Exception as exc:
        QMessageBox.warning(mw, "Rename Album", f"Could not rename album: {exc}")
        return
    if mw.left_nav_dock.active_album_id() == int(album_id):
        mw.left_nav_dock._album_name = new_name.strip()
        mw._update_scope_bar_visibility()
    mw._refresh_albums_ui()

def _on_delete_album_requested(mw: Any, album_id: int, current_name: str) -> None:
    resp = QMessageBox.question(
        mw,
        "Delete Album",
        f"Delete album '{current_name}'?\n\nPhotos inside will remain in your gallery.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if resp != QMessageBox.StandardButton.Yes:
        return
    was_active = mw.left_nav_dock.active_album_id() == int(album_id)
    mw.catalog_repo.delete_album(int(album_id))
    if was_active:
        mw.left_nav_dock.clear_all_filters()
    mw._refresh_albums_ui()

def _on_delete_albums_requested(mw: Any, albums: list[tuple[int, str]]) -> None:
    from src.ui.album_delete_helper import confirm_and_delete_albums

    confirm_and_delete_albums(mw, albums)

def _on_new_smart_album_requested(
    mw: Any, initial_name: str = "", initial_rules: dict[str, Any] | None = None
) -> None:
    from src.ui.smart_album_dialog import SmartAlbumDialog

    dlg = SmartAlbumDialog(
        mw.catalog_repo,
        initial_name=initial_name,
        initial_rules=initial_rules,
        title="New Smart Album",
        parent=mw,
    )
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return
    try:
        sid = mw.catalog_repo.create_smart_album(dlg.get_name(), dlg.get_rules_dict())
    except Exception as exc:
        QMessageBox.warning(mw, "New Smart Album", f"Could not create Smart Album: {exc}")
        return
    mw._refresh_albums_ui()
    mw.left_nav_dock._select_smart_album_scope(sid, dlg.get_name())

def _on_edit_smart_album_requested(mw: Any, smart_album_id: int) -> None:
    row = mw.catalog_repo.get_smart_album(int(smart_album_id))
    if not row:
        return
    try:
        parsed_rules = json.loads(row.get("rules_json") or "{}")
    except Exception:
        parsed_rules = {"match_mode": "all", "rules": []}
    from src.ui.smart_album_dialog import SmartAlbumDialog

    dlg = SmartAlbumDialog(
        mw.catalog_repo,
        initial_name=str(row.get("name") or ""),
        initial_rules=parsed_rules,
        title="Edit Smart Album Rules",
        parent=mw,
    )
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return
    try:
        mw.catalog_repo.update_smart_album(
            int(smart_album_id), name=dlg.get_name(), rules_dict=dlg.get_rules_dict()
        )
    except Exception as exc:
        QMessageBox.warning(mw, "Edit Smart Album", f"Could not update Smart Album: {exc}")
        return
    if mw.left_nav_dock.current_filter_state().get("smart_album_id") == int(smart_album_id):
        mw.left_nav_dock._smart_album_name = dlg.get_name()
        mw._update_scope_bar_visibility()
        mw._last_applied_smart_album_defaults_id = None
        apply_smart_album_view_defaults(mw, int(smart_album_id))
        mw.rebuild_and_run_query()
    mw._refresh_albums_ui()

def _on_rename_smart_album_requested(mw: Any, smart_album_id: int, current_name: str) -> None:
    new_name, ok = QInputDialog.getText(
        mw, "Rename Smart Album", "Smart Album name:", text=current_name
    )
    if not ok or not new_name.strip() or new_name.strip() == current_name:
        return
    try:
        mw.catalog_repo.update_smart_album(int(smart_album_id), name=new_name.strip())
    except Exception as exc:
        QMessageBox.warning(mw, "Rename Smart Album", f"Could not rename Smart Album: {exc}")
        return
    if mw.left_nav_dock.current_filter_state().get("smart_album_id") == int(smart_album_id):
        mw.left_nav_dock._smart_album_name = new_name.strip()
        mw._update_scope_bar_visibility()
    mw._refresh_albums_ui()

def _on_delete_smart_album_requested(mw: Any, smart_album_id: int, current_name: str) -> None:
    resp = QMessageBox.question(
        mw,
        "Delete Smart Album",
        f"Delete Smart Album '{current_name}'?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if resp != QMessageBox.StandardButton.Yes:
        return
    was_active = (
        mw.left_nav_dock.current_filter_state().get("smart_album_id") == int(smart_album_id)
    )
    mw.catalog_repo.delete_smart_album(int(smart_album_id))
    if was_active:
        mw.left_nav_dock.clear_all_filters()
    mw._refresh_albums_ui()

def _on_delete_smart_albums_requested(mw: Any, smart_albums: list[tuple[int, str]]) -> None:
    from src.ui.album_delete_helper import confirm_and_delete_smart_albums

    confirm_and_delete_smart_albums(mw, smart_albums)

def _build_rules_dict_from_current_filter(mw: Any) -> dict[str, Any]:
    """Convert active LeftNavDock + search bar facets into a Smart Album rule tree."""
    state = mw.left_nav_dock.current_filter_state()
    rules: list[dict[str, Any]] = []

    if state.get("folder_id") is not None:
        rules.append({"field": "folder", "op": "in_folder", "value": int(state["folder_id"])})
    if state.get("date_year") is not None:
        yr = int(state["date_year"])
        mo = state.get("date_month")
        dy = state.get("date_day")
        if mo is not None and dy is not None:
            rules.append(
                {"field": "date_taken", "op": "eq", "value": f"{yr:04d}-{int(mo):02d}-{int(dy):02d}"}
            )
        else:
            rules.append({"field": "year", "op": "eq", "value": str(yr)})
            if mo is not None:
                rules.append({"field": "month", "op": "eq", "value": str(int(mo))})
    elif state.get("date_month") is not None:
        rules.append({"field": "month", "op": "eq", "value": str(int(state["date_month"]))})

    people_lookup = {
        int(p["id"]): str(p.get("name") or "")
        for p in mw.catalog_repo.get_people_list()
    }
    for pid in state.get("person_ids") or ():
        pname = people_lookup.get(int(pid), "").strip()
        rules.append({"field": "people", "op": "includes", "value": pname or int(pid)})

    tag_lookup = {
        int(t["id"]): str(t.get("full_path") or t.get("name") or "")
        for t in mw.catalog_repo.get_tag_tree()
    }
    for tid in state.get("include_tag_ids") or ():
        tname = tag_lookup.get(int(tid))
        if tname:
            rules.append({"field": "tag", "op": "includes", "value": tname})
    for tid in state.get("exclude_tag_ids") or ():
        tname = tag_lookup.get(int(tid))
        if tname:
            rules.append({"field": "tag", "op": "excludes", "value": tname})
    if state.get("untagged_only"):
        rules.append({"field": "tag", "op": "is_empty", "value": ""})

    ratings = sorted(state.get("ratings") or ())
    if len(ratings) == 1:
        rules.append({"field": "rating", "op": "eq", "value": int(ratings[0])})
    elif ratings:
        rules.append({"field": "rating", "op": "gte", "value": int(min(ratings))})

    if state.get("flagged_only"):
        rules.append({"field": "flag", "op": "is_flagged", "value": ""})

    m_type = str(state.get("media_type") or "").lower()
    if m_type == "image":
        rules.append({"field": "media_type", "op": "is", "value": "photo"})
    elif m_type in ("video", "raw"):
        rules.append({"field": "media_type", "op": "is", "value": m_type})

    o_filt = str(state.get("orientation_filter") or "").lower()
    if o_filt in ("landscape", "portrait", "square"):
        rules.append({"field": "orientation", "op": "is", "value": o_filt})

    if getattr(mw, "_search_text", "").strip():
        rules.append(
            {"field": "caption_filename", "op": "contains", "value": mw._search_text.strip()}
        )
    if getattr(mw, "_active_map_location_label", None):
        rules.append(
            {
                "field": "place",
                "op": "contains",
                "value": str(mw._active_map_location_label),
            }
        )
    return {"match_mode": "all", "rules": rules}

def _on_save_filter_as_smart_album_requested(mw: Any) -> None:
    rules_dict = mw._build_rules_dict_from_current_filter()
    mw._on_new_smart_album_requested(initial_name="", initial_rules=rules_dict)


def _find_smart_album_id_by_name(repo: Any, target_name: str) -> int | None:
    """Return the id of the first smart album matching target_name (case-insensitive)."""
    needle = target_name.strip().lower()
    engine = getattr(repo, "engine", None)
    if engine is not None and hasattr(engine, "catalog_conn"):
        row = engine.catalog_conn().execute(
            "SELECT id FROM smart_albums WHERE LOWER(TRIM(name)) = ? ORDER BY id ASC LIMIT 1;",
            (needle,),
        ).fetchone()
        return int(row[0]) if row is not None else None
    if hasattr(repo, "get_smart_albums_with_counts"):
        for r in repo.get_smart_albums_with_counts():
            if str(r.get("name") or "").strip().lower() == needle:
                return int(r["id"])
    return None


def activate_builtin_smart_album(mw: Any, key: str) -> None:
    """Activate a built-in Smart Album or Library Maintenance view and switch to Gallery Grid."""
    from src.db.library_maintenance_ops import normalize_maintenance_key

    mw._active_map_media_ids = None
    norm = str(key or "").strip().lower()
    maint_key = normalize_maintenance_key(norm)
    if maint_key is not None:
        mw._favourites_only = False
        if hasattr(mw, "_clear_scope_for_builtin_smart_album"):
            mw._clear_scope_for_builtin_smart_album()
        nav = getattr(mw, "left_nav_dock", None)
        if nav is not None and hasattr(nav, "set_maintenance_filter"):
            nav.set_maintenance_filter(maint_key)
        mw.show_grid_view()
        return
    if norm == "favourites":
        mw._on_favourite_filter_selected(True)
        target_type, target_payload = "favourites", True
    elif norm == "picked":
        mw._on_nav_smart_flag_selected(1)
        target_type, target_payload = "smart_flag", 1
    elif norm == "rejected":
        mw._on_nav_smart_flag_selected(-1)
        target_type, target_payload = "smart_flag", -1
    elif norm == "unflagged":
        mw._on_nav_smart_flag_selected(0)
        target_type, target_payload = "smart_flag", 0
    elif norm == "last_import":
        mw._favourites_only = False
        if hasattr(mw, "_clear_scope_for_builtin_smart_album"):
            mw._clear_scope_for_builtin_smart_album()
        mw._active_last_import = True
        nav = getattr(mw, "left_nav_dock", None)
        if nav is not None and hasattr(nav, "refresh_albums_only") and getattr(mw, "catalog_repo", None) is not None:
            has_li_node = False
            root_smart = getattr(nav, "root_smart_albums", None)
            if root_smart is not None:
                from src.ui.left_nav_dock import _NODE_TYPE_ROLE
                for i in range(root_smart.childCount()):
                    if root_smart.child(i).data(0, _NODE_TYPE_ROLE) == "smart_last_import":
                        has_li_node = True
                        break
            if not has_li_node:
                nav.refresh_albums_only(mw.catalog_repo)
        if hasattr(mw, "_update_scope_bar_visibility"):
            mw._update_scope_bar_visibility()
        if hasattr(mw, "rebuild_and_run_query"):
            mw.rebuild_and_run_query()
        if not getattr(mw, "_is_navigating_history", False) and hasattr(mw, "_push_nav_state"):
            nav_st = dict(nav.current_filter_state()) if (nav is not None and hasattr(nav, "current_filter_state")) else {}
            nav_st["last_import_only"] = True
            mw._push_nav_state({"view": "grid", "filter": nav_st, "last_import_only": True})
        if hasattr(mw, "show_grid_view"):
            mw.show_grid_view()
        target_type, target_payload = "smart_last_import", "last_import"
    elif norm == "recently_added":
        import json as _json
        repo = getattr(mw, "catalog_repo", None)
        if repo is None:
            return
        mw._favourites_only = False
        if hasattr(mw, "_clear_scope_for_builtin_smart_album"):
            mw._clear_scope_for_builtin_smart_album()
        sid = _find_smart_album_id_by_name(repo, "Recently Added")
        if sid is None:
            rules_json = _json.dumps(
                {
                    "match_mode": "all",
                    "rules": [{"field": "date_added", "op": "in_relative", "value": "last_30_days"}],
                    "sort_by": "added_at",
                }
            )
            sid = repo.create_smart_album("Recently Added", rules_json)
            if hasattr(mw, "refresh_navigation_and_autocomplete"):
                mw.refresh_navigation_and_autocomplete()
        if hasattr(mw, "_on_albums_view_smart_album_selected"):
            mw._on_albums_view_smart_album_selected(sid, "Recently Added")
        elif hasattr(mw, "left_nav_dock") and hasattr(mw.left_nav_dock, "_select_smart_album_scope"):
            mw.left_nav_dock._select_smart_album_scope(smart_album_id=sid, smart_album_name="Recently Added")
        mw.show_grid_view()
        return
    else:
        return

    nav = getattr(mw, "left_nav_dock", None)
    root_smart = getattr(nav, "root_smart_albums", None)
    tree = getattr(nav, "tree", None)
    if root_smart is not None and tree is not None:
        from src.ui.left_nav_dock import _NODE_PAYLOAD_ROLE, _NODE_TYPE_ROLE

        for i in range(root_smart.childCount()):
            child = root_smart.child(i)
            if (
                child.data(0, _NODE_TYPE_ROLE) == target_type
                and child.data(0, _NODE_PAYLOAD_ROLE) == target_payload
            ):
                tree.blockSignals(True)
                tree.setCurrentItem(child)
                tree.blockSignals(False)
                break
    mw.show_grid_view()


def apply_smart_album_view_defaults(mw: Any, smart_album_id: int) -> None:
    """Apply optional per-album sort_by, sort_order, and group_by defaults on single Smart Album activation."""
    sid = int(smart_album_id)
    if getattr(mw, "_last_applied_smart_album_defaults_id", None) == sid:
        return
    mw._last_applied_smart_album_defaults_id = sid
    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return
    row = repo.get_smart_album(sid)
    if not row:
        return
    rules_dict = row.get("rules")
    if not isinstance(rules_dict, dict):
        try:
            rules_dict = json.loads(row.get("rules_json") or "{}")
        except Exception:
            return
    if not isinstance(rules_dict, dict):
        return

    sort_by = rules_dict.get("sort_by")
    sort_order = rules_dict.get("sort_order")
    group_by = rules_dict.get("group_by")
    if sort_by is None and sort_order is None and group_by is None:
        return

    if sort_by is not None:
        mw._sort_by = str(sort_by).strip().lower()
    if sort_order in ("asc", "desc"):
        eff_sort = str(getattr(mw, "_sort_by", "date")).lower()
        mw._sort_reverse = (sort_order == "desc") if eff_sort == "name" else (sort_order == "asc")
    if group_by is not None:
        g_low = str(group_by).strip().lower()
        mw._group_by = g_low
        mw._arrange_by = "date" if g_low in ("month", "auto") else g_low

    ribbon = getattr(mw, "ribbon", None)
    if ribbon is not None:
        ribbon._arrange_by = getattr(mw, "_group_by", "month")
        if hasattr(ribbon, "sync_group_sort_state"):
            ribbon.sync_group_sort_state(
                getattr(mw, "_group_by", "month"),
                bool(getattr(mw, "_group_reverse", False)),
                getattr(mw, "_sort_by", "date"),
                bool(getattr(mw, "_sort_reverse", False)),
            )
    scope_bar = getattr(mw, "scope_bar", None)
    if scope_bar is not None:
        if hasattr(scope_bar, "sync_quick_group_state"):
            scope_bar.sync_quick_group_state(
                getattr(mw, "_group_by", "month"),
                bool(getattr(mw, "_group_reverse", False)),
            )
        if hasattr(scope_bar, "sync_quick_sort_state"):
            scope_bar.sync_quick_sort_state(
                getattr(mw, "_sort_by", "date"),
                bool(getattr(mw, "_sort_reverse", False)),
            )


def _resolve_album_media_and_title(mw: Any, album_kind: str, album_ident: Any) -> tuple[list[int], str]:
    """Resolve eligible still-photo media IDs and display title for an album or built-in smart album."""
    from src.db.repository import FilterQuerySpec

    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return [], ""

    kind = str(album_kind or "").strip().lower()
    spec_kwargs: dict[str, Any] = {
        "media_type": "image",
        "collapse_stacks": False,
    }
    album_title = ""
    if kind == "static":
        aid = int(album_ident)
        spec_kwargs["album_id"] = aid
        try:
            for alb in repo.get_albums_with_counts():
                if int(alb.get("id", -1)) == aid:
                    album_title = str(alb.get("name") or "").strip()
                    break
        except Exception:
            pass
    elif kind == "smart":
        sid = int(album_ident)
        spec_kwargs["smart_album_id"] = sid
        try:
            sa = repo.get_smart_album(sid)
            if sa:
                album_title = str(sa.get("name") or "").strip()
        except Exception:
            pass
    elif kind == "builtin_smart":
        key = str(album_ident or "").strip().lower()
        if key == "favourites":
            spec_kwargs["favourites_only"] = True
            album_title = "Favourites"
        elif key == "picked":
            spec_kwargs["flag_filter"] = 1
            album_title = "Picked"
        elif key == "last_import":
            spec_kwargs["last_import_only"] = True
            album_title = "Last Import"
        elif key == "recently_added":
            album_title = "Recently Added"
            sid = _find_smart_album_id_by_name(repo, "Recently Added")
            if sid is not None:
                spec_kwargs["smart_album_id"] = sid
            else:
                spec_kwargs["smart_album_rules"] = json.dumps(
                    {
                        "match_mode": "all",
                        "rules": [{"field": "date_added", "op": "in_relative", "value": "last_30_days"}],
                        "sort_by": "added_at",
                    }
                )
            spec_kwargs["sort_by"] = "added_at"
        else:
            return [], ""
    else:
        return [], ""

    records = repo.query_media_records(FilterQuerySpec(**spec_kwargs))
    eligible_ids = [
        int(r.id)
        for r in records
        if not bool(getattr(r, "is_video", 0)) and not bool(getattr(r, "is_offline", 0))
    ]
    return eligible_ids, album_title


def create_photo_movie_from_album(mw: Any, album_kind: str, album_ident: Any) -> list[int]:
    """Resolve eligible still-photo media IDs for an album and open Photo Movie."""
    eligible_ids, _album_title = _resolve_album_media_and_title(mw, album_kind, album_ident)
    if not eligible_ids:
        if hasattr(mw, "show_status_message"):
            mw.show_status_message("No available still photos in this album for Photo Movie.", 4000)
        return []
    mw.open_photo_movie_dialog(media_ids=eligible_ids)
    return eligible_ids


def create_web_gallery_from_album(mw: Any, album_kind: str, album_ident: Any) -> list[int]:
    """Resolve eligible still-photo media IDs for an album and open Web Gallery pre-titled."""
    from src.ui.secondary_view_factory import open_web_gallery_workspace

    eligible_ids, album_title = _resolve_album_media_and_title(mw, album_kind, album_ident)
    if not eligible_ids:
        if hasattr(mw, "show_status_message"):
            mw.show_status_message("No available still photos in this album for Web Gallery.", 4000)
        return []
    open_web_gallery_workspace(mw, media_ids=eligible_ids, initial_title=album_title)
    return eligible_ids
