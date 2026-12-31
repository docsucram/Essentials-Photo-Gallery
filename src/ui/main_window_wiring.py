"""
Extracted MainWindow status bar construction and signal/slot wiring helpers.
Zero imports from src.ui.main_window; keeps cold boot free of cv2/numpy/QtWebEngineWidgets.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QWidget,
)

import src.ui.icon_provider as icon_provider
from src.ui.icon_provider import make_wlpg_icon


def build_status_bar(mw: Any) -> None:
    sb = mw.statusBar()
    sb.setFixedHeight(28)
    sb.setStyleSheet(
        """
        QStatusBar {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F0F4FA, stop:1 #D9E4F2);
            border-top: 1px solid #B8CDE3;
            color: #1E395B;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
        }
        QStatusBar QPushButton {
            border: 1px solid transparent;
            background: transparent;
            border-radius: 2px;
            min-width: 22px;
            max-width: 26px;
            height: 20px;
        }
        QStatusBar QPushButton:hover {
            border: 1px solid #7DA2CE;
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:0.5 #E7F1FB, stop:1 #D0E4F9);
        }
        QStatusBar QPushButton:pressed {
            border: 1px solid #5A85B8;
            background: #BFDCF7;
        }
        QStatusBar QSlider::groove:horizontal {
            height: 3px;
            background: #B6C8DA;
            border-radius: 1px;
        }
        QStatusBar QSlider::handle:horizontal {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F0F6FA, stop:1 #D8E5F0);
            border: 1px solid #7592B5;
            width: 6px;
            height: 12px;
            margin: -5px 0;
            border-radius: 2px;
        }
        QStatusBar QSlider::handle:horizontal:hover {
            border: 1px solid #3380CC;
            background: #E5F1FC;
        }
        """
    )

    mw.lbl_status_counts = QLabel("0 items", sb)
    mw.lbl_status_counts.setStyleSheet("padding-left: 6px; font-weight: bold;")
    sb.addWidget(mw.lbl_status_counts)

    # Worker Monitor consolidated widget right next to item count
    mw.worker_monitor_widget = QWidget(sb)
    mon_hbox = QHBoxLayout(mw.worker_monitor_widget)
    mon_hbox.setContentsMargins(4, 0, 4, 0)
    mon_hbox.setSpacing(4)

    # Subtle vertical separator between item count and worker status
    sep_w = QFrame(mw.worker_monitor_widget)
    sep_w.setFrameShape(QFrame.VLine)
    sep_w.setStyleSheet("color: #AFC3D8; margin: 3px 2px;")
    mon_hbox.addWidget(sep_w)

    mw.btn_pause_workers = QPushButton("⏸", mw.worker_monitor_widget)
    mw.btn_pause_workers.setCursor(Qt.PointingHandCursor)
    mw.btn_pause_workers.setToolTip("Pause background indexing, face detection, and file write-back")
    mw.btn_pause_workers.setStyleSheet(
        """
        QPushButton {
            font-family: 'Segoe UI Symbol', 'Segoe UI', sans-serif;
            font-size: 11pt;
            border: none;
            background: transparent;
            color: #1E395B;
            padding: 0;
            min-width: 18px;
            max-width: 20px;
            height: 18px;
        }
        QPushButton:hover {
            color: #0078D7;
        }
        """
    )
    mw.btn_pause_workers.clicked.connect(mw.toggle_pause_all_workers)
    mon_hbox.addWidget(mw.btn_pause_workers)

    mw.lbl_worker_monitor = QLabel("Idle", mw.worker_monitor_widget)
    mw.lbl_worker_monitor.setCursor(Qt.PointingHandCursor)
    mw.lbl_worker_monitor.setToolTip("Background tasks status\nClick for details")
    mw.lbl_worker_monitor.setStyleSheet(
        """
        QLabel {
            color: #5A738E;
            font-size: 8.5pt;
            padding: 1px 4px;
            border-radius: 3px;
        }
        QLabel:hover {
            color: #0078D7;
            background: #E5F1FC;
        }
        """
    )
    mw.lbl_worker_monitor.mousePressEvent = lambda e: mw._show_worker_details_menu(e)
    mon_hbox.addWidget(mw.lbl_worker_monitor)

    sb.addWidget(mw.worker_monitor_widget)

    # Subtle vertical separator before transient status message
    mw.sep_status_msg = QFrame(sb)
    mw.sep_status_msg.setFrameShape(QFrame.VLine)
    mw.sep_status_msg.setStyleSheet("color: #AFC3D8; margin: 3px 6px;")
    mw.sep_status_msg.setVisible(False)
    sb.addWidget(mw.sep_status_msg)

    mw.lbl_sync_status = QLabel("", sb)
    mw.lbl_sync_status.setStyleSheet("color: #0066CC; padding-left: 4px;")
    sb.addWidget(mw.lbl_sync_status, 1)

    # Quiet non-modal update pill shown only when a newer GitHub Release is detected
    mw._pending_update_info: dict[str, Any] | None = None
    mw.btn_update_pill = QPushButton("", sb)
    mw.btn_update_pill.setCursor(Qt.PointingHandCursor)
    mw.btn_update_pill.setToolTip("Click to view release notes and install update")
    mw.btn_update_pill.setStyleSheet(
        "QPushButton { background: #E0F2FE; color: #0369A1; border: 1px solid #7DD3FC; "
        "border-radius: 9px; padding: 1px 10px; font-size: 8.5pt; font-weight: 600; }"
        "QPushButton:hover { background: #BAE6FD; border-color: #0284C7; }"
    )
    mw.btn_update_pill.setVisible(False)
    mw.btn_update_pill.clicked.connect(mw._on_update_pill_clicked)
    sb.addWidget(mw.btn_update_pill)

    # Override statusBar().showMessage and clearMessage so temporary notifications
    # display in lbl_sync_status without ever hiding item counts or worker monitor controls
    sb.showMessage = mw.show_status_message
    sb.clearMessage = lambda: mw.show_status_message("")

    # Right-aligned WLPG Bottom Bar Controls matching media_1792165701201_517fc7f1.png
    right_ctrl = QWidget(sb)
    right_ctrl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
    r_hbox = QHBoxLayout(right_ctrl)
    r_hbox.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    r_hbox.setContentsMargins(0, 0, 6, 0)
    r_hbox.setSpacing(2)

    mw.btn_status_prev = QPushButton(right_ctrl)
    mw.btn_status_prev.setIcon(make_wlpg_icon("prev_media", 18))
    mw.btn_status_prev.setIconSize(QSize(18, 18))
    mw.btn_status_prev.setFixedSize(22, 22)
    mw.btn_status_prev.setToolTip("Previous (Left Arrow)")
    mw.btn_status_prev.clicked.connect(lambda: mw.navigate_single_viewer(-1))
    mw.btn_status_prev.setVisible(False)
    r_hbox.addWidget(mw.btn_status_prev)

    mw.btn_status_next = QPushButton(right_ctrl)
    mw.btn_status_next.setIcon(make_wlpg_icon("next_media", 18))
    mw.btn_status_next.setIconSize(QSize(18, 18))
    mw.btn_status_next.setFixedSize(22, 22)
    mw.btn_status_next.setToolTip("Next (Right Arrow)")
    mw.btn_status_next.clicked.connect(lambda: mw.navigate_single_viewer(1))
    mw.btn_status_next.setVisible(False)
    r_hbox.addWidget(mw.btn_status_next)

    mw.btn_status_rot_ccw = QPushButton(right_ctrl)
    mw.btn_status_rot_ccw.setIcon(make_wlpg_icon("rotate_ccw", 18))
    mw.btn_status_rot_ccw.setIconSize(QSize(18, 18))
    mw.btn_status_rot_ccw.setFixedSize(22, 22)
    mw.btn_status_rot_ccw.setToolTip("Rotate left (Ctrl+,)")
    mw.btn_status_rot_ccw.clicked.connect(lambda: mw.rotate_selection(clockwise=False))
    r_hbox.addWidget(mw.btn_status_rot_ccw)

    mw.btn_status_rot_cw = QPushButton(right_ctrl)
    mw.btn_status_rot_cw.setIcon(make_wlpg_icon("rotate_cw", 18))
    mw.btn_status_rot_cw.setIconSize(QSize(18, 18))
    mw.btn_status_rot_cw.setFixedSize(22, 22)
    mw.btn_status_rot_cw.setToolTip("Rotate right (Ctrl+.)")
    mw.btn_status_rot_cw.clicked.connect(lambda: mw.rotate_selection(clockwise=True))
    r_hbox.addWidget(mw.btn_status_rot_cw)

    mw.btn_status_delete = QPushButton(right_ctrl)
    mw.btn_status_delete.setIcon(make_wlpg_icon("recycle_bin", 16))
    mw.btn_status_delete.setIconSize(QSize(16, 16))
    mw.btn_status_delete.setFixedSize(22, 22)
    mw.btn_status_delete.setToolTip("Delete selected items to Recycle Bin (Del)")
    mw.btn_status_delete.clicked.connect(mw.delete_selection_to_recycle_bin)
    r_hbox.addWidget(mw.btn_status_delete)

    mw.btn_status_slideshow = QPushButton(right_ctrl)
    mw.btn_status_slideshow.setIcon(make_wlpg_icon("slideshow", 18))
    mw.btn_status_slideshow.setIconSize(QSize(18, 18))
    mw.btn_status_slideshow.setFixedSize(22, 22)
    mw.btn_status_slideshow.setToolTip("Slide show (F12)")
    mw.btn_status_slideshow.clicked.connect(lambda: mw.dispatch_ribbon_action("slide_show"))
    r_hbox.addWidget(mw.btn_status_slideshow)

    # Subtle vertical separator
    sep = QFrame(right_ctrl)
    sep.setFrameShape(QFrame.VLine)
    sep.setFixedSize(1, 16)
    sep.setStyleSheet("color: #AFC3D8; margin: 3px 2px;")
    r_hbox.addWidget(sep)

    mw.btn_status_grid = QPushButton(right_ctrl)
    mw.btn_status_grid.setIcon(make_wlpg_icon("view_details", 18))
    mw.btn_status_grid.setIconSize(QSize(18, 18))
    mw.btn_status_grid.setFixedSize(22, 22)
    mw.btn_status_grid.setToolTip("View Details")
    mw.btn_status_grid.clicked.connect(mw._on_status_grid_or_details_clicked)
    r_hbox.addWidget(mw.btn_status_grid)

    mw.btn_status_filmstrip = QPushButton(right_ctrl)
    mw.btn_status_filmstrip.setCheckable(True)
    mw.btn_status_filmstrip.setChecked(False)
    mw.btn_status_filmstrip.setIcon(make_wlpg_icon("filmstrip", 18))
    mw.btn_status_filmstrip.setIconSize(QSize(18, 18))
    mw.btn_status_filmstrip.setFixedSize(22, 22)
    mw.btn_status_filmstrip.setToolTip("Show / hide filmstrip (Ctrl+Shift+F)")
    mw.btn_status_filmstrip.clicked.connect(lambda: mw.dispatch_ribbon_action("toggle_filmstrip_pane"))
    mw.btn_status_filmstrip.setVisible(False)
    mw.btn_status_filmstrip.hide()

    mw.btn_status_fit = QPushButton(right_ctrl)
    mw.btn_status_fit.setIcon(make_wlpg_icon("actual_size", 18))
    mw.btn_status_fit.setIconSize(QSize(18, 18))
    mw.btn_status_fit.setFixedSize(22, 22)
    mw.btn_status_fit.setToolTip("Actual size (Ctrl+1)")
    mw.btn_status_fit.clicked.connect(mw._on_status_zoom_toggle_clicked)
    mw.btn_status_fit.setVisible(False)
    r_hbox.addWidget(mw.btn_status_fit)

    # Alias for backward compatibility with existing tests
    mw.btn_status_actual = mw.btn_status_fit

    # Legacy alias for test compatibility
    mw.btn_status_viewer = QPushButton(right_ctrl)
    mw.btn_status_viewer.setVisible(False)
    mw.btn_status_viewer.clicked.connect(mw._on_status_viewer_clicked)

    mw.btn_status_zoom_out = QPushButton(right_ctrl)
    mw.btn_status_zoom_out.setIcon(make_wlpg_icon("zoom_out", 18))
    mw.btn_status_zoom_out.setIconSize(QSize(18, 18))
    mw.btn_status_zoom_out.setFixedSize(22, 22)
    mw.btn_status_zoom_out.setToolTip("Zoom out (-)")
    mw.btn_status_zoom_out.clicked.connect(lambda: mw.dispatch_ribbon_action("zoom_out"))
    r_hbox.addWidget(mw.btn_status_zoom_out)

    mw.slider_status_zoom = QSlider(Qt.Horizontal, right_ctrl)
    mw.slider_status_zoom.setCursor(Qt.PointingHandCursor)
    mw.slider_status_zoom.setRange(72, 420)
    mw.slider_status_zoom.setValue(150)
    mw.slider_status_zoom.setFixedWidth(95)
    mw.slider_status_zoom.setToolTip("Thumbnail / Viewer zoom")
    mw.slider_status_zoom.valueChanged.connect(mw._on_status_zoom_changed)
    r_hbox.addWidget(mw.slider_status_zoom)

    mw.btn_status_zoom_in = QPushButton(right_ctrl)
    mw.btn_status_zoom_in.setIcon(make_wlpg_icon("zoom_in", 18))
    mw.btn_status_zoom_in.setIconSize(QSize(18, 18))
    mw.btn_status_zoom_in.setFixedSize(22, 22)
    mw.btn_status_zoom_in.setToolTip("Zoom in (+)")
    mw.btn_status_zoom_in.clicked.connect(lambda: mw.dispatch_ribbon_action("zoom_in"))
    r_hbox.addWidget(mw.btn_status_zoom_in)

    for sb_btn in (
        mw.btn_status_prev,
        mw.btn_status_next,
        mw.btn_status_rot_ccw,
        mw.btn_status_rot_cw,
        mw.btn_status_delete,
        mw.btn_status_slideshow,
        mw.btn_status_grid,
        mw.btn_status_filmstrip,
        mw.btn_status_fit,
        mw.btn_status_zoom_out,
        mw.slider_status_zoom,
        mw.btn_status_zoom_in,
    ):
        sb_btn.setFocusPolicy(Qt.NoFocus)
        sb_btn.setCursor(Qt.PointingHandCursor)

    sb.addPermanentWidget(right_ctrl)


def connect_signals(mw: Any) -> None:
    # Left Navigation Dock
    mw.left_nav_dock.filter_changed.connect(mw._on_nav_filter_changed)
    mw.left_nav_dock.favourite_filter_requested.connect(mw._on_favourite_filter_selected)
    mw.left_nav_dock.flag_filter_requested.connect(mw._on_nav_smart_flag_selected)
    mw.left_nav_dock.builtin_smart_albums_changed.connect(mw._save_builtin_smart_albums_prefs)
    mw.left_nav_dock.builtin_smart_album_requested.connect(mw._on_albums_view_builtin_smart_album_selected)
    mw.left_nav_dock.people_directory_requested.connect(mw.open_people_directory_view)
    mw.left_nav_dock.timeline_view_requested.connect(mw._on_open_visual_timeline_requested)
    mw.left_nav_dock.albums_section_requested.connect(mw.open_albums_view)
    mw.left_nav_dock.dates_section_requested.connect(mw._on_dates_section_requested)
    mw.left_nav_dock.section_order_changed.connect(mw._on_nav_section_order_changed)
    mw.left_nav_dock.folder_add_requested.connect(mw._prompt_and_add_folder)
    mw.left_nav_dock.folder_remove_requested.connect(mw._on_remove_folder_from_library)
    mw.left_nav_dock.folder_about_to_rename.connect(mw._on_folder_about_to_rename)
    mw.left_nav_dock.folder_renamed.connect(mw._on_folder_renamed)
    mw.left_nav_dock.folder_created.connect(mw._on_folder_created)
    mw.left_nav_dock.folder_deleted.connect(mw._on_folder_deleted)
    mw.left_nav_dock.favourite_path_selected.connect(
        lambda path: mw.scan_folder(path, include_subfolders=True)
    )
    mw.left_nav_dock.files_dropped_on_folder.connect(mw._on_files_dropped_on_folder)
    mw.left_nav_dock.folder_dropped_on_folder.connect(mw._on_folder_dropped_on_folder)
    mw.left_nav_dock.folder_paste_requested.connect(mw._on_folder_paste_requested)
    mw.left_nav_dock.tag_hierarchy_changed.connect(mw.refresh_navigation_and_autocomplete)
    mw.left_nav_dock.manage_tags_requested.connect(mw.open_tag_hierarchy_dialog)
    mw.left_nav_dock.place_selected.connect(mw._on_place_selected)
    mw.left_nav_dock.subjects_selected.connect(mw._on_subjects_selected)
    mw.left_nav_dock.subjects_section_clicked.connect(mw._on_subjects_section_clicked)
    def _open_cat(mode: str) -> None:
        from src.ui.secondary_view_factory import open_category_grid_view
        open_category_grid_view(mw, mode)
    mw.left_nav_dock.places_root_clicked.connect(lambda: _open_cat("places"))
    mw.left_nav_dock.cameras_root_clicked.connect(lambda: _open_cat("cameras"))
    mw.left_nav_dock.subjects_root_clicked.connect(lambda: _open_cat("subjects"))
    mw.left_nav_dock.new_album_requested.connect(mw._on_new_album_requested)
    mw.left_nav_dock.rename_album_requested.connect(mw._on_rename_album_requested)
    mw.left_nav_dock.delete_album_requested.connect(mw._on_delete_album_requested)
    mw.left_nav_dock.delete_albums_requested.connect(mw._on_delete_albums_requested)
    mw.left_nav_dock.new_smart_album_requested.connect(mw._on_new_smart_album_requested)
    mw.left_nav_dock.edit_smart_album_requested.connect(mw._on_edit_smart_album_requested)
    mw.left_nav_dock.rename_smart_album_requested.connect(mw._on_rename_smart_album_requested)
    mw.left_nav_dock.delete_smart_album_requested.connect(mw._on_delete_smart_album_requested)
    mw.left_nav_dock.delete_smart_albums_requested.connect(mw._on_delete_smart_albums_requested)
    mw.left_nav_dock.save_filter_as_smart_album_requested.connect(
        mw._on_save_filter_as_smart_album_requested
    )
    from src.ui.main_window_albums import create_photo_movie_from_album, create_web_gallery_from_album

    mw.left_nav_dock.album_create_movie_requested.connect(
        lambda kind, ident: create_photo_movie_from_album(mw, kind, ident)
    )
    mw.left_nav_dock.album_create_web_gallery_requested.connect(
        lambda kind, ident: create_web_gallery_from_album(mw, kind, ident)
    )
    mw.left_nav_dock.folder_options_requested.connect(mw.open_folder_manager)
    if hasattr(mw.left_nav_dock, "folder_locate_requested"):
        mw.left_nav_dock.folder_locate_requested.connect(
            lambda fid, _fp, _fn: mw.open_folder_manager(fid or None)
        )
    mw.left_nav_dock.private_mode_toggled.connect(mw.set_show_private_folders)
    if hasattr(mw.grid_view, "add_folder_requested"):
        mw.grid_view.add_folder_requested.connect(mw._prompt_and_add_folder)

    # Top Ribbon Toolbar
    mw.ribbon.arrange_changed.connect(mw.on_arrange_changed)
    mw.ribbon.group_by_selected.connect(mw.set_group_by)
    mw.ribbon.sort_by_selected.connect(mw.set_sort_by)
    if hasattr(mw.grid_view, "is_group_index_enabled"):
        mw.ribbon.set_show_group_index(mw.grid_view.is_group_index_enabled())
        mw.ribbon.group_index_toggled.connect(mw.grid_view.set_group_index_enabled)
        mw.grid_view.group_index_toggled.connect(mw.ribbon.set_show_group_index)
    mw.ribbon.details_overlay_changed.connect(mw._on_details_overlay_changed)
    mw.ribbon.person_quick_find_selected.connect(mw.on_quick_find_person)
    mw.ribbon.search_text_changed.connect(mw._on_search_text_changed)
    mw.ribbon.search_all_requested.connect(mw.left_nav_dock.clear_all_filters)
    mw.ribbon.action_triggered.connect(mw.dispatch_ribbon_action)
    mw.ribbon.layout_mode_changed.connect(mw._on_layout_mode_changed)
    mw.ribbon.zoom_size_changed.connect(mw._on_ribbon_zoom_changed)
    if hasattr(mw.ribbon, "tab_widget"):
        mw.ribbon.tab_widget.currentChanged.connect(mw._on_ribbon_tab_changed)
    mw.central_stack.currentChanged.connect(mw._on_central_stack_changed)
    icon_provider.signals.theme_changed.connect(mw._on_icon_theme_changed)

    # Authentic WLPG Find & Home Tab Filter Signal Connections
    mw.ribbon.date_filter_selected.connect(mw._on_date_filter_selected)
    mw.ribbon.date_preset_selected.connect(mw._on_date_preset_selected)
    mw.ribbon.rating_filter_selected.connect(mw._on_rating_filter_selected)
    mw.ribbon.tag_filter_selected.connect(mw._on_ribbon_tag_filter)
    mw.ribbon.untagged_filter_selected.connect(
        mw.left_nav_dock.set_untagged_only
    )
    mw.ribbon.flagged_filter_selected.connect(
        mw.left_nav_dock.set_flagged_only
    )
    mw.ribbon.flag_filter_selected.connect(
        mw.left_nav_dock.set_flag_filter
    )
    mw.ribbon.edited_filter_selected.connect(
        mw.left_nav_dock.set_edited_only
    )
    mw.ribbon.edited_filter_mode_selected.connect(
        mw.left_nav_dock.set_edited_filter
    )
    mw.ribbon.orientation_filter_selected.connect(
        mw.left_nav_dock.set_orientation_filter
    )
    mw.ribbon.media_type_filter_selected.connect(
        mw._on_ribbon_media_type_selected
    )
    mw.ribbon.hide_docs_toggled.connect(mw._on_hide_docs_toggled)

    def _get_cached_subtype_presence() -> dict[str, bool]:
        inc_priv = bool(getattr(mw, "_show_private_folders", False))
        cached = getattr(mw, "_media_subtype_presence_cache", None)
        if isinstance(cached, tuple) and len(cached) == 2 and cached[0] == inc_priv:
            return cached[1]
        repo = getattr(mw, "catalog_repo", None)
        res = repo.get_media_subtype_presence(include_private=inc_priv) if repo is not None else {}
        mw._media_subtype_presence_cache = (inc_priv, res)
        return res

    def _get_media_type_menu_state() -> dict[str, Any]:
        mt = "all"
        if hasattr(mw, "left_nav_dock"):
            mt = str(mw.left_nav_dock.current_filter_state().get("media_type") or "all").lower()
        return {
            "media_type": mt,
            "subtype_presence": _get_cached_subtype_presence(),
            "hide_docs": bool(getattr(mw, "_hide_docs_screenshots", False)),
            "theme_name": str(getattr(mw.ribbon, "_current_theme_mode", "dark" if getattr(mw.ribbon, "_dark_mode", False) else "wlpg_aero")),
        }

    if hasattr(mw.ribbon, "set_media_type_state_provider"):
        mw.ribbon.set_media_type_state_provider(_get_media_type_menu_state)
    if hasattr(mw.scope_bar, "set_media_subtype_presence_provider"):
        mw.scope_bar.set_media_subtype_presence_provider(_get_cached_subtype_presence)
    mw.ribbon.person_boolean_mode_changed.connect(
        mw.left_nav_dock.set_person_boolean_mode
    )
    mw.ribbon.people_special_filter_selected.connect(
        mw._on_people_special_filter
    )
    mw.ribbon.text_search_toggle_requested.connect(lambda: mw.toggle_search_scope_bar(force_visible=True))
    mw.ribbon.find_duplicates_requested.connect(mw.open_duplicate_finder)
    mw.ribbon.find_subject_selected.connect(mw._on_subject_selected)
    mw.ribbon.find_subject_clear_requested.connect(mw._on_clear_subject_filter)
    mw.ribbon.customize_subjects_requested.connect(mw.open_customize_subjects_dialog)
    mw.ribbon.install_semantic_requested.connect(mw._ensure_semantic_addon_with_prompt)
    mw.left_nav_dock.customize_subjects_requested.connect(mw.open_customize_subjects_dialog)
    mw.left_nav_dock.hide_subject_requested.connect(lambda _k: mw._sync_subjects_menus())

    # Markup, Crop, Fine-Tune & Depth/Light <-> SingleMediaViewer signals connect lazily
    # inside src/ui/secondary_view_factory.ensure_media_viewer() on first viewer open.
    mw._syncing_markup_ribbon: bool = False

    # Central Search Scope Bar Signals
    mw.scope_bar.search_text_changed.connect(mw._on_search_text_changed)
    mw.scope_bar.search_return_pressed.connect(lambda _t: mw._hybrid_search.trigger_visual_now())
    mw.scope_bar.search_all_requested.connect(mw._on_search_all_requested)
    mw.scope_bar.location_clear_requested.connect(mw._on_clear_location_filter)
    mw.scope_bar.subject_clear_requested.connect(mw._on_clear_subject_filter)
    mw.scope_bar.similarity_threshold_changed.connect(mw._on_similar_threshold_changed)
    mw.scope_bar.similar_scan_stop_requested.connect(mw._stop_similar_search)
    mw.scope_bar.pin_toggled.connect(mw._on_scope_bar_pin_toggled)
    mw.scope_bar.close_requested.connect(mw.hide_search_scope_bar)
    mw.scope_bar.quick_filter_selected.connect(mw._on_scope_bar_quick_filter_selected)
    mw.scope_bar.hide_docs_toggled.connect(mw._on_hide_docs_toggled)
    mw.scope_bar.quick_subject_selected.connect(mw._on_subject_selected)
    mw.scope_bar.customize_subjects_requested.connect(mw.open_customize_subjects_dialog)
    mw.scope_bar.quick_sort_selected.connect(mw.set_sort_by)
    mw.scope_bar.quick_group_selected.connect(mw.set_group_by)
    mw.scope_bar.person_remove_requested.connect(mw.left_nav_dock.unselect_person)
    mw.scope_bar.person_boolean_toggled.connect(mw.left_nav_dock.set_person_boolean_mode)
    mw.scope_bar.tag_boolean_toggled.connect(mw.left_nav_dock.set_tag_boolean_mode)
    mw.scope_bar.special_people_clear_requested.connect(mw._on_clear_special_people_filter)
    mw.scope_bar.tag_remove_requested.connect(
        lambda tid: mw.left_nav_dock.set_tag_filter_state(tid, "neutral")
    )
    mw.scope_bar.rating_clear_requested.connect(mw.left_nav_dock.clear_rating_filters)
    mw.scope_bar.flagged_clear_requested.connect(
        lambda: (mw.left_nav_dock.set_flag_filter(None), mw.left_nav_dock.set_flagged_only(False))
    )
    mw.scope_bar.favourites_clear_requested.connect(
        lambda: mw._on_favourite_filter_selected(False)
    )
    mw.scope_bar.last_import_clear_requested.connect(
        lambda: (setattr(mw, "_active_last_import", False), mw._update_scope_bar_visibility(), mw.rebuild_and_run_query())
    )
    mw.scope_bar.stacks_clear_requested.connect(
        lambda: mw.set_stacks_only_filter(False)
    )
    mw.scope_bar.date_clear_requested.connect(mw._clear_date_filter)
    mw.scope_bar.media_type_clear_requested.connect(
        lambda: mw.left_nav_dock.set_media_type(None)
    )
    mw.scope_bar.orientation_clear_requested.connect(
        lambda: mw.left_nav_dock.set_orientation_filter("all")
    )
    mw.scope_bar.edited_clear_requested.connect(
        lambda: mw.left_nav_dock.set_edited_filter(None)
    )
    mw.scope_bar.maintenance_clear_requested.connect(
        mw.left_nav_dock.clear_maintenance_filter
    )
    mw.scope_bar.untagged_clear_requested.connect(
        lambda: mw.left_nav_dock.set_untagged_only(False)
    )
    mw.scope_bar.exclude_tag_remove_requested.connect(
        lambda tid: mw.left_nav_dock.set_tag_filter_state(tid, "neutral")
    )
    from src.ui.exiftool_enrichment_helper import wire_exif_scope_and_pivot_signals

    wire_exif_scope_and_pivot_signals(mw)
    if hasattr(mw.ribbon, "find_exif_filter_changed"):
        mw.ribbon.find_exif_filter_changed.connect(mw._on_find_exif_filter_changed)
    if hasattr(mw.ribbon, "find_color_filter_toggled"):
        mw.ribbon.find_color_filter_toggled.connect(mw._on_find_color_filter_toggled)
    if hasattr(mw.ribbon, "find_favourites_toggled"):
        mw.ribbon.find_favourites_toggled.connect(mw._on_find_favourites_toggled)
    mw.left_nav_dock.filter_changed.connect(mw._sync_ribbon_exif_color_state)

    # Quick Access Toolbar & Navigation History Signals
    mw.ribbon.back_requested.connect(mw.navigate_history_back)
    mw.ribbon.forward_requested.connect(mw.navigate_history_forward)
    mw.ribbon.undo_requested.connect(mw._on_undo)
    mw.ribbon.redo_requested.connect(mw._on_redo)
    mw.ribbon.qat_thumbnails_clicked.connect(mw.trigger_thumbnail_view)
    mw.ribbon.qat_map_clicked.connect(mw.show_map_view)
    mw.ribbon.qat_albums_clicked.connect(mw.open_albums_view)
    mw.ribbon.qat_people_clicked.connect(mw.open_people_directory_view)
    if hasattr(mw.ribbon, "map_location_chosen"):
        mw.ribbon.map_location_chosen.connect(mw._on_ribbon_map_location_chosen)
    if hasattr(mw.ribbon, "map_location_search_requested"):
        mw.ribbon.map_location_search_requested.connect(mw._on_ribbon_map_location_search)
    if hasattr(mw.ribbon, "map_scope_changed"):
        mw.ribbon.map_scope_changed.connect(mw._on_ribbon_map_scope_changed)
    if hasattr(mw.ribbon, "map_filters_changed"):
        mw.ribbon.map_filters_changed.connect(mw._on_ribbon_map_filters_changed)
    mw.ribbon.filter_month_selected.connect(
        lambda m: mw._on_date_filter_selected(None, m if m > 0 else None, None)
    )

    # Unified Undo / Redo stack listeners (viewer undo signals connect in ensure_media_viewer)
    mw.undo_stack.canUndoChanged.connect(lambda _: mw._update_undo_redo_enabled())
    mw.undo_stack.canRedoChanged.connect(lambda _: mw._update_undo_redo_enabled())

    # ThumbnailGridView & MediaCardDelegate
    mw.card_delegate.rating_clicked.connect(mw.on_inline_rating_changed)
    mw.card_delegate.flag_toggled.connect(mw.on_inline_flag_changed)
    mw.card_delegate.caption_changed.connect(mw.on_inline_caption_changed)
    mw.grid_view.viewport_range_changed.connect(mw.enqueue_visible_thumbnails)
    mw.grid_view.selection_ids_changed.connect(mw.on_grid_selection_changed)
    mw.grid_view.media_activated.connect(mw.open_single_viewer)
    mw.grid_view.thumbnail_size_changed.connect(mw._on_grid_thumbnail_size_changed)

    # Right Tag & Caption / Fine-Tune Dock
    mw.right_tag_dock.rating_edited.connect(mw.apply_rating_to_selection)
    mw.right_tag_dock.flag_edited.connect(mw.apply_flag_to_selection)
    mw.right_tag_dock.favourite_edited.connect(mw.apply_favourite_to_selection)
    mw.right_tag_dock.caption_committed.connect(mw.apply_caption_to_selection)
    mw.right_tag_dock.geotag_edited.connect(mw.apply_geotag_to_selection)
    mw.right_tag_dock.custom_geotag_selected.connect(mw.apply_custom_geotag_label)
    mw.right_tag_dock.adjust_geotag_requested.connect(mw.open_adjust_location_dialog)
    mw.right_tag_dock.adjust_geotag_with_query_requested.connect(
        lambda q: mw.open_adjust_location_dialog(initial_search=q)
    )
    mw.right_tag_dock.tag_added.connect(mw.on_selection_tag_added)
    mw.right_tag_dock.tag_removed.connect(mw.on_selection_tag_removed)
    mw.right_tag_dock.tag_assign_to_all_requested.connect(mw.on_selection_tag_assign_to_all)
    mw.right_tag_dock.tag_filter_requested.connect(mw._on_right_dock_tag_filter_requested)
    mw.right_tag_dock.manage_tags_requested.connect(mw.open_tag_hierarchy_dialog)
    mw.right_tag_dock.person_added.connect(mw.on_selection_person_added)
    mw.right_tag_dock.person_removed.connect(mw.on_selection_person_removed)
    mw.right_tag_dock.person_hovered.connect(mw._on_dock_person_hovered)
    mw.right_tag_dock.person_search_requested.connect(mw._on_dock_person_search_requested)
    mw.right_tag_dock.person_view_suggestions_requested.connect(mw._on_dock_person_view_suggestions_requested)
    mw.right_tag_dock.person_tag_as_other_requested.connect(mw._on_dock_person_tag_as_other_requested)
    mw.right_tag_dock.person_set_display_pic_requested.connect(mw._on_dock_person_set_display_pic_requested)
    mw.right_tag_dock.person_merge_requested.connect(mw._on_dock_person_merge_requested)
    mw.right_tag_dock.person_rename_requested.connect(mw._on_dock_person_rename_requested)
    mw.right_tag_dock.ocr_text_edited.connect(mw._on_ocr_text_edited)
    mw.right_tag_dock.ocr_rescan_requested.connect(mw._on_ocr_rescan_requested)
    mw.right_tag_dock.person_confirm_requested.connect(mw._on_dock_person_confirm_requested)
    mw.right_tag_dock.person_reject_suggestion_requested.connect(mw._on_dock_person_reject_suggestion_requested)
    mw.right_tag_dock.person_tag_mode_requested.connect(mw._on_dock_person_tag_mode_requested)
    mw.right_tag_dock.face_region_hovered.connect(mw._on_dock_face_region_hovered)
    mw.right_tag_dock.assign_face_requested.connect(mw._on_assign_face_requested)
    mw.right_tag_dock.dismiss_face_requested.connect(mw._on_dismiss_face_requested)
    mw.right_tag_dock.remove_face_requested.connect(mw._on_remove_face_requested)
    mw.right_tag_dock.person_locate_face_requested.connect(mw.on_locate_person_face_requested)
    mw.right_tag_dock.person_link_face_requested.connect(mw.on_link_person_face_requested)
    mw.right_tag_dock.change_time_requested.connect(mw.open_change_time_taken_dialog)
    mw.right_tag_dock.filename_committed.connect(mw.on_selection_filename_committed)
    mw.right_tag_dock.folder_open_requested.connect(mw.open_folder_in_explorer)
    mw.right_tag_dock.folder_gallery_requested.connect(mw._on_right_dock_folder_gallery_requested)
    mw.right_tag_dock.date_taken_edited.connect(mw.on_selection_date_taken_edited)
    mw.right_tag_dock.author_committed.connect(mw.on_selection_author_committed)
    mw.left_nav_dock.visibilityChanged.connect(
        lambda vis: mw._sync_nav_pane_buttons(vis)
    )
    mw.right_tag_dock.visibilityChanged.connect(
        lambda vis: mw._sync_tag_pane_buttons(vis)
    )

    # Dock signals that apply directly to MainWindow (Fine-Tune / Depth signals -> viewer
    # are wired lazily inside secondary_view_factory.ensure_media_viewer())
    mw.right_tag_dock.pane_interacted.connect(mw._on_right_pane_interacted)
    mw.right_tag_dock.region_scope_changed.connect(
        mw._update_region_histogram_mask
    )
    mw.right_tag_dock.analyze_noise_requested.connect(
        mw._on_analyze_noise_requested
    )
    mw.right_tag_dock.depth_addon_requested.connect(
        lambda: mw._open_settings_dialog(initial_tab="addons")
    )
    mw.bottom_dock.media_selected.connect(mw._on_filmstrip_media_selected)
    mw.bottom_dock.close_requested.connect(mw._on_bottom_dock_close_requested)

    # Keyboard shortcuts: Ctrl+I, Ctrl+F, Ctrl+N, Ctrl+T, Undo/Redo, Navigation, Select All, Cut/Copy/Paste
    mw.sc_info = QShortcut(QKeySequence("Ctrl+I"), mw)
    mw.sc_info.activated.connect(lambda: mw.toggle_right_pane("info"))

    mw.sc_nav_pane = QShortcut(QKeySequence("Ctrl+N"), mw)
    mw.sc_nav_pane.activated.connect(mw.toggle_navigation_pane)

    mw.sc_add_tag = QShortcut(QKeySequence("Ctrl+T"), mw)
    mw.sc_add_tag.activated.connect(mw.focus_descriptive_tag_box)

    mw.sc_fine_tune = QShortcut(QKeySequence("Ctrl+F"), mw)
    mw.sc_fine_tune.activated.connect(mw._on_ctrl_f)

    mw.sc_undo = QShortcut(QKeySequence("Ctrl+Z"), mw)
    mw.sc_undo.activated.connect(mw._on_undo)

    mw.sc_redo = QShortcut(QKeySequence("Ctrl+Y"), mw)
    mw.sc_redo.activated.connect(mw._on_redo)

    mw.sc_back = QShortcut(QKeySequence("Alt+Left"), mw)
    mw.sc_back.activated.connect(mw.navigate_history_back)

    mw.sc_forward = QShortcut(QKeySequence("Alt+Right"), mw)
    mw.sc_forward.activated.connect(mw.navigate_history_forward)

    mw.sc_browser_back = QShortcut(QKeySequence(QKeySequence.StandardKey.Back), mw)
    mw.sc_browser_back.activated.connect(mw.navigate_history_back)

    mw.sc_browser_forward = QShortcut(QKeySequence(QKeySequence.StandardKey.Forward), mw)
    mw.sc_browser_forward.activated.connect(mw.navigate_history_forward)

    mw.sc_select_all = QShortcut(QKeySequence("Ctrl+A"), mw)
    mw.sc_select_all.activated.connect(mw.select_all_items)

    mw.sc_cut = QShortcut(QKeySequence("Ctrl+X"), mw)
    mw.sc_cut.activated.connect(mw.cut_selection_to_clipboard)

    mw.sc_copy = QShortcut(QKeySequence("Ctrl+C"), mw)
    mw.sc_copy.activated.connect(mw.copy_selection_to_clipboard)

    mw.sc_paste = QShortcut(QKeySequence("Ctrl+V"), mw)
    mw.sc_paste.activated.connect(mw.paste_from_clipboard)

    mw.sc_copy_edits = QShortcut(QKeySequence("Ctrl+Shift+C"), mw)
    mw.sc_copy_edits.activated.connect(mw.copy_edit_adjustments)

    mw.sc_copy_resized = QShortcut(QKeySequence("Ctrl+Shift+Alt+C"), mw)
    mw.sc_copy_resized.setContext(Qt.ShortcutContext.WindowShortcut)
    def _on_copy_resized_shortcut() -> None:
        from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit
        if not isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit, QPlainTextEdit)):
            mw.copy_resized_to_clipboard()
    mw.sc_copy_resized.activated.connect(_on_copy_resized_shortcut)

    mw.sc_paste_edits = QShortcut(QKeySequence("Ctrl+Shift+V"), mw)
    mw.sc_paste_edits.activated.connect(lambda: mw.paste_edit_adjustments(interactive=False))

    mw.sc_rot_left = QShortcut(QKeySequence("Ctrl+,"), mw)
    mw.sc_rot_left.activated.connect(lambda: mw.rotate_selection(clockwise=False))

    mw.sc_rot_right = QShortcut(QKeySequence("Ctrl+."), mw)
    mw.sc_rot_right.activated.connect(lambda: mw.rotate_selection(clockwise=True))

    mw.sc_slideshow = QShortcut(QKeySequence(Qt.Key_F12), mw)
    mw.sc_slideshow.activated.connect(lambda: mw.dispatch_ribbon_action("slide_show"))

    mw.sc_thumbnail_view = QShortcut(QKeySequence("Ctrl+0"), mw)
    mw.sc_thumbnail_view.activated.connect(mw.trigger_thumbnail_view)

    mw.sc_actual_size = QShortcut(QKeySequence("Ctrl+1"), mw)
    mw.sc_actual_size.activated.connect(mw._on_actual_size_shortcut)

    # F4: Immersive Viewer Mode (hides side panes, status bar, QAT, and collapses ribbon)
    mw.sc_immersive = QShortcut(QKeySequence("F4"), mw)
    mw.sc_immersive.setContext(Qt.ApplicationShortcut)
    mw.sc_immersive.activated.connect(mw.toggle_immersive_viewer_mode)

    # Star rating shortcuts (0 through 5)
    mw._rating_shortcuts = []
    for r in range(6):
        sc = QShortcut(QKeySequence(str(r)), mw)
        sc.activated.connect(lambda val=r: mw._on_rating_shortcut(val))
        mw._rating_shortcuts.append(sc)

    # Zoom in / out shortcuts (+, =, -, _) and Print shortcut (Ctrl+P)
    mw._zoom_shortcuts = []
    for seq in ("+", "="):
        sc = QShortcut(QKeySequence(seq), mw)
        sc.activated.connect(mw._on_zoom_in_shortcut)
        mw._zoom_shortcuts.append(sc)
    for seq in ("-", "_"):
        sc = QShortcut(QKeySequence(seq), mw)
        sc.activated.connect(mw._on_zoom_out_shortcut)
        mw._zoom_shortcuts.append(sc)

    sc_print = QShortcut(QKeySequence("Ctrl+P"), mw)
    sc_print.activated.connect(mw.open_print_dialog)
    mw._zoom_shortcuts.append(sc_print)

    mw.sc_save = QShortcut(QKeySequence("Ctrl+S"), mw)
    mw.sc_save.activated.connect(lambda: mw.dispatch_ribbon_action("save_photo"))

    mw.sc_save_copy = QShortcut(QKeySequence("Ctrl+Shift+S"), mw)
    mw.sc_save_copy.activated.connect(lambda: mw.dispatch_ribbon_action("save_as_copy"))

    mw.sc_filmstrip = QShortcut(QKeySequence("Ctrl+Shift+F"), mw)
    mw.sc_filmstrip.setContext(Qt.ShortcutContext.WindowShortcut)
    mw.sc_filmstrip.activated.connect(
        lambda: mw.dispatch_ribbon_action("toggle_filmstrip_pane")
        if mw._is_active_lazy_view("_media_viewer")
        and getattr(mw, "_active_create_workspace", None) is None
        else None
    )

    mw.sc_basket_toggle = QShortcut(QKeySequence("Shift+B"), mw)
    mw.sc_basket_toggle.setContext(Qt.ShortcutContext.WindowShortcut)
    def _on_basket_toggle_shortcut() -> None:
        from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        mw.toggle_selection_in_basket()
    mw.sc_basket_toggle.activated.connect(_on_basket_toggle_shortcut)

    mw.sc_properties_ret = QShortcut(QKeySequence("Alt+Return"), mw)
    mw.sc_properties_ret.activated.connect(mw.open_file_properties)
    mw.sc_properties_enter = QShortcut(QKeySequence("Alt+Enter"), mw)
    mw.sc_properties_enter.activated.connect(mw.open_file_properties)

    # F1: Keyboard Shortcuts Cheat-Sheet & Quick-Tag Hotkeys (Alt+1..Alt+9)
    mw.sc_shortcuts = QShortcut(QKeySequence(Qt.Key_F1), mw)
    mw.sc_shortcuts.activated.connect(lambda: mw.open_keyboard_shortcuts_dialog(0))
    mw._quick_tag_shortcuts: list[QShortcut] = []
    for slot in range(1, 10):
        sc_qt = QShortcut(QKeySequence(f"Alt+{slot}"), mw)
        sc_qt.activated.connect(lambda s=slot: mw._on_quick_tag_hotkey(s))
        mw._quick_tag_shortcuts.append(sc_qt)

    # Ribbon Exposure & Color popup real-time preview connections
    mw.ribbon.exposure_preview_requested.connect(mw._on_exposure_preview)
    mw.ribbon.auto_exposure_preview_requested.connect(mw._on_auto_exposure_preview)
    mw.ribbon.exposure_preview_cancelled.connect(mw._on_preview_cancelled)
    mw.ribbon.exposure_adjustment_selected.connect(mw._on_exposure_selected)
    mw.ribbon.auto_exposure_selected.connect(mw._on_auto_exposure_selected)
    mw.ribbon.exposure_menu_about_to_show.connect(mw._on_exposure_menu_about_to_show)

    mw.ribbon.color_preview_requested.connect(mw._on_color_preview)
    mw.ribbon.auto_color_preview_requested.connect(mw._on_auto_color_preview)
    mw.ribbon.color_preview_cancelled.connect(mw._on_preview_cancelled)
    mw.ribbon.color_adjustment_selected.connect(mw._on_color_selected)
    mw.ribbon.auto_color_selected.connect(mw._on_auto_color_selected)
    mw.ribbon.color_menu_about_to_show.connect(mw._on_color_menu_about_to_show)

    # Ribbon Effects gallery hover real-time preview connections
    mw.ribbon.effect_preview_requested.connect(mw._on_effect_hovered)
    mw.ribbon.effect_preview_cancelled.connect(mw._on_preview_cancelled)
    from src.ui.grid_quick_edit_helper import on_effect_intensity_changed

    mw.ribbon.effect_intensity_changed.connect(
        lambda val: on_effect_intensity_changed(mw, val)
    )
