"""
Persistence helpers for Essentials Photo Gallery grid/view preferences
(grouping, sort order, zoom, layout, visible overlay details, and index visibility).
"""

from __future__ import annotations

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
