"""
Per-view scroll position, selection, and focus memory for ThumbnailGridView.

Stores an in-session LRU cache (capped at 128 views) keyed by the active catalog
scope so switching between folders, albums, tags, people, dates, and locations
restores where the user left off without flashing the floating scroll indicator.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

MAX_SAVED_VIEWS = 128
MAX_SELECTED_IDS = 500


def _norm_tuple(val: Any) -> tuple[Any, ...]:
    if not val:
        return ()
    try:
        return tuple(val)
    except TypeError:
        return (val,)


def _layout_signature(main_window: Any) -> tuple[Any, ...]:
    gv = getattr(main_window, "grid_view", None)
    model = getattr(main_window, "catalog_model", None)
    layout_mode = str(getattr(model, "layout_mode", "wlpg_grid") or "wlpg_grid")
    thumb_size = int(getattr(gv, "_thumb_size", 0) or 0) if gv is not None else 0
    group_by = str(getattr(main_window, "_group_by", "month") or "month")
    group_reverse = bool(getattr(main_window, "_group_reverse", False))
    sort_by = str(getattr(main_window, "_sort_by", "date") or "date")
    sort_reverse = bool(getattr(main_window, "_sort_reverse", False))
    vp_w = 0
    if gv is not None:
        try:
            vp = gv.viewport()
            if vp is not None:
                vp_w = int(vp.width())
        except Exception:
            vp_w = 0
    return (layout_mode, thumb_size, group_by, group_reverse, sort_by, sort_reverse, vp_w // 16)


@dataclass(slots=True)
class ViewScrollState:
    scroll_y: int = 0
    top_visible_id: int | None = None
    top_visible_rel_y: int | None = None
    focused_media_id: int | None = None
    selected_media_ids: tuple[int, ...] = ()
    layout_sig: tuple[Any, ...] = ()


class ViewScrollMemory:
    """In-session OrderedDict LRU tracking scroll, focus, and selection per catalog view."""

    def __init__(self, max_entries: int = MAX_SAVED_VIEWS) -> None:
        self._max_entries = max(1, int(max_entries))
        self._states: OrderedDict[tuple[Any, ...], ViewScrollState] = OrderedDict()
        self._active_key: tuple[Any, ...] | None = None

    def clear(self) -> None:
        self._states.clear()
        self._active_key = None

    def build_view_key(self, main_window: Any, spec: Any) -> tuple[Any, ...] | None:
        search_text = str(getattr(main_window, "_search_text", "") or "").strip()
        if search_text or str(getattr(spec, "search_text", "") or "").strip():
            return None
        return (
            ("folder", getattr(spec, "folder_id", None), _norm_tuple(getattr(spec, "folder_ids", ())), bool(getattr(spec, "include_subfolders", True))),
            ("album", getattr(spec, "album_id", None), _norm_tuple(getattr(spec, "album_ids", ()))),
            ("smart", getattr(spec, "smart_album_id", None), _norm_tuple(getattr(spec, "smart_album_ids", ()))),
            ("people", _norm_tuple(getattr(spec, "person_ids", ())), str(getattr(spec, "person_boolean_mode", "OR"))),
            ("tags", _norm_tuple(getattr(spec, "include_tag_ids", ())), _norm_tuple(getattr(spec, "exclude_tag_ids", ())), bool(getattr(spec, "untagged_only", False)), str(getattr(spec, "tag_boolean_mode", "AND"))),
            ("dates", getattr(spec, "date_year", None), getattr(spec, "date_month", None), getattr(spec, "date_day", None), _norm_tuple(getattr(spec, "dates", ())), getattr(spec, "date_from", None), getattr(spec, "date_to", None)),
            ("loc", _norm_tuple(getattr(spec, "locations", ())), getattr(spec, "location_country", None), getattr(spec, "location_state", None), getattr(spec, "location_city", None)),
            ("filter", _norm_tuple(getattr(spec, "ratings", ())), getattr(spec, "flag_filter", None), bool(getattr(spec, "flagged_only", False)), bool(getattr(spec, "favourites_only", False)), bool(getattr(spec, "last_import_only", False)), str(getattr(spec, "media_type", "all"))),
            ("special", getattr(main_window, "_active_special_people_filter", None), getattr(main_window, "_active_map_location_label", None)),
        )

    def _capture_state(self, main_window: Any) -> ViewScrollState | None:
        gv = getattr(main_window, "grid_view", None)
        if gv is None:
            return None
        sb = gv.verticalScrollBar()
        scroll_y = int(sb.value()) if sb is not None else 0
        top_id: int | None = None
        top_rel_y: int | None = None
        if hasattr(gv, "capture_top_visible_anchor"):
            top_id, top_rel_y = gv.capture_top_visible_anchor()

        sel_raw = list(gv.selected_media_ids()) if hasattr(gv, "selected_media_ids") else []
        if len(sel_raw) > MAX_SELECTED_IDS:
            sel_ids = tuple(int(mid) for mid in sel_raw[:MAX_SELECTED_IDS])
        else:
            sel_ids = tuple(int(mid) for mid in sel_raw)

        focused_id: int | None = None
        if hasattr(gv, "lead_selected_media_id"):
            lead = gv.lead_selected_media_id()
            if lead is not None and lead >= 0:
                focused_id = int(lead)
        if focused_id is None:
            try:
                model = getattr(main_window, "catalog_model", None)
                curr = gv.currentIndex()
                if model is not None and curr.isValid():
                    mid = model.media_id_at(curr)
                    if mid is not None:
                        focused_id = int(mid)
            except Exception:
                focused_id = None

        return ViewScrollState(
            scroll_y=scroll_y,
            top_visible_id=top_id,
            top_visible_rel_y=top_rel_y,
            focused_media_id=focused_id,
            selected_media_ids=sel_ids,
            layout_sig=_layout_signature(main_window),
        )

    def _store_state(self, key: tuple[Any, ...], state: ViewScrollState) -> None:
        if key in self._states:
            self._states.move_to_end(key)
        self._states[key] = state
        while len(self._states) > self._max_entries:
            self._states.popitem(last=False)

    def before_set_records(
        self,
        main_window: Any,
        spec: Any,
        *,
        want_top: bool,
        is_ranked: bool,
    ) -> dict[str, Any]:
        new_key = None if is_ranked else self.build_view_key(main_window, spec)
        old_key = self._active_key
        same_view = (old_key is not None and old_key == new_key)
        if old_key is not None and not same_view:
            snap = self._capture_state(main_window)
            if snap is not None:
                self._store_state(old_key, snap)

        gv = getattr(main_window, "grid_view", None)
        prev_scroll_val = (
            int(gv.verticalScrollBar().value())
            if (not want_top and gv is not None and gv.verticalScrollBar() is not None)
            else 0
        )
        return {
            "old_key": old_key,
            "new_key": new_key,
            "same_view": same_view,
            "prev_scroll_val": prev_scroll_val,
            "want_top": bool(want_top),
        }

    def after_set_records(
        self,
        main_window: Any,
        ctx: dict[str, Any],
        *,
        preserve_selection: bool,
        prev_ids: list[int] | None,
    ) -> None:
        new_key = ctx.get("new_key")
        same_view = bool(ctx.get("same_view"))
        want_top = bool(ctx.get("want_top"))
        prev_scroll_val = int(ctx.get("prev_scroll_val") or 0)
        self._active_key = new_key

        gv = getattr(main_window, "grid_view", None)
        if gv is None:
            return

        if same_view:
            if preserve_selection and prev_ids:
                gv.set_selected_media_ids(prev_ids)
            elif hasattr(main_window, "_update_status_counts"):
                main_window._update_status_counts()
            if want_top:
                main_window._scroll_to_top_pending = False
                gv.scrollToTop()
            elif prev_scroll_val > 0:
                if hasattr(gv, "set_scroll_y_silent"):
                    gv.set_scroll_y_silent(prev_scroll_val)
                else:
                    sb = gv.verticalScrollBar()
                    if sb is not None:
                        sb.setValue(min(prev_scroll_val, sb.maximum()))
            return

        if want_top:
            main_window._scroll_to_top_pending = False

        saved = self._states.get(new_key) if new_key is not None else None
        if saved is not None:
            self._states.move_to_end(new_key)
            if saved.selected_media_ids or saved.focused_media_id is not None:
                gv.set_selected_media_ids(
                    saved.selected_media_ids,
                    scroll_lead=False,
                    focus_media_id=saved.focused_media_id,
                )
            elif hasattr(main_window, "_update_status_counts"):
                main_window._update_status_counts()

            cur_sig = _layout_signature(main_window)
            if saved.layout_sig == cur_sig:
                if hasattr(gv, "set_scroll_y_silent"):
                    gv.set_scroll_y_silent(saved.scroll_y)
                else:
                    sb = gv.verticalScrollBar()
                    if sb is not None:
                        sb.setValue(max(sb.minimum(), min(sb.maximum(), saved.scroll_y)))
            elif saved.top_visible_id is not None and hasattr(gv, "_restore_viewport_anchor"):
                old_guard = bool(getattr(gv, "_suppress_scroll_indicator", False))
                gv._suppress_scroll_indicator = True
                try:
                    gv._restore_viewport_anchor(saved.top_visible_id, saved.top_visible_rel_y)
                finally:
                    gv._suppress_scroll_indicator = old_guard
            else:
                if hasattr(gv, "set_scroll_y_silent"):
                    gv.set_scroll_y_silent(0)
                else:
                    gv.scrollToTop()
            return

        if preserve_selection and prev_ids:
            gv.set_selected_media_ids(prev_ids)
        elif hasattr(main_window, "_update_status_counts"):
            main_window._update_status_counts()
        if hasattr(gv, "set_scroll_y_silent"):
            gv.set_scroll_y_silent(0)
        else:
            gv.scrollToTop()


def get_view_scroll_memory(main_window: Any) -> ViewScrollMemory:
    mem = getattr(main_window, "_view_scroll_memory", None)
    if mem is None:
        mem = ViewScrollMemory()
        main_window._view_scroll_memory = mem
    return mem
