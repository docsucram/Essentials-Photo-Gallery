"""
Persistence helpers for Essentials Photo Gallery grid/view preferences
(grouping, sort order, zoom, layout, visible overlay details, and index visibility).
"""

from __future__ import annotations

import json
from typing import Any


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
    if hasattr(mw, "card_delegate") and hasattr(mw.card_delegate, "_visible_details"):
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
                    for k, chk in mw.ribbon._detail_checkboxes.items():
                        chk.blockSignals(True)
                        chk.setChecked(k in detail_set)
                        chk.blockSignals(False)
                    if hasattr(mw.ribbon, "_on_detail_checkbox_toggled"):
                        mw.ribbon._on_detail_checkbox_toggled()
                elif hasattr(mw, "_on_details_overlay_changed"):
                    mw._on_details_overlay_changed(detail_set)
        except Exception:
            pass
