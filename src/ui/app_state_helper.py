"""
Persistence helpers for Essentials Photo Gallery grid/view preferences
(grouping, sort order, zoom, layout, visible overlay details, and index visibility).
"""

from __future__ import annotations

from PySide6.QtCore import QSettings, QTimer, Qt
import src.ui.icon_provider as icon_provider

import json
import os
from typing import Any

SETTINGS_ORG = "EssentialsPhotoGallery"
SETTINGS_APP = "EssentialsPhotoGallery"
SETTINGS_MIGRATED_KEY = "migration/settings_v1_migrated"

LEGACY_SETTINGS_STORES: tuple[tuple[str, str], ...] = (
    ("PhotoGallery64", "PhotoGallery64"),
    ("EssentialsPhotoGallery", "MainWindow"),
)

_DB_PATH_KEYS = ("storage/custom_db_dir", "db/custom_dir")


def get_app_settings() -> Any:
    """Return the canonical QSettings('EssentialsPhotoGallery', 'EssentialsPhotoGallery') store."""
    from PySide6.QtCore import QSettings

    return QSettings(SETTINGS_ORG, SETTINGS_APP)


def migrate_legacy_qsettings_if_needed(
    *,
    target_settings: Any | None = None,
    legacy_stores: list[Any] | tuple[Any, ...] | None = None,
) -> bool:
    """
    One-time silent migration copying keys from legacy QSettings stores
    ('PhotoGallery64'/'PhotoGallery64' and 'EssentialsPhotoGallery'/'MainWindow')
    into the canonical 'EssentialsPhotoGallery'/'EssentialsPhotoGallery' store
    without overwriting any key already set in the target store.
    Also rewrites legacy %LOCALAPPDATA%/PhotoGallery prefixes in custom DB path keys.
    Legacy keys are intentionally left intact for rollback safety (Fresh Start clears them).
    Returns True if migration executed, False if skipped or already migrated.
    """
    if target_settings is None and legacy_stores is None and "PYTEST_CURRENT_TEST" in os.environ:
        return False

    from src.utils.paths import rewrite_legacy_appdata_prefix

    target = target_settings if target_settings is not None else get_app_settings()
    if bool(target.value(SETTINGS_MIGRATED_KEY, False, type=bool)):
        return False

    if legacy_stores is None:
        from PySide6.QtCore import QSettings

        stores = [QSettings(org, app) for org, app in LEGACY_SETTINGS_STORES]
    else:
        stores = list(legacy_stores)

    for legacy in stores:
        try:
            keys = legacy.allKeys()
        except Exception:
            continue
        for key in keys:
            if not target.contains(key):
                val = legacy.value(key)
                if key in _DB_PATH_KEYS and isinstance(val, str) and val.strip():
                    val = rewrite_legacy_appdata_prefix(val)
                target.setValue(key, val)

    for path_key in _DB_PATH_KEYS:
        if target.contains(path_key):
            raw = target.value(path_key)
            if isinstance(raw, str) and raw.strip():
                rewritten = rewrite_legacy_appdata_prefix(raw)
                if rewritten != raw:
                    target.setValue(path_key, rewritten)

    target.setValue(SETTINGS_MIGRATED_KEY, True)
    target.sync()
    return True


def _parse_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("true", "1", "yes")


def save_view_preferences(mw: Any, settings: Any) -> None:
    """Saves grid/view preferences from *mw* into *settings* (`QSettings`)."""
    settings.setValue("arrange_by", getattr(mw, "_arrange_by", "date"))
    settings.setValue("reverse_sort", bool(getattr(mw, "_reverse_sort", False)))
    settings.setValue("group_by", getattr(mw, "_group_by", "month"))
    settings.setValue("group_reverse", bool(getattr(mw, "_group_reverse", False)))
    settings.setValue("sort_by", getattr(mw, "_sort_by", "date"))
    settings.setValue("sort_reverse", bool(getattr(mw, "_sort_reverse", False)))
    settings.setValue("zoom_val", int(mw.slider_status_zoom.value()))
    if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "catalog_model"):
        settings.setValue(
            "layout_mode",
            getattr(mw.grid_view.catalog_model, "_layout_mode", "wlpg_grid"),
        )
    if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "is_group_index_enabled"):
        settings.setValue("show_group_index", bool(mw.grid_view.is_group_index_enabled()))
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "grid_visible_details"):
        settings.setValue(
            "visible_details",
            json.dumps(sorted(str(d) for d in mw.ribbon.grid_visible_details())),
        )
        if hasattr(mw.ribbon, "photo_layout_visible_details"):
            settings.setValue(
                "photo_layout_visible_details",
                json.dumps(sorted(str(d) for d in mw.ribbon.photo_layout_visible_details())),
            )
    elif hasattr(mw, "card_delegate") and hasattr(mw.card_delegate, "_visible_details"):
        settings.setValue(
            "visible_details",
            json.dumps(sorted(str(d) for d in mw.card_delegate._visible_details)),
        )


def restore_view_preferences(
    mw: Any, settings: Any, backup_prefs: dict[str, Any] | None = None
) -> None:
    """Restores grid/view preferences onto *mw* from *settings* and optional *backup_prefs*."""
    bprefs = backup_prefs or {}

    zoom_val = settings.value("zoom_val", type=int)
    if not zoom_val and isinstance(bprefs.get("zoom_val"), int):
        zoom_val = int(bprefs["zoom_val"])
    if not (zoom_val and 72 <= int(zoom_val) <= 420):
        zoom_val = 150
    mw.slider_status_zoom.setValue(int(zoom_val))

    saved_layout = settings.value("layout_mode", type=str)
    if saved_layout in ("wlpg_grid", "tiles", "mosaic", "masonry"):
        if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_layout_mode"):
            mw.ribbon.set_layout_mode(saved_layout)
        if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "set_layout_mode"):
            mw.grid_view.set_layout_mode(saved_layout)

    arr_by = settings.value("arrange_by", type=str)
    rev_sort = settings.value("reverse_sort")
    if arr_by:
        mw._arrange_by = arr_by
        mw._reverse_sort = _parse_bool(rev_sort, False)
        if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_arrange_by"):
            mw.ribbon.set_arrange_by(mw._arrange_by, mw._reverse_sort, emit_signal=False)

    grp_by = settings.value("group_by", type=str)
    if grp_by:
        mw._group_by = str(grp_by).lower()
        mw._arrange_by = (
            "date" if mw._group_by in ("month", "auto") else mw._group_by
        )
    grp_rev = settings.value("group_reverse")
    if grp_rev is not None:
        mw._group_reverse = _parse_bool(grp_rev, False)
    elif rev_sort is not None:
        mw._group_reverse = _parse_bool(rev_sort, False)

    srt_by = settings.value("sort_by", type=str)
    if srt_by:
        mw._sort_by = str(srt_by).lower()
    srt_rev = settings.value("sort_reverse")
    if srt_rev is not None:
        mw._sort_reverse = _parse_bool(srt_rev, False)

    if hasattr(mw, "ribbon"):
        mw.ribbon._arrange_by = getattr(mw, "_group_by", "month")
        mw.ribbon._reverse_sort = bool(getattr(mw, "_group_reverse", False))
        if hasattr(mw.ribbon, "btn_reverse_sort"):
            mw.ribbon.btn_reverse_sort.setChecked(mw.ribbon._reverse_sort)
        if hasattr(mw.ribbon, "sync_group_sort_state"):
            mw.ribbon.sync_group_sort_state(
                getattr(mw, "_group_by", "month"),
                bool(getattr(mw, "_group_reverse", False)),
                getattr(mw, "_sort_by", "date"),
                bool(getattr(mw, "_sort_reverse", False)),
            )
    if hasattr(mw, "scope_bar"):
        if hasattr(mw.scope_bar, "sync_quick_group_state"):
            mw.scope_bar.sync_quick_group_state(
                getattr(mw, "_group_by", "month"),
                bool(getattr(mw, "_group_reverse", False)),
            )
        if hasattr(mw.scope_bar, "sync_quick_sort_state"):
            mw.scope_bar.sync_quick_sort_state(
                getattr(mw, "_sort_by", "date"),
                bool(getattr(mw, "_sort_reverse", False)),
            )

    raw_idx = settings.value("show_group_index")
    if raw_idx is not None:
        show_idx = _parse_bool(raw_idx, True)
        if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "set_group_index_enabled"):
            mw.grid_view.set_group_index_enabled(show_idx)
        if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_show_group_index"):
            mw.ribbon.set_show_group_index(show_idx)

    raw_details = settings.value("visible_details", type=str)
    if raw_details:
        try:
            parsed = json.loads(raw_details)
            if isinstance(parsed, list):
                detail_set = {str(x) for x in parsed if x}
                if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "_detail_checkboxes"):
                    mw.ribbon._grid_visible_details = set(detail_set)
                elif hasattr(mw, "_on_details_overlay_changed"):
                    mw._on_details_overlay_changed(detail_set)
        except Exception:
            pass

    raw_photo_details = settings.value("photo_layout_visible_details", type=str)
    photo_detail_set: set[str] = set()
    if raw_photo_details:
        try:
            parsed_p = json.loads(raw_photo_details)
            if isinstance(parsed_p, list):
                photo_detail_set = {str(x) for x in parsed_p if x}
        except Exception:
            photo_detail_set = set()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "_photo_layout_visible_details"):
        mw.ribbon._photo_layout_visible_details = set(photo_detail_set)

    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "_sync_detail_buttons_for_layout"):
        mw.ribbon._sync_detail_buttons_for_layout()
        mw.ribbon.details_overlay_changed.emit(set(mw.ribbon._visible_details))


def has_private_pin() -> bool:
    """Return True when a private-folder PIN hash is configured in QSettings."""
    return bool(str(get_app_settings().value("privacy/pin_hash", "") or "").strip())


def get_private_auth_mode() -> str:
    """Return private folder unlock mode: 'none', 'pin', or 'windows'."""
    mode = str(get_app_settings().value("privacy/auth_mode", "") or "").strip().lower()
    if mode in ("none", "pin", "windows"):
        return mode
    return "pin" if has_private_pin() else "none"

# Consolidated MRU tags, save/restore app state handlers

def _load_saved_mru_tags(self) -> list[str]:
    """Loads persisted most-recently-used descriptive tags from QSettings / settings.json."""
    try:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        raw = settings.value("recent_descriptive_tags")
        if isinstance(raw, str) and raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()][:15]
        elif isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()][:15]
    except Exception:
        pass
    try:
        from src.utils.paths import get_app_data_dir
        s_path = get_app_data_dir() / "settings.json"
        if s_path.exists():
            data = json.loads(s_path.read_text(encoding="utf-8"))
            parsed = data.get("recent_descriptive_tags")
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()][:15]
    except Exception:
        pass
    return []


def _record_mru_descriptive_tag(self, tag_path: str) -> None:
    """Promotes tag_path to the front of the MRU list and persists it."""
    clean = str(tag_path).strip()
    if not clean:
        return
    cur = getattr(self, "_mru_descriptive_tags", [])
    self._mru_descriptive_tags = [
        clean,
        *[t for t in cur if t.lower() != clean.lower()],
    ][:15]
    try:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("recent_descriptive_tags", json.dumps(self._mru_descriptive_tags))
    except Exception:
        pass
    try:
        from src.utils.paths import get_app_data_dir
        s_path = get_app_data_dir() / "settings.json"
        pref_data: dict[str, Any] = {}
        if s_path.exists():
            try:
                pref_data = json.loads(s_path.read_text(encoding="utf-8"))
            except Exception:
                pref_data = {}
        pref_data["recent_descriptive_tags"] = list(self._mru_descriptive_tags)
        s_path.write_text(json.dumps(pref_data, indent=2), encoding="utf-8")
    except Exception:
        pass


def _save_app_state(self, force: bool = False) -> None:
    """Persists window geometry, filter query, selected folder, docks, and view mode to QSettings."""
    if not force and "PYTEST_CURRENT_TEST" in os.environ:
        return
    try:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("windowState", self.saveState())
        filter_state = self.left_nav_dock.current_filter_state()
        settings.setValue("filter_state", json.dumps(filter_state))
        ws_snap = getattr(self, "_create_ws_snapshot", None)
        if getattr(self, "_active_create_workspace", None) is not None and ws_snap is not None:
            settings.setValue("tag_dock_visible", bool(ws_snap.get("tag_visible", True)))
            settings.setValue("nav_dock_visible", bool(ws_snap.get("nav_visible", True)))
            current_view = "viewer" if ws_snap.get("was_viewer") else "grid"
        else:
            settings.setValue("tag_dock_visible", not self.right_tag_dock.isHidden())
            mv = getattr(self, "_media_viewer", None)
            if mv is not None and self.central_stack.currentWidget() == mv:
                settings.setValue("nav_dock_visible", getattr(self, "_nav_dock_was_visible", True))
            else:
                settings.setValue("nav_dock_visible", not self.left_nav_dock.isHidden())
            current_view = "grid"
            if mv is not None and self.central_stack.currentWidget() == mv:
                current_view = "viewer"
            elif self.central_stack.currentWidget() == getattr(self, "_map_view", None):
                current_view = "map"
        settings.setValue("filmstrip_visible", bool(getattr(self, "_filmstrip_viewer_enabled", False)))
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
            settings.setValue("filmstrip_height", int(self.bottom_dock.saved_filmstrip_height()))
        from src.ui.app_state_helper import save_view_preferences

        save_view_preferences(self, settings)
        settings.setValue("view_mode", current_view)

        lead_id = (
            self.media_viewer.current_media_id
            if current_view == "viewer"
            else (self._lead_selected_id or (self._selected_ids[0] if self._selected_ids else None))
        )
        if lead_id is not None:
            settings.setValue("last_selected_id", lead_id)

        settings.setValue("nav_show_dates", getattr(self.left_nav_dock, "_show_dates", True))
        settings.setValue("nav_show_tags", getattr(self.left_nav_dock, "_show_tags", True))
        settings.setValue("nav_show_people", getattr(self.left_nav_dock, "_show_people", True))
        settings.setValue("nav_show_ratings", getattr(self.left_nav_dock, "_show_ratings", True))
        settings.setValue("nav_show_places", getattr(self.left_nav_dock, "_show_places", True))
        settings.setValue("nav_show_albums", getattr(self.left_nav_dock, "_show_albums", True))
        settings.setValue("nav_show_cameras", getattr(self.left_nav_dock, "_show_cameras", False))
        settings.setValue("nav_show_subjects", getattr(self.left_nav_dock, "_show_subjects", False))
        settings.setValue("favourites_enabled", getattr(self, "favourites_enabled", True))
        settings.setValue("smart_show_favourites", getattr(self.left_nav_dock, "_show_smart_favourites", True))
        settings.setValue("smart_show_picked", getattr(self.left_nav_dock, "_show_smart_picked", True))
        settings.setValue("smart_show_rejected", getattr(self.left_nav_dock, "_show_smart_rejected", True))
        settings.setValue("smart_show_unflagged", getattr(self.left_nav_dock, "_show_smart_unflagged", False))
        settings.setValue("smart_show_recently_added", getattr(self.left_nav_dock, "_show_smart_recently_added", True))
        settings.setValue("smart_show_last_import", getattr(self.left_nav_dock, "_show_smart_last_import", True))
        settings.setValue("nav_section_order", json.dumps(self.left_nav_dock.get_section_order()))
        settings.setValue("find_people_enabled", getattr(self, "find_people_enabled", True))
        settings.setValue("tooltip_previews", getattr(self, "tooltip_previews", True))
        settings.setValue("jpeg_quality", getattr(self, "jpeg_quality", 90))
        settings.setValue("retention_days", getattr(self, "retention_days", 180))
        settings.setValue("write_back_paused", getattr(self, "write_back_paused", True))
        settings.setValue("theme", self.current_theme)
        settings.setValue("icon_theme", getattr(self, "current_icon_theme", "wlpg_aero"))

        # Also persist core user preferences to %LOCALAPPDATA%/EssentialsPhotoGallery/settings.json
        # ensuring they survive application reinstalls, updates, and registry resets.
        try:
            from src.utils.paths import get_app_data_dir
            settings_json_path = get_app_data_dir() / "settings.json"
            pref_data = {
                "write_back_paused": bool(getattr(self, "write_back_paused", True)),
                "theme": getattr(self, "current_theme", "wlpg_aero"),
                "icon_theme": getattr(self, "current_icon_theme", "wlpg_aero"),
                "nav_show_dates": getattr(self.left_nav_dock, "_show_dates", True),
                "nav_show_tags": getattr(self.left_nav_dock, "_show_tags", True),
                "nav_show_people": getattr(self.left_nav_dock, "_show_people", True),
                "nav_show_ratings": getattr(self.left_nav_dock, "_show_ratings", True),
                "nav_show_places": getattr(self.left_nav_dock, "_show_places", True),
                "nav_show_cameras": getattr(self.left_nav_dock, "_show_cameras", False),
                "nav_show_subjects": getattr(self.left_nav_dock, "_show_subjects", False),
                "find_people_enabled": getattr(self, "find_people_enabled", True),
                "tooltip_previews": getattr(self, "tooltip_previews", True),
                "jpeg_quality": getattr(self, "jpeg_quality", 90),
                "retention_days": getattr(self, "retention_days", 180),
                "zoom_val": self.slider_status_zoom.value(),
                "recent_descriptive_tags": list(getattr(self, "_mru_descriptive_tags", [])),
            }
            with open(settings_json_path, "w", encoding="utf-8") as f:
                json.dump(pref_data, f, indent=2)
        except Exception:
            pass
    except Exception:
        pass


def _restore_app_state(self, force: bool = False) -> None:
    """Restores window geometry, filter query, selected folder, docks, and view mode from QSettings."""
    if not force and "PYTEST_CURRENT_TEST" in os.environ:
        return
    try:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        # Load backup preferences from %LOCALAPPDATA%/EssentialsPhotoGallery/settings.json if present
        backup_prefs: dict[str, Any] = {}
        try:
            from src.utils.paths import get_app_data_dir
            settings_json_path = get_app_data_dir() / "settings.json"
            if settings_json_path.exists():
                with open(settings_json_path, "r", encoding="utf-8") as f:
                    backup_prefs = json.load(f)
        except Exception:
            backup_prefs = {}
        if not getattr(self, "_geometry_state_restored", False):
            geom = settings.value("geometry")
            if geom is not None:
                self.restoreGeometry(geom)
            win_state = settings.value("windowState")
            if win_state is not None:
                self.restoreState(win_state)
            self._geometry_state_restored = True
        self._filmstrip_viewer_enabled = str(settings.value("filmstrip_visible", "false")).lower() in ("true", "1")
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
            fs_h = settings.value("filmstrip_height", type=int)
            if fs_h and fs_h >= 92:
                self.bottom_dock.set_saved_filmstrip_height(fs_h)
            self.bottom_dock.hide()

        f_json = settings.value("filter_state")
        if f_json and isinstance(f_json, str):
            try:
                f_dict = json.loads(f_json)
                self.left_nav_dock.restore_filter_state(f_dict)
            except Exception:
                pass

        from src.ui.app_state_helper import restore_view_preferences

        restore_view_preferences(self, settings, backup_prefs)

        tag_visible = settings.value("tag_dock_visible")
        if tag_visible is not None:
            is_vis = str(tag_visible).lower() in ("true", "1")
            self.right_tag_dock.setVisible(is_vis)
            if hasattr(self.ribbon, "btn_toggle_tag_pane"):
                self.ribbon.btn_toggle_tag_pane.setChecked(is_vis)

        view_mode = settings.value("view_mode", type=str)
        nav_visible = settings.value("nav_dock_visible")
        if nav_visible is not None:
            is_nav_vis = str(nav_visible).lower() in ("true", "1")
        else:
            is_nav_vis = True
        if view_mode != "viewer":
            is_nav_vis = True
        self.left_nav_dock.setVisible(is_nav_vis)
        if is_nav_vis:
            self.left_nav_dock.show()
            if hasattr(self.ribbon, "btn_toggle_nav_pane"):
                self.ribbon.btn_toggle_nav_pane.setChecked(True)
        self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)

        def _to_bool(val, default):
            if val is None:
                return default
            return str(val).lower() in ("true", "1")

        def _get_val(key, default):
            v = settings.value(key)
            if v is not None:
                return v
            return backup_prefs.get(key, default)

        self.nav_show_dates = _to_bool(_get_val("nav_show_dates", True), True)
        self.nav_show_tags = _to_bool(_get_val("nav_show_tags", True), True)
        self.nav_show_people = _to_bool(_get_val("nav_show_people", True), True)
        self.nav_show_ratings = _to_bool(_get_val("nav_show_ratings", True), True)
        self.nav_show_places = _to_bool(_get_val("nav_show_places", True), True)
        self.nav_show_albums = _to_bool(_get_val("nav_show_albums", True), True)
        self.nav_show_cameras = _to_bool(_get_val("nav_show_cameras", False), False)
        self.nav_show_subjects = _to_bool(_get_val("nav_show_subjects", False), False)
        raw_order = _get_val("nav_section_order", None)
        if raw_order:
            try:
                parsed_order = json.loads(str(raw_order)) if isinstance(raw_order, str) else list(raw_order)
                if isinstance(parsed_order, list):
                    self.left_nav_dock.set_section_order(parsed_order)
            except Exception:
                pass
        self.find_people_enabled = _to_bool(_get_val("find_people_enabled", True), True)
        self.auto_group_bursts = _to_bool(_get_val("auto_group_bursts", False), False)
        self.auto_group_raw_jpeg = _to_bool(_get_val("auto_group_raw_jpeg", True), True)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_photo_grouping_state"):
            self.ribbon.set_photo_grouping_state(
                auto_bursts=self.auto_group_bursts,
                auto_raw_jpeg=self.auto_group_raw_jpeg,
            )
        self.set_badge_visibility(
            flags=_to_bool(_get_val("badge_show_flags", True), True),
            favourites=_to_bool(_get_val("badge_show_favourites", True), True),
            groups=_to_bool(_get_val("badge_show_groups", True), True),
            motion=_to_bool(_get_val("badge_show_motion", True), True),
            hdr=_to_bool(_get_val("badge_show_hdr", False), False),
            geotagged=_to_bool(_get_val("badge_show_geotagged", False), False),
            desc_tags=_to_bool(_get_val("badge_show_desc_tags", False), False),
            people_tags=_to_bool(_get_val("badge_show_people_tags", False), False),
            save=False,
        )
        self.tooltip_previews = _to_bool(_get_val("tooltip_previews", True), True)
        self.jpeg_quality = int(_get_val("jpeg_quality", 90))
        self.retention_days = int(_get_val("retention_days", 180))
        self.write_back_paused = _to_bool(_get_val("write_back_paused", True), True)
        self.xmp_daemon.set_paused(self.write_back_paused)
        self.ribbon.set_write_back_paused(self.write_back_paused)

        self.left_nav_dock.set_navigation_sections_visibility(
            show_dates=self.nav_show_dates,
            show_tags=self.nav_show_tags,
            show_people=self.nav_show_people,
            show_ratings=self.nav_show_ratings,
            show_places=self.nav_show_places,
            show_albums=self.nav_show_albums,
            show_cameras=self.nav_show_cameras,
            show_subjects=self.nav_show_subjects,
        )
        if self.nav_show_subjects:
            if self._defer_initial_load and "PYTEST_CURRENT_TEST" not in os.environ:
                QTimer.singleShot(700, self._refresh_subjects_nav_counts)
            else:
                self._refresh_subjects_nav_counts()
        elif (
            "PYTEST_CURRENT_TEST" not in os.environ
            and getattr(self, "semantic_repo", None) is not None
            and getattr(self, "semantic_engine", None) is not None
            and self.semantic_engine.is_available()
        ):
            QTimer.singleShot(2500, self._prewarm_semantic_matrix_async)
        from src.ui.smart_album_visibility import load_builtin_smart_visibility_prefs as _load_sv
        _sv_m = _load_sv()["maintenance"]
        self.left_nav_dock.set_builtin_smart_albums_visibility(
            favourites=_to_bool(_get_val("smart_show_favourites", True), True),
            picked=_to_bool(_get_val("smart_show_picked", True), True),
            rejected=_to_bool(_get_val("smart_show_rejected", True), True),
            unflagged=_to_bool(_get_val("smart_show_unflagged", False), False),
            recently_added=_to_bool(_get_val("smart_show_recently_added", True), True),
            last_import=_to_bool(_get_val("smart_show_last_import", True), True),
            maintenance=_sv_m,
            emit_signal=False,
        )

        saved_theme = _get_val("theme", "wlpg_aero")
        if saved_theme and saved_theme in ("wlpg_aero", "modern", "dark", "dark_modern"):
            if getattr(self, "current_theme", None) != saved_theme:
                self.apply_theme(saved_theme)
        saved_icon_theme = _get_val("icon_theme", "wlpg_aero")
        if saved_icon_theme and saved_icon_theme in ("wlpg_aero", "fluent", "minimal"):
            if getattr(self, "current_icon_theme", None) != saved_icon_theme:
                self.current_icon_theme = saved_icon_theme
                icon_provider.set_icon_theme(saved_icon_theme)
                self._on_icon_theme_changed(saved_icon_theme)
                if hasattr(self, "left_nav_dock") and self.left_nav_dock is not None:
                    self.left_nav_dock.refresh_icons()
                if hasattr(self, "ribbon"):
                    self.ribbon.refresh_icons()

        # Defer phantom/duplicate person-tag cleanup so it never blocks app launch
        QTimer.singleShot(
            2200,
            lambda: self._safe_deduplicate_media_people_async(),
        )

        # Restore un-pinned private folders visibility across restarts
        try:
            if bool(settings.value("ui/show_private_folders", False, type=bool)):
                from src.ui.app_state_helper import get_private_auth_mode, has_private_pin

                if get_private_auth_mode() == "none" and not has_private_pin():
                    self.set_show_private_folders(True)
        except Exception:
            pass

        # Re-run query with restored filter
        from src.utils.scan_logger import record_startup_timing

        record_startup_timing("restore_pre_query")
        records = self.rebuild_and_run_query()
        record_startup_timing("restore_query_done")
        self._did_initial_query = True
        if len(records) == 0 and self.catalog_repo.get_total_media_count() > 0:
            # Restored filter produced 0 results (e.g. stale/conflicting sub-filter from prior session).
            # Reset to All Media so the user never starts with an empty/blank gallery.
            self.left_nav_dock.clear_all_filters()
            records = self.rebuild_and_run_query()

        last_id = settings.value("last_selected_id", type=int)
        view_mode = settings.value("view_mode", type=str)
        if last_id and any(r.id == last_id for r in records):
            if view_mode == "viewer":
                self.open_single_viewer(last_id)
            else:
                self._selected_ids = [last_id]
                self._lead_selected_id = last_id
                summary = self.catalog_repo.get_selection_summary([last_id])
                self.right_tag_dock.bind_selection([last_id], summary)
                self.grid_view.select_media_id(last_id)
    except Exception:
        pass
