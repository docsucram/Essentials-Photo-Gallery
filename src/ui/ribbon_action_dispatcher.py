"""
Ribbon action dispatcher extracted from src/ui/main_window.py.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtWidgets import QMessageBox

from src.core.originals_vault import (
    delete_original_backup,
    resolve_db_dir_from_repo,
    resolve_original_backup_path,
)
import src.ui.icon_provider as icon_provider


def dispatch_ribbon_action(mw: Any, action_id: str) -> None:
    if (
        mw._is_active_lazy_view("_media_viewer")
        and getattr(mw.media_viewer, "current_is_video", False)
        and (
            action_id in (
                "auto_adjust",
                "crop_photo",
                "straighten",
                "noise_reduction",
                "retouch",
                "red_eye",
                "fine_tune",
                "depth_light_pane",
                "markup",
                "save_photo",
                "revert_original",
                "tag_face",
                "rotate_left",
                "rotate_right",
            )
            or (
                action_id != "color_pop"
                and action_id.startswith(("color_", "exposure_", "effect_"))
            )
        )
    ):
        return
    if action_id in ("toggle_immersive", "exit_immersive"):
        mw.toggle_immersive_viewer_mode()
    elif action_id == "add_folder":
        mw._prompt_and_add_folder()
    elif action_id == "open_folder_manager":
        mw.open_folder_manager()
    elif action_id == "open_date_heatmap_popover":
        mw._open_date_heatmap_popover()
    elif action_id == "find_similar":
        target_id: int | None = None
        if mw._is_active_lazy_view("_media_viewer"):
            target_id = getattr(mw.media_viewer, "current_media_id", None)
        if target_id is None:
            target_id = mw._lead_selected_id or (mw._selected_ids[0] if mw._selected_ids else None)
        if target_id is not None:
            mw.open_find_similar_for_media(int(target_id))
        else:
            QMessageBox.information(mw, "Find Similar Photos", "Please select a photo first to find similar photos.")
    elif action_id == "toggle_best_shots":
        ctrl = getattr(mw, "_best_shots_ctrl", None)
        if ctrl is not None:
            if ctrl.is_active(getattr(ctrl, "_last_spec", None)):
                ctrl.deactivate()
            else:
                ctrl.activate()
    elif action_id == "toggle_private_folders":
        checked = bool(getattr(mw.ribbon, "act_show_private_folders", None) and mw.ribbon.act_show_private_folders.isChecked())
        mw.set_show_private_folders(checked)
    elif action_id in ("import_media", "import_photos"):
        mw.open_import_wizard()
    elif action_id == "select_all":
        mw.select_all_items()
    elif action_id == "cut":
        mw.cut_selection_to_clipboard()
    elif action_id == "copy":
        mw.copy_selection_to_clipboard()
    elif action_id == "paste":
        mw.paste_from_clipboard()
    elif action_id == "rotate_left":
        mw.rotate_selection(clockwise=False)
    elif action_id == "rotate_right":
        mw.rotate_selection(clockwise=True)
    elif action_id == "edit_caption":
        mw.right_tag_dock.set_mode("info")
        mw.right_tag_dock.show()
        mw.right_tag_dock.txt_caption.setFocus()
        mw.right_tag_dock.txt_caption.selectAll()
    elif action_id == "photo_grouping_primary":
        mw.toggle_photo_stacks_master()
    elif action_id in ("toggle_auto_group_bursts:1", "toggle_auto_group_bursts:0"):
        mw.set_auto_group_bursts(action_id.endswith(":1"))
    elif action_id in ("toggle_auto_group_raw_jpeg:1", "toggle_auto_group_raw_jpeg:0"):
        mw.set_auto_group_raw_jpeg(action_id.endswith(":1"))
    elif action_id == "stack_toggle":
        mw.toggle_selected_stack_expanded()
    elif action_id == "stack_compare":
        mw.open_compare_view()
    elif action_id == "expand_all_stacks":
        mw.expand_all_stacks()
    elif action_id == "collapse_all_stacks":
        mw.collapse_all_stacks()
    elif action_id in ("toggle_stacks_only:1", "toggle_stacks_only:0"):
        mw.set_stacks_only_filter(action_id.endswith(":1"))
    elif action_id == "toggle_light_dark_theme":
        from src.ui.app_state_helper import get_app_settings
        from src.ui.theme_tokens import paired_light_dark_theme

        prev_icon = getattr(mw, "current_icon_theme", icon_provider.get_icon_theme())
        target_theme = paired_light_dark_theme(getattr(mw, "current_theme", "wlpg_aero"))
        try:
            mw.apply_theme(target_theme, preserve_icon_theme=True)
        except TypeError:
            mw.apply_theme(target_theme)
        mw.current_icon_theme = prev_icon
        if icon_provider.get_icon_theme() != prev_icon:
            icon_provider.set_icon_theme(prev_icon)
        _s = get_app_settings()
        _s.setValue("theme", mw.current_theme)
        _s.setValue("icon_theme", prev_icon)
        if hasattr(mw, "ribbon"):
            mw.ribbon._sync_view_theme_actions(mw.current_theme, prev_icon)
    elif action_id == "open_available_update":
        info = getattr(mw, "_available_update_info", None) or getattr(mw, "_pending_update_info", None)
        if info:
            mw._on_update_pill_clicked()
        else:
            mw._open_about_dialog()
    elif action_id.startswith(("set_theme:", "set_icon_theme:")):
        if action_id.startswith("set_theme:"):
            mw.apply_theme(action_id.split(":", 1)[1])
        else:
            mw.current_icon_theme = action_id.split(":", 1)[1]
            icon_provider.set_icon_theme(mw.current_icon_theme)
        _s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        _s.setValue("theme", mw.current_theme)
        _s.setValue("icon_theme", getattr(mw, "current_icon_theme", "wlpg_aero"))
        mw._on_icon_theme_changed(mw.current_icon_theme)
        if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
            mw.left_nav_dock.refresh_icons()
        if hasattr(mw, "ribbon"):
            mw.ribbon.refresh_icons()
            mw.ribbon._sync_view_theme_actions(mw.current_theme, mw.current_icon_theme)
    elif action_id == "toggle_all_badges":
        mw.toggle_all_badges()
    elif action_id in ("toggle_badge_flags:1", "toggle_badge_flags:0"):
        mw.set_badge_visibility(flags=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_favourites:1", "toggle_badge_favourites:0"):
        mw.set_badge_visibility(favourites=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_groups:1", "toggle_badge_groups:0"):
        mw.set_badge_visibility(groups=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_motion:1", "toggle_badge_motion:0"):
        mw.set_badge_visibility(motion=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_hdr:1", "toggle_badge_hdr:0"):
        mw.set_badge_visibility(hdr=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_geotagged:1", "toggle_badge_geotagged:0"):
        mw.set_badge_visibility(geotagged=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_desc_tags:1", "toggle_badge_desc_tags:0"):
        mw.set_badge_visibility(desc_tags=action_id.endswith(":1"))
    elif action_id in ("toggle_badge_people_tags:1", "toggle_badge_people_tags:0"):
        mw.set_badge_visibility(people_tags=action_id.endswith(":1"))
    elif action_id == "batch_people_tag":
        mw.open_batch_people_view()
    elif action_id in ("open_batch_outliers", "open_batch_boxless"):
        target_mode = "outliers" if action_id == "open_batch_outliers" else "boxless"
        if not mw._is_active_lazy_view("_batch_people_view"):
            mw.open_batch_people_view()
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None and mw.central_stack.currentWidget() == bpv:
            bpv.set_view_mode(target_mode)
            if hasattr(mw, "ribbon"):
                for attr, mode_key in (
                    ("btn_batch_mode_sugg", "suggestions"),
                    ("btn_batch_mode_outliers", "outliers"),
                    ("btn_batch_mode_boxless", "boxless"),
                ):
                    btn = getattr(mw.ribbon, attr, None)
                    if btn is not None:
                        btn.setChecked(mode_key == target_mode)
    elif action_id == "batch_select_all":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.select_all()
    elif action_id == "batch_confirm":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.confirm_selected()
    elif action_id == "batch_switch":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.switch_selected()
    elif action_id == "batch_reject":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.reject_selected()
    elif action_id == "batch_tag_as":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv._on_tag_as_clicked()
    elif action_id == "batch_ignore":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.ignore_selected()
    elif action_id == "batch_mode_suggestions":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.set_view_mode("suggestions")
    elif action_id == "batch_mode_outliers":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.set_view_mode("outliers")
    elif action_id == "batch_mode_boxless":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv.set_view_mode("boxless")
    elif action_id == "batch_face_options":
        bpv = getattr(mw, "_batch_people_view", None)
        if bpv is not None:
            bpv._open_face_options_dialog()
    elif action_id == "batch_close":
        mw.close_batch_people_view()
    elif action_id == "dup_scan":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.start_scan()
    elif action_id == "dup_stop":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.stop_scan(refresh=True)
    elif action_id in ("dup_choose_folder", "dup_open_scope_menu"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            anchor = getattr(mw.ribbon, "btn_dup_scope", None) or getattr(mw.ribbon, "btn_dup_folder", None)
            dfv.open_scope_menu(anchor)
    elif action_id.startswith("dup_mode:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            mode = action_id.split(":", 1)[1]
            dfv.set_view_mode(mode)
            if hasattr(mw.ribbon, "set_duplicates_view_mode"):
                mw.ribbon.set_duplicates_view_mode(mode)
    elif action_id == "dup_unmark_all":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None and hasattr(dfv, "unmark_all"):
            dfv.unmark_all()
    elif action_id.startswith("dup_toggle_exact:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.chk_exact.setChecked(action_id.endswith(":1"))
    elif action_id.startswith("dup_toggle_ignore_jpeg_meta:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None and hasattr(dfv, "chk_ignore_jpeg_meta"):
            dfv.chk_ignore_jpeg_meta.setChecked(action_id.endswith(":1"))
    elif action_id.startswith("dup_toggle_visual:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.chk_visual.setChecked(action_id.endswith(":1"))
    elif action_id.startswith("dup_toggle_bursts:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.chk_bursts.setChecked(action_id.endswith(":1"))
    elif action_id.startswith("dup_similarity:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            try:
                dfv.set_similarity_threshold(int(action_id.split(":", 1)[1]))
            except ValueError:
                pass
    elif action_id == "dup_compare_selected":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.compare_active_group()
    elif action_id == "dup_zoom_in":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv._zoom_in()
    elif action_id == "dup_zoom_out":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv._zoom_out()
    elif action_id.startswith("dup_rule:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.set_rule_by_name(action_id.split(":", 1)[1])
            dfv._apply_rule_to_all_groups()
    elif action_id.startswith("dup_sort:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.set_sort_by_key(action_id.split(":", 1)[1])
    elif action_id.startswith("dup_group_by:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.set_group_by_key(action_id.split(":", 1)[1])
    elif action_id.startswith("dup_meta_mode:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.set_metadata_mode(action_id.split(":", 1)[1])
    elif action_id.startswith("dup_toggle_tag_pane:"):
        show_pane = action_id.endswith(":1")
        mw.right_tag_dock.setVisible(show_pane)
        if show_pane:
            mw.right_tag_dock.show()
            mw.resizeDocks([mw.right_tag_dock], [270], Qt.Horizontal)
            dfv = getattr(mw, "_duplicate_finder_view", None)
            if dfv is not None:
                sel_mid = dfv.selected_media_id()
                if sel_mid is not None:
                    mw._on_duplicates_media_selected(sel_mid)
    elif action_id == "dup_apply_all":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv._apply_rule_to_all_groups()
    elif action_id.startswith("dup_merge_meta:"):
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv.set_merge_metadata_enabled(action_id.endswith(":1"))
    elif action_id == "dup_backup":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv._move_marked_to_backup()
    elif action_id == "dup_recycle":
        dfv = getattr(mw, "_duplicate_finder_view", None)
        if dfv is not None:
            dfv._move_marked_to_recycle_bin()
    elif action_id == "dup_close":
        mw.show_grid_view()
    elif action_id == "imp_refresh":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.refresh_sources()
    elif action_id == "imp_browse_source":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.browse_source_folder()
    elif action_id == "imp_toggle_sources":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            btn = getattr(mw.ribbon, "btn_imp_sources", None)
            iw.set_sources_pane_visible(bool(btn.isChecked()) if btn is not None else not iw.sources_panel.isVisible())
    elif action_id == "imp_select_new":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.select_all_new()
    elif action_id == "imp_select_none":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.select_none()
    elif action_id == "imp_toggle_hide_imported":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            btn = getattr(mw.ribbon, "btn_imp_hide_imported", None)
            iw.set_hide_imported(bool(btn.isChecked()) if btn is not None else not iw._hide_imported)
    elif action_id.startswith("imp_raw_mode:"):
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            mode = action_id.split(":", 1)[1]
            iw.set_raw_jpeg_mode(mode)
            if hasattr(mw.ribbon, "update_import_state"):
                mw.ribbon.update_import_state(raw_mode=mode)
    elif action_id == "imp_start_import":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.start_import()
    elif action_id == "imp_rotate_left":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.grid_view.rotate_focused(-90)
    elif action_id == "imp_rotate_right":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.grid_view.rotate_focused(90)
    elif action_id == "imp_quick_preview":
        iw = getattr(mw, "_import_workspace", None)
        if iw is not None:
            iw.open_quick_preview()
    elif action_id == "imp_close":
        from src.ui.secondary_view_factory import close_import_workspace
        close_import_workspace(mw)
    elif action_id == "people_tag":
        mw._on_dock_person_tag_mode_requested()
    elif action_id == "toggle_flag":
        target_ids = (
            [mw.media_viewer.current_media_id]
            if mw._is_active_lazy_view("_media_viewer")
            and mw.media_viewer.current_media_id is not None
            else list(mw._selected_ids)
        )
        if target_ids:
            flags_map = mw.catalog_repo.get_field_map_for_ids(target_ids, "flag")
            has_unflagged = any(flags_map.get(mid, 0) != 1 for mid in target_ids)
            mw.apply_flag_to_selection(1 if has_unflagged else 0)
    elif action_id == "flag_pick":
        mw.apply_flag_to_selection(1)
    elif action_id == "flag_reject":
        mw.apply_flag_to_selection(-1)
    elif action_id == "flag_unflag":
        mw.apply_flag_to_selection(0)
    elif action_id == "toggle_favourite":
        mw.toggle_favourite_selection()
    elif action_id == "select_rejected":
        mw.select_all_rejected()
    elif action_id == "delete_rejected":
        mw.delete_all_rejected()
    elif action_id == "import_picasa":
        mw.open_picasa_import_dialog()
    elif action_id.startswith("rate_"):
        try:
            r_val = int(action_id.split("_")[1])
            mw.apply_rating_to_selection(r_val)
        except ValueError:
            pass
    elif action_id == "toggle_scope_bar":
        mw.toggle_search_scope_bar()
    elif action_id == "help":
        mw._open_about_dialog()
    elif action_id == "exit_app":
        mw.close()
    elif action_id == "change_time_taken":
        mw.open_change_time_taken_dialog()
    elif action_id == "delete":
        mw.delete_selection_to_recycle_bin()
    elif action_id == "toggle_tag_pane":
        mw.toggle_right_pane("info")
    elif action_id in ("focus_tag_box", "tag_desc"):
        mw.focus_descriptive_tag_box()
    elif action_id == "delete_unused_tags":
        if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
            mw.left_nav_dock._on_delete_unused_tags()
    elif action_id in ("merge_orphan_tags", "clean_duplicate_tags"):
        mw.clean_up_orphan_tags()
    elif action_id in ("restore_orphan_tags", "restore_duplicate_tags"):
        mw.restore_last_tag_cleanup()
    elif action_id == "fine_tune":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
        mw.toggle_right_pane("fine_tune")
    elif action_id == "depth_light_pane":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
        mw.toggle_right_pane("depth_light")
    elif action_id.startswith("depth_preset:"):
        preset_key = action_id.split(":", 1)[1].strip()
        if mw._is_active_lazy_view("_media_viewer") and not getattr(
            mw.media_viewer, "current_is_video", False
        ):
            mw.media_viewer.apply_quick_depth_light_preset(preset_key)
        elif hasattr(mw, "show_status_message"):
            mw.show_status_message("Open a photo to apply a Depth & Light preset.", 3000)
    elif action_id == "save_photo":
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            out_p = ws.save_result()
            if out_p is not None:
                mw.close_create_workspace(force=True, saved_path=out_p)
        elif mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.save_current_image_with_backup()
    elif action_id == "toggle_filmstrip_pane":
        new_fs = not bool(getattr(mw, "_filmstrip_viewer_enabled", False))
        mw._filmstrip_viewer_enabled = new_fs
        if hasattr(mw.ribbon, "btn_toggle_filmstrip"):
            mw.ribbon.btn_toggle_filmstrip.blockSignals(True)
            mw.ribbon.btn_toggle_filmstrip.setChecked(new_fs)
            mw.ribbon.btn_toggle_filmstrip.blockSignals(False)
        if hasattr(mw, "btn_status_filmstrip"):
            mw.btn_status_filmstrip.blockSignals(True)
            mw.btn_status_filmstrip.setChecked(new_fs)
            mw.btn_status_filmstrip.blockSignals(False)
        if mw._is_active_lazy_view("_media_viewer") and hasattr(mw, "bottom_dock"):
            if new_fs:
                mw.bottom_dock.refresh_items()
                mw.bottom_dock.set_filmstrip_mode()
                mw.bottom_dock.set_active_media_id(getattr(mw.media_viewer, "current_media_id", None))
                mw._bottom_dock_dirty = False
            if hasattr(mw.bottom_dock, "animate_visible"):
                mw.bottom_dock.animate_visible(new_fs)
            else:
                mw.bottom_dock.setVisible(new_fs)
            if hasattr(mw.media_viewer, "_update_filmstrip_toggle"):
                mw.media_viewer._update_filmstrip_toggle()
            if hasattr(mw.media_viewer, "graphics_view"):
                mw.media_viewer.graphics_view.setFocus()
            else:
                mw.media_viewer.setFocus()
    elif action_id == "create_ws_save":
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            out_p = ws.save_result()
            if out_p is not None:
                mw.close_create_workspace(force=True, saved_path=out_p)
    elif action_id == "create_ws_cancel":
        mw.close_create_workspace()
    elif action_id.startswith("create_ws:"):
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            ws.handle_ribbon_action(action_id.split(":", 1)[1])
            mw._sync_create_ws_ribbon_states()
            mw._update_undo_redo_enabled()
    elif action_id == "save_as_copy":
        if mw._is_active_lazy_view("_media_viewer"):
            saved = mw.media_viewer.save_as_copy()
            if saved:
                mw.show_status_message(f"✓ Saved copy: {Path(saved).name}", 4000)
    elif action_id == "save_as_copy_original":
        if mw._is_active_lazy_view("_media_viewer"):
            saved = mw.media_viewer.save_as_copy(forced_target="original")
            if saved:
                mw.show_status_message(f"✓ Quick saved copy in original location: {Path(saved).name}", 4000)
    elif action_id == "save_as_copy_choose_location":
        if mw._is_active_lazy_view("_media_viewer"):
            saved = mw.media_viewer.save_as_copy(forced_target="choose")
            if saved:
                mw.show_status_message(f"✓ Saved copy: {Path(saved).name}", 4000)
    elif action_id == "save_as_resized_copy":
        if mw._is_active_lazy_view("_media_viewer"):
            generated = mw.media_viewer.save_as_resized_copy()
            if generated:
                for d in {p.parent for p in generated}:
                    mw.scan_folder(d, include_subfolders=False)
                mw.show_status_message(f"✓ Resized and saved {len(generated)} photo(s)", 4000)
    elif action_id == "open_options_edit":
        mw._open_settings_dialog(initial_tab="save")
    elif action_id == "toggle_nav_pane":
        new_vis = not mw.left_nav_dock.isVisible()
        mw.left_nav_dock.setVisible(new_vis)
        if new_vis:
            mw.left_nav_dock.show()
            mw.resizeDocks([mw.left_nav_dock], [230], Qt.Horizontal)
        mw._sync_nav_pane_buttons(new_vis)
    elif action_id == "show_tag_hierarchy":
        mw.open_tag_hierarchy_dialog()
    elif action_id in ("show_thumbnails_view", "show_grid_view"):
        mw.trigger_thumbnail_view()
    elif action_id == "toggle_albums_view":
        if mw._is_active_lazy_view("_albums_view"):
            keep_view = (
                hasattr(mw, "ribbon")
                and hasattr(mw.ribbon, "tab_widget")
                and hasattr(mw.ribbon, "tab_view")
                and mw.ribbon.tab_widget.currentWidget() == mw.ribbon.tab_view
            )
            mw.show_grid_view(preserve_view_tab=keep_view)
        else:
            mw.open_albums_view()
    elif action_id == "open_compare_view":
        mw.open_compare_view()
    elif action_id == "compare_layout_side":
        mw.compare_view.set_layout_mode("side_by_side")
    elif action_id == "compare_layout_top_bottom":
        mw.compare_view.set_layout_mode("top_bottom")
    elif action_id == "compare_layout_3up":
        mw.compare_view.set_layout_mode("three_up")
    elif action_id == "compare_layout_quad":
        mw.compare_view.set_layout_mode("quad")
    elif action_id == "compare_layout_wipe":
        mw.compare_view.set_layout_mode("wipe")
    elif action_id == "compare_swap_panes":
        mw.compare_view.swap_panes()
    elif action_id.startswith("compare_lock_sync:"):
        mw.compare_view.set_lock_sync(action_id.endswith(":1"))
    elif action_id == "compare_zoom_face":
        mw.compare_view.zoom_to_faces()
    elif action_id == "compare_zoom_1to1":
        mw.compare_view.zoom_actual_1_to_1()
    elif action_id == "compare_zoom_fit":
        mw.compare_view.zoom_fit()
    elif action_id.startswith("compare_focus_peaking:"):
        mw.compare_view.set_focus_peaking(action_id.endswith(":1"))
    elif action_id.startswith("compare_af_points:"):
        enabled = action_id.endswith(":1")
        found = mw.compare_view.set_af_overlay(enabled)
        if enabled and found == 0:
            mw.show_status_message("No camera AF focus point metadata in compared photos", 3000)
    elif action_id.startswith("compare_clipping_warnings:"):
        mw.compare_view.set_clipping_warnings(action_id.endswith(":1"))
    elif action_id.startswith("compare_histogram:"):
        mw.compare_view.set_histogram_visible(action_id.endswith(":1"))
    elif action_id.startswith("compare_auto_advance:"):
        mw.compare_view.set_auto_advance(action_id.endswith(":1"))
    elif action_id.startswith("compare_dark_backdrop:"):
        mw.compare_view.set_dark_backdrop(action_id.endswith(":1"))
    elif action_id.startswith("compare_toggle_tag_pane:"):
        show_pane = action_id.endswith(":1")
        mw.right_tag_dock.setVisible(show_pane)
        if show_pane:
            mw.right_tag_dock.show()
            mw.resizeDocks([mw.right_tag_dock], [270], Qt.Horizontal)
            mw._on_compare_focused_media_changed(mw.compare_view.focused_media_id())
    elif action_id == "compare_pin_active":
        mw.compare_view.toggle_pin_focused_pane()
    elif action_id == "compare_dismiss_active":
        mw.compare_view.dismiss_focused_pane()
    elif action_id == "compare_keep_winner":
        mw.compare_view.keep_winner_only()
    elif action_id == "compare_open_editor":
        mw.compare_view.open_winner_in_editor()
    elif action_id == "compare_close":
        mw.compare_view.close_compare()
    elif action_id == "toggle_people_directory":
        pdv = getattr(mw, "_people_directory_view", None)
        if pdv is not None and mw.central_stack.currentWidget() == pdv:
            keep_view = (
                hasattr(mw, "ribbon")
                and hasattr(mw.ribbon, "tab_widget")
                and hasattr(mw.ribbon, "tab_view")
                and mw.ribbon.tab_widget.currentWidget() == mw.ribbon.tab_view
            )
            mw.show_grid_view(preserve_view_tab=keep_view)
        else:
            mw.open_people_directory_view()
    elif action_id == "toggle_map_view":
        if mw._is_active_lazy_view("_duplicate_finder_view"):
            mw.show_grid_view()
            return
        if mw.central_stack.currentWidget() == mw.map_view:
            keep_view = (
                hasattr(mw, "ribbon")
                and hasattr(mw.ribbon, "tab_widget")
                and hasattr(mw.ribbon, "tab_view")
                and mw.ribbon.tab_widget.currentWidget() == mw.ribbon.tab_view
            )
            mw.show_grid_view(preserve_view_tab=keep_view)
        else:
            mw.show_map_view()
    elif action_id == "map_style_light":
        mv = mw._ensure_map_view()
        mv.set_map_style("clean")
    elif action_id == "map_style_street":
        mv = mw._ensure_map_view()
        mv.set_map_style("street")
    elif action_id == "map_style_satellite":
        mv = mw._ensure_map_view()
        mv.set_map_style("satellite")
    elif action_id == "map_style_dark":
        mv = mw._ensure_map_view()
        mv.set_map_style("dark")
    elif action_id == "map_fit_photos":
        mv = mw._ensure_map_view()
        mv.fit_to_photos()
    elif action_id == "map_view_area_in_grid":
        mv = mw._ensure_map_view()
        mv.view_area_in_grid()
    elif action_id == "close_map":
        mw.show_grid_view()
    elif action_id in ("geotag", "open_map"):
        mw.show_map_view()
    elif action_id == "focus_geotag_box":
        mw.right_tag_dock.set_mode("info")
        mw.right_tag_dock.show()
        mw.right_tag_dock.raise_()
        try:
            mw.resizeDocks([mw.right_tag_dock], [280], Qt.Horizontal)
        except Exception:
            pass
        mw.right_tag_dock.focus_geotag_input()
    elif action_id == "adjust_geotag_pin":
        mw.open_adjust_location_dialog()
    elif action_id == "match_gps_locations":
        mw.open_gps_match_dialog()
    elif action_id == "refine_geotag_online":
        mw.refine_selected_locations_online()
    elif action_id == "close_viewer":
        mw.show_grid_view()
    elif action_id == "prev_media":
        mw.navigate_single_viewer(-1)
    elif action_id == "next_media":
        mw.navigate_single_viewer(1)
    elif action_id == "copy_edits":
        mw.copy_edit_adjustments()
    elif action_id == "paste_edits":
        mw.paste_edit_adjustments(interactive=True)
    elif action_id == "auto_adjust":
        if mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.apply_auto_adjust()
        else:
            from src.ui.grid_quick_edit_helper import apply_quick_edit_in_grid

            apply_quick_edit_in_grid(mw, "auto_adjust")
    elif action_id == "crop_photo":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
                mw.media_viewer.set_crop_mode(True)
        else:
            mw.media_viewer.set_crop_mode(not mw.media_viewer.is_crop_mode)
    elif action_id == "revert_original":
        if mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.revert_to_original()
        else:
            from src.ui.grid_quick_edit_helper import revert_selection_in_grid

            revert_selection_in_grid(mw)
    elif action_id.startswith("effect_"):
        eff_name = action_id.split("_", 1)[1]
        if mw._is_active_lazy_view("_media_viewer"):
            if eff_name.startswith("preset:"):
                from src.ui.edit_presets_ui import apply_user_preset_to_viewer

                apply_user_preset_to_viewer(mw, eff_name[7:])
            else:
                mw.media_viewer.apply_preset_effect(eff_name)
        else:
            from src.ui.grid_quick_edit_helper import apply_quick_edit_in_grid

            apply_quick_edit_in_grid(mw, "effect", effect_id=eff_name)
    elif action_id == "make_copy":
        mw.make_copy_of_selection()
    elif action_id == "view_file":
        target = mw._lead_selected_id or (mw._selected_ids[0] if mw._selected_ids else None)
        if target is not None:
            mw.open_single_viewer(target)
    elif action_id == "rename_file":
        mw.rename_selection()
    elif action_id == "resize_photo":
        mw.open_resize_dialog()
    elif action_id == "straighten":
        if mw._is_active_lazy_view("_media_viewer"):
            angle = float(mw.media_viewer.apply_auto_straighten() or 0.0)
            if abs(angle) >= 0.05:
                mw.show_status_message(f"✓ Auto straightened ({angle:+.1f}°)", 3000)
            else:
                mw.show_status_message("Photo is already level (0.0°)", 3000)
        else:
            from src.ui.grid_quick_edit_helper import apply_quick_edit_in_grid

            apply_quick_edit_in_grid(mw, "auto_straighten")
    elif action_id == "noise_reduction":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
        mw._on_analyze_noise_requested()
    elif action_id == "retouch":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
                mw.media_viewer.set_retouch_mode(True)
        else:
            mw.media_viewer.set_retouch_mode(not mw.media_viewer.is_retouch_mode)
    elif action_id == "red_eye":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
            if sel:
                mw.open_single_viewer(sel[0])
                mw.media_viewer.set_red_eye_mode(True)
        else:
            mw.media_viewer.set_red_eye_mode(not mw.media_viewer.is_red_eye_mode)
    elif action_id == "color_warm":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_color_parameters(
            temperature=min(100.0, mw.media_viewer.current_recipe.temperature + 25.0)
        )
    elif action_id == "color_cool":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_color_parameters(
            temperature=max(-100.0, mw.media_viewer.current_recipe.temperature - 25.0)
        )
    elif action_id == "color_sat_up":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_color_parameters(
            saturation=min(100.0, mw.media_viewer.current_recipe.saturation + 25.0)
        )
    elif action_id == "color_sat_down":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_color_parameters(
            saturation=max(-100.0, mw.media_viewer.current_recipe.saturation - 25.0)
        )
    elif action_id == "exposure_brighten":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_exposure_parameters(
            brightness=min(100.0, mw.media_viewer.current_recipe.brightness + 15.0)
        )
    elif action_id == "exposure_darken":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_exposure_parameters(
            brightness=max(-100.0, mw.media_viewer.current_recipe.brightness - 15.0)
        )
    elif action_id == "exposure_contrast_up":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_exposure_parameters(
            contrast=min(100.0, mw.media_viewer.current_recipe.contrast + 20.0)
        )
    elif action_id == "exposure_contrast_down":
        if not mw._is_active_lazy_view("_media_viewer"):
            sel = mw.grid_view.selected_media_ids()
            if sel:
                mw.open_single_viewer(sel[0])
        mw.media_viewer.set_exposure_parameters(
            contrast=max(-100.0, mw.media_viewer.current_recipe.contrast - 20.0)
        )
    elif action_id == "tag_face":
        mw.media_viewer.tag_selected_crop_as_face()
    elif action_id == "filter_flagged":
        mw.left_nav_dock.set_flagged_only(True)
    elif action_id == "filter_photos":
        mw.left_nav_dock.set_media_type("image")
    elif action_id == "filter_videos":
        mw.left_nav_dock.set_media_type("video")
    elif action_id == "filter_clear":
        mw.left_nav_dock.clear_all_filters()
    elif action_id == "slide_show":
        records = mw.catalog_model._records
        if not records:
            return
        start_idx = 0
        from src.ui.slideshow_view import FullscreenSlideshowDialog

        mv_v = getattr(mw, "_media_viewer", None)
        curr_id = (
            mv_v.current_media_id
            if mv_v is not None and mw.central_stack.currentWidget() == mv_v
            else (mw._lead_selected_id or (mw._selected_ids[0] if mw._selected_ids else None))
        )
        if curr_id is not None:
            start_idx = mw.catalog_model.record_index_for_id(curr_id) or 0
        theme = getattr(mw.ribbon, "current_slideshow_theme", "static")
        dlg = FullscreenSlideshowDialog(
            records=records,
            start_index=start_idx,
            catalog_repo=mw.catalog_repo,
            theme=theme,
            parent=mw,
        )
        dlg.exec()
        if hasattr(dlg, "current_theme") and hasattr(mw.ribbon, "set_slideshow_theme"):
            mw.ribbon.set_slideshow_theme(dlg.current_theme)
        last_id = dlg.current_media_id()
        if last_id is not None:
            mw._selected_ids = [last_id]
            mw._lead_selected_id = last_id
            summary = mw.catalog_repo.get_selection_summary([last_id])
            mw.right_tag_dock.bind_selection([last_id], summary)
            if mw._is_active_lazy_view("_media_viewer"):
                mw.open_single_viewer(last_id)
            else:
                mw.grid_view.select_media_id(last_id)
    elif action_id == "zoom_in":
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            ws.zoom_in()
        elif mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.zoom_in()
        elif mw._is_active_lazy_view("_duplicate_finder_view"):
            mw.duplicate_finder_view._zoom_in()
        elif not __import__("src.ui.batch_people_zoom_helpers", fromlist=["step_batch_people_zoom"]).step_batch_people_zoom(mw, 16):
            mw.slider_status_zoom.setValue(
                min(mw.slider_status_zoom.maximum(), mw.slider_status_zoom.value() + 25)
            )
    elif action_id == "zoom_out":
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            ws.zoom_out()
        elif mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.zoom_out()
        elif mw._is_active_lazy_view("_duplicate_finder_view"):
            mw.duplicate_finder_view._zoom_out()
        elif not __import__("src.ui.batch_people_zoom_helpers", fromlist=["step_batch_people_zoom"]).step_batch_people_zoom(mw, -16):
            mw.slider_status_zoom.setValue(
                max(mw.slider_status_zoom.minimum(), mw.slider_status_zoom.value() - 25)
            )
    elif action_id in ("viewer_zoom_actual", "zoom_actual"):
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            ws.zoom_actual()
        elif mw._is_active_lazy_view("_media_viewer"):
            mw.media_viewer.set_zoom_mode("100")
    elif action_id in ("viewer_zoom_fit", "zoom_fit"):
        ws = getattr(mw, "_active_create_workspace", None)
        if ws is not None:
            ws.zoom_fit()
        elif mw._is_active_lazy_view("_media_viewer"):
            if mw._is_viewer_image_bigger_than_window():
                mw.media_viewer.set_zoom_mode("fit")
            else:
                mw.media_viewer.set_zoom_mode("fit_window")
            mw._update_status_zoom_toggle_button()
    elif action_id == "toggle_lock_zoom":
        if mw._is_active_lazy_view("_media_viewer"):
            locked = bool(mw.ribbon.btn_lock_zoom.isChecked()) if hasattr(mw.ribbon, "btn_lock_zoom") else (not mw.media_viewer.is_zoom_locked())
            mw.media_viewer.set_zoom_locked(locked)
    elif action_id == "toggle_pause_write_back":
        mw.toggle_pause_write_back()
    elif action_id == "print":
        mw.open_print_dialog()
    elif action_id in ("panorama", "panoramic"):
        mw.open_panorama_dialog()
    elif action_id in ("collage", "auto_collage"):
        mw.open_collage_dialog()
    elif action_id in ("photo_fuse", "fuse"):
        mw.open_photo_fuse_dialog()
    elif action_id in ("markup_redact", "markup"):
        mw.toggle_markup_mode()
    elif action_id == "trim_video":
        if mw._is_active_lazy_view("_media_viewer") and getattr(mw.media_viewer, "current_is_video", False):
            from src.ui.video_trim_controller import toggle_video_trim_mode
            toggle_video_trim_mode(mw.media_viewer)
        elif hasattr(mw, "grid_view") and hasattr(mw, "central_stack") and mw.central_stack.currentWidget() == mw.grid_view:
            sel = mw.grid_view.selected_media_ids() if hasattr(mw.grid_view, "selected_media_ids") else []
            if len(sel) == 1 and mw.open_single_viewer(int(sel[0])) and getattr(mw.media_viewer, "current_is_video", False):
                from src.ui.video_trim_controller import toggle_video_trim_mode
                toggle_video_trim_mode(mw.media_viewer)
    elif action_id == "save_video_frame":
        if mw._is_active_lazy_view("_media_viewer") and getattr(mw.media_viewer, "current_is_video", False):
            mw.media_viewer.save_current_video_frame()
    elif action_id == "color_pop":
        mw.open_color_pop_dialog()
    elif action_id == "portrait_bokeh":
        mw.open_portrait_bokeh_dialog()
    elif action_id in ("photo_movie", "cinematic_motion"):
        mw.open_photo_movie_dialog()
    elif action_id == "create_year_in_review":
        from src.ui.secondary_view_factory import open_year_in_review_workspace
        open_year_in_review_workspace(mw)
    elif action_id == "create_web_gallery":
        from src.ui.secondary_view_factory import open_web_gallery_workspace
        open_web_gallery_workspace(mw)
    elif action_id == "backup_catalog":
        mw.backup_catalog_dialog()
    elif action_id == "open_properties":
        mw.open_file_properties()
    elif action_id == "open_settings":
        # Allow the File menu popup to close and MainWindow to finish repainting
        # before constructing the modal Options dialog.
        QTimer.singleShot(25, mw._open_settings_dialog)
    elif action_id == "show_shortcuts":
        mw.open_keyboard_shortcuts_dialog(0)
    elif action_id in ("about_photo_gallery", "about_app"):
        mw._open_about_dialog()
    elif action_id == "report_bug":
        from src.ui.bug_report_helper import open_bug_report

        open_bug_report(mw)
