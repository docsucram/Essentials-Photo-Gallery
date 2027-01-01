"""
Photo Stacks, Thumbnail Badge visibility, and Quick Preview handlers extracted
from src/ui/main_window.py for Essentials Photo Gallery.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QMessageBox


def show_quick_preview(mw: Any, media_id: int | None = None) -> None:
    """Open or update the Spacebar Quick Preview dialog for the selected media item."""
    if media_id is None:
        target_ids = mw.get_active_target_ids()
        if not target_ids:
            return
        media_id = int(target_ids[-1])
    try:
        detail = mw.catalog_repo.get_media_detail(int(media_id))
    except Exception:
        detail = None
    if not detail:
        return
    folder_p = Path(str(detail.get("folder_path") or ""))
    filename = str(detail.get("filename") or "")
    file_path = folder_p / filename
    rating = int(detail.get("rating") or 0)
    flag = -1 if int(detail.get("is_rejected") or 0) else int(detail.get("flag") or 0)
    is_fav = bool(detail.get("is_favourite") or 0)

    is_vid = bool(detail.get("is_video") or 0)
    raw_dur = detail.get("duration")
    if raw_dur is None:
        raw_dur = detail.get("duration_sec")
    if raw_dur is None and detail.get("duration_ms"):
        raw_dur = float(detail["duration_ms"]) / 1000.0
    duration_sec = float(raw_dur) if raw_dur is not None and float(raw_dur) > 0 else None
    fallback_pixmap = mw.pixmap_cache.get(int(media_id)) if hasattr(mw, "pixmap_cache") else None
    if (fallback_pixmap is None or fallback_pixmap.isNull()) and hasattr(mw, "thumb_repo") and mw.thumb_repo is not None:
        try:
            fallback_pixmap = mw.thumb_repo.load_thumbnail_pixmap(int(media_id))
        except Exception:
            fallback_pixmap = None

    dlg = getattr(mw, "_quick_preview_dialog", None)
    if dlg is None:
        from src.ui.quick_preview_dialog import QuickPreviewDialog

        dlg = QuickPreviewDialog(parent=mw)
        dlg.open_full_requested.connect(mw._on_quick_preview_open_full)
        dlg.rate_requested.connect(mw._on_quick_preview_rate)
        dlg.flag_set_requested.connect(mw._on_quick_preview_flag_set)
        dlg.favourite_requested.connect(mw._on_quick_preview_favourite)
        dlg.navigate_requested.connect(mw._on_quick_preview_navigate)
        dlg.delete_requested.connect(mw._on_quick_preview_delete)
        if hasattr(dlg, "closed"):
            dlg.closed.connect(lambda: _on_quick_preview_closed(mw))
        mw._quick_preview_dialog = dlg

    dlg.show_media(
        int(media_id),
        file_path,
        filename,
        rating=rating,
        flag=flag,
        fallback_pixmap=fallback_pixmap,
        is_favourite=is_fav,
        is_video=is_vid,
        duration_sec=float(duration_sec) if duration_sec is not None else None,
    )
    if not dlg.isVisible():
        dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    dlg.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    if hasattr(dlg, "prefetch_neighbors"):
        _schedule_quick_preview_prefetch(mw, dlg, int(media_id))


def _schedule_quick_preview_prefetch(mw: Any, dlg: Any, media_id: int) -> None:
    model = getattr(mw, "catalog_model", None)
    records = getattr(model, "_records", None) or []
    idx = model.record_index_for_id(int(media_id)) if hasattr(model, "record_index_for_id") else None
    if idx is None or not (0 <= idx < len(records)):
        return
    neighbors: list[tuple[int, Path, bool]] = []
    for offset in (1, -1):
        ni = idx + offset
        if 0 <= ni < len(records):
            rec = records[ni]
            nid = int(rec.id)
            try:
                ndetail = mw.catalog_repo.get_media_detail(nid)
            except Exception:
                ndetail = None
            if ndetail:
                nf = Path(str(ndetail.get("folder_path") or "")) / str(ndetail.get("filename") or "")
                neighbors.append((nid, nf, bool(ndetail.get("is_video") or 0)))
    if neighbors:
        dlg.prefetch_neighbors(neighbors)


def _on_quick_preview_closed(mw: Any) -> None:
    if not getattr(mw, "_quick_preview_selection_dirty", False):
        return
    mw._quick_preview_selection_dirty = False
    sel_ids = mw.grid_view.selected_media_ids() if hasattr(mw, "grid_view") else list(getattr(mw, "_selected_ids", []))
    lead_id = int(sel_ids[-1]) if sel_ids else 0
    if hasattr(mw, "on_grid_selection_changed"):
        mw.on_grid_selection_changed(list(sel_ids), lead_id)


def _on_quick_preview_open_full(mw: Any, media_id: int) -> None:
    dlg = getattr(mw, "_quick_preview_dialog", None)
    if dlg is not None and dlg.isVisible():
        dlg.close()
    mw.open_single_viewer(int(media_id))


def _on_quick_preview_rate(mw: Any, media_id: int, rating: int) -> None:
    from src.ui.main_window_commands import _RatingUndoCommand
    cmd = _RatingUndoCommand(mw, [int(media_id)], int(rating))
    mw.undo_stack.push(cmd)


def _on_quick_preview_flag(mw: Any, media_id: int) -> None:
    detail = mw.catalog_repo.get_media_detail(int(media_id))
    cur_flag = int(detail.get("flag") or 0) if detail else 0
    new_flag = 0 if cur_flag else 1
    mw._on_quick_preview_flag_set(media_id, new_flag)


def _on_quick_preview_flag_set(mw: Any, media_id: int, new_flag: int) -> None:
    from src.ui.main_window_commands import _FlagUndoCommand
    cmd = _FlagUndoCommand(mw, [int(media_id)], int(new_flag))
    mw.undo_stack.push(cmd)
    if hasattr(mw, "left_nav_dock") and hasattr(mw, "catalog_repo"):
        try:
            mw.left_nav_dock.refresh_albums_only(mw.catalog_repo)
        except Exception:
            pass
    if hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
        try:
            mw.right_tag_dock._update_flag_button(int(new_flag))
        except Exception:
            pass


def _on_quick_preview_favourite(mw: Any, media_id: int) -> None:
    fav_map = mw.catalog_repo.get_field_map_for_ids([int(media_id)], "is_favourite")
    cur_fav = bool(fav_map.get(int(media_id), 0))
    mw.apply_favourite_to_selection(not cur_fav, target_ids=[int(media_id)])


def _on_quick_preview_navigate(mw: Any, delta: int) -> None:
    if not hasattr(mw.grid_view, "advance_selection"):
        return
    mw._quick_preview_navigating = True
    try:
        advanced = bool(mw.grid_view.advance_selection(delta))
        if advanced:
            mw._quick_preview_selection_dirty = True
            sel_ids = mw.grid_view.selected_media_ids()
            if sel_ids:
                mw.show_quick_preview(int(sel_ids[-1]))
    finally:
        mw._quick_preview_navigating = False


def _on_quick_preview_delete(mw: Any, media_id: int) -> None:
    """Move the currently previewed item to the Recycle Bin and advance Quick Preview."""
    mid = int(media_id)
    dlg = getattr(mw, "_quick_preview_dialog", None)
    next_id: int | None = None
    records = getattr(getattr(mw, "catalog_model", None), "_records", None) or []
    cur_idx = mw.catalog_model.record_index_for_id(mid) if hasattr(mw, "catalog_model") else None
    if cur_idx is not None and 0 <= cur_idx < len(records):
        if cur_idx + 1 < len(records):
            next_id = int(records[cur_idx + 1].id)
        elif cur_idx - 1 >= 0:
            next_id = int(records[cur_idx - 1].id)

    was_visible = bool(dlg is not None and dlg.isVisible())
    if was_visible:
        dlg.hide()

    # Keep Quick Preview's active item targeted even if grid focus changed.
    mw._selected_ids = [mid]
    deleted = mw.delete_selection_to_recycle_bin()
    if deleted <= 0:
        # Deletion cancelled or failed — reopen Quick Preview on the same item.
        if was_visible and dlg is not None:
            mw.show_quick_preview(mid)
        return

    new_records = getattr(getattr(mw, "catalog_model", None), "_records", None) or []
    target_after: int | None = None
    if next_id is not None and hasattr(mw, "catalog_model") and mw.catalog_model.record_index_for_id(next_id) is not None:
        target_after = next_id
    elif new_records:
        fallback_idx = min(max(0, cur_idx or 0), len(new_records) - 1)
        target_after = int(new_records[fallback_idx].id)

    if target_after is not None:
        if hasattr(mw, "grid_view") and hasattr(mw.grid_view, "select_media_id"):
            mw.grid_view.select_media_id(target_after)
        mw.show_quick_preview(target_after)


def toggle_stack_expanded(mw: Any, head_id: int) -> None:
    members = mw.catalog_repo.get_stack_member_ids(int(head_id))
    hid = int(members[0]) if len(members) > 1 else int(head_id)
    if hid in mw._expanded_stack_ids:
        mw._expanded_stack_ids.discard(hid)
    else:
        mw._expanded_stack_ids.add(hid)
    mw.rebuild_and_run_query()


def toggle_selected_stack_expanded(mw: Any) -> None:
    target_ids = list(mw.get_active_target_ids())
    if not target_ids:
        return
    members = mw.catalog_repo.get_stack_member_ids(int(target_ids[0]))
    if len(members) > 1:
        mw.toggle_stack_expanded(members[0])


def expand_all_stacks(mw: Any) -> None:
    records = getattr(mw.catalog_model, "_records", []) or []
    heads = [
        int(r.id)
        for r in records
        if int(getattr(r, "stack_count", 1) or 1) > 1
    ]
    if not heads:
        mw.show_status_message("No photo groups in current view.", 2500)
        return
    for hid in heads:
        members = mw.catalog_repo.get_stack_member_ids(hid)
        if len(members) > 1:
            mw._expanded_stack_ids.add(int(members[0]))
    mw.rebuild_and_run_query()
    mw.show_status_message("✓ Expanded all photo groups in view", 2500)


def collapse_all_stacks(mw: Any) -> None:
    if not mw._expanded_stack_ids:
        return
    mw._expanded_stack_ids.clear()
    mw.rebuild_and_run_query()
    mw.show_status_message("✓ Collapsed all photo groups", 2500)


def set_auto_group_bursts(mw: Any, enabled: bool) -> None:
    mw.auto_group_bursts = bool(enabled)
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    settings.setValue("auto_group_bursts", mw.auto_group_bursts)
    settings.setValue("photo_stacks_last_bursts", mw.auto_group_bursts)
    settings.setValue("photo_stacks_last_raw_jpeg", bool(mw.auto_group_raw_jpeg))
    if not mw.auto_group_bursts and not mw.auto_group_raw_jpeg and getattr(mw, "_stacks_only", False):
        mw._stacks_only = False
        mw._update_scope_bar_visibility()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_photo_grouping_state"):
        mw.ribbon.set_photo_grouping_state(
            auto_bursts=mw.auto_group_bursts,
            auto_raw_jpeg=mw.auto_group_raw_jpeg,
            stacks_only=getattr(mw, "_stacks_only", False),
        )
    if mw.auto_group_bursts:
        count = mw.catalog_repo.auto_stack_bursts(
            folder_ids=None,
            max_gap_sec=2.0,
            thumb_repo=mw.thumb_repo,
        )
        mw._expanded_stack_ids.clear()
        mw.rebuild_and_run_query()
        mw.show_status_message(f"✓ Auto-group bursts enabled ({count} group(s))", 3500)
    else:
        removed = mw.catalog_repo.unstack_by_source("burst")
        mw._expanded_stack_ids.clear()
        mw.rebuild_and_run_query()
        mw.show_status_message(f"✓ Auto-group bursts disabled ({removed} photo(s) ungrouped)", 3500)


def set_auto_group_raw_jpeg(mw: Any, enabled: bool) -> None:
    mw.auto_group_raw_jpeg = bool(enabled)
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    settings.setValue("auto_group_raw_jpeg", mw.auto_group_raw_jpeg)
    settings.setValue("photo_stacks_last_bursts", bool(mw.auto_group_bursts))
    settings.setValue("photo_stacks_last_raw_jpeg", mw.auto_group_raw_jpeg)
    if not mw.auto_group_bursts and not mw.auto_group_raw_jpeg and getattr(mw, "_stacks_only", False):
        mw._stacks_only = False
        mw._update_scope_bar_visibility()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_photo_grouping_state"):
        mw.ribbon.set_photo_grouping_state(
            auto_bursts=mw.auto_group_bursts,
            auto_raw_jpeg=mw.auto_group_raw_jpeg,
            stacks_only=getattr(mw, "_stacks_only", False),
        )
    if mw.auto_group_raw_jpeg:
        count = mw.catalog_repo.auto_stack_raw_jpeg_pairs(folder_ids=None)
        mw._expanded_stack_ids.clear()
        mw.rebuild_and_run_query()
        mw.show_status_message(f"✓ Auto-group RAW + JPEG enabled ({count} pair(s))", 3500)
    else:
        removed = mw.catalog_repo.unstack_by_source("raw_jpeg")
        mw._expanded_stack_ids.clear()
        mw.rebuild_and_run_query()
        mw.show_status_message(f"✓ Auto-group RAW + JPEG disabled ({removed} photo(s) ungrouped)", 3500)


def toggle_photo_stacks_master(mw: Any) -> None:
    """
    Master toggle for the Home -> Photo stacks button:
    - When currently ON (bursts or RAW+JPEG enabled): remembers which options were on,
      turns both off, clears View-stacks-only filter if active, and ungroups auto-stacks.
    - When currently OFF: restores whichever options were last enabled (or turns both ON
      if both were previously turned off), collapses all stacks, and refreshes once.
    """
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    currently_on = bool(mw.auto_group_bursts or mw.auto_group_raw_jpeg)
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        if currently_on:
            settings.setValue("photo_stacks_last_bursts", bool(mw.auto_group_bursts))
            settings.setValue("photo_stacks_last_raw_jpeg", bool(mw.auto_group_raw_jpeg))
            mw.auto_group_bursts = False
            mw.auto_group_raw_jpeg = False
            settings.setValue("auto_group_bursts", False)
            settings.setValue("auto_group_raw_jpeg", False)

            removed = int(mw.catalog_repo.unstack_by_source("burst") or 0)
            removed += int(mw.catalog_repo.unstack_by_source("raw_jpeg") or 0)
            mw._expanded_stack_ids.clear()
            if getattr(mw, "_stacks_only", False):
                mw._stacks_only = False
                mw._update_scope_bar_visibility()

            if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_photo_grouping_state"):
                mw.ribbon.set_photo_grouping_state(
                    auto_bursts=False,
                    auto_raw_jpeg=False,
                    stacks_only=getattr(mw, "_stacks_only", False),
                )
            mw.rebuild_and_run_query()
            msg = (
                f"✓ Photo stacks disabled ({removed} photo(s) ungrouped)"
                if removed > 0
                else "✓ Photo stacks disabled"
            )
            mw.show_status_message(msg, 3200)
        else:
            want_bursts = settings.value("photo_stacks_last_bursts", True, type=bool)
            want_raw = settings.value("photo_stacks_last_raw_jpeg", True, type=bool)
            if not want_bursts and not want_raw:
                want_bursts = True
                want_raw = True

            mw.auto_group_bursts = bool(want_bursts)
            mw.auto_group_raw_jpeg = bool(want_raw)
            settings.setValue("auto_group_bursts", mw.auto_group_bursts)
            settings.setValue("auto_group_raw_jpeg", mw.auto_group_raw_jpeg)

            total_stacks = 0
            if mw.auto_group_raw_jpeg:
                total_stacks += int(mw.catalog_repo.auto_stack_raw_jpeg_pairs(folder_ids=None) or 0)
            if mw.auto_group_bursts:
                total_stacks += int(
                    mw.catalog_repo.auto_stack_bursts(
                        folder_ids=None,
                        max_gap_sec=2.0,
                        thumb_repo=mw.thumb_repo,
                    )
                    or 0
                )

            mw._expanded_stack_ids.clear()
            if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_photo_grouping_state"):
                mw.ribbon.set_photo_grouping_state(
                    auto_bursts=mw.auto_group_bursts,
                    auto_raw_jpeg=mw.auto_group_raw_jpeg,
                    stacks_only=getattr(mw, "_stacks_only", False),
                )
            mw.rebuild_and_run_query()
            mw.show_status_message(f"✓ Photo stacks enabled ({total_stacks} stack(s))", 3200)
    finally:
        QApplication.restoreOverrideCursor()


def set_stacks_only_filter(mw: Any, enabled: bool) -> None:
    """Filter the current gallery view to show only stacked photos (bursts & RAW+JPEG stacks)."""
    mw._stacks_only = bool(enabled)
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_photo_grouping_state"):
        mw.ribbon.set_photo_grouping_state(
            auto_bursts=mw.auto_group_bursts,
            auto_raw_jpeg=mw.auto_group_raw_jpeg,
            stacks_only=mw._stacks_only,
        )
    if mw._stacks_only and mw.central_stack.currentWidget() != mw.grid_view:
        mw.show_grid_view()
    mw._update_scope_bar_visibility()
    recs = mw.rebuild_and_run_query()
    if mw._stacks_only:
        if recs:
            mw.show_status_message(f"Showing photo stacks only ({len(recs):,} item(s))", 2500)
        else:
            mw.show_status_message("No photo stacks in current view", 2500)
    else:
        mw.show_status_message("Cleared photo stacks filter", 2000)


def toggle_all_badges(mw: Any) -> None:
    hdr_on = bool(getattr(mw, "_badge_show_hdr", False))
    any_on = bool(
        mw._badge_show_flags
        or mw._badge_show_favourites
        or mw._badge_show_groups
        or mw._badge_show_motion
        or hdr_on
        or mw._badge_show_geotagged
        or mw._badge_show_desc_tags
        or mw._badge_show_people_tags
    )
    if any_on:
        mw._saved_badge_prefs = (
            bool(mw._badge_show_flags),
            bool(mw._badge_show_favourites),
            bool(mw._badge_show_groups),
            bool(mw._badge_show_motion),
            hdr_on,
            bool(mw._badge_show_geotagged),
            bool(mw._badge_show_desc_tags),
            bool(mw._badge_show_people_tags),
        )
        mw.set_badge_visibility(
            flags=False,
            favourites=False,
            groups=False,
            motion=False,
            hdr=False,
            geotagged=False,
            desc_tags=False,
            people_tags=False,
        )
        mw.show_status_message("Thumbnail badges hidden", 2000)
    else:
        default_prefs = (True, True, True, True, False, False, False, False)
        saved = getattr(mw, "_saved_badge_prefs", default_prefs)
        if len(saved) == 7:
            saved = (*saved[:4], False, *saved[4:])
        elif len(saved) < 8:
            saved = tuple(saved) + (False,) * (8 - len(saved))
        if not any(saved):
            saved = default_prefs
        mw.set_badge_visibility(
            flags=saved[0],
            favourites=saved[1],
            groups=saved[2],
            motion=saved[3],
            hdr=saved[4],
            geotagged=saved[5],
            desc_tags=saved[6],
            people_tags=saved[7],
        )
        mw.show_status_message("Thumbnail badges shown", 2000)


def set_badge_visibility(
    mw,
    *,
    flags: bool | None = None,
    favourites: bool | None = None,
    groups: bool | None = None,
    motion: bool | None = None,
    hdr: bool | None = None,
    geotagged: bool | None = None,
    desc_tags: bool | None = None,
    people_tags: bool | None = None,
    save: bool = True,
) -> None:
    need_geo = False
    need_desc = False
    need_people = False
    if flags is not None:
        mw._badge_show_flags = bool(flags)
    if favourites is not None:
        mw._badge_show_favourites = bool(favourites)
    if groups is not None:
        mw._badge_show_groups = bool(groups)
    if motion is not None:
        mw._badge_show_motion = bool(motion)
    if hdr is not None:
        mw._badge_show_hdr = bool(hdr)
    if geotagged is not None:
        need_geo = bool(geotagged) and not mw._badge_show_geotagged
        mw._badge_show_geotagged = bool(geotagged)
    if desc_tags is not None:
        need_desc = bool(desc_tags) and not mw._badge_show_desc_tags
        mw._badge_show_desc_tags = bool(desc_tags)
    if people_tags is not None:
        need_people = bool(people_tags) and not mw._badge_show_people_tags
        mw._badge_show_people_tags = bool(people_tags)
    if hasattr(mw, "catalog_repo") and mw.catalog_repo is not None:
        mw.catalog_repo.include_geotag_badge = mw._badge_show_geotagged
        mw.catalog_repo.include_desc_tag_badge = mw._badge_show_desc_tags
        mw.catalog_repo.include_people_tag_badge = mw._badge_show_people_tags
        if (need_geo or need_desc or need_people) and hasattr(mw, "catalog_model"):
            recs = getattr(mw.catalog_model, "_records", None)
            if recs:
                mw.catalog_repo.annotate_tag_badges(
                    recs,
                    geotagged=need_geo,
                    desc_tagged=need_desc,
                    people_tagged=need_people,
                )
    if hasattr(mw, "card_delegate") and mw.card_delegate is not None:
        mw.card_delegate.show_flag_badges = mw._badge_show_flags
        mw.card_delegate.show_favourite_badges = mw._badge_show_favourites
        mw.card_delegate.show_group_badges = mw._badge_show_groups
        mw.card_delegate.show_motion_badges = mw._badge_show_motion
        mw.card_delegate.show_hdr_badges = bool(getattr(mw, "_badge_show_hdr", False))
        mw.card_delegate.show_geotag_badges = mw._badge_show_geotagged
        mw.card_delegate.show_desc_tag_badges = mw._badge_show_desc_tags
        mw.card_delegate.show_people_tag_badges = mw._badge_show_people_tags
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "set_badges_state"):
        mw.ribbon.set_badges_state(
            show_flags=mw._badge_show_flags,
            show_favourites=mw._badge_show_favourites,
            show_groups=mw._badge_show_groups,
            show_motion=mw._badge_show_motion,
            show_hdr=bool(getattr(mw, "_badge_show_hdr", False)),
            show_geotagged=mw._badge_show_geotagged,
            show_desc_tags=mw._badge_show_desc_tags,
            show_people_tags=mw._badge_show_people_tags,
        )
    if save:
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("badge_show_flags", mw._badge_show_flags)
        settings.setValue("badge_show_favourites", mw._badge_show_favourites)
        settings.setValue("badge_show_groups", mw._badge_show_groups)
        settings.setValue("badge_show_motion", mw._badge_show_motion)
        settings.setValue("badge_show_hdr", bool(getattr(mw, "_badge_show_hdr", False)))
        settings.setValue("badge_show_geotagged", mw._badge_show_geotagged)
        settings.setValue("badge_show_desc_tags", mw._badge_show_desc_tags)
        settings.setValue("badge_show_people_tags", mw._badge_show_people_tags)
    if hasattr(mw, "grid_view") and mw.grid_view is not None:
        mw.grid_view.viewport().update()


def _current_stack_scope_folder_ids(mw: Any) -> list[int] | None:
    """Return folder IDs for the active view/folder scope, or None for entire library."""
    if not hasattr(mw, "left_nav_dock") or mw.left_nav_dock is None:
        return None
    spec = mw.left_nav_dock.build_filter_spec()
    records = getattr(mw.catalog_model, "_records", []) or []
    if spec.folder_id is not None:
        fids = {int(spec.folder_id)}
        for r in records:
            fid = getattr(r, "folder_id", None)
            if fid:
                fids.add(int(fid))
        return sorted(fids)
    has_scope = any(
        getattr(spec, attr, None) is not None
        for attr in (
            "album_id",
            "smart_album_id",
            "tag_id",
            "person_id",
            "camera_model",
            "location_country",
            "location_state",
            "location_city",
            "date_from",
        )
    ) or bool(getattr(mw, "_active_subject_ids", None))
    if has_scope and records:
        fids = sorted({int(r.folder_id) for r in records if getattr(r, "folder_id", None)})
        if fids:
            return fids
    return None


def auto_stack_for_folder_paths(
    mw: Any,
    folder_paths: Sequence[str | Path] | None = None,
    *,
    include_subtrees: bool = False,
) -> None:
    """Run enabled auto-stackers (RAW+JPEG and/or bursts) for the given folder paths."""
    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return
    want_raw = bool(getattr(mw, "auto_group_raw_jpeg", False))
    want_bursts = bool(getattr(mw, "auto_group_bursts", False))
    if not want_raw and not want_bursts:
        return

    import os

    norm_paths: list[str] = []
    seen_low: set[str] = set()
    for p in folder_paths or ():
        s = str(p or "").strip()
        if not s:
            continue
        np = os.path.normpath(s).replace("/", "\\").rstrip("\\")
        if not np:
            continue
        low = np.lower()
        if low not in seen_low:
            seen_low.add(low)
            norm_paths.append(np)

    fids: list[int] | None = None
    if norm_paths:
        resolved: set[int] = set()
        try:
            conn = repo.engine.catalog_conn()
            for np in norm_paths:
                esc = np.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                if include_subtrees:
                    rows = conn.execute(
                        "SELECT id FROM folders WHERE LOWER(REPLACE(path, '/', '\\')) = LOWER(?) "
                        "OR LOWER(REPLACE(path, '/', '\\')) LIKE LOWER(?) || '\\\\%' ESCAPE '\\';",
                        (np, esc),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id FROM folders WHERE LOWER(REPLACE(path, '/', '\\')) = LOWER(?);",
                        (np,),
                    ).fetchall()
                for r in rows:
                    resolved.add(int(r[0]))
        except Exception:
            resolved.clear()
        if resolved:
            fids = sorted(resolved)

    if fids is None:
        fids = mw._current_stack_scope_folder_ids() if hasattr(mw, "_current_stack_scope_folder_ids") else None

    if want_raw:
        try:
            repo.auto_stack_raw_jpeg_pairs(folder_ids=fids)
        except Exception:
            pass
    if want_bursts:
        try:
            repo.auto_stack_bursts(
                max_gap_sec=2.0,
                folder_ids=fids,
                thumb_repo=getattr(mw, "thumb_repo", None),
            )
        except Exception:
            pass


def auto_stack_raw_jpeg_pairs(mw: Any, *, entire_library: bool = False) -> None:
    scope_fids = None if entire_library else mw._current_stack_scope_folder_ids()
    before_map: dict[int, int | None] = {}
    count = mw.catalog_repo.auto_stack_raw_jpeg_pairs(
        folder_ids=scope_fids,
        capture_undo_out=before_map,
    )
    if before_map:
        after_map = mw.catalog_repo.get_stack_parent_map(list(before_map.keys()))
        from src.ui.main_window_commands import _StackMutationUndoCommand
        mw.undo_stack.push(
            _StackMutationUndoCommand(mw, before_map, after_map, "Auto-Group RAW + JPEG")
        )
    mw._expanded_stack_ids.clear()
    mw.rebuild_and_run_query()
    scope_lbl = "in current folder" if scope_fids else "across library"
    mw.show_status_message(f"✓ Paired {count} RAW + JPEG group(s) {scope_lbl}", 3500)


def auto_stack_bursts(mw: Any, *, entire_library: bool = False) -> None:
    scope_fids = None if entire_library else mw._current_stack_scope_folder_ids()
    before_map: dict[int, int | None] = {}
    count = mw.catalog_repo.auto_stack_bursts(
        folder_ids=scope_fids,
        max_gap_sec=2.0,
        thumb_repo=mw.thumb_repo,
        capture_undo_out=before_map,
    )
    if before_map:
        after_map = mw.catalog_repo.get_stack_parent_map(list(before_map.keys()))
        from src.ui.main_window_commands import _StackMutationUndoCommand
        mw.undo_stack.push(
            _StackMutationUndoCommand(mw, before_map, after_map, "Auto-Group Bursts")
        )
    mw._expanded_stack_ids.clear()
    mw.rebuild_and_run_query()
    scope_lbl = "in current folder" if scope_fids else "across library"
    mw.show_status_message(f"✓ Grouped {count} burst group(s) {scope_lbl}", 3500)


def expand_stack_targets_if_collapsed(
    mw, target_ids: Sequence[int], *, action_label: str = "modify"
) -> list[int] | None:
    """If any selected ID is a collapsed stack head, prompt with clear scope choices.

    Returns the resolved list of media IDs to act on, or ``None`` if the user cancelled.
    """
    from src.db.repository import RAW_EXTENSIONS

    out: list[int] = []
    seen: set[int] = set()
    extra_count = 0
    total_stacked_items = 0
    collapsed_sources: set[str] = set()
    expanded_groups: list[tuple[int, list[int], bool, str]] = []
    conn = mw.engine.catalog_conn()

    for mid in target_ids:
        imid = int(mid)
        members = mw.catalog_repo.get_stack_member_ids(imid)
        if len(members) > 1 and imid not in mw._expanded_stack_ids and members[0] == imid:
            extra_count += len(members) - 1
            total_stacked_items += len(members)
            src_row = conn.execute(
                "SELECT COALESCE(stack_source, '') FROM media WHERE id = ?;", (imid,)
            ).fetchone()
            st_src = str(src_row[0] or "").lower() if src_row else ""
            collapsed_sources.add(st_src or "burst")
            expanded_groups.append((imid, members, True, st_src))
        else:
            expanded_groups.append((imid, [imid], False, ""))

    choice = "all"
    if extra_count > 0:
        is_pure_raw_jpeg = collapsed_sources == {"raw_jpeg"}
        auto_choice = getattr(mw, "_auto_stack_scope_choice", None)
        if auto_choice is not None:
            choice = str(auto_choice)
        elif action_label == "delete" and is_pure_raw_jpeg:
            box = QMessageBox(mw)
            box.setWindowTitle("Delete RAW + JPEG Pair")
            box.setIcon(QMessageBox.Question)
            box.setText(
                f"Your selection includes collapsed RAW + JPEG pair(s) ({total_stacked_items} files total).\n\n"
                "Which files would you like to move to the Recycle Bin?"
            )
            btn_both = box.addButton("Delete Both (RAW + JPEG)", QMessageBox.AcceptRole)
            btn_jpg = box.addButton("Delete JPEG Only", QMessageBox.ActionRole)
            btn_raw = box.addButton("Delete RAW Only", QMessageBox.ActionRole)
            btn_cancel = box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(btn_both)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_cancel or clicked is None:
                return None
            if clicked is btn_jpg:
                choice = "jpeg_only"
            elif clicked is btn_raw:
                choice = "raw_only"
            else:
                choice = "all"
        elif action_label in ("delete", "move"):
            verb = "Delete" if action_label == "delete" else "Move"
            box = QMessageBox(mw)
            box.setWindowTitle(f"{verb} Collapsed Photo Group")
            box.setIcon(QMessageBox.Question)
            if is_pure_raw_jpeg:
                box.setText(
                    f"Your selection includes collapsed RAW + JPEG pair(s) ({total_stacked_items} files total).\n\n"
                    f"How would you like to {action_label} them?"
                )
                btn_all = box.addButton(f"{verb} Both (RAW + JPEG)", QMessageBox.AcceptRole)
            else:
                box.setText(
                    f"Your selection includes collapsed photo group(s) with {extra_count} hidden item(s).\n\n"
                    f"How would you like to {action_label} them?"
                )
                btn_all = box.addButton(f"{verb} All {total_stacked_items} Photos", QMessageBox.AcceptRole)
            btn_top = box.addButton(f"{verb} Top Photo Only", QMessageBox.ActionRole)
            btn_cancel = box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(btn_all)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_cancel or clicked is None:
                return None
            choice = "top" if clicked is btn_top else "all"
        else:
            reply = QMessageBox.question(
                mw,
                "Collapsed Stack Scope",
                f"Your selection includes collapsed stack(s) with {extra_count} hidden item(s).\n\n"
                f"Include all items in the stack(s) when you {action_label}?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            choice = "all" if reply == QMessageBox.Yes else "top"

    if choice == "cancel":
        return None

    for imid, members, is_collapsed, _src in expanded_groups:
        if not is_collapsed or choice == "all":
            use_list = members
        elif choice == "top":
            use_list = [imid]
        elif choice in ("jpeg_only", "raw_only"):
            # Partition RAW vs non-RAW (JPEG/HEIC) members cleanly
            ph = ",".join("?" for _ in members)
            ext_rows = conn.execute(
                f"SELECT id, LOWER(COALESCE(ext, '')) FROM media WHERE id IN ({ph});",
                tuple(members),
            ).fetchall()
            ext_map = {int(r[0]): str(r[1]).lstrip(".") for r in ext_rows}
            want_raw = (choice == "raw_only")
            use_list = [
                m for m in members
                if ((ext_map.get(m, "") in RAW_EXTENSIONS) == want_raw)
            ]
        else:
            use_list = [imid]

        for m in use_list:
            if m not in seen:
                seen.add(m)
                out.append(m)
    return out
