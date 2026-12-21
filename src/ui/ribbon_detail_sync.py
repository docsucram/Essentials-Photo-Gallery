"""Helpers for per-layout `View -> Show details` profiles on RibbonToolbar."""

from __future__ import annotations

from typing import Any

_SUB_DETAIL_KEYS = ("filename", "size", "date_taken", "dimensions", "date_modified")
_PHOTO_LAYOUT_MODES = ("tiles", "mosaic", "masonry")


def is_photo_layout(mode: str) -> bool:
    return mode in _PHOTO_LAYOUT_MODES


def active_detail_profile(ribbon: Any) -> set[str]:
    if is_photo_layout(getattr(ribbon, "_current_layout_mode", "wlpg_grid")):
        return ribbon._photo_layout_visible_details
    return ribbon._grid_visible_details


def sync_detail_buttons_for_layout(ribbon: Any) -> None:
    """
    Keeps all 8 `View -> Show details` buttons enabled across every layout mode and
    syncs their checked state to the active layout's profile (`_grid_visible_details`
    for `wlpg_grid`, `_photo_layout_visible_details` for `tiles`/`mosaic`/`masonry`).
    """
    active = active_detail_profile(ribbon)
    ribbon._visible_details = active
    detail_map = getattr(ribbon, "_detail_checkboxes", {}) or {}
    chk_all = getattr(ribbon, "chk_all_details", None)

    for key, btn in detail_map.items():
        btn.blockSignals(True)
        btn.setEnabled(True)
        btn.setChecked(key in active)
        if hasattr(btn, "_orig_detail_tooltip"):
            btn.setToolTip(btn._orig_detail_tooltip)
        btn.blockSignals(False)

    if chk_all is not None:
        chk_all.blockSignals(True)
        chk_all.setEnabled(True)
        chk_all.setChecked(all(k in active for k in _SUB_DETAIL_KEYS))
        if hasattr(chk_all, "_orig_detail_tooltip"):
            chk_all.setToolTip(chk_all._orig_detail_tooltip)
        chk_all.blockSignals(False)


def on_detail_checkbox_toggled(ribbon: Any) -> None:
    detail_map = getattr(ribbon, "_detail_checkboxes", {}) or {}
    active = {k for k, chk in detail_map.items() if chk.isChecked()}
    if is_photo_layout(getattr(ribbon, "_current_layout_mode", "wlpg_grid")):
        ribbon._photo_layout_visible_details = active
    else:
        ribbon._grid_visible_details = active
    ribbon._visible_details = active

    chk_all = getattr(ribbon, "chk_all_details", None)
    if chk_all is not None:
        all_on = all(k in active for k in _SUB_DETAIL_KEYS)
        chk_all.blockSignals(True)
        chk_all.setChecked(all_on)
        chk_all.blockSignals(False)
    ribbon.details_overlay_changed.emit(set(active))


def set_detail_flag(ribbon: Any, key: str, enabled: bool) -> None:
    detail_map = getattr(ribbon, "_detail_checkboxes", {}) or {}
    if key not in detail_map:
        return
    if is_photo_layout(getattr(ribbon, "_current_layout_mode", "wlpg_grid")):
        target = set(ribbon._photo_layout_visible_details)
        target.add(key) if enabled else target.discard(key)
        ribbon._photo_layout_visible_details = target
    else:
        target = set(ribbon._grid_visible_details)
        target.add(key) if enabled else target.discard(key)
        ribbon._grid_visible_details = target
    sync_detail_buttons_for_layout(ribbon)
    ribbon.details_overlay_changed.emit(set(target))
