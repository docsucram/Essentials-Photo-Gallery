"""
Lazy Factory & Signal Wiring for Secondary Workspace Views (v0.26.0).

Keeps heavy secondary views (`SingleMediaViewer`, `BatchPeopleView`, `PeopleDirectoryView`,
`AlbumsView`, `DuplicateFinderView`, `CompareMediaView`) — and heavy computer-vision imports
such as `cv2` and `src.imaging.opencv_engine` — completely out of initial boot until opened.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from PySide6.QtWidgets import QMessageBox

logger = logging.getLogger(__name__)

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut


def _sync_view_theme(mw: Any, w: Any) -> None:
    """Propagate current MainWindow theme to a lazily constructed secondary view."""
    if w is None:
        return
    theme_name = getattr(mw, "current_theme", None) or ("dark" if getattr(mw, "_dark_mode", False) else "wlpg_aero")
    try:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(str(theme_name))
        if hasattr(w, "apply_theme_mode"):
            w.apply_theme_mode(tok.name)
        elif hasattr(w, "set_dark_mode"):
            w.set_dark_mode(bool(tok.is_dark))
    except Exception:
        pass


def ensure_media_viewer(mw: Any) -> Any:
    """Lazy-construct SingleMediaViewer and connect all Ribbon / Dock / Viewer signals once."""
    mv = getattr(mw, "_media_viewer", None)
    if mv is not None:
        return mv

    from src.ui.media_viewer import SingleMediaViewer

    mv = SingleMediaViewer(mw.central_stack)
    mv.main_window = mw
    mv.catalog_repo = mw.catalog_repo
    mv.repo = mw.catalog_repo
    mv._use_ribbon_markup_controls = True
    if hasattr(mv, "markup_toolbar"):
        mv.markup_toolbar.obscure_mode = "brush"
    mv.markup_mode_changed.connect(mw._on_viewer_markup_mode_changed)
    mv.markup_saved.connect(mw.ribbon.flash_markup_saved)
    mv.undo_stack.canUndoChanged.connect(mw._on_viewer_can_undo_changed)

    # Contextual Markup Ribbon <-> SingleMediaViewer 2-Way Connections
    mk_tb = mv.markup_toolbar
    mw.ribbon.markup_tool_changed.connect(lambda tid: mw._run_markup_ribbon_action(lambda: mk_tb.set_tool(tid)))
    mw.ribbon.markup_shape_changed.connect(lambda sid: mw._run_markup_ribbon_action(lambda: mk_tb.set_tool(sid)))
    mw.ribbon.markup_stroke_width_changed.connect(lambda w: mw._run_markup_ribbon_action(lambda: mk_tb.set_stroke_width(w)))
    mw.ribbon.markup_primary_color_changed.connect(lambda c: mw._run_markup_ribbon_action(lambda: mk_tb.set_primary_color(c)))
    mw.ribbon.markup_secondary_color_changed.connect(lambda c: mw._run_markup_ribbon_action(lambda: mk_tb.set_secondary_color(c)))
    mw.ribbon.markup_colors_swapped.connect(lambda p, s: mw._run_markup_ribbon_action(lambda: mk_tb.swap_colors(p, s)))
    mw.ribbon.markup_font_family_changed.connect(lambda f: mw._run_markup_ribbon_action(lambda: mk_tb.set_font_family(f)))
    mw.ribbon.markup_text_format_changed.connect(
        lambda b, it: mw._run_markup_ribbon_action(lambda: (mk_tb.set_text_bold(b), mk_tb.set_text_italic(it)))
    )
    mw.ribbon.markup_text_style_changed.connect(lambda s: mw._run_markup_ribbon_action(lambda: mk_tb.set_text_style(s)))
    mw.ribbon.markup_text_align_changed.connect(lambda a: mw._run_markup_ribbon_action(lambda: mk_tb.set_text_align(a)))
    mw.ribbon.markup_opacity_changed.connect(lambda o: mw._run_markup_ribbon_action(lambda: mk_tb.set_opacity(o)))
    mw.ribbon.markup_bg_opacity_changed.connect(lambda bo: mw._run_markup_ribbon_action(lambda: mk_tb.set_bg_opacity(bo)))
    mw.ribbon.markup_shape_filled_changed.connect(lambda fl: mw._run_markup_ribbon_action(lambda: mk_tb.set_shape_filled(fl)))
    mw.ribbon.markup_line_style_changed.connect(lambda ls: mw._run_markup_ribbon_action(lambda: mk_tb.set_line_style(ls)))
    mw.ribbon.markup_dash_style_changed.connect(lambda ds: mw._run_markup_ribbon_action(lambda: mk_tb.set_dash_style(ds)))
    mw.ribbon.markup_sticker_requested.connect(
        lambda sid: mw._run_markup_ribbon_action(lambda: (mk_tb.set_active_sticker(sid), mk_tb.set_tool("sticker")))
    )
    mw.ribbon.markup_obscure_mode_changed.connect(lambda om: mw._run_markup_ribbon_action(lambda: mk_tb.set_obscure_mode(om)))
    mw.ribbon.markup_obscure_strength_changed.connect(lambda os_: mw._run_markup_ribbon_action(lambda: mk_tb.set_obscure_strength(os_)))
    mw.ribbon.markup_rotation_reset_requested.connect(lambda: mv.set_active_markup_rotation(0.0))
    mw.ribbon.markup_rotation_preview_changed.connect(mv.preview_active_markup_rotation)
    mw.ribbon.markup_rotation_changed.connect(mv.set_active_markup_rotation)
    mv.markup_rotation_changed.connect(lambda deg: mw.ribbon.sync_markup_state(rotation_deg=deg))
    mw.ribbon.markup_pill_bg_toggled.connect(lambda en: mw._run_markup_ribbon_action(lambda: mk_tb.set_pill_bg_enabled(en)))
    mw.ribbon.markup_magnifier_zoom_changed.connect(lambda z: mw._run_markup_ribbon_action(lambda: mk_tb.set_magnifier_zoom(z)))
    mw.ribbon.markup_stamp_requested.connect(mv.insert_markup_stamp)
    mw.ribbon.markup_stamp_kind_selected.connect(
        lambda kind: mw.ribbon.set_markup_stamp_preview_text(mv.resolve_markup_stamp_text(kind))
    )
    mw.ribbon.markup_delete_selected_requested.connect(mv.delete_active_markup_element)
    mw.ribbon.markup_duplicate_selected_requested.connect(mv.duplicate_active_markup_element)
    mw.ribbon.markup_copy_selected_requested.connect(mv.copy_active_markup_element)
    mw.ribbon.markup_paste_requested.connect(mv.paste_markup_element)
    mw.ribbon.markup_edit_text_requested.connect(mv.edit_active_markup_text)
    mv.markup_selection_changed.connect(mw.ribbon.set_markup_selection_state)
    mw.ribbon.markup_undo_requested.connect(mv._undo_markup)
    mw.ribbon.markup_clear_requested.connect(mv._clear_markup_overlays)
    mw.ribbon.markup_save_requested.connect(mv._on_markup_save_requested)
    mw.ribbon.markup_save_copy_requested.connect(lambda: mw.dispatch_ribbon_action("save_as_copy"))
    mw.ribbon.markup_close_requested.connect(mv._commit_markup)

    # Contextual Crop & Perspective Ribbon bindings
    mv._use_ribbon_crop_controls = True
    mw.ribbon.crop_ratio_text_changed.connect(mv.set_crop_ratio_text)
    mw.ribbon.crop_delete_ratio_requested.connect(mv._on_crop_delete_ratio_clicked)
    mw.ribbon.crop_custom_ratio_changed.connect(mv.set_crop_custom_ratio)
    mw.ribbon.crop_swap_ratio_requested.connect(mv._on_crop_swap_clicked)
    mw.ribbon.crop_flip_h_toggled.connect(mv.set_crop_flip_h)
    mw.ribbon.crop_flip_v_toggled.connect(mv.set_crop_flip_v)
    mw.ribbon.crop_grid_mode_changed.connect(mv.set_crop_grid_mode)
    mw.ribbon.crop_straighten_changed.connect(mv.set_crop_straighten_deg)
    mw.ribbon.crop_straighten_drag_started.connect(lambda: mv.set_crop_perspective_dragging(True))
    mw.ribbon.crop_straighten_drag_ended.connect(lambda: mv.set_crop_perspective_dragging(False))
    mw.ribbon.crop_straighten_line_toggled.connect(mv._on_crop_straighten_line_toggled)
    mw.ribbon.crop_perspective_v_changed.connect(mv.set_crop_perspective_v)
    mw.ribbon.crop_perspective_h_changed.connect(mv.set_crop_perspective_h)
    mw.ribbon.crop_perspective_drag_started.connect(lambda: mv.set_crop_perspective_dragging(True))
    mw.ribbon.crop_perspective_drag_ended.connect(lambda: mv.set_crop_perspective_dragging(False))
    from src.ui.guided_upright_controller import toggle_guided_upright_mode
    mw.ribbon.crop_auto_perspective_requested.connect(mv.run_crop_auto_perspective)
    mw.ribbon.crop_guided_upright_toggled.connect(lambda c: toggle_guided_upright_mode(mv, c))
    mw.ribbon.crop_reset_geometry_requested.connect(mv.reset_crop_geometry)
    mw.ribbon.crop_ai_expand_toggled.connect(mw._on_ribbon_crop_ai_expand_toggled)
    mw.ribbon.crop_apply_requested.connect(mv.apply_crop)
    mw.ribbon.crop_cancel_requested.connect(lambda: mv.set_crop_mode(False))
    mv.crop_mode_changed.connect(mw._on_viewer_crop_mode_changed)
    mv.crop_ui_state_changed.connect(mw._sync_ribbon_crop_from_viewer)
    if hasattr(mw.ribbon, "get_auto_adjust_options"):
        mv.set_auto_adjust_options(mw.ribbon.get_auto_adjust_options())
        mw.ribbon.auto_adjust_options_changed.connect(mv.set_auto_adjust_options)

    for sig in (
        mk_tb.tool_changed,
        mk_tb.stroke_width_changed,
        mk_tb.color_changed,
        mk_tb.secondary_color_changed,
        mk_tb.colors_swapped,
        mk_tb.font_family_changed,
        mk_tb.text_format_changed,
        mk_tb.text_style_changed,
        mk_tb.text_align_changed,
        mk_tb.opacity_changed,
        mk_tb.bg_opacity_changed,
        mk_tb.shape_filled_changed,
        mk_tb.line_style_changed,
        mk_tb.sticker_changed,
        mk_tb.obscure_mode_changed,
        mk_tb.obscure_strength_changed,
        mk_tb.magnifier_zoom_changed,
    ):
        sig.connect(lambda *_args: mw._sync_ribbon_markup_from_viewer())

    # Fine-Tune Sliders & Depth/Light -> SingleMediaViewer
    dock = mw.right_tag_dock
    dock.fine_tune_exposure_changed.connect(mv.set_exposure_parameters)
    dock.fine_tune_exposure_ext_changed.connect(mv.set_exposure_ext_parameters)
    dock.fine_tune_smart_enhance_changed.connect(mv.set_smart_enhance_parameters)
    dock.fine_tune_structure_changed.connect(mv.set_structure_parameters)
    dock.fine_tune_color_changed.connect(mv.set_color_parameters)
    dock.fine_tune_optics_changed.connect(mv.set_optics_parameters)
    dock.fine_tune_optics_ext_changed.connect(mv.set_optics_ext_parameters)
    def _on_look_profile_changed(eff: str, intensity: int) -> None:
        mv.set_look_profile_parameters(eff, intensity)
        eg = getattr(mw.ribbon, "effects_gallery", None)
        if eg is not None:
            eg.set_active_effect(eff)
            eg.set_effect_intensity(float(intensity))

    dock.fine_tune_look_profile_changed.connect(_on_look_profile_changed)
    from src.ui.edit_presets_ui import (
        apply_user_preset_to_viewer,
        handle_save_user_preset,
        refresh_user_presets_in_ui,
    )
    dock.fine_tune_save_preset_requested.connect(lambda: handle_save_user_preset(mw))
    dock.fine_tune_custom_preset_selected.connect(lambda pid: apply_user_preset_to_viewer(mw, pid))
    dock.fine_tune_presets_changed.connect(lambda: refresh_user_presets_in_ui(mw))
    dock.fine_tune_region_changed.connect(mv.set_region_parameters)
    dock.region_mask_preview_toggled.connect(mv.set_region_mask_preview)
    dock.region_mask_fill_toggled.connect(mv.set_region_mask_fill)
    dock.region_brush_mode_changed.connect(mv.set_region_brush_mode)
    dock.region_brush_cleared.connect(mv.clear_region_mask_strokes)
    dock.region_mask_invert_requested.connect(mv.invert_region_mask)
    mv.region_brush_size_shortcut_changed.connect(
        lambda v: dock.slider_region_brush_size.setValue(v)
        if hasattr(dock, "slider_region_brush_size")
        else None
    )
    dock.dock_mode_changed.connect(
        lambda m: (
            mv.set_suppress_face_overlays(m in ("fine_tune", "depth_light")),
            mv.set_depth_light_active(m == "depth_light"),
            mw.ribbon.set_edit_pane_mode(m),
            refresh_user_presets_in_ui(mw) if m == "fine_tune" else None,
        )
    )
    dock.fine_tune_levels_changed.connect(mv.set_levels)
    dock.fine_tune_reset_requested.connect(mv.reset_recipe)
    dock.fine_tune_straighten_changed.connect(mv.set_straighten)
    dock.fine_tune_detail_changed.connect(mv.set_detail)
    dock.fine_tune_detail_ext_changed.connect(mv.set_detail_ext)
    dock.fine_tune_curve_changed.connect(mv.set_tone_curves)
    dock.fine_tune_hsl_changed.connect(mv.set_hsl_parameters)
    dock.wb_eyedropper_toggled.connect(mv.set_wb_eyedropper_mode)
    mv.wb_eyedropper_finished.connect(
        lambda: dock.btn_wb_eyedropper.setChecked(False) if hasattr(dock, "btn_wb_eyedropper") else None
    )
    dock.compare_started.connect(lambda: mv.set_compare_mode(True))
    dock.compare_ended.connect(lambda: mv.set_compare_mode(False))
    dock.split_compare_toggled.connect(mv.set_split_compare_mode)
    mv.split_compare_changed.connect(dock.set_split_compare_checked)
    dock.fine_tune_slider_pressed.connect(mv.begin_slider_adjustment)
    dock.fine_tune_slider_released.connect(mv.commit_slider_adjustment)
    mv.rotate_requested.connect(mw.rotate_selection)
    dock.auto_straighten_requested.connect(mv.apply_auto_straighten)
    dock.draw_line_straighten_requested.connect(
        lambda: mv.set_crop_mode(True, focus_straighten=True)
        if not getattr(mv, "is_crop_mode", False)
        else mv.btn_crop_straighten_line.setChecked(True)
    )
    mv.straighten_preview_changed.connect(dock.sync_straighten_angle)
    dock.fine_tune_auto_adjust.connect(mv.apply_auto_adjust)
    dock.depth_bokeh_changed.connect(mv.set_depth_bokeh_parameters)
    dock.depth_relight_changed.connect(mv.set_depth_relight_parameters)
    dock.depth_virtual_lights_changed.connect(mv.set_virtual_lights_parameters)
    dock.depth_light_gizmos_toggled.connect(mv.set_virtual_light_gizmos_visible)
    dock.depth_selected_light_changed.connect(mv.set_selected_virtual_light)
    dock.depth_relight_clear_requested.connect(mv.clear_relight_only)
    mv.virtual_lights_canvas_changed.connect(dock.sync_virtual_lights_from_canvas)
    dock.depth_haze_changed.connect(mv.set_depth_haze_parameters)
    dock.depth_reset_requested.connect(mv.reset_depth_light)
    dock.copy_subject_requested.connect(mv.copy_subject_to_clipboard)

    # SingleMediaViewer -> MainWindow & Dock
    mv.closed.connect(mw.show_grid_view)
    mv.navigate_requested.connect(mw.navigate_single_viewer)
    mv.pixel_edit_saved.connect(mw._on_pixel_edit_saved)
    mv.pixel_edit_saved_as_copy.connect(mw._on_pixel_edit_saved_as_copy)
    mv.pixel_edit_reverted.connect(mw._on_pixel_edit_reverted)
    mv.face_region_tagged.connect(mw._on_viewer_face_region_tagged)
    mv.image_changed.connect(lambda _img: mw._update_region_histogram_mask(from_image_changed=True))
    mv.image_changed.connect(
        lambda img: dock.histogram_widget.set_histogram_data(img)
        if hasattr(dock, "histogram_widget")
        else None
    )
    mv.image_changed.connect(lambda _: mw._refresh_effects_gallery_thumbnails())
    mv.recipe_changed.connect(dock.sync_recipe)
    def _sync_ribbon_effects_from_recipe(rec: Any) -> None:
        eg = getattr(mw.ribbon, "effects_gallery", None)
        if eg is not None:
            eg.set_active_effect(rec.effect)
            if hasattr(eg, "set_effect_intensity"):
                eg.set_effect_intensity(getattr(rec, "effect_intensity", 100.0))

    mv.recipe_changed.connect(_sync_ribbon_effects_from_recipe)
    mv.zoom_percent_changed.connect(lambda _: mw._update_status_zoom_toggle_button())
    mv.zoom_percent_changed.connect(mw._sync_status_slider_from_viewer)
    mv.undo_stack.canUndoChanged.connect(lambda _: mw._update_undo_redo_enabled())
    mv.undo_stack.canRedoChanged.connect(lambda _: mw._update_undo_redo_enabled())
    mv.face_region_named.connect(mw._on_assign_face_requested)
    mv.face_suggestion_confirmed.connect(mw._on_dock_person_confirm_requested)
    mv.face_suggestion_rejected.connect(mw._on_dock_person_reject_suggestion_requested)
    mv.status_message_requested.connect(mw.show_status_message)
    mv.video_trim_mode_changed.connect(mw.ribbon.set_video_trim_checked)
    mv.doc_override_requested.connect(mw._on_set_media_doc_override)
    dock.remove_background_requested.connect(mv.remove_background_cutout)
    dock.mask_preview_toggled.connect(mv.set_mask_overlay_preview)
    if hasattr(mw, "bottom_dock") and mw.bottom_dock is not None:
        mw.bottom_dock.height_anim_tick.connect(mv._update_filmstrip_toggle)
    mw.central_stack.addWidget(mv)
    mw._media_viewer = mv
    _sync_view_theme(mw, mv)
    return mv


def ensure_batch_people_view(mw: Any) -> Any:
    """Lazy-construct BatchPeopleView and connect signals once."""
    v = getattr(mw, "_batch_people_view", None)
    if v is not None:
        return v

    from src.ui.batch_people_view import BatchPeopleView

    v = BatchPeopleView(mw.engine, mw.central_stack, repo=mw.catalog_repo)
    v.faces_confirmed.connect(mw._on_batch_faces_confirmed)
    v.faces_rejected.connect(mw._on_batch_faces_rejected)
    v.faces_ignored.connect(mw._on_batch_faces_ignored)
    v.person_renamed.connect(mw._on_batch_person_renamed)
    v.view_person_photos_requested.connect(mw._on_batch_view_person_photos)
    v.person_filter_changed.connect(mw._on_batch_person_filter_changed)
    v.back_to_gallery_requested.connect(mw.close_batch_people_view)
    v.open_media_queue_requested.connect(mw.open_single_viewer)
    v.card_selection_changed.connect(mw._on_batch_card_selection_changed)
    QShortcut(
        QKeySequence(Qt.Key_Escape),
        v,
        mw.close_batch_people_view,
        context=Qt.WidgetWithChildrenShortcut,
    )
    mw.central_stack.addWidget(v)
    mw._batch_people_view = v
    _sync_view_theme(mw, v)
    return v


def ensure_people_directory_view(mw: Any) -> Any:
    """Lazy-construct PeopleDirectoryView and connect signals once."""
    v = getattr(mw, "_people_directory_view", None)
    if v is not None:
        return v

    from src.ui.people_directory_view import PeopleDirectoryView

    v = PeopleDirectoryView(mw.engine, mw.central_stack)
    v.person_selected.connect(mw._on_directory_person_selected)
    v.person_suggestions_requested.connect(mw.open_batch_people_view)
    v.unnamed_selected.connect(mw._on_directory_unnamed_selected)
    v.review_suggestions_requested.connect(mw.open_batch_people_view)
    v.data_loaded.connect(mw._update_status_counts)
    v.directory_updated.connect(mw.refresh_people_navigation_and_autocomplete)
    v.face_models_downloaded.connect(mw._maybe_start_startup_face_scan)
    mw.central_stack.addWidget(v)
    mw._people_directory_view = v
    _sync_view_theme(mw, v)
    return v


def ensure_albums_view(mw: Any) -> Any:
    """Lazy-construct AlbumsView and connect signals once."""
    v = getattr(mw, "_albums_view", None)
    if v is not None:
        return v

    from src.ui.albums_view import AlbumsView

    v = AlbumsView(mw.engine, mw.central_stack)
    v.repo.set_include_private(bool(getattr(mw.catalog_repo, "include_private", False)))
    v.album_selected.connect(mw._on_albums_view_album_selected)
    v.smart_album_selected.connect(mw._on_albums_view_smart_album_selected)
    v.builtin_smart_album_selected.connect(mw._on_albums_view_builtin_smart_album_selected)
    v.data_loaded.connect(mw._update_status_counts)
    v.new_album_requested.connect(mw._on_new_album_requested)
    v.set_album_cover_requested.connect(mw._on_set_album_cover_requested)
    v.rename_album_requested.connect(mw._on_rename_album_requested)
    v.delete_album_requested.connect(mw._on_delete_album_requested)
    v.new_smart_album_requested.connect(mw._on_new_smart_album_requested)
    v.edit_smart_album_requested.connect(mw._on_edit_smart_album_requested)
    v.set_smart_album_cover_requested.connect(mw._on_set_smart_album_cover_requested)
    v.rename_smart_album_requested.connect(mw._on_rename_smart_album_requested)
    v.delete_smart_album_requested.connect(mw._on_delete_smart_album_requested)
    v.open_folder_manager_requested.connect(mw.open_folder_manager)
    if hasattr(v, "builtin_smart_albums_changed"):
        v.builtin_smart_albums_changed.connect(
            lambda: mw._on_albums_view_builtin_smart_albums_changed()
            if hasattr(mw, "_on_albums_view_builtin_smart_albums_changed")
            else None
        )
    mw.central_stack.addWidget(v)
    mw._albums_view = v
    _sync_view_theme(mw, v)
    return v


def ensure_duplicate_finder_view(mw: Any) -> Any:
    """Lazy-construct DuplicateFinderView and connect signals once."""
    v = getattr(mw, "_duplicate_finder_view", None)
    if v is not None:
        return v

    from src.ui.duplicate_finder_dialog import DuplicateFinderView

    v = DuplicateFinderView(
        engine=mw.engine,
        parent=mw.central_stack,
        is_dark=getattr(mw, "_dark_mode", False),
        theme_name=getattr(mw, "current_theme", None),
    )
    v.back_to_gallery_requested.connect(mw.show_grid_view)
    v.duplicates_cleaned.connect(mw._on_duplicates_cleaned)
    v.scan_state_changed.connect(mw._on_duplicates_scan_state_changed)
    v.summary_state_changed.connect(mw._on_duplicates_summary_state_changed)
    v.find_similar_requested.connect(mw.open_find_similar_for_media)
    v.compare_group_requested.connect(mw._on_duplicates_compare_group_requested)
    v.zoom_changed.connect(mw._on_duplicates_zoom_changed)
    v.media_selected.connect(mw._on_duplicates_media_selected)
    if hasattr(mw, "ribbon"):
        if hasattr(mw.ribbon, "set_duplicates_scope_label"):
            v.scope_label_changed.connect(mw.ribbon.set_duplicates_scope_label)
        if hasattr(mw.ribbon, "set_duplicates_view_mode"):
            v.view_mode_changed.connect(mw.ribbon.set_duplicates_view_mode)
    mw.central_stack.addWidget(v)
    mw._duplicate_finder_view = v
    _sync_view_theme(mw, v)
    return v


def sync_compare_ribbon_controls(mw: Any) -> None:
    """Sync Compare Ribbon button enabled/checked states from CompareMediaView."""
    v = getattr(mw, "_compare_view", None)
    r = getattr(mw, "ribbon", None)
    if v is None or r is None:
        return
    if hasattr(r, "btn_cmp_3up"):
        r.btn_cmp_3up.setEnabled(v.can_three_up())
    if hasattr(r, "btn_cmp_quad"):
        r.btn_cmp_quad.setEnabled(v.can_quad())
    if hasattr(r, "btn_cmp_auto_advance"):
        r.btn_cmp_auto_advance.setEnabled(v.can_auto_advance())
    if hasattr(r, "btn_cmp_histogram"):
        r.btn_cmp_histogram.blockSignals(True)
        r.btn_cmp_histogram.setChecked(v.histogram_visible)
        r.btn_cmp_histogram.blockSignals(False)
    if hasattr(r, "btn_cmp_dark_bg"):
        app_dark = v.is_app_theme_dark()
        r.btn_cmp_dark_bg.blockSignals(True)
        r.btn_cmp_dark_bg.setChecked(True if app_dark else v.dark_backdrop)
        r.btn_cmp_dark_bg.setEnabled(not app_dark)
        r.btn_cmp_dark_bg.setToolTip(
            "Already active in dark themes"
            if app_dark
            else "Dark Backdrop (Compare Only)\nToggle a neutral dark studio backdrop without changing the rest of the app's theme."
        )
        r.btn_cmp_dark_bg.blockSignals(False)


def _handle_compare_delete(mw: Any, v: Any, media_id: int) -> None:
    from PySide6.QtWidgets import QMessageBox

    mid = int(media_id)
    det = mw.catalog_repo.get_media_detail(mid) if getattr(mw, "catalog_repo", None) else None
    fname = str((det or {}).get("filename") or f"Media #{mid}")
    reply = QMessageBox.question(
        mw,
        "Delete Photo",
        f"Move '{fname}' to the Recycle Bin?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    if hasattr(mw, "grid_view"):
        mw.grid_view.set_selected_media_ids([mid])
    deleted = mw.delete_selection_to_recycle_bin() if hasattr(mw, "delete_selection_to_recycle_bin") else 0
    if deleted > 0:
        v.on_external_media_deleted(mid)


def ensure_compare_view(mw: Any) -> Any:
    """Lazy-construct CompareMediaView and connect signals once."""
    v = getattr(mw, "_compare_view", None)
    if v is not None:
        return v

    from src.ui.compare_view import CompareMediaView

    v = CompareMediaView(mw.central_stack)
    v.bind_repositories(mw.catalog_repo, mw.thumb_repo)
    v.close_requested.connect(mw._on_compare_closed)
    v.rating_changed.connect(lambda _mid, _r: mw.rebuild_and_run_query())
    v.flag_toggled.connect(lambda _mid, _f: mw.rebuild_and_run_query())
    v.favourite_changed.connect(lambda _mid, _fav: mw.rebuild_and_run_query())
    v.media_deleted.connect(lambda _mid: mw.rebuild_and_run_query())
    v.delete_requested.connect(lambda mid: _handle_compare_delete(mw, v, mid))
    v.open_in_editor_requested.connect(mw._on_compare_open_editor)
    v.focused_media_changed.connect(mw._on_compare_focused_media_changed)
    v.controls_state_changed.connect(lambda: sync_compare_ribbon_controls(mw))
    mw.central_stack.addWidget(v)
    mw._compare_view = v
    _sync_view_theme(mw, v)
    return v


def ensure_timeline_view(mw: Any) -> Any:
    """Lazy-construct TimelineView and connect signals once."""
    v = getattr(mw, "_timeline_view", None)
    if v is not None:
        return v

    from src.ui.timeline_view import TimelineView

    v = TimelineView(mw.engine, mw.catalog_repo, mw.thumb_repo, mw.central_stack)
    v.open_year_in_gallery_requested.connect(lambda y: _open_year_from_timeline(mw, int(y)))
    v.open_month_in_gallery_requested.connect(lambda y, m: _open_month_from_timeline(mw, int(y), int(m)))
    v.open_day_in_gallery_requested.connect(lambda iso: _open_day_from_timeline(mw, iso))
    v.open_year_in_review_requested.connect(lambda y: open_year_in_review_workspace(mw, initial_year=int(y)))
    v.back_to_gallery_requested.connect(mw.show_grid_view)
    v.data_loaded.connect(mw._update_status_counts)
    v.timeline_state_changed.connect(
        lambda _yr: (mw._update_status_counts(), mw._sync_window_title_for_current_view())
    )
    mw.central_stack.addWidget(v)
    mw._timeline_view = v
    _sync_view_theme(mw, v)
    return v


def _clear_scope_for_timeline_drill(mw: Any) -> None:
    """Clears prior Album/Smart Album/Folder/Person/Search filters so Timeline counts match Gallery."""
    if hasattr(mw, "left_nav_dock"):
        mw.left_nav_dock.clear_all_filters(emit_signal=False, select_all_default=False)
    mw._favourites_only = False
    mw._stacks_only = False
    mw._search_text = ""
    if hasattr(mw, "scope_bar") and hasattr(mw.scope_bar, "set_search_text"):
        mw.scope_bar.set_search_text("")


def _open_year_from_timeline(mw: Any, year: int) -> None:
    if not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "timeline", "timeline_year": None})
    _clear_scope_for_timeline_drill(mw)
    mw._on_date_filter_selected(year, None, None)


def _open_month_from_timeline(mw: Any, year: int, month: int) -> None:
    if not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "timeline", "timeline_year": year})
    _clear_scope_for_timeline_drill(mw)
    mw._on_date_filter_selected(year, month, None)


def _open_day_from_timeline(mw: Any, iso: str) -> None:
    from src.ui.date_heatmap_popover import format_date_range_label

    yr = int(iso.split("-")[0])
    if not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "timeline", "timeline_year": yr})
    _clear_scope_for_timeline_drill(mw)
    mw._on_date_range_selected(iso, iso, format_date_range_label(iso, iso))


def open_timeline_view(mw: Any, *, year: int | None = None, push_history: bool = True) -> Any:
    """Opens the Mylio-style Visual Timeline View (Years or specific Year's Months)."""
    v = ensure_timeline_view(mw)
    mw._restore_docks_after_batch_people()
    mw._active_map_media_ids = None
    mw.grid_view.set_person_header(None)
    mw.card_delegate.set_face_crop_person_id(None)
    mw.central_stack.setCurrentWidget(v)
    from src.ui.batch_people_zoom_helpers import enter_timeline_zoom

    enter_timeline_zoom(mw)
    if year is not None:
        v.open_year_months(int(year))
    elif v.current_level() == "months":
        v.show_years_grid(emit_state=True)
    else:
        v.refresh_if_needed()
    mw.scope_bar.set_scope_label("Timeline")
    mw.ribbon.set_scope_label("Timeline")
    mw._update_status_counts()
    if hasattr(mw, "_sync_window_title_for_current_view"):
        mw._sync_window_title_for_current_view()
    if push_history and not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "timeline", "timeline_year": year})
    return v


def ensure_category_grid_view(mw: Any) -> Any:
    """Lazy-construct CategoryGridView and connect signals once (keeps cold boot clean)."""
    v = getattr(mw, "_category_grid_view", None)
    if v is not None:
        v.set_semantic_services(getattr(mw, "semantic_repo", None), getattr(mw, "semantic_engine", None))
        return v

    from src.ui.category_grid_view import CategoryGridView

    v = CategoryGridView(
        mw.engine,
        mw.catalog_repo,
        mw.thumb_repo,
        mw.central_stack,
        semantic_repo=getattr(mw, "semantic_repo", None),
        semantic_engine=getattr(mw, "semantic_engine", None),
        theme_name=getattr(mw, "current_theme", "wlpg_aero"),
    )
    v.drill_to_gallery_requested.connect(lambda payload: _on_category_drill_to_gallery(mw, payload))
    v.open_map_requested.connect(lambda _st: mw.show_map_view() if hasattr(mw, "show_map_view") else None)
    v.customize_subjects_requested.connect(
        lambda: mw.open_customize_subjects_dialog() if hasattr(mw, "open_customize_subjects_dialog") else None
    )
    v.subjects_pins_changed.connect(
        lambda: (
            mw.refresh_navigation_and_autocomplete({"subjects"})
            if hasattr(mw, "refresh_navigation_and_autocomplete")
            else None,
            mw._sync_subjects_menus() if hasattr(mw, "_sync_subjects_menus") else None,
        )
    )
    v.install_semantic_requested.connect(
        lambda: mw._ensure_semantic_addon_with_prompt() if hasattr(mw, "_ensure_semantic_addon_with_prompt") else None
    )
    v.data_loaded.connect(mw._update_status_counts)
    v.state_changed.connect(lambda st: _on_category_state_changed(mw, st))
    mw.central_stack.addWidget(v)
    mw._category_grid_view = v
    _sync_view_theme(mw, v)
    return v


def _on_category_state_changed(mw: Any, state: dict[str, Any]) -> None:
    from src.ui.main_window_nav_helpers import on_category_grid_state_changed

    on_category_grid_state_changed(mw, state)
    mw._update_status_counts()
    if hasattr(mw, "_sync_window_title_for_current_view"):
        mw._sync_window_title_for_current_view()


def _on_category_drill_to_gallery(mw: Any, payload: dict[str, Any]) -> None:
    mode = str(payload.get("mode") or "places")
    v = getattr(mw, "_category_grid_view", None)
    if v is not None and not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "category_grid", "category_state": v.current_state()})

    _clear_scope_for_timeline_drill(mw)
    mw.show_grid_view()

    if mode == "places":
        c = str(payload.get("country") or "")
        s = str(payload.get("state") or "")
        ci = str(payload.get("city") or "")
        mw.left_nav_dock.select_place(c, s, ci, clear_scope=True)
        return

    if mode == "cameras":
        cams = [str(m) for m in (payload.get("camera_models") or ()) if str(m).strip()]
        if cams:
            dock = mw.left_nav_dock
            dock._camera_models = list(cams)
            dock._camera_model = cams[0]
            dock._sync_tree_selection(scroll_to_selected=False)
            dock._update_summary_label()
            dock.filter_changed.emit()
        return

    if mode == "subjects":
        key = str(payload.get("subject_key") or "").strip()
        label = str(payload.get("label") or key)
        if key and hasattr(mw, "_on_subject_selected"):
            mw._on_subject_selected(key, label)


def open_category_grid_view(
    mw: Any,
    mode: str,
    *,
    country: str | None = None,
    state: str | None = None,
    manufacturer: str | None = None,
    push_history: bool = True,
) -> Any:
    """Opens CategoryGridView for 'places', 'cameras', or 'subjects'."""
    v = ensure_category_grid_view(mw)
    mw._restore_docks_after_batch_people()
    mw._active_map_media_ids = None
    mw.grid_view.set_person_header(None)
    mw.card_delegate.set_face_crop_person_id(None)
    mw.central_stack.setCurrentWidget(v)
    from src.ui.batch_people_zoom_helpers import enter_category_grid_zoom

    enter_category_grid_zoom(mw)
    target_state = {
        "mode": str(mode),
        "country": country,
        "state": state,
        "manufacturer": manufacturer,
    }
    v.set_view_state(target_state, emit_state=False)
    labels = {"places": "Places", "cameras": "Cameras", "subjects": "Subjects"}
    lbl = labels.get(str(mode), str(mode).title())
    mw.scope_bar.set_scope_label(lbl)
    mw.ribbon.set_scope_label(lbl)
    mw._update_status_counts()
    if hasattr(mw, "_sync_window_title_for_current_view"):
        mw._sync_window_title_for_current_view()
    if push_history and not getattr(mw, "_is_navigating_history", False):
        mw._push_nav_state({"view": "category_grid", "category_state": target_state})
    return v


def _open_year_in_review_slide_in_gallery(mw: Any, target: dict[str, Any]) -> None:
    """Close Year in Review and open the target slide's photos inside the Gallery grid."""
    if not isinstance(target, dict):
        return
    if hasattr(mw, "close_create_workspace"):
        mw.close_create_workspace(force=True)
    _clear_scope_for_timeline_drill(mw)
    mw._active_bbox = None
    mw._active_subject_ids = None
    mw._active_subject_label = ""
    mw._active_map_media_ids = None
    mw._active_map_location_label = None
    mw._active_special_people_filter = None
    mw._active_special_people_label = None
    mw._active_date_range = None
    mw._active_date_label = None
    if hasattr(mw, "grid_view") and mw.grid_view is not None:
        mw.grid_view.set_person_header(None)
    if hasattr(mw, "card_delegate") and mw.card_delegate is not None:
        mw.card_delegate.set_face_crop_person_id(None)
    if hasattr(mw, "show_grid_view"):
        mw.show_grid_view()

    kind = str(target.get("kind") or "all")
    label = str(target.get("label") or "Year in Review")

    if kind == "year" and target.get("year") is not None:
        yr = int(target["year"])
        mw._on_date_filter_selected(yr, None, None, label=str(yr))
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"Showing photos from {yr}", 4000)
        return

    if kind == "date" and target.get("date_str"):
        dstr = str(target["date_str"])
        mw._on_date_range_selected(dstr, dstr, label)
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"Showing photos from {label}", 4000)
        return

    if kind == "person" and target.get("person_id") is not None:
        pid = int(target["person_id"])
        yr = target.get("year")
        if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
            mw.left_nav_dock.select_person(pid, emit_signal=False)
            if yr is not None:
                mw.left_nav_dock.select_date(int(yr), None, None)
        if hasattr(mw, "grid_view") and mw.grid_view is not None:
            mw.grid_view.set_person_header(pid)
        if hasattr(mw, "scope_bar") and mw.scope_bar is not None:
            mw.scope_bar.set_scope_label(label)
        if hasattr(mw, "ribbon") and mw.ribbon is not None:
            mw.ribbon.set_scope_label(label)
        if hasattr(mw, "_update_scope_bar_visibility"):
            mw._update_scope_bar_visibility()
        if hasattr(mw, "rebuild_and_run_query"):
            mw.rebuild_and_run_query()
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"Showing {label}", 4000)
        return

    if kind == "media_ids":
        mids = [int(m) for m in (target.get("media_ids") or ()) if m is not None]
        if mids:
            mw._active_map_media_ids = mids
            mw._active_map_location_label = label
            if hasattr(mw, "scope_bar") and mw.scope_bar is not None:
                mw.scope_bar.set_scope_label(label)
            if hasattr(mw, "ribbon") and mw.ribbon is not None:
                mw.ribbon.set_scope_label(label)
            if hasattr(mw, "_update_scope_bar_visibility"):
                mw._update_scope_bar_visibility()
            if hasattr(mw, "rebuild_and_run_query"):
                mw.rebuild_and_run_query()
            if hasattr(mw, "show_status_message"):
                mw.show_status_message(f"Showing {len(mids):,} photos from {label}", 4000)
            return

    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
        mw.left_nav_dock.clear_all_filters(emit_signal=False)
    if hasattr(mw, "_update_scope_bar_visibility"):
        mw._update_scope_bar_visibility()
    if hasattr(mw, "rebuild_and_run_query"):
        mw.rebuild_and_run_query()


def open_year_in_review_workspace(mw: Any, *, initial_year: int | None = None) -> Any:
    """Lazy-construct and open Create -> Year in Review inside MainWindow."""
    from src.ui.create_studio.year_in_review_workspace import YearInReviewWorkspace

    include_private = bool(getattr(getattr(mw, "catalog_repo", None), "include_private", False))
    ws = YearInReviewWorkspace(
        mw.catalog_repo,
        include_private=include_private,
        initial_year=initial_year,
        auto_start=(initial_year is not None),
        parent=mw,
    )
    ws.albums_modified.connect(lambda: mw._mark_nav_dirty("albums") if hasattr(mw, "_mark_nav_dirty") else None)
    ws.view_in_gallery_requested.connect(lambda target: _open_year_in_review_slide_in_gallery(mw, target))
    mw.open_create_workspace(ws)
    return ws


def open_web_gallery_workspace(
    mw: Any,
    *,
    media_ids: Any = None,
    initial_title: str = "",
) -> Any:
    """Lazy-construct and open Create -> Web Gallery inside MainWindow."""
    from pathlib import Path

    from src.imaging.web_gallery import WebGalleryPhoto, format_photo_date_short
    from src.ui.create_studio.web_gallery_workspace import WebGalleryWorkspace

    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return None

    target_ids: list[int] = []
    if media_ids is not None:
        target_ids = [int(mid) for mid in media_ids]
    elif hasattr(mw, "_is_active_lazy_view") and mw._is_active_lazy_view("_media_viewer"):
        mv = mw.media_viewer
        if not getattr(mv, "current_is_video", False) and getattr(mv, "current_media_id", None) is not None:
            target_ids = [int(mv.current_media_id)]
    else:
        selected = [int(mid) for mid in (getattr(mw, "_selected_ids", None) or [])]
        if len(selected) >= 2:
            target_ids = selected
        else:
            model = getattr(mw, "catalog_model", None)
            recs = list(getattr(model, "_records", None) or [])
            visible_ids = [
                int(r.id)
                for r in recs
                if not bool(getattr(r, "is_video", 0)) and not bool(getattr(r, "is_offline", 0))
            ]
            target_ids = visible_ids if visible_ids else selected

    photos: list[WebGalleryPhoto] = []
    seen_ids: set[int] = set()
    for mid in target_ids:
        if mid in seen_ids:
            continue
        seen_ids.add(mid)
        try:
            det = repo.get_media_detail(mid)
        except Exception:
            continue
        if bool(det.get("is_video")):
            continue
        folder_p = det.get("folder_path") or ""
        fname = str(det.get("filename") or "")
        raw_path = det.get("file_path") or (Path(folder_p) / fname if folder_p and fname else None)
        if not raw_path:
            continue
        src_p = Path(raw_path)

        w = int(det.get("width") or 0)
        h = int(det.get("height") or 0)
        orient = int(det.get("orientation") or 1)
        if orient in (5, 6, 7, 8) and w > 0 and h > 0:
            w, h = h, w

        date_epoch = det.get("date_taken") or det.get("mtime") or None
        try:
            date_epoch_f = float(date_epoch) if date_epoch else None
        except (TypeError, ValueError):
            date_epoch_f = None
        date_lbl = format_photo_date_short(date_epoch_f)

        loc_parts = [
            str(det.get("location_name") or "").strip(),
            str(det.get("location_city") or "").strip(),
            str(det.get("location_country") or "").strip(),
        ]
        location_label = loc_parts[0] or ", ".join(p for p in loc_parts[1:] if p)

        make = str(det.get("camera_make") or "").strip()
        model_s = str(det.get("camera_model") or "").strip()
        if make and model_s and model_s.lower().startswith(make.lower()):
            camera_label = model_s
        else:
            camera_label = " ".join(p for p in (make, model_s) if p)

        photos.append(
            WebGalleryPhoto(
                media_id=mid,
                source_path=src_p,
                filename=fname or src_p.name,
                caption=str(det.get("caption") or "").strip(),
                date_label=date_lbl,
                date_epoch=date_epoch_f,
                location_label=location_label,
                camera_label=camera_label,
                width=w,
                height=h,
            )
        )

    if not photos:
        QMessageBox.information(
            mw,
            "Web Gallery",
            "Please select or open one or more still photos to create a Web Gallery.",
        )
        return None

    ws = WebGalleryWorkspace(photos, initial_title=initial_title, parent=mw)
    mw.open_create_workspace(ws)
    return ws


def ensure_import_workspace(mw: Any) -> Any:
    """Lazy-construct ImportWorkspaceView and wire signals once (keeps cold boot clean)."""
    iw = getattr(mw, "_import_workspace", None)
    if iw is not None:
        return iw

    from src.ui.import_workspace import ImportWorkspaceView

    iw = ImportWorkspaceView(mw.catalog_repo, mw.central_stack)
    def _on_import_completed(_folders: Any, _paths: Any) -> None:
        dest_folders: list[Path] = []
        if _folders:
            for f in _folders:
                if f:
                    dest_folders.append(Path(f))
        if _paths:
            for p in _paths:
                if p:
                    dest_folders.append(Path(p).parent)
        try:
            from src.ui.main_window_stacks import auto_stack_for_folder_paths

            auto_stack_for_folder_paths(mw, dest_folders)
        except Exception:
            pass
        if getattr(mw, "folder_watcher", None) is not None:
            try:
                mw.folder_watcher.update_watched_paths()
            except Exception:
                pass
        mw.refresh_navigation_and_autocomplete()
        mw.rebuild_and_run_query()

    iw.import_completed.connect(_on_import_completed)
    iw.view_imported_requested.connect(lambda folder, album_id: _jump_to_imported_photos(mw, folder, album_id))
    iw.summary_state_changed.connect(lambda _msg: mw._update_status_counts())
    iw.hide_imported_changed.connect(
        lambda hide: mw.ribbon.update_import_state(hide_imported=bool(hide))
        if hasattr(mw.ribbon, "update_import_state")
        else None
    )
    iw.close_requested.connect(lambda: close_import_workspace(mw))
    QShortcut(QKeySequence(Qt.Key.Key_Escape), iw, activated=lambda: close_import_workspace(mw)).setContext(
        Qt.ShortcutContext.WidgetWithChildrenShortcut
    )
    mw.central_stack.addWidget(iw)
    mw._import_workspace = iw
    _sync_view_theme(mw, iw)
    return iw


def open_import_workspace(mw: Any, initial_source: Any = None) -> Any:
    """Opens the full-window Import Workspace inside central_stack with contextual Import ribbon."""
    iw = ensure_import_workspace(mw)
    if not getattr(mw, "_is_active_lazy_view", lambda _a: False)("_import_workspace"):
        mw._nav_dock_was_visible = mw.left_nav_dock.isVisible()
        mw._tag_dock_was_visible = mw.right_tag_dock.isVisible()
    mw.left_nav_dock.hide()
    mw.right_tag_dock.hide()
    if hasattr(mw, "bottom_dock") and mw.bottom_dock is not None:
        mw.bottom_dock.hide()
    _sync_view_theme(mw, iw)
    mw.central_stack.setCurrentWidget(iw)
    if hasattr(mw.ribbon, "set_active_mode"):
        mw.ribbon.set_active_mode("import")
    from src.ui.batch_people_zoom_helpers import enter_import_zoom
    enter_import_zoom(mw)
    if initial_source is not None:
        iw.select_source_path(initial_source)
    else:
        iw.refresh_sources()
    iw.dest_panel.refresh_albums_list(mw.catalog_repo)
    iw.dest_panel.refresh_tags_list(mw.catalog_repo)
    mw.setWindowTitle("Import - Essentials Photo Gallery")
    return iw


def _jump_to_imported_photos(mw: Any, folder: Any, album_id: Any) -> None:
    """Closes Import Workspace and routes to the built-in Last Import Smart Album (with fallback)."""
    close_import_workspace(mw)
    if hasattr(mw, "refresh_navigation_and_autocomplete"):
        mw.refresh_navigation_and_autocomplete()

    repo = getattr(mw, "catalog_repo", None)
    if repo is not None and hasattr(repo, "get_latest_import_batch_media_ids"):
        try:
            li_ids = repo.get_latest_import_batch_media_ids()
        except Exception:
            li_ids = []
        if li_ids:
            if hasattr(mw, "_on_albums_view_builtin_smart_album_selected"):
                mw._on_albums_view_builtin_smart_album_selected("last_import")
            if hasattr(mw, "show_status_message"):
                mw.show_status_message(f"Showing {len(li_ids):,} imported photo(s) in Last Import", 4000)
            return

    iw = getattr(mw, "_import_workspace", None)
    imported_ids = [
        int(mid)
        for mid in (getattr(iw, "_last_imported_media_ids", None) or ())
        if mid is not None
    ]
    if imported_ids:
        mw._favourites_only = False
        mw._search_text = ""
        if hasattr(mw, "_active_date_range"):
            mw._active_date_range = None
        if hasattr(mw, "_active_date_audit_filter"):
            mw._active_date_audit_filter = None
        if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None and hasattr(mw.left_nav_dock, "clear_all_filters"):
            mw.left_nav_dock.clear_all_filters(emit_signal=False)
        if hasattr(mw, "_clear_scope_for_builtin_smart_album"):
            mw._clear_scope_for_builtin_smart_album()
        label = f"Imported Photos ({len(imported_ids):,})"
        mw._active_map_media_ids = list(imported_ids)
        mw._active_map_location_label = label
        if hasattr(mw, "scope_bar") and mw.scope_bar is not None:
            mw.scope_bar.set_search_text("")
            mw.scope_bar.set_scope_label(label)
        if hasattr(mw, "ribbon") and mw.ribbon is not None:
            mw.ribbon.set_scope_label(label)
        if hasattr(mw, "_update_scope_bar_visibility"):
            mw._update_scope_bar_visibility()
        if hasattr(mw, "rebuild_and_run_query"):
            mw.rebuild_and_run_query()
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"Showing {len(imported_ids):,} imported photo(s)", 4000)
        return

    nav = getattr(mw, "left_nav_dock", None)
    if isinstance(album_id, int) and nav is not None and hasattr(nav, "_select_album_scope"):
        nav._select_album_scope(album_id=album_id)
        return
    if folder is not None and nav is not None and hasattr(nav, "select_folder"):
        try:
            target_norm = os.path.normcase(os.path.normpath(str(folder)))
            repo = getattr(mw, "catalog_repo", None)
            folders = repo.get_folders() if repo is not None and hasattr(repo, "get_folders") else []
            for f in folders:
                fp = os.path.normcase(os.path.normpath(str(f.get("path") or "")))
                if fp == target_norm:
                    nav.select_folder(int(f["id"]))
                    return
        except Exception:
            pass
    if hasattr(mw, "rebuild_and_run_query"):
        mw.rebuild_and_run_query()


def close_import_workspace(mw: Any) -> None:
    """Exits Import Workspace back to Gallery view and restores zoom slider & docks."""
    iw = getattr(mw, "_import_workspace", None)
    if iw is not None:
        iw.grid_view.cancel_thumbnails()
    if hasattr(mw.ribbon, "set_import_ribbon_mode"):
        mw.ribbon.set_import_ribbon_mode(False)
    mw.show_grid_view()

# Consolidated albums, compare & duplicate finder view openers

def open_albums_view(self, section: str = "all") -> None:
    """Opens the visual Albums & Smart Albums directory view (all, my, or smart)."""
    sec = section if section in ("all", "my", "smart") else "all"
    label = "My Albums" if sec == "my" else ("Smart Albums" if sec == "smart" else "Albums")
    self._restore_docks_after_batch_people()
    self._active_map_media_ids = None
    self.grid_view.set_person_header(None)
    self.card_delegate.set_face_crop_person_id(None)
    av = self.albums_view
    av.repo.set_include_private(bool(getattr(self.catalog_repo, "include_private", False)))
    self.central_stack.setCurrentWidget(av)
    self.ribbon.set_active_mode("albums")
    from src.ui.batch_people_zoom_helpers import enter_albums_zoom; enter_albums_zoom(self)
    av.set_section_filter(sec)
    av.refresh()
    self.scope_bar.set_scope_label(label)
    self.ribbon.set_scope_label(label)
    self._update_status_counts()
    if not self._is_navigating_history:
        self._push_nav_state({"view": "albums_view", "section": sec})


def open_compare_view(self, media_ids: list[int] | None = None) -> None:
    """Open the Multi-Photo Compare / Light Table view for the selected or active grid photos."""
    ids = list(media_ids) if media_ids is not None else self.grid_view.selected_media_ids()
    if not ids:
        return
    if len(ids) == 1:
        members = self.catalog_repo.get_stack_member_ids(int(ids[0]))
        if len(members) > 1:
            ids = members

    photo_ids: list[int] = []
    video_ids: list[int] = []
    for mid in ids:
        try:
            det = self.catalog_repo.get_media_detail(int(mid))
            if det and bool(det.get("is_video")):
                video_ids.append(int(mid))
            else:
                photo_ids.append(int(mid))
        except Exception:
            photo_ids.append(int(mid))

    if not photo_ids:
        QMessageBox.information(
            self,
            "Compare Mode",
            "Compare Mode is only available for photos and cannot compare video files.\n\nPlease select one or more photos.",
        )
        return

    all_grid_ids = [
        int(r.id)
        for r in getattr(self.catalog_model, "_records", [])
        if getattr(r, "id", None) is not None and not bool(getattr(r, "is_video", 0))
    ]
    self.left_nav_dock.setVisible(False)
    self.right_tag_dock.setVisible(False)
    if hasattr(self, "bottom_dock") and getattr(self, "_active_create_workspace", None) is None:
        self.bottom_dock.hide()
    theme_name = getattr(self, "current_theme", "wlpg_aero")
    self.compare_view.bind_repositories(self.catalog_repo, self.thumb_repo)
    self.compare_view.apply_theme_mode(theme_name)
    self.compare_view.open_media_ids(photo_ids, all_grid_ids=all_grid_ids, repo=self.catalog_repo, thumb_repo=self.thumb_repo)
    self.central_stack.setCurrentWidget(self.compare_view)
    self.ribbon.set_active_mode("compare")
    if video_ids:
        self.show_status_message(
            f"Skipped {len(video_ids)} video file(s) — Compare Mode compares photos only.",
            4500,
        )
    if hasattr(self.ribbon, "btn_cmp_lock_sync"):
        self.ribbon.btn_cmp_lock_sync.setChecked(self.compare_view.lock_sync)
    if hasattr(self.ribbon, "btn_cmp_peaking"):
        self.ribbon.btn_cmp_peaking.setChecked(self.compare_view.focus_peaking)
    if hasattr(self.ribbon, "btn_cmp_clipping"):
        self.ribbon.btn_cmp_clipping.setChecked(self.compare_view.clipping_warnings)
    if hasattr(self.ribbon, "btn_cmp_auto_advance"):
        self.ribbon.btn_cmp_auto_advance.setChecked(self.compare_view.auto_advance)
    from src.ui.secondary_view_factory import sync_compare_ribbon_controls

    sync_compare_ribbon_controls(self)
    if hasattr(self.ribbon, "btn_cmp_tag_pane"):
        self.ribbon.btn_cmp_tag_pane.blockSignals(True)
        self.ribbon.btn_cmp_tag_pane.setChecked(False)
        self.ribbon.btn_cmp_tag_pane.blockSignals(False)
    self._on_compare_focused_media_changed(self.compare_view.focused_media_id())
    self.compare_view.setFocus()


def _on_compare_closed(self, winner_id: Any = None) -> None:
    if getattr(self, "_compare_return_to_duplicates", False) and getattr(self, "_duplicate_finder_view", None) is not None:
        self._compare_return_to_duplicates = False
        self.left_nav_dock.setVisible(False)
        self.right_tag_dock.setVisible(False)
        self.central_stack.setCurrentWidget(self.duplicate_finder_view)
        self.ribbon.set_active_mode("duplicates")
        if hasattr(self.ribbon, "btn_dup_tag_pane"):
            self.ribbon.btn_dup_tag_pane.blockSignals(True)
            self.ribbon.btn_dup_tag_pane.setChecked(self.right_tag_dock.isVisible())
            self.ribbon.btn_dup_tag_pane.blockSignals(False)
        self.setWindowTitle("Find Duplicates & Bursts - Essentials Photo Gallery")
        from src.ui.batch_people_zoom_helpers import enter_duplicates_zoom; enter_duplicates_zoom(self)
        self._update_status_counts()
        return
    self.left_nav_dock.setVisible(True)
    self.right_tag_dock.setVisible(True)
    self.show_grid_view()
    if winner_id is not None and hasattr(self.grid_view, "select_media_id"):
        try:
            self.grid_view.select_media_id(int(winner_id))
        except Exception:
            pass


def show_duplicate_finder_view(self) -> None:
    """Switches central stack to integrated duplicate & burst finder view."""
    if self._is_active_lazy_view("_duplicate_finder_view"):
        return

    # Save previous docks visibility
    self._nav_dock_was_visible = self.left_nav_dock.isVisible()
    self._tag_dock_was_visible = self.right_tag_dock.isVisible()
    self.left_nav_dock.hide()
    self.right_tag_dock.hide()
    if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
        self.bottom_dock.hide()

    # Switch view immediately so the user always sees the Duplicate Finder
    dup_view = self.duplicate_finder_view
    if dup_view is not None:
        dup_view.set_use_ribbon_mode(True)
        self.central_stack.setCurrentWidget(dup_view)
        self.ribbon.set_active_mode("duplicates")
        if hasattr(self.ribbon, "set_duplicates_view_mode"):
            self.ribbon.set_duplicates_view_mode(getattr(dup_view, "_view_mode", "focus"))
        if hasattr(self.ribbon, "btn_dup_tag_pane"):
            self.ribbon.btn_dup_tag_pane.blockSignals(True)
            self.ribbon.btn_dup_tag_pane.setChecked(self.right_tag_dock.isVisible())
            self.ribbon.btn_dup_tag_pane.blockSignals(False)
        self.setWindowTitle("Find Duplicates & Bursts - Essentials Photo Gallery")

    records = getattr(self.catalog_model, "_records", None) if hasattr(self, "catalog_model") else None
    sel_ids = set(self.grid_view.selected_media_ids() or ())
    sel_records = (
        [r for r in (records or []) if (r.get("id") if isinstance(r, dict) else getattr(r, "id", None)) in sel_ids]
        if (sel_ids and records)
        else None
    )

    active_folder_path: str | None = None
    fid = getattr(self.left_nav_dock, "_folder_id", None)
    if fid is not None:
        try:
            folder_id_val = int(fid[0]) if isinstance(fid, (tuple, list)) else int(fid)
            folder_info = self.catalog_repo.get_folder_by_id(folder_id_val)
            if folder_info:
                active_folder_path = folder_info.get("path")
        except Exception as e:
            logger.debug(f"Could not resolve active folder path for duplicate finder: {e}")

    if getattr(self, "_duplicate_finder_view", None) is not None:
        try:
            dup_view.set_media_records(
                records=records,
                selected_records=sel_records,
                current_folder=active_folder_path,
            )
            dup_view.apply_theme_mode(getattr(self, "current_theme", "wlpg_aero"))
            dup_view.ensure_workspace_visible()
            from src.ui.batch_people_zoom_helpers import enter_duplicates_zoom; enter_duplicates_zoom(self)
            self._update_status_counts()
        except Exception as e:
            logger.error(f"Error initializing duplicate finder view: {e}")


def _apply_nav_state(self, state: dict[str, Any]) -> None:
    """Applies a view/filter navigation state restored from the history stack."""
    self._is_navigating_history = True
    try:
        view = state.get("view", "grid")
        if (
            self._is_active_lazy_view("_batch_people_view")
            and view not in ("batch_people", "viewer")
        ):
            self._restore_docks_after_batch_people()
            if getattr(self, "_batch_people_modified", False):
                self._batch_people_modified = False
                self.refresh_people_navigation_and_autocomplete()
        if view == "people_directory":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self._active_map_media_ids = None
            self.grid_view.set_person_header(None)
            self.card_delegate.set_face_crop_person_id(None)
            from src.ui.main_window_nav_helpers import clear_filters_for_people_directory

            clear_filters_for_people_directory(self)
            pdv = self.people_directory_view
            self.central_stack.setCurrentWidget(pdv)
            pdv.refresh_directory()
            self.scope_bar.set_scope_label("People directory")
            self.ribbon.set_scope_label("People")
        elif view == "timeline":
            from src.ui.main_window_nav_helpers import apply_timeline_nav_state
            apply_timeline_nav_state(self, state, ensure_timeline_view)
        elif view == "category_grid":
            from src.ui.main_window_nav_helpers import apply_category_grid_nav_state
            apply_category_grid_nav_state(self, state, ensure_category_grid_view)
        elif view == "albums_view":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self._active_map_media_ids = None
            self.grid_view.set_person_header(None)
            self.card_delegate.set_face_crop_person_id(None)
            sec = state.get("section", "all")
            label = "My Albums" if sec == "my" else ("Smart Albums" if sec == "smart" else "Albums")
            av = self.albums_view
            self.central_stack.setCurrentWidget(av)
            self.ribbon.set_active_mode("albums")
            av.set_section_filter(sec)
            av.refresh()
            self.scope_bar.set_scope_label(label)
            self.ribbon.set_scope_label(label)
        elif view == "unnamed_person":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            face_ids = state.get("face_ids", [])
            thumb_blob = state.get("thumb_blob")
            mids = state.get("media_ids", [])
            self._active_map_media_ids = set(mids) if mids else None
            self._active_map_location_label = None
            self._active_special_people_filter = "unnamed_person"
            self._active_special_people_label = "Unnamed person"
            self.central_stack.setCurrentWidget(self.grid_view)
            self.ribbon.set_active_mode("grid")
            self.person_header_bar.load_unnamed_person(face_ids, thumb_blob, photo_count=len(mids))
            self.grid_view.person_header_bar.show()
            self.grid_view._update_top_bars_geometry()
            self.scope_bar.set_scope_label("People to Name")
            self.ribbon.set_scope_label("People")
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
        elif view == "viewer":
            mid = state.get("media_id")
            if mid is not None:
                self.open_single_viewer(mid)
        elif view == "grid_special_people":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self._active_map_media_ids = set(state.get("media_ids", []))
            if self.central_stack.currentWidget() != self.grid_view:
                self.central_stack.setCurrentWidget(self.grid_view)
                self.ribbon.set_active_mode("grid")
            self.grid_view.set_person_header(None)
            self.card_delegate.set_face_crop_person_id(None)
            kind = state.get("special_filter", "")
            lbl = {
                "all_people": "All tagged or detected",
                "detected_untagged": "All detected but not tagged",
                "untagged": "Not tagged or detected",
            }.get(kind, "People")
            self._active_special_people_filter = kind
            self._active_special_people_label = lbl
            folder_name = self.left_nav_dock.selected_folder_name()
            self.scope_bar.set_scope_label(f"Folder: {folder_name}" if folder_name else None)
            self.ribbon.set_scope_label(lbl)
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
        elif view == "batch_people":
            if self._is_active_lazy_view("_media_viewer"):
                if self.media_viewer.has_unsaved_adjustments():
                    self.media_viewer.save_current_image_with_backup()
                    self.rebuild_and_run_query()
                self.media_viewer.release_video_source()
            self.open_batch_people_view(person_id=state.get("person_id"))
        elif view == "map":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self.show_map_view()
        elif view == "grid_map_selection":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            mids = state.get("media_ids", [])
            loc_label = state.get("location_label", "")
            self._active_map_media_ids = list(mids)
            self._active_map_location_label = loc_label
            filt = state.get("filter")
            if isinstance(filt, dict):
                self.left_nav_dock.restore_filter_state(filt)
                selected_pids = filt.get("person_ids", ())
                self.grid_view.set_person_header(selected_pids[0] if len(selected_pids) == 1 else None)
                if len(selected_pids) != 1:
                    self.card_delegate.set_face_crop_person_id(None)
            if self.central_stack.currentWidget() != self.grid_view:
                self.central_stack.setCurrentWidget(self.grid_view)
                self.ribbon.set_active_mode("grid")
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
        elif view == "grid_map_bbox":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            bbox = state.get("bbox")
            loc_label = state.get("location_label", "")
            self._active_bbox = bbox
            self._active_map_media_ids = None
            self._active_map_location_label = loc_label
            filt = state.get("filter")
            if isinstance(filt, dict):
                self.left_nav_dock.restore_filter_state(filt)
                selected_pids = filt.get("person_ids", ())
                self.grid_view.set_person_header(selected_pids[0] if len(selected_pids) == 1 else None)
                if len(selected_pids) != 1:
                    self.card_delegate.set_face_crop_person_id(None)
            if self.central_stack.currentWidget() != self.grid_view:
                self.central_stack.setCurrentWidget(self.grid_view)
                self.ribbon.set_active_mode("grid")
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
        elif view == "grid_subject":
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self._active_map_media_ids = None
            self._active_special_people_filter = None
            self._active_special_people_label = None
            self._active_subject_ids = list(state.get("media_ids") or ())
            self._active_subject_label = str(state.get("label") or "")
            if self.central_stack.currentWidget() != self.grid_view:
                self.central_stack.setCurrentWidget(self.grid_view)
                self.ribbon.set_active_mode("grid")
            self.grid_view.set_person_header(None)
            self.card_delegate.set_face_crop_person_id(None)
            self.scope_bar.set_scope_label(f"Subject: {self._active_subject_label}" if self._active_subject_label else "Subjects")
            self.ribbon.set_scope_label(self._active_subject_label or "Subjects")
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
        else:
            # Standard grid view (view == "grid" or legacy filter dict)
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            self._active_map_media_ids = None
            self._active_special_people_filter = None
            self._active_special_people_label = None
            self._active_subject_ids = None
            self._active_subject_label = ""
            filt = state.get("filter", state)
            self._active_last_import = bool(
                state.get("last_import_only") or (isinstance(filt, dict) and filt.get("last_import_only"))
            )
            self.left_nav_dock.restore_filter_state(filt)
            if self.central_stack.currentWidget() != self.grid_view:
                self.central_stack.setCurrentWidget(self.grid_view)
                self.ribbon.set_active_mode("grid")
            selected_pids = filt.get("person_ids", ())
            if len(selected_pids) == 1:
                self.grid_view.set_person_header(selected_pids[0])
            else:
                self.grid_view.set_person_header(None)
                self.card_delegate.set_face_crop_person_id(None)
            folder_name = self.left_nav_dock.selected_folder_name()
            scope_desc = f"Folder: {folder_name}" if folder_name else ""
            self.scope_bar.set_scope_label(scope_desc)
            self.ribbon.set_scope_label(scope_desc or "All photos and videos")
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
    finally:
        self._is_navigating_history = False
        self._update_nav_buttons()
