"""
TagAndCaptionDock (QDockWidget) implementing Windows Live Photo Gallery's Right Inspector:
- Modes (mutually exclusive, toggled by Ctrl+I / Ctrl+F):
  1. Information & Tag Mode (Ctrl+I):
     - People tags, Geotag, Caption, Descriptive tags
     - Subtle divider
     - Information: Filename, Date taken, Size, Rating, Flag, Dimensions,
       Published, Camera, Author, Exposure, Aperture, Focal length, ISO, Latitude, Longitude
  2. Fine-Tune Mode (Ctrl+F):
     - Adjust exposure: Brightness, Contrast, Shadows, Highlights + Live Luminance Histogram
     - Adjust color: Color temperature, Tint, Saturation
     - Straighten photo: angle slider with zero detent
     - Adjust detail: Sharpen, Reduce noise + Analyze button
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

if TYPE_CHECKING:
    import numpy as np
from PySide6.QtCore import (
    QDate,
    QDateTime,
    QEvent,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    QStringListModel,
    QTime,
    QTimeZone,
    QTimer,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QStyle,
    QTextEdit,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.utils.runtime_helpers import (
    _format_exif_orientation,
    format_file_size,
)
from src.core.geotag_resolver import (
    resolve_location_query,
    reverse_geocode,
    search_places_offline,
    search_places_online,
)
from src.db.repository import _epoch_to_datetime_utc
from src.ui.geotag_input import _GeotagInput, _make_cross_icon, _make_pin_icon
from src.ui.icon_provider import make_person_avatar_pixmap, make_symbol_icon, make_wlpg_icon
from src.ui.people_autocomplete import RankedPeopleCompleter
from src.ui.theme_tokens import set_ui_role


from src.ui.right_dock_widgets import (
    _AddPersonLineEdit,
    _AeroFineTuneSlider,
    _ClickableFolderLabel,
    _ClickToEditLabel,
    _ClickToEditWidget,
    _CollapsibleDrawer,
    _DescriptiveTagInput,
    _DescriptiveTagRowWidget,
    _FineTuneGroup,
    _NoHorizontalScrollArea,
    _PersonTagCardWidget,
    _RelightSphereButton,
    _RemovableChipWidget,
    _StarButton,
    _StarRatingHoverWidget,
    _ToneCurveCanvas,
    _UnknownFaceCardWidget,
    HistogramWidget,
    WLPGSplitter,
    WLPGSplitterHandle,
)


class TagAndCaptionDock(QDockWidget):
    """
    Unified Right Sidebar for Essentials Photo Gallery:
    - Mode 'info': Tag and Caption / Information (Ctrl+I)
    - Mode 'fine_tune': Fine-Tune & Adjustments with Live Histogram (Ctrl+F)
    """

    # Signals for information editing
    rating_edited = Signal(int)             # 0..5
    flag_edited = Signal(int)               # -1, 0, or 1
    favourite_edited = Signal(bool)         # True or False
    caption_committed = Signal(str)         # new caption string
    tag_added = Signal(str)                 # full_path or tag name
    tag_removed = Signal(int)               # tag_id
    person_added = Signal(str)              # person name
    person_removed = Signal(int)            # person_id
    geotag_edited = Signal(str)             # location_name
    change_time_requested = Signal()        # user clicked Date Taken link
    filename_committed = Signal(str)        # renamed filename
    folder_open_requested = Signal(str)     # user clicked Open in File Explorer
    folder_gallery_requested = Signal(str)  # user clicked folder breadcrumb segment to open in Gallery
    camera_filter_requested = Signal(str)   # user clicked Camera link to filter gallery
    lens_filter_requested = Signal(str)     # user clicked Lens link to filter gallery
    film_mode_filter_requested = Signal(str)  # user clicked Film / Profile link to filter gallery
    date_taken_edited = Signal(int)         # new timestamp (epoch seconds)
    author_committed = Signal(str)          # author string
    tag_filter_requested = Signal(int)      # tag_id clicked to filter gallery
    tag_assign_to_all_requested = Signal(int) # tag_id to assign to all selected items
    manage_tags_requested = Signal()        # user clicked Manage Tags... from tag context menu
    person_hovered = Signal(int, bool)      # (person_id, hovered)
    person_search_requested = Signal(int, str)  # (person_id, person_name)
    person_view_suggestions_requested = Signal(int)  # person_id
    person_tag_as_other_requested = Signal(int)  # person_id
    person_set_display_pic_requested = Signal(int)  # person_id
    person_merge_requested = Signal(int, str)  # (person_id, person_name)
    person_rename_requested = Signal(int, str)  # (person_id, person_name)
    person_confirm_requested = Signal(int, int)  # (person_id, face_id)
    person_reject_suggestion_requested = Signal(int, int)  # (person_id, face_id)
    person_tag_mode_requested = Signal()    # user clicked 'Add people tags'
    face_region_hovered = Signal(object)    # face_id / region_id: int | None
    assign_face_requested = Signal(int, str) # (face_id, person_name)
    dismiss_face_requested = Signal(int)     # (face_id)
    remove_face_requested = Signal(int)      # (face_id)
    person_locate_face_requested = Signal(int, str)  # (person_id, person_name)
    person_link_face_requested = Signal(int, int)    # (person_id, face_id)

    # Signals for Fine-Tune adjustments
    fine_tune_exposure_changed = Signal(int, int, int, int, int)   # brightness, contrast, shadows, highlights, clarity
    fine_tune_exposure_ext_changed = Signal(int, int)              # whites, blacks
    fine_tune_smart_enhance_changed = Signal(int)                  # smart_enhance (0..100)
    fine_tune_structure_changed = Signal(int)                      # structure (-100..100)
    fine_tune_color_changed = Signal(int, int, int, int)           # temp, tint, saturation, dehaze
    fine_tune_straighten_changed = Signal(float)                   # angle
    fine_tune_detail_changed = Signal(int, int)                    # sharpen, denoise
    fine_tune_detail_ext_changed = Signal(int, int, int, int, int, int, int) # denoise_chroma, grain_amount, grain_size, sharpen_masking, sharpen_radius, denoise_detail, defringe
    fine_tune_curve_changed = Signal(dict)                         # {"rgb": [...], "r": [...], "g": [...], "b": [...]}
    fine_tune_hsl_changed = Signal(dict, dict, dict)               # hue, sat, lum dicts
    fine_tune_region_changed = Signal(str, dict)                   # region_name, region_dict
    region_scope_changed = Signal(str)                             # "whole"|"subject"|"background"|"sky"
    region_mask_preview_toggled = Signal(str)                      # "subject"|"background"|"sky"|""
    region_mask_fill_toggled = Signal(bool)                        # False=outline only, True=red fill+outline
    region_brush_mode_changed = Signal(str, str, int, bool)        # region, mode ("paint"|"erase"|""), brush_size, smart_select
    region_brush_cleared = Signal(str)                             # region
    region_mask_invert_requested = Signal(str)                     # region
    wb_eyedropper_toggled = Signal(bool)
    fine_tune_look_profile_changed = Signal(str, int)              # effect_key_or_cube, intensity (0..200)
    fine_tune_save_preset_requested = Signal()
    fine_tune_custom_preset_selected = Signal(str)                 # preset_id
    fine_tune_presets_changed = Signal()
    fine_tune_optics_changed = Signal(int)                         # vignette
    fine_tune_optics_ext_changed = Signal(int, int, int, int)      # vignette, vignette_feather, orton_glow, golden_hour
    fine_tune_levels_changed = Signal(int, int)                    # black_point, white_point
    fine_tune_reset_requested = Signal()                           # reset all adjustments to default
    fine_tune_auto_adjust = Signal()
    auto_straighten_requested = Signal()
    draw_line_straighten_requested = Signal()
    analyze_noise_requested = Signal()
    compare_started = Signal()
    compare_ended = Signal()
    split_compare_toggled = Signal(bool)
    fine_tune_slider_pressed = Signal()
    fine_tune_slider_released = Signal(str)
    dock_mode_changed = Signal(str)  # "info"|"fine_tune"|"depth_light"|"" (when hidden)
    pane_interacted = Signal()       # emitted when user clicks inside the right pane (excluding Add people input)

    # Signals for Depth & Light adjustments
    depth_bokeh_changed = Signal(int, int, int, int, int)    # blur, focal_plane, glow, boundary_shift, boundary_feather
    depth_relight_changed = Signal(int, int, int, int)       # near, far, warmth_near, warmth_far
    depth_virtual_lights_changed = Signal(int, list, bool)   # ambient_dim, virtual_lights, commit
    depth_light_gizmos_toggled = Signal(bool)
    depth_selected_light_changed = Signal(int)
    depth_relight_clear_requested = Signal()
    depth_haze_changed = Signal(int, int)                    # haze, haze_warmth
    depth_reset_requested = Signal()
    copy_subject_requested = Signal()
    remove_background_requested = Signal()
    depth_addon_requested = Signal()
    mask_preview_toggled = Signal(bool)                      # live ruby mask overlay
    map_location_selected = Signal(list, str, float, float)  # media_ids, label, lat, lon
    adjust_geotag_requested = Signal()
    adjust_geotag_with_query_requested = Signal(str)
    custom_geotag_selected = Signal(str)
    ocr_rescan_requested = Signal(str)                       # preferred backend key
    ocr_text_edited = Signal(str)                            # edited or cleared OCR text

    def __init__(self, parent: QWidget | None = None, *, defer_stylesheet: bool = False) -> None:
        super().__init__("Tag and caption", parent)
        self.setObjectName("TagAndCaptionDock")
        self.setFeatures(
            QDockWidget.DockWidgetClosable
        )
        self.setTitleBarWidget(QWidget(self))  # Hide default ugly dock titlebar
        self.setMinimumWidth(240)
        self.setMaximumWidth(700)

        self._current_mode: Literal["info", "fine_tune", "depth_light"] = "info"
        self._is_video_mode: bool = False
        self._selected_ids: list[int] = []
        self._current_rating: int = 0
        self._current_flag: int = 0
        self._current_favourite: bool = False
        self._favourites_enabled: bool = True
        self._total_view_count: int = 0
        self._updating_ui: bool = False
        self._original_filename: str = ""
        self._current_date_taken_ts: int = 0
        self._last_caption_text: str = ""
        self._last_valid_geotag: str = ""

        # Real-time event throttler/coalescer to maintain responsive 60 FPS interactions
        self._dl_timer = QTimer(self)
        self._dl_timer.setSingleShot(True)
        self._dl_timer.setInterval(16)
        self._dl_timer.timeout.connect(self._flush_depth_light_emits)
        self._pending_dl_bokeh = False
        self._pending_dl_relight = False
        self._pending_dl_virtual_lights = False
        self._pending_dl_haze = False
        self._dl_virtual_lights: list[dict[str, Any]] = []
        self._dl_selected_light_idx: int = 0

        self._ft_timer = QTimer(self)
        self._ft_timer.setSingleShot(True)
        self._ft_timer.setInterval(16)
        self._ft_timer.timeout.connect(self._flush_fine_tune_emits)
        self._pending_ft_exposure = False
        self._pending_ft_exposure_ext = False
        self._pending_ft_smart_enhance = False
        self._pending_ft_structure = False
        self._pending_ft_color = False
        self._pending_ft_optics = False
        self._pending_ft_straighten = False
        self._pending_ft_detail = False
        self._pending_ft_curve = False
        self._pending_ft_hsl = False
        self._pending_ft_detail_ext = False
        self._pending_ft_region = False
        self._pending_ft_look = False
        self._fine_tune_advanced_mode = False
        self._active_region_scope: str = "whole"
        self._last_preview_region: str = "subject"
        self._region_edits: dict[str, dict[str, Any]] = {}
        self._global_region_mirror: dict[str, Any] = {
            "brightness": 0,
            "contrast": 0,
            "shadows": 0,
            "highlights": 0,
            "whites": 0,
            "blacks": 0,
            "clarity": 0,
            "temperature": 0,
            "tint": 0,
            "saturation": 0,
            "dehaze": 0,
            "curve_rgb": [(0.0, 0.0), (1.0, 1.0)],
            "curve_r": [(0.0, 0.0), (1.0, 1.0)],
            "curve_g": [(0.0, 0.0), (1.0, 1.0)],
            "curve_b": [(0.0, 0.0), (1.0, 1.0)],
        }

        # Outer Container & Header Row with close '✕' button
        self.container = QFrame(self)
        self.container.setObjectName("RightSidebarContainer")
        self.container.setStyleSheet(
            """
            QFrame#RightSidebarContainer {
                background-color: #FFFFFF;
                border-left: 1px solid qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #DCE7F5, stop:0.08 #B7D1EE, stop:0.92 #B7D1EE, stop:1 #DCE7F5);
            }
            """
        )
        outer_vbox = QVBoxLayout(self.container)
        outer_vbox.setContentsMargins(1, 0, 0, 0)
        outer_vbox.setSpacing(0)

        # Subtle Header Row with small '✕' button in top right (matches WLPG screenshots)
        header_row = QWidget(self.container)
        header_row.setFixedHeight(18)
        h_layout = QHBoxLayout(header_row)
        h_layout.setContentsMargins(6, 1, 6, 0)
        h_layout.addStretch(1)

        self.btn_close_dock = QPushButton("✕", header_row)
        self.btn_close_dock.setFixedSize(18, 18)
        self.btn_close_dock.setCursor(Qt.PointingHandCursor)
        self.btn_close_dock.setToolTip("Close pane (Esc)")
        self.btn_close_dock.setStyleSheet(
            """
            QPushButton {
                border: none;
                background: transparent;
                color: #7B8B9B;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: bold;
            }
            QPushButton:hover {
                color: #C50F1F;
                background: #F8D7DA;
                border-radius: 2px;
            }
            """
        )
        self.btn_close_dock.clicked.connect(self.hide)
        h_layout.addWidget(self.btn_close_dock)
        outer_vbox.addWidget(header_row)

        # Mode Stack: Page 0 = Information & Tags, Page 1 = Fine-Tune, Page 2 = Depth & Light, Page 3 = Custom Inspector, Page 4 = Video Unavailable Notice
        self.mode_stack = QStackedWidget(self.container)

        self.page_info = self._build_info_page()
        self._fine_tune_built = self._depth_light_built = self._pending_split_compare = False
        self._pending_ft_recipe = self._pending_dl_recipe = None
        self.page_fine_tune, self.page_depth_light = QWidget(self.mode_stack), QWidget(self.mode_stack)
        self.page_custom_inspector = self._build_custom_inspector_page()
        self.page_video_unavailable = self._build_video_unavailable_page()

        self.mode_stack.addWidget(self.page_info)
        self.mode_stack.addWidget(self.page_fine_tune)
        self.mode_stack.addWidget(self.page_depth_light)
        self.mode_stack.addWidget(self.page_custom_inspector)
        self.mode_stack.addWidget(self.page_video_unavailable)
        outer_vbox.addWidget(self.mode_stack, 1)

        self.setWidget(self.container)
        if not defer_stylesheet:
            self._apply_stylesheet()
            self.set_dark_mode(False)
        self.container.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.MouseButtonPress and watched is self.container:
            if not (hasattr(self, "txt_add_person") and self.txt_add_person.underMouse()):
                self.pane_interacted.emit()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: Any) -> None:
        if not (hasattr(self, "txt_add_person") and self.txt_add_person.underMouse()):
            self.pane_interacted.emit()
        super().mousePressEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(310, 600) if getattr(self, "_current_mode", "info") in ("fine_tune", "depth_light", "custom_inspector") else QSize(280, 600)

    def minimumSizeHint(self) -> QSize:
        min_w = 295 if getattr(self, "_current_mode", "info") == "custom_inspector" else (
            285 if getattr(self, "_current_mode", "info") in ("fine_tune", "depth_light") else 240
        )
        return QSize(min_w, 300)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()
            return
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            focus_w = self.focusWidget() or QApplication.focusWidget()
            if isinstance(focus_w, (QLineEdit, QTextEdit, QPlainTextEdit)):
                super().keyPressEvent(event)
                return
            event.ignore()
            return
        super().keyPressEvent(event)

    def _build_custom_inspector_page(self) -> QWidget:
        page = QWidget(self.mode_stack)
        page.setObjectName("CustomInspectorPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 4, 8, 8)
        lay.setSpacing(6)

        self.lbl_custom_inspector_title = QLabel("", page)
        self.lbl_custom_inspector_title.setFont(QFont("Segoe UI", 12, QFont.DemiBold))
        self.lbl_custom_inspector_title.setProperty("uiRole", "heading")
        self.lbl_custom_inspector_title.hide()
        lay.addWidget(self.lbl_custom_inspector_title)

        self.custom_inspector_scroll = QScrollArea(page)
        self.custom_inspector_scroll.setObjectName("StudioInspectorScroll")
        self.custom_inspector_scroll.setWidgetResizable(True)
        self.custom_inspector_scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.custom_inspector_scroll, 1)
        return page

    def set_custom_inspector(self, widget: QWidget | None, title: str = "") -> None:
        """Host an external Create Studio workspace inspector panel inside RightTagDock."""
        self.clear_custom_inspector()
        if title:
            self.lbl_custom_inspector_title.setText(title)
            self.lbl_custom_inspector_title.show()
        else:
            self.lbl_custom_inspector_title.hide()
        if widget is not None:
            self.custom_inspector_scroll.setWidget(widget)
            theme_name = getattr(self, "_theme_name", "dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
            if hasattr(widget, "apply_theme_mode"):
                widget.apply_theme_mode(theme_name)
        self.set_mode("custom_inspector")

    def clear_custom_inspector(self) -> None:
        """Detach hosted inspector widget cleanly without deleting workspace-owned objects."""
        if hasattr(self, "custom_inspector_scroll"):
            old = self.custom_inspector_scroll.takeWidget()
            if old is not None:
                old.setParent(None)
        if hasattr(self, "lbl_custom_inspector_title"):
            self.lbl_custom_inspector_title.hide()

    def _build_video_unavailable_page(self) -> QWidget:
        """Placeholder notice shown when Fine Tune or Depth & Light is open for a video file."""
        page = QWidget(self.mode_stack)
        page.setObjectName("VideoUnavailablePage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 28, 18, 24)
        lay.setSpacing(10)
        lay.addStretch(1)

        card = QFrame(page)
        card.setObjectName("VideoUnavailableCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(16, 20, 16, 20)
        card_lay.setSpacing(8)
        card_lay.setAlignment(Qt.AlignCenter)

        self.lbl_video_unavail_icon = QLabel("🎬", card)
        self.lbl_video_unavail_icon.setAlignment(Qt.AlignCenter)
        self.lbl_video_unavail_icon.setStyleSheet("font-size: 24pt; border: none; background: transparent;")
        card_lay.addWidget(self.lbl_video_unavail_icon)

        self.lbl_video_unavail_title = QLabel("Fine Tune", card)
        self.lbl_video_unavail_title.setAlignment(Qt.AlignCenter)
        self.lbl_video_unavail_title.setFont(QFont("Segoe UI", 11, QFont.DemiBold))
        card_lay.addWidget(self.lbl_video_unavail_title)

        self.lbl_video_unavail_msg = QLabel("Not available for video files.", card)
        self.lbl_video_unavail_msg.setAlignment(Qt.AlignCenter)
        self.lbl_video_unavail_msg.setWordWrap(True)
        self.lbl_video_unavail_msg.setFont(QFont("Segoe UI", 9.5, QFont.DemiBold))
        card_lay.addWidget(self.lbl_video_unavail_msg)

        self.lbl_video_unavail_sub = QLabel(
            "Switch to a photo to use this tool, or open Information to view details and tags.",
            card,
        )
        self.lbl_video_unavail_sub.setAlignment(Qt.AlignCenter)
        self.lbl_video_unavail_sub.setWordWrap(True)
        self.lbl_video_unavail_sub.setFont(QFont("Segoe UI", 8.5))
        card_lay.addWidget(self.lbl_video_unavail_sub)

        self.btn_video_unavail_info = QPushButton("View Information", card)
        self.btn_video_unavail_info.setCursor(Qt.PointingHandCursor)
        self.btn_video_unavail_info.clicked.connect(lambda: self.set_mode("info"))
        card_lay.addSpacing(4)
        card_lay.addWidget(self.btn_video_unavail_info, 0, Qt.AlignCenter)

        lay.addWidget(card)
        lay.addStretch(2)
        self._video_unavail_card = card
        return page

    def set_video_mode(self, is_video: bool) -> None:
        """Marks whether the active item is a video so photo-only panes display a clear notice."""
        self._is_video_mode = bool(is_video)
        self._sync_mode_stack_page()

    def _ensure_lazy_page(self, kind: str) -> QWidget:
        is_ft = kind == "fine_tune"
        built_attr, page_attr = f"_{kind}_built", f"page_{kind}"
        if getattr(self, built_attr, False): return getattr(self, page_attr)
        old = getattr(self, page_attr)
        pend_split = getattr(self, "_pending_split_compare", False)
        pend_presets = list(getattr(self, "_user_presets", None) or [])
        new_page = self._build_fine_tune_page() if is_ft else self._build_depth_light_page()
        setattr(self, page_attr, new_page); setattr(self, built_attr, True)
        self.mode_stack.removeWidget(old); old.deleteLater()
        self.mode_stack.insertWidget(1 if is_ft else 2, new_page)
        if is_ft and pend_presets: self.set_user_presets(pend_presets)
        if pend_split: self.set_split_compare_checked(True)
        pend_attr = "_pending_ft_recipe" if is_ft else "_pending_dl_recipe"
        if getattr(self, pend_attr, None) is not None:
            rec = getattr(self, pend_attr); setattr(self, pend_attr, None); self.sync_recipe(rec)
        if getattr(self, "_applied_theme_key", None) is not None: self._applied_theme_key = None; self.set_dark_mode(getattr(self, "_is_dark", False))
        return new_page

    def _sync_mode_stack_page(self) -> None:
        mode = getattr(self, "_current_mode", "info")
        if getattr(self, "_is_video_mode", False) and mode in ("fine_tune", "depth_light"):
            if mode == "fine_tune":
                self.clear_mask_editing_session()
            title = "Depth & Light" if mode == "depth_light" else "Fine Tune"
            if hasattr(self, "lbl_video_unavail_title"):
                self.lbl_video_unavail_title.setText(title)
            if hasattr(self, "lbl_video_unavail_msg"):
                self.lbl_video_unavail_msg.setText("Not available for video files.")
            self.setMinimumWidth(260)
            self.mode_stack.setCurrentIndex(4)
            return

        if mode == "custom_inspector":
            self.setMinimumWidth(295)
            self.mode_stack.setCurrentIndex(3)
        elif mode == "depth_light":
            self._ensure_lazy_page("depth_light")
            self.refresh_depth_addon_hint()
            self.setMinimumWidth(285)
            self.mode_stack.setCurrentIndex(2)
        elif mode == "fine_tune":
            self._ensure_lazy_page("fine_tune")
            self.setMinimumWidth(285)
            self.mode_stack.setCurrentIndex(1)
        else:
            self.setMinimumWidth(240)
            self.mode_stack.setCurrentIndex(0)

    def set_mode(self, mode: Literal["info", "fine_tune", "depth_light", "custom_inspector"]) -> None:
        """Switches between Tag & Caption (Ctrl+I), Fine-Tune (Ctrl+F), Depth & Light, and Custom Inspector."""
        prev_mode = getattr(self, "_current_mode", "info")
        self._current_mode = mode
        if prev_mode == "fine_tune" and mode != "fine_tune":
            self.clear_mask_editing_session()
        elif prev_mode == "depth_light" and mode != "depth_light":
            self.clear_depth_light_session()
        self._sync_mode_stack_page()
        self.updateGeometry()
        self.show()
        self.dock_mode_changed.emit(mode)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self.dock_mode_changed.emit(getattr(self, "_current_mode", "info"))

    def hideEvent(self, event: Any) -> None:
        cur = getattr(self, "_current_mode", "info")
        if cur == "fine_tune":
            self.clear_mask_editing_session()
        elif cur == "depth_light":
            self.clear_depth_light_session()
        self.dock_mode_changed.emit("")
        super().hideEvent(event)

    def clear_mask_editing_session(self) -> None:
        """Clears active mask overlay, brush editing & WB eyedropper when Fine Tune is closed."""
        self._clear_region_brush_buttons()
        self._set_mask_preview_visible(False)
        self.region_mask_preview_toggled.emit("")
        self.region_brush_mode_changed.emit("", "", self.slider_region_brush_size.value() if hasattr(self, "slider_region_brush_size") else 40, True)
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self.set_active_region_scope("whole")
        if hasattr(self, "btn_wb_eyedropper") and self.btn_wb_eyedropper.isChecked():
            self.btn_wb_eyedropper.setChecked(False)
        self.set_split_compare_checked(False)
        self.split_compare_toggled.emit(False)

    def clear_depth_light_session(self) -> None:
        """Clears active subject mask preview overlay when Depth & Light is closed."""
        if hasattr(self, "btn_toggle_mask_preview") and self.btn_toggle_mask_preview.isChecked():
            self.btn_toggle_mask_preview.blockSignals(True)
            self.btn_toggle_mask_preview.setChecked(False)
            self.btn_toggle_mask_preview.blockSignals(False)
        self.mask_preview_toggled.emit(False)
        self.set_split_compare_checked(False)
        self.split_compare_toggled.emit(False)

    def get_current_full_file_path(self) -> str:
        """Return the normalized full file path for the active single selection, or ''."""
        import os

        fname = (self._original_filename or "").strip()
        folder = (getattr(self, "_current_folder_path", "") or "").strip()
        if not fname or not folder or getattr(self, "_folder_is_multiple", False):
            return ""
        return os.path.normpath(os.path.join(folder, fname))

    def _copy_filename_full_path(self) -> bool:
        full_path = self.get_current_full_file_path()
        if not full_path:
            return False
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(full_path)
            return True
        return False

    def _build_filename_context_menu(self) -> QMenu:
        menu = QMenu(self.stack_filename.view_label)
        act_rename = menu.addAction(make_wlpg_icon("edited", 16), "Rename")
        can_rename = bool(
            getattr(self.stack_filename, "_editable", False)
            and (self._original_filename or "").strip()
        )
        act_rename.setEnabled(can_rename)
        act_rename.triggered.connect(self.focus_filename_rename)

        act_copy = menu.addAction(make_wlpg_icon("copy", 16), "Copy file path")
        act_copy.setEnabled(bool(self.get_current_full_file_path()))
        act_copy.triggered.connect(self._copy_filename_full_path)
        return menu

    def _show_filename_context_menu(self, pos: QPoint) -> None:
        menu = self._build_filename_context_menu()
        menu.exec(self.stack_filename.view_label.mapToGlobal(pos))

    def focus_filename_rename(self) -> None:
        """Switches to Information mode, reveals dock, and focuses filename input with select-all."""
        self.set_mode("info")
        self.show()
        self.raise_()
        if hasattr(self, "stack_filename") and hasattr(self, "txt_filename"):
            self.stack_filename.start_edit()
            self.txt_filename.setFocus()
            self.txt_filename.selectAll()

    def focus_geotag_input(self) -> None:
        """Switches to Information mode, reveals dock, and focuses geotag input so edit actions appear."""
        self.set_mode("info")
        self.show()
        self.raise_()
        if hasattr(self, "txt_geotag"):
            self.txt_geotag.setFocus()
            self.txt_geotag.selectAll()

    def current_mode(self) -> str:
        return self._current_mode

    def bind_database_engine(self, engine: Any) -> None:
        self._db_engine = engine
        if hasattr(self, "txt_geotag") and isinstance(self.txt_geotag, _GeotagInput):
            self.txt_geotag._db_engine = engine

    def _crop_face_pixmap_from_photo(
        self,
        summary: dict[str, Any],
        face_reg: dict[str, Any],
        *,
        face_id: int = 0,
        size: int = 34,
    ) -> QPixmap:
        """Fast-path face crop from cached thumbnail; offloads full-res disk decode off the GUI thread."""
        import os
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        from src.ui.face_crop_async_helper import start_async_face_crop_task, start_save_face_thumb_task
        from src.workers.thumb_scheduler import compute_centered_face_crop_rect

        rx = float(face_reg.get("rect_x") or 0.0)
        ry = float(face_reg.get("rect_y") or 0.0)
        rw = float(face_reg.get("rect_w") or 0.0)
        rh = float(face_reg.get("rect_h") or 0.0)
        if rw <= 0.001 or rh <= 0.001:
            return QPixmap()

        src_img = QImage()
        eng = getattr(self, "_db_engine", None)
        media_id = int(summary.get("id") or 0)
        if eng is not None and media_id > 0:
            try:
                from src.db.repository import ThumbnailRepository

                t_blob = ThumbnailRepository(eng).get_webp_blob(media_id)
                if t_blob:
                    src_img.loadFromData(bytes(t_blob))
            except Exception:
                pass

        if not hasattr(self, "_inflight_face_tasks"):
            self._inflight_face_tasks: set[Any] = set()

        if src_img.isNull():
            if not summary.get("volume_offline") and face_id > 0:
                folder_p = str(summary.get("folder_path") or "")
                fname = str(summary.get("filename") or "")
                full_p = os.path.join(folder_p, fname) if folder_p and fname else ""
                if full_p:
                    start_async_face_crop_task(
                        self,
                        self._inflight_face_tasks,
                        int(getattr(self, "_face_crop_gen", 0)),
                        face_id,
                        full_p,
                        (rx, ry, rw, rh),
                        size,
                        eng,
                        self._on_async_face_crop_ready,
                    )
            return QPixmap()

        ix, iy, side, side_h = compute_centered_face_crop_rect(
            src_img.width(), src_img.height(), rx, ry, rw, rh
        )
        if side <= 0 or side_h <= 0:
            return QPixmap()
        cropped = src_img.copy(ix, iy, side, side_h)
        if cropped.isNull():
            return QPixmap()

        if eng is not None and face_id > 0:
            crop_96 = cropped.scaled(96, 96, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if crop_96.save(buf, "WEBP", 85):
                start_save_face_thumb_task(
                    self, self._inflight_face_tasks, eng, face_id, bytes(buf.data())
                )

        scaled = cropped.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        return QPixmap.fromImage(scaled)

    def _on_async_face_crop_ready(self, gen: int, face_id: int, img: QImage) -> None:
        if gen != int(getattr(self, "_face_crop_gen", 0)) or img.isNull():
            return
        chip_map = getattr(self, "_face_chip_by_id", None)
        if not chip_map:
            return
        chip = chip_map.get(int(face_id))
        if chip is not None and hasattr(chip, "icon_lbl"):
            try:
                chip.icon_lbl.setPixmap(QPixmap.fromImage(img))
            except RuntimeError:
                pass

    # -------------------------------------------------------------------------
    # Page 1: Information & Tag Pane
    # -------------------------------------------------------------------------
    def _build_info_page(self) -> QWidget:
        page_widget = QWidget()
        page_widget.setObjectName("InfoPage")
        page_widget.setObjectName(page_widget.objectName() or 'RightTagDock_page_widget')
        page_widget.setStyleSheet("QWidget#" + page_widget.objectName() + " { " + ("background-color: #FFFFFF;") + " }")
        page_layout = QVBoxLayout(page_widget)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        self.info_splitter = WLPGSplitter(Qt.Vertical, page_widget)
        self.info_splitter.setObjectName("InfoSplitter")
        self.info_splitter.setStyleSheet("background-color: #FFFFFF;")
        self.info_splitter.setChildrenCollapsible(True)

        # 1. Top Section: Tagging scroll area (People, Geotag, Caption, Descriptive Tags)
        top_scroll = _NoHorizontalScrollArea(self.info_splitter)
        top_scroll.setObjectName("TopScroll")
        top_scroll.setWidgetResizable(True)
        top_scroll.setFrameShape(QFrame.NoFrame)
        top_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        top_scroll.setObjectName(top_scroll.objectName() or 'RightTagDock_top_scroll')
        top_scroll.setStyleSheet("QWidget#" + top_scroll.objectName() + " { " + ("background-color: #FFFFFF; border: none;") + " }")

        top_content = QWidget(top_scroll)
        top_content.setObjectName(top_content.objectName() or 'RightTagDock_top_content')
        top_content.setStyleSheet("QWidget#" + top_content.objectName() + " { " + ("background-color: #FFFFFF;") + " }")
        top_vbox = QVBoxLayout(top_content)
        top_vbox.setContentsMargins(10, 2, 10, 8)
        top_vbox.setSpacing(6)

        # 0. Locations in View (shown in World Map View)
        self.locations_in_view_container = QWidget(top_content)
        loc_vbox = QVBoxLayout(self.locations_in_view_container)
        loc_vbox.setContentsMargins(0, 0, 0, 4)
        loc_vbox.setSpacing(4)

        lbl_locations = QLabel("Locations in this view", self.locations_in_view_container)
        lbl_locations.setObjectName("SectionTitle")
        loc_vbox.addWidget(lbl_locations)

        self.list_locations_in_view = QListWidget(self.locations_in_view_container)
        self.list_locations_in_view.setFixedHeight(140)
        self.list_locations_in_view.setStyleSheet(
            "QListWidget { border: 1px solid #C8D2E0; border-radius: 2px; background: #FFFFFF; font-family: 'Segoe UI'; font-size: 9pt; } "
            "QListWidget::item { padding: 3px 6px; } "
            "QListWidget::item:hover { background-color: #E5F3FF; } "
            "QListWidget::item:selected { background-color: #CCE8FF; color: #000000; font-weight: 600; }"
        )
        self.list_locations_in_view.itemClicked.connect(self._on_location_in_view_clicked)
        loc_vbox.addWidget(self.list_locations_in_view)

        self._locations_sep = QFrame(self.locations_in_view_container)
        self._locations_sep.setFrameShape(QFrame.HLine)
        self._locations_sep.setStyleSheet("color: #E2E8F0;")
        loc_vbox.addWidget(self._locations_sep)

        self.locations_in_view_container.hide()
        top_vbox.addWidget(self.locations_in_view_container)

        # 1. People tags (Add people tags box above the tagged people list)
        lbl_people = QLabel("People tags", top_content)
        lbl_people.setObjectName("SectionTitle")
        top_vbox.addWidget(lbl_people)

        self.txt_add_person = _AddPersonLineEdit(top_content)
        self.txt_add_person.setObjectName("InlineEdit")
        self.txt_add_person.setPlaceholderText("Add people tags")
        self.txt_add_person.returnPressed.connect(self._on_add_person_return)
        self.txt_add_person.clicked.connect(self.person_tag_mode_requested.emit)
        self._people_completer = RankedPeopleCompleter(self)
        self._people_model = self._people_completer.model()
        self._people_completer.activated[str].connect(self._on_person_completer_activated)
        self._people_completer.attach_to_line_edit(self.txt_add_person)
        top_vbox.addWidget(self.txt_add_person)

        self.people_chips_container = QWidget(top_content)
        self.people_chips_layout = QVBoxLayout(self.people_chips_container)
        self.people_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.people_chips_layout.setSpacing(3)
        top_vbox.addWidget(self.people_chips_container)

        # 2. Geotag (with Searching... status label and autocomplete)
        geo_hdr_row = QWidget(top_content)
        geo_hdr_layout = QHBoxLayout(geo_hdr_row)
        geo_hdr_layout.setContentsMargins(0, 0, 0, 0)
        geo_hdr_layout.setSpacing(4)

        lbl_geo = QLabel("Geotag", geo_hdr_row)
        lbl_geo.setObjectName("SectionTitle")
        geo_hdr_layout.addWidget(lbl_geo)

        self.lbl_geotag_status = QLabel("", geo_hdr_row)
        self.lbl_geotag_status.setStyleSheet("color: #718096; font-size: 11px; font-style: italic;")
        self.lbl_geotag_status.setVisible(False)
        geo_hdr_layout.addStretch(1)
        geo_hdr_layout.addWidget(self.lbl_geotag_status)
        top_vbox.addWidget(geo_hdr_row)

        self.txt_geotag = _GeotagInput(top_content)
        self.txt_geotag.setObjectName("InlineEdit")
        self.txt_geotag.lbl_status = self.lbl_geotag_status
        self.txt_geotag.returnPressed.connect(self._on_geotag_committed)
        self.txt_geotag.place_selected.connect(self._on_place_selected)
        self.txt_geotag.custom_place_selected.connect(self._on_custom_place_selected)
        self.txt_geotag.geotag_cleared.connect(self._on_geotag_cleared)
        self.txt_geotag.adjust_pin_requested.connect(self.adjust_geotag_requested.emit)
        self.txt_geotag.adjust_pin_with_query_requested.connect(self.adjust_geotag_with_query_requested.emit)
        top_vbox.addWidget(self.txt_geotag)

        self._current_coords_str: str = ""
        self.txt_geotag._current_coords_str = ""
        self.txt_geotag.setToolTip("Add a geotag location (city, landmark, or address)")

        # 3. Caption
        lbl_cap = QLabel("Caption", top_content)
        lbl_cap.setObjectName("SectionTitle")
        top_vbox.addWidget(lbl_cap)

        self.txt_caption = QLineEdit(top_content)
        self.txt_caption.setObjectName("InlineEdit")
        self.txt_caption.setPlaceholderText("Add caption")
        self.txt_caption.returnPressed.connect(self._on_caption_return_pressed)
        self.txt_caption.editingFinished.connect(self._on_caption_editing_finished)
        top_vbox.addWidget(self.txt_caption)

        # 4. Descriptive tags
        lbl_tags = QLabel("Descriptive tags", top_content)
        lbl_tags.setObjectName("SectionTitle")
        top_vbox.addWidget(lbl_tags)

        self.txt_add_tag = _DescriptiveTagInput(top_content)
        self.txt_add_tag.setObjectName("InlineEdit")
        self.txt_add_tag.setPlaceholderText("Add descriptive tags")
        self.txt_add_tag.setToolTip(
            "Add descriptive words to help find and organize photos and videos (Ctrl+T)"
        )
        self.txt_add_tag.returnPressed.connect(self._on_add_tag_return)
        self.txt_add_tag.tag_selected.connect(self.tag_added.emit)
        self._tags_model = self.txt_add_tag._model
        self._tags_completer = self.txt_add_tag._completer
        self._tags_completer.activated[str].connect(self._on_tag_completer_activated)
        top_vbox.addWidget(self.txt_add_tag)

        self.tags_chips_container = QWidget(top_content)
        self.tags_chips_layout = QVBoxLayout(self.tags_chips_container)
        self.tags_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.tags_chips_layout.setSpacing(3)
        top_vbox.addWidget(self.tags_chips_container)
        top_vbox.addStretch(1)
        top_scroll.setWidget(top_content)

        # 2. Bottom Section: Information scroll area
        bottom_scroll = _NoHorizontalScrollArea(self.info_splitter)
        bottom_scroll.setObjectName("BottomScroll")
        bottom_scroll.setWidgetResizable(True)
        bottom_scroll.setFrameShape(QFrame.NoFrame)
        bottom_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        bottom_scroll.setMinimumHeight(28)
        bottom_scroll.setObjectName(bottom_scroll.objectName() or 'RightTagDock_bottom_scroll')
        bottom_scroll.setStyleSheet("QWidget#" + bottom_scroll.objectName() + " { " + ("background-color: #FFFFFF; border: none;") + " }")

        bottom_content = QWidget(bottom_scroll)
        bottom_content.setObjectName(bottom_content.objectName() or 'RightTagDock_bottom_content')
        bottom_content.setStyleSheet("QWidget#" + bottom_content.objectName() + " { " + ("background-color: #FFFFFF;") + " }")
        bottom_vbox = QVBoxLayout(bottom_content)
        bottom_vbox.setContentsMargins(10, 4, 10, 10)
        bottom_vbox.setSpacing(4)

        lbl_info = QLabel("Information", bottom_content)
        lbl_info.setObjectName("SectionTitle")
        bottom_vbox.addWidget(lbl_info)

        # Empty state label: "X items in this view"
        self.lbl_view_items_count = QLabel("0 items in this view", bottom_content)
        self.lbl_view_items_count.setStyleSheet(
            "color: #475569; font-family: 'Segoe UI'; font-size: 9pt; padding-top: 2px;"
        )
        bottom_vbox.addWidget(self.lbl_view_items_count)

        # Form frame containing metadata when items ARE selected
        self.info_form_frame = QFrame(bottom_content)
        self.info_form_frame.setObjectName("InfoFormFrame")
        form_vbox = QVBoxLayout(self.info_form_frame)
        form_vbox.setContentsMargins(0, 0, 0, 0)
        form_vbox.setSpacing(4)

        self.lbl_selection_header = QLabel("No items selected", self.info_form_frame)
        self.lbl_selection_header.setStyleSheet(
            "color: #64748B; font-family: 'Segoe UI'; font-size: 9pt;"
        )
        form_vbox.addWidget(self.lbl_selection_header)

        form = QFormLayout()
        form.setContentsMargins(0, 2, 0, 2)
        form.setSpacing(4)
        form.setLabelAlignment(Qt.AlignLeft)

        def make_val_lbl() -> QLabel:
            lbl = QLabel("-", self.info_form_frame)
            lbl.setStyleSheet("color: #1E293B; font-family: 'Segoe UI'; font-size: 9pt;")
            lbl.setWordWrap(True)
            return lbl

        def make_field_lbl(text: str) -> QLabel:
            lbl = QLabel(text, self.info_form_frame)
            lbl.setStyleSheet("color: #475569; font-family: 'Segoe UI'; font-size: 9pt;")
            return lbl

        self.txt_filename = QLineEdit(self.info_form_frame)
        self.txt_filename.setStyleSheet(
            """
            QLineEdit {
                background: #FFFFFF;
                border: 1px solid #7BA7C9;
                border-radius: 2px;
                padding: 1px 4px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            QLineEdit:focus {
                border: 1px solid #000000;
            }
            """
        )
        self.txt_filename.returnPressed.connect(self._on_filename_return)
        self.txt_filename.editingFinished.connect(self._on_filename_return)
        self.lbl_filename = self.txt_filename  # Alias for backward compatibility
        self.stack_filename = _ClickToEditWidget(
            self.txt_filename, self.info_form_frame, empty_placeholder="-"
        )
        self.stack_filename.view_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.stack_filename.view_label.customContextMenuRequested.connect(self._show_filename_context_menu)
        form.addRow(make_field_lbl("Filename:"), self.stack_filename)

        from src.ui.folder_breadcrumb import FolderBreadcrumbWidget

        self._current_folder_path: str = ""
        self._folder_is_multiple: bool = False
        self.folder_breadcrumb = FolderBreadcrumbWidget(self.info_form_frame)
        self.folder_breadcrumb.setObjectName("InfoFolderBreadcrumb")
        self.folder_breadcrumb.folder_gallery_requested.connect(self.folder_gallery_requested)
        self.folder_breadcrumb.folder_explorer_requested.connect(self.folder_open_requested)
        form.addRow(make_field_lbl("Folder:"), self.folder_breadcrumb)

        self.date_time_widget = QWidget(self.info_form_frame)
        dt_hbox = QHBoxLayout(self.date_time_widget)
        dt_hbox.setContentsMargins(0, 0, 0, 0)
        dt_hbox.setSpacing(4)

        self.date_edit = QDateEdit(self.date_time_widget)
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setStyleSheet(
            """
            QDateEdit {
                background: #FFFFFF;
                border: 1px solid #7BA7C9;
                border-radius: 2px;
                padding: 1px 2px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            """
        )
        self.date_edit.setMinimumWidth(102)
        self.date_edit.editingFinished.connect(self._on_datetime_committed)

        self.time_edit = QTimeEdit(self.date_time_widget)
        self.time_edit.setDisplayFormat("HH:mm:ss")
        self.time_edit.setMinimumWidth(76)
        self.time_edit.setStyleSheet(
            """
            QTimeEdit {
                background: #FFFFFF;
                border: 1px solid #7BA7C9;
                border-radius: 2px;
                padding: 1px 2px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            """
        )
        self.time_edit.editingFinished.connect(self._on_datetime_committed)

        dt_hbox.addWidget(self.date_edit)
        dt_hbox.addWidget(self.time_edit)
        dt_hbox.addStretch(1)

        self.btn_date_taken = QPushButton("-", self.info_form_frame)
        self.btn_date_taken.setVisible(False)
        self.btn_date_taken.clicked.connect(self.change_time_requested.emit)

        self.stack_date_time = _ClickToEditWidget(
            self.date_time_widget, self.info_form_frame, empty_placeholder="-"
        )
        form.addRow(make_field_lbl("Date taken:"), self.stack_date_time)

        self.lbl_size = make_val_lbl()
        form.addRow(make_field_lbl("Size:"), self.lbl_size)

        # 5-Star Rating row with interactive hover outline
        self.star_rating_widget = _StarRatingHoverWidget(self.info_form_frame)
        self.star_buttons = self.star_rating_widget.buttons
        self.star_rating_widget.rating_changed.connect(self._on_hover_rating_changed)
        form.addRow(make_field_lbl("Rating:"), self.star_rating_widget)

        # Flag & Favourite row (Picked / Rejected / Favourite)
        flag_widget = QWidget(self.info_form_frame)
        flag_hbox = QHBoxLayout(flag_widget)
        flag_hbox.setContentsMargins(0, 0, 0, 0)
        flag_hbox.setSpacing(4)

        self.btn_flag = QPushButton(flag_widget)
        self.btn_flag.setFixedSize(18, 22)
        self.btn_flag.setFlat(True)
        self.btn_flag.setCursor(Qt.PointingHandCursor)
        self.btn_flag.setIconSize(QSize(15, 15))
        self.btn_flag.setStyleSheet("QPushButton { padding: 0px; margin: 0px; border: none; text-align: left; }")
        self.btn_flag.setToolTip("Cycle Flag: Pick → Reject → Unflagged (Z / X / U)")
        self.btn_flag.clicked.connect(self._on_flag_button_clicked)
        flag_hbox.addWidget(self.btn_flag)

        self.btn_info_fav = QPushButton(flag_widget)
        self.btn_info_fav.setFixedSize(24, 22)
        self.btn_info_fav.setFlat(True)
        self.btn_info_fav.setCursor(Qt.PointingHandCursor)
        self.btn_info_fav.setIconSize(QSize(15, 15))
        self.btn_info_fav.setToolTip("Favourite (F)")
        self.btn_info_fav.clicked.connect(self._on_favourite_button_clicked)
        flag_hbox.addWidget(self.btn_info_fav)

        flag_hbox.addStretch(1)
        form.addRow(make_field_lbl("Flag:"), flag_widget)
        self._update_flag_button(0, False)

        self.lbl_dimensions = make_val_lbl()
        form.addRow(make_field_lbl("Dimensions:"), self.lbl_dimensions)

        self.lbl_published = make_val_lbl()
        form.addRow(make_field_lbl("Published:"), self.lbl_published)

        # Video-only rows (shown instead of Camera/Author/Exposure/... for videos)
        self._info_form = form
        self.lbl_duration = make_val_lbl()
        form.addRow(make_field_lbl("Duration:"), self.lbl_duration)
        self.lbl_bitrate = make_val_lbl()
        form.addRow(make_field_lbl("Bitrate:"), self.lbl_bitrate)
        self.lbl_frame_rate = make_val_lbl()
        form.addRow(make_field_lbl("Frame rate:"), self.lbl_frame_rate)

        self.lbl_camera = _ClickableFolderLabel("-", self.info_form_frame)
        self.lbl_camera.setObjectName("InfoPivotLinkLabel")
        self.lbl_camera.clicked.connect(lambda: self._emit_pivot_filter(self.lbl_camera, self.camera_filter_requested))
        form.addRow(make_field_lbl("Camera:"), self.lbl_camera)

        self.lbl_lens = _ClickableFolderLabel("", self.info_form_frame)
        self.lbl_lens.setObjectName("InfoPivotLinkLabel")
        self.lbl_lens.clicked.connect(lambda: self._emit_pivot_filter(self.lbl_lens, self.lens_filter_requested))
        form.addRow(make_field_lbl("Lens:"), self.lbl_lens)

        self.lbl_film_mode = _ClickableFolderLabel("", self.info_form_frame)
        self.lbl_film_mode.setObjectName("InfoPivotLinkLabel")
        self.lbl_film_mode.clicked.connect(lambda: self._emit_pivot_filter(self.lbl_film_mode, self.film_mode_filter_requested))
        form.addRow(make_field_lbl("Film / Profile:"), self.lbl_film_mode)

        self.txt_author = QLineEdit(self.info_form_frame)
        self.txt_author.setPlaceholderText("Add an author")
        self.txt_author.setStyleSheet(
            """
            QLineEdit {
                background: #FFFFFF;
                border: 1px solid #D5E2F0;
                border-radius: 2px;
                padding: 1px 4px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            QLineEdit:hover, QLineEdit:focus {
                border: 1px solid #7BA7C9;
            }
            """
        )
        self.txt_author.returnPressed.connect(self._on_author_return)
        self.txt_author.editingFinished.connect(self._on_author_return)
        self.lbl_author = self.txt_author  # Alias for backward compatibility
        self.stack_author = _ClickToEditWidget(
            self.txt_author, self.info_form_frame, empty_placeholder="Add an author"
        )
        form.addRow(make_field_lbl("Author:"), self.stack_author)

        self.lbl_exposure = make_val_lbl()
        form.addRow(make_field_lbl("Exposure:"), self.lbl_exposure)

        self.lbl_aperture = make_val_lbl()
        form.addRow(make_field_lbl("Aperture:"), self.lbl_aperture)

        self.lbl_focal_length = make_val_lbl()
        form.addRow(make_field_lbl("Focal length:"), self.lbl_focal_length)

        self.lbl_iso = make_val_lbl()
        form.addRow(make_field_lbl("ISO:"), self.lbl_iso)

        self.lbl_lat = make_val_lbl()
        self.lbl_lat.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(make_field_lbl("Latitude:"), self.lbl_lat)

        self.lbl_lon = make_val_lbl()
        self.lbl_lon.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(make_field_lbl("Longitude:"), self.lbl_lon)

        self._apply_video_info_rows(None)

        # Legacy aliases for test compatibility
        self.lbl_orientation = self.lbl_published
        self.lbl_gps = self.lbl_lat

        form_vbox.addLayout(form)
        bottom_vbox.addWidget(self.info_form_frame)

        # Collapsible OCR "Text in Photo" box (shown ONLY when single selected photo has non-empty ocr_text)
        self.ocr_section_widget = QFrame(bottom_content)
        self.ocr_section_widget.setObjectName("OcrSectionWidget")
        ocr_vbox = QVBoxLayout(self.ocr_section_widget)
        ocr_vbox.setContentsMargins(0, 6, 0, 0)
        ocr_vbox.setSpacing(4)

        ocr_hdr = QHBoxLayout()
        ocr_hdr.setContentsMargins(0, 0, 0, 0)
        self.btn_ocr_toggle = QToolButton(self.ocr_section_widget)
        self.btn_ocr_toggle.setObjectName("OcrToggleBtn")
        self.btn_ocr_toggle.setText("Text in Photo (OCR)")
        self.btn_ocr_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_ocr_toggle.setIconSize(QSize(12, 12))
        self.btn_ocr_toggle.setCheckable(True)
        self.btn_ocr_toggle.setChecked(True)
        from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

        _ocr_tok = get_theme_tokens(is_dark=bool(getattr(self, "_is_dark", False)))
        self.btn_ocr_toggle.setIcon(make_chevron_icon(expanded=True, color=_ocr_tok.text_secondary, size=12))
        self.btn_copy_ocr = QToolButton(self.ocr_section_widget)
        self.btn_copy_ocr.setObjectName("OcrCopyBtn")
        self.btn_copy_ocr.setText("Copy Text")
        self.btn_copy_ocr.setPopupMode(QToolButton.MenuButtonPopup)
        self.btn_copy_ocr.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.btn_copy_ocr.setFixedHeight(22)

        self._ocr_menu = QMenu(self.btn_copy_ocr)
        act_copy_ocr = self._ocr_menu.addAction("Copy Text")
        act_edit_ocr = self._ocr_menu.addAction("Edit OCR Text")
        rescan_menu = self._ocr_menu.addMenu("Rescan with...")
        for lbl, key in (
            ("Auto (Best Available)", "auto"),
            ("RapidOCR (ONNX)", "rapidocr"),
            ("Windows OCR", "windows_media_ocr"),
            ("Tesseract", "pytesseract"),
        ):
            act_r = rescan_menu.addAction(lbl)
            act_r.triggered.connect(lambda _c=False, b=key: self.ocr_rescan_requested.emit(b))
        self._ocr_menu.addSeparator()
        act_remove_ocr = self._ocr_menu.addAction("Remove OCR Text")
        self.btn_copy_ocr.setMenu(self._ocr_menu)

        ocr_hdr.addWidget(self.btn_ocr_toggle)
        ocr_hdr.addStretch(1)
        ocr_hdr.addWidget(self.btn_copy_ocr)
        ocr_vbox.addLayout(ocr_hdr)

        self.ocr_edit_bar = QWidget(self.ocr_section_widget)
        ocr_edit_row = QHBoxLayout(self.ocr_edit_bar)
        ocr_edit_row.setContentsMargins(0, 0, 0, 0)
        ocr_edit_row.setSpacing(4)
        ocr_edit_row.addStretch(1)
        self.btn_ocr_save_edit = QPushButton("Save", self.ocr_edit_bar)
        self.btn_ocr_save_edit.setObjectName("FineTuneActionBtn")
        self.btn_ocr_save_edit.setFixedHeight(20)
        self.btn_ocr_save_edit.setToolTip("Save OCR text (Ctrl+Enter)")
        self.btn_ocr_cancel_edit = QPushButton("Cancel", self.ocr_edit_bar)
        self.btn_ocr_cancel_edit.setObjectName("FineTuneResetBtn")
        self.btn_ocr_cancel_edit.setFixedHeight(20)
        self.btn_ocr_cancel_edit.setToolTip("Cancel editing (Esc)")
        ocr_edit_row.addWidget(self.btn_ocr_save_edit)
        ocr_edit_row.addWidget(self.btn_ocr_cancel_edit)
        self.ocr_edit_bar.setVisible(False)
        ocr_vbox.addWidget(self.ocr_edit_bar)

        self.txt_ocr_preview = QPlainTextEdit(self.ocr_section_widget)
        self.txt_ocr_preview.setObjectName("OcrPreviewEdit")
        self.txt_ocr_preview.setReadOnly(True)
        self.txt_ocr_preview.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        self.txt_ocr_preview.setMaximumHeight(92)
        ocr_vbox.addWidget(self.txt_ocr_preview)
        self._ocr_pre_edit_text: str = ""

        def _refresh_ocr_edit_style() -> None:
            st = self.txt_ocr_preview.style()
            if st is not None:
                st.unpolish(self.txt_ocr_preview)
                st.polish(self.txt_ocr_preview)

        def _toggle_ocr_box(expanded: bool) -> None:
            from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

            self.txt_ocr_preview.setVisible(expanded)
            if not expanded and self.ocr_edit_bar.isVisible():
                _cancel_ocr_edit()
            _tok = get_theme_tokens(is_dark=bool(getattr(self, "_is_dark", False)))
            self.btn_ocr_toggle.setIcon(make_chevron_icon(expanded=bool(expanded), color=_tok.text_secondary, size=12))

        def _copy_ocr_text() -> None:
            txt = self.txt_ocr_preview.toPlainText().strip()
            if txt:
                QApplication.clipboard().setText(txt)
                self.btn_copy_ocr.setText("Copied ✓")
                QTimer.singleShot(1500, lambda: self.btn_copy_ocr.setText("Copy Text"))

        def _begin_ocr_edit() -> None:
            self._ocr_pre_edit_text = self.txt_ocr_preview.toPlainText()
            if not self.btn_ocr_toggle.isChecked():
                self.btn_ocr_toggle.setChecked(True)
            self.txt_ocr_preview.setReadOnly(False)
            self.txt_ocr_preview.setTextInteractionFlags(Qt.TextEditorInteraction)
            _refresh_ocr_edit_style()
            self.ocr_edit_bar.setVisible(True)
            bottom_scroll.ensureWidgetVisible(self.ocr_edit_bar)
            self.txt_ocr_preview.setFocus()

        def _save_ocr_edit() -> None:
            if self.txt_ocr_preview.isReadOnly():
                return
            new_txt = self.txt_ocr_preview.toPlainText().strip()
            self.txt_ocr_preview.setReadOnly(True)
            self.txt_ocr_preview.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
            )
            _refresh_ocr_edit_style()
            self.ocr_edit_bar.setVisible(False)
            self.ocr_text_edited.emit(new_txt)

        def _cancel_ocr_edit() -> None:
            self.txt_ocr_preview.setPlainText(self._ocr_pre_edit_text)
            self.txt_ocr_preview.setReadOnly(True)
            self.txt_ocr_preview.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
            )
            _refresh_ocr_edit_style()
            self.ocr_edit_bar.setVisible(False)

        def _remove_ocr_text() -> None:
            if self.ocr_edit_bar.isVisible():
                _cancel_ocr_edit()
            self.txt_ocr_preview.clear()
            self.ocr_section_widget.setVisible(False)
            self.ocr_text_edited.emit("")

        self.btn_ocr_toggle.toggled.connect(_toggle_ocr_box)
        self.btn_copy_ocr.clicked.connect(_copy_ocr_text)
        act_copy_ocr.triggered.connect(_copy_ocr_text)
        act_edit_ocr.triggered.connect(_begin_ocr_edit)
        act_remove_ocr.triggered.connect(_remove_ocr_text)
        self.btn_ocr_save_edit.clicked.connect(_save_ocr_edit)
        self.btn_ocr_cancel_edit.clicked.connect(_cancel_ocr_edit)
        QShortcut(QKeySequence("Ctrl+Return"), self.txt_ocr_preview, _save_ocr_edit, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence("Ctrl+Enter"), self.txt_ocr_preview, _save_ocr_edit, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Escape), self.txt_ocr_preview, _cancel_ocr_edit, context=Qt.WidgetShortcut)
        self.ocr_section_widget.setVisible(False)
        bottom_vbox.addWidget(self.ocr_section_widget)

        bottom_vbox.addStretch(1)

        bottom_scroll.setWidget(bottom_content)

        self.info_splitter.addWidget(top_scroll)
        self.info_splitter.addWidget(bottom_scroll)
        self.info_splitter.setCollapsible(0, False)
        self.info_splitter.setCollapsible(1, False)
        self.info_splitter.setSizes([320, 240])

        page_layout.addWidget(self.info_splitter)

        # Initially nothing selected
        self.info_form_frame.setVisible(False)
        self.lbl_view_items_count.setVisible(True)

        return page_widget

    # -------------------------------------------------------------------------
    # Page 2: Fine-Tune Adjustments Pane
    # -------------------------------------------------------------------------
    def _build_fine_tune_page(self) -> QWidget:
        page_wrap = QWidget()
        page_vbox = QVBoxLayout(page_wrap)
        page_vbox.setContentsMargins(0, 0, 0, 0)
        page_vbox.setSpacing(4)

        # Header Bar: Basic | Advanced segmented toggle (always pinned at top)
        mode_bar_wrap = QWidget(page_wrap)
        mode_bar = QHBoxLayout(mode_bar_wrap)
        mode_bar.setContentsMargins(8, 0, 8, 2)
        mode_bar.setSpacing(4)
        lbl_mode = QLabel("Mode:", mode_bar_wrap)
        lbl_mode.setObjectName("SliderHeaderLabel")
        mode_bar.addWidget(lbl_mode)
        mode_bar.addStretch(1)

        self.btn_ft_basic = QPushButton("Basic", mode_bar_wrap)
        self.btn_ft_basic.setObjectName("FineTunePillBtn")
        self.btn_ft_basic.setCheckable(True)
        self.btn_ft_basic.setFixedHeight(22)
        self.btn_ft_basic.setCursor(Qt.PointingHandCursor)
        self.btn_ft_basic.clicked.connect(lambda: self.set_fine_tune_advanced_mode(False))

        self.btn_ft_advanced = QPushButton("Advanced", mode_bar_wrap)
        self.btn_ft_advanced.setObjectName("FineTunePillBtn")
        self.btn_ft_advanced.setCheckable(True)
        self.btn_ft_advanced.setFixedHeight(22)
        self.btn_ft_advanced.setCursor(Qt.PointingHandCursor)
        self.btn_ft_advanced.clicked.connect(lambda: self.set_fine_tune_advanced_mode(True))

        mode_bar.addWidget(self.btn_ft_basic)
        self.btn_ft_advanced.setFixedWidth(74)
        self.btn_ft_basic.setFixedWidth(56)
        mode_bar.addWidget(self.btn_ft_advanced)
        page_vbox.addWidget(mode_bar_wrap)

        # Pinned Histogram slot (Advanced mode: freezes Histogram above the scroll area)
        self.ft_pinned_hist_slot = QFrame(page_wrap)
        self.ft_pinned_hist_slot.setObjectName("FineTuneGroup")
        self._pinned_hist_layout = QVBoxLayout(self.ft_pinned_hist_slot)
        self._pinned_hist_layout.setContentsMargins(8, 4, 8, 4)
        self._pinned_hist_layout.setSpacing(2)
        self.ft_pinned_hist_slot.setVisible(False)
        page_vbox.addWidget(self.ft_pinned_hist_slot)

        scroll = _NoHorizontalScrollArea(page_wrap)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page_vbox.addWidget(scroll, 1)

        content = QWidget(scroll)
        vbox = QVBoxLayout(content)
        vbox.setContentsMargins(8, 0, 8, 8)
        vbox.setSpacing(8)

        # Phase 1 Regional Masking Scope Bar (Visible in Advanced Mode)
        # Group 0 (Advanced): Mask (styled identically to Adjust exposure)
        self._grp_mask = _FineTuneGroup("Mask", content)
        self.region_scope_widget = QWidget(self._grp_mask)
        reg_vbox = QVBoxLayout(self.region_scope_widget)
        reg_vbox.setContentsMargins(0, 2, 0, 2)
        reg_vbox.setSpacing(7)

        # Row 1: Mask: [ Show | Hide ]
        mask_vis_row = QHBoxLayout()
        mask_vis_row.setContentsMargins(0, 0, 0, 0)
        mask_vis_row.setSpacing(6)
        lbl_mvis = QLabel("Mask:", self.region_scope_widget)
        lbl_mvis.setObjectName("SliderHeaderLabel")
        lbl_mvis.setFixedWidth(68)
        mask_vis_row.addWidget(lbl_mvis)

        vis_seg = QHBoxLayout()
        vis_seg.setContentsMargins(0, 0, 0, 0)
        vis_seg.setSpacing(4)
        self.btn_mask_show = QPushButton("Show", self.region_scope_widget)
        self.btn_mask_show.setObjectName("FineTuneSubBtn")
        self.btn_mask_show.setCheckable(True)
        self.btn_mask_show.setFixedHeight(24)
        self.btn_mask_show.setCursor(Qt.PointingHandCursor)
        self.btn_mask_show.setToolTip("Show mask overlay on the photo (even when Whole Photo is selected)")

        self.btn_mask_hide = QPushButton("Hide", self.region_scope_widget)
        self.btn_mask_hide.setObjectName("FineTuneSubBtn")
        self.btn_mask_hide.setCheckable(True)
        self.btn_mask_hide.setChecked(True)
        self.btn_mask_hide.setFixedHeight(24)
        self.btn_mask_hide.setCursor(Qt.PointingHandCursor)
        self.btn_mask_hide.setToolTip("Hide mask overlay (adjustments still apply to the selected region)")

        self.btn_mask_fill = QPushButton("", self.region_scope_widget)
        self.btn_mask_fill.setObjectName("FineTuneMaskFillBtn")
        self.btn_mask_fill.setCheckable(True)
        self.btn_mask_fill.setChecked(True)
        self.btn_mask_fill.setFixedSize(26, 24)
        self.btn_mask_fill.setIcon(self._make_mask_fill_icon(True, 16))
        self.btn_mask_fill.setIconSize(QSize(16, 16))
        self.btn_mask_fill.setCursor(Qt.PointingHandCursor)
        self.btn_mask_fill.setToolTip("Toggle red mask fill (on = red fill + outline, off = dotted outline only; temporarily hides fill while dragging sliders)")
        self.btn_mask_fill.toggled.connect(self._on_mask_fill_toggled)

        # Alias kept for backward compatibility
        self.btn_region_mask_preview = self.btn_mask_show
        self.btn_mask_show.clicked.connect(lambda _=False: self._set_mask_preview_visible(True))
        self.btn_mask_hide.clicked.connect(lambda _=False: self._set_mask_preview_visible(False))
        vis_seg.addWidget(self.btn_mask_show, 1)
        vis_seg.addWidget(self.btn_mask_hide, 1)
        vis_seg.addWidget(self.btn_mask_fill, 0)
        mask_vis_row.addLayout(vis_seg, 1)
        reg_vbox.addLayout(mask_vis_row)

        # Row 2: Auto Mask: Pure Icon-Only Tiles (hover tooltip shows name & description)
        auto_row = QHBoxLayout()
        auto_row.setContentsMargins(0, 0, 0, 0)
        auto_row.setSpacing(6)
        lbl_auto = QLabel("Auto Mask:", self.region_scope_widget)
        lbl_auto.setObjectName("SliderHeaderLabel")
        lbl_auto.setFixedWidth(68)
        auto_row.addWidget(lbl_auto)

        reg_pills = QHBoxLayout()
        reg_pills.setSpacing(4)
        reg_pills.setContentsMargins(0, 0, 0, 0)
        self._region_scope_buttons: dict[str, QPushButton] = {}
        self._region_scope_tips = {
            "whole": "Whole Photo\nApply Fine Tune adjustments to the entire image",
            "subject": "Subject\nAutomatically isolate and adjust the main person or subject",
            "background": "Background\nAutomatically isolate and adjust the background behind the subject",
            "sky": "Sky\nAutomatically detect and adjust the sky region",
        }
        for r_key in ("whole", "subject", "background", "sky"):
            rb = QPushButton("", self.region_scope_widget)
            rb.setObjectName("FineTuneIconTileBtn")
            rb.setCheckable(True)
            rb.setChecked(r_key == "whole")
            rb.setFixedHeight(30)
            rb.setIcon(self._make_mask_tool_icon(r_key, 20, is_checked=(r_key == "whole")))
            rb.setIconSize(QSize(20, 20))
            rb.setCursor(Qt.PointingHandCursor)
            rb.setToolTip(self._region_scope_tips[r_key])
            rb.clicked.connect(lambda _=False, rk=r_key: self.set_active_region_scope(rk))
            reg_pills.addWidget(rb, 1)
            self._region_scope_buttons[r_key] = rb
        auto_row.addLayout(reg_pills, 1)
        reg_vbox.addLayout(auto_row)

        # Row 3: Edit Mask: Photoshop-style Add (+) / Subtract (-) Smart Brush toggles
        tool_row = QHBoxLayout()
        tool_row.setContentsMargins(0, 0, 0, 0)
        tool_row.setSpacing(6)
        lbl_edit = QLabel("Edit Mask:", self.region_scope_widget)
        lbl_edit.setObjectName("SliderHeaderLabel")
        lbl_edit.setFixedWidth(68)
        tool_row.addWidget(lbl_edit)

        edit_bar = QHBoxLayout()
        edit_bar.setContentsMargins(0, 0, 0, 0)
        edit_bar.setSpacing(4)

        self.btn_region_paint = QPushButton("", self.region_scope_widget)
        self.btn_region_paint.setObjectName("FineTuneIconTileBtn")
        self.btn_region_paint.setCheckable(True)
        self.btn_region_paint.setFixedHeight(30)
        self.btn_region_paint.setIcon(self._make_mask_tool_icon("add", 18))
        self.btn_region_paint.setIconSize(QSize(18, 18))
        self.btn_region_paint.setCursor(Qt.PointingHandCursor)
        self.btn_region_paint.setToolTip("Add to Mask (+)\nSmart brush: drag on the photo to add areas to the mask (automatically snaps to edges)")
        self.btn_region_paint.clicked.connect(lambda checked: self._on_region_brush_toggled("paint", checked))
        edit_bar.addWidget(self.btn_region_paint, 1)

        self.btn_region_erase = QPushButton("", self.region_scope_widget)
        self.btn_region_erase.setObjectName("FineTuneIconTileBtn")
        self.btn_region_erase.setCheckable(True)
        self.btn_region_erase.setFixedHeight(30)
        self.btn_region_erase.setIcon(self._make_mask_tool_icon("subtract", 18))
        self.btn_region_erase.setIconSize(QSize(18, 18))
        self.btn_region_erase.setCursor(Qt.PointingHandCursor)
        self.btn_region_erase.setToolTip("Subtract from Mask (−)\nSmart brush: drag on the photo to remove areas from the mask (automatically snaps to edges)")
        self.btn_region_erase.clicked.connect(lambda checked: self._on_region_brush_toggled("erase", checked))
        edit_bar.addWidget(self.btn_region_erase, 1)

        self.btn_mask_invert = QPushButton("", self.region_scope_widget)
        self.btn_mask_invert.setObjectName("FineTuneIconTileBtn")
        self.btn_mask_invert.setFixedHeight(30)
        self.btn_mask_invert.setIcon(self._make_mask_tool_icon("invert", 18))
        self.btn_mask_invert.setIconSize(QSize(18, 18))
        self.btn_mask_invert.setCursor(Qt.PointingHandCursor)
        self.btn_mask_invert.setToolTip("Invert Mask\nFlip selected and unselected areas of the mask")
        self.btn_mask_invert.clicked.connect(self._on_mask_invert_clicked)
        edit_bar.addWidget(self.btn_mask_invert, 1)

        tool_row.addLayout(edit_bar, 1)
        reg_vbox.addLayout(tool_row)

        # Row 4: Brush size + Clear mask (visible when a sub-region or brush is active)
        self.region_brush_row_widget = QWidget(self.region_scope_widget)
        brush_col = QVBoxLayout(self.region_brush_row_widget)
        brush_col.setContentsMargins(0, 0, 0, 0)
        brush_col.setSpacing(5)

        size_row = QHBoxLayout()
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setSpacing(6)
        lbl_bsz = QLabel("Brush size:", self.region_brush_row_widget)
        lbl_bsz.setObjectName("SliderHeaderLabel")
        lbl_bsz.setFixedWidth(68)
        size_row.addWidget(lbl_bsz)

        self.slider_region_brush_size = QSlider(Qt.Horizontal, self.region_brush_row_widget)
        self.slider_region_brush_size.setRange(10, 120)
        self.slider_region_brush_size.setValue(40)
        self.slider_region_brush_size.setFixedHeight(16)
        self.slider_region_brush_size.setCursor(Qt.SizeHorCursor)
        self.slider_region_brush_size.setToolTip("Adjust the brush radius (10–120 px)")
        self.slider_region_brush_size.valueChanged.connect(self._on_region_brush_size_changed)
        size_row.addWidget(self.slider_region_brush_size, 1)

        self.lbl_brush_size_val = QLabel("40px", self.region_brush_row_widget)
        self.lbl_brush_size_val.setObjectName("val_lbl")
        self.lbl_brush_size_val.setFixedWidth(30)
        self.lbl_brush_size_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        size_row.addWidget(self.lbl_brush_size_val)
        brush_col.addLayout(size_row)

        # Row 5: Clear mask + Reset edits
        clr_row = QHBoxLayout()
        clr_row.setContentsMargins(0, 0, 0, 0)
        clr_row.setSpacing(6)
        self.btn_region_brush_clear = QPushButton("Clear mask", self.region_brush_row_widget)
        self.btn_region_brush_clear.setObjectName("FineTuneSubBtn")
        self.btn_region_brush_clear.setFixedHeight(22)
        self.btn_region_brush_clear.setCursor(Qt.PointingHandCursor)
        self.btn_region_brush_clear.setToolTip("Clear all manual brush strokes on this mask")
        self.btn_region_brush_clear.clicked.connect(self._on_region_brush_clear)
        clr_row.addWidget(self.btn_region_brush_clear)

        self.btn_region_reset = QPushButton("Reset edits", self.region_scope_widget)
        self.btn_region_reset.setObjectName("FineTuneSubBtn")
        self.btn_region_reset.setFixedHeight(22)
        self.btn_region_reset.setVisible(False)
        self.btn_region_reset.setCursor(Qt.PointingHandCursor)
        self.btn_region_reset.setToolTip("Reset all exposure & color slider edits for this region")
        self.btn_region_reset.clicked.connect(self._reset_active_region)
        clr_row.addWidget(self.btn_region_reset)
        clr_row.addStretch(1)
        brush_col.addLayout(clr_row)

        self.region_brush_row_widget.setVisible(False)
        reg_vbox.addWidget(self.region_brush_row_widget)

        self._grp_mask.vbox.addWidget(self.region_scope_widget)
        vbox.addWidget(self._grp_mask)

        # Group 0b: Presets (Look Profiles + .cube 3D LUT + Amount)
        self._grp_presets = _FineTuneGroup("Presets", content)
        self.look_profile_widget = QWidget(self._grp_presets)
        look_vbox = QVBoxLayout(self.look_profile_widget)
        look_vbox.setContentsMargins(0, 0, 0, 0)
        look_vbox.setSpacing(4)
        look_top = QHBoxLayout()
        look_top.setContentsMargins(0, 0, 0, 0)
        look_top.setSpacing(5)
        lbl_look = QLabel("Look:", self.look_profile_widget)
        lbl_look.setObjectName("SliderHeaderLabel")
        look_top.addWidget(lbl_look)
        self.cmb_look_profile = QComboBox(self.look_profile_widget)
        self.cmb_look_profile.setFixedHeight(22)
        from src.imaging.look_catalog import BUILTIN_LOOKS

        for spec in BUILTIN_LOOKS:
            self.cmb_look_profile.addItem(spec.name, spec.id)
        self.cmb_look_profile.setToolTip("Apply a non-destructive color look profile or .cube 3D LUT")
        self.cmb_look_profile.currentIndexChanged.connect(self._on_look_profile_combo_changed)
        look_top.addWidget(self.cmb_look_profile, 1)

        self.btn_import_cube_lut = QPushButton("LUT...", self.look_profile_widget)
        self.btn_import_cube_lut.setObjectName("FineTuneSubBtn")
        self.btn_import_cube_lut.setFixedHeight(22)
        self.btn_import_cube_lut.setCursor(Qt.PointingHandCursor)
        self.btn_import_cube_lut.setToolTip("Import a .cube 3D LUT file")
        self.btn_import_cube_lut.clicked.connect(self._on_import_cube_lut_clicked)
        look_top.addWidget(self.btn_import_cube_lut)

        self.btn_save_user_preset = QPushButton("Save…", self.look_profile_widget)
        self.btn_save_user_preset.setObjectName("FineTuneSubBtn")
        self.btn_save_user_preset.setFixedHeight(22)
        self.btn_save_user_preset.setCursor(Qt.PointingHandCursor)
        self.btn_save_user_preset.setToolTip("Save current Fine Tune adjustments as a reusable preset")
        self.btn_save_user_preset.clicked.connect(self.fine_tune_save_preset_requested.emit)
        look_top.addWidget(self.btn_save_user_preset)

        self.btn_manage_user_presets = QToolButton(self.look_profile_widget)
        self.btn_manage_user_presets.setObjectName("FineTuneSubBtn")
        self.btn_manage_user_presets.setText("⋯")
        self.btn_manage_user_presets.setFixedSize(22, 22)
        self.btn_manage_user_presets.setCursor(Qt.PointingHandCursor)
        self.btn_manage_user_presets.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_manage_user_presets.setToolTip("Rename or delete saved presets")
        self.menu_manage_user_presets = QMenu(self.btn_manage_user_presets)
        self.menu_manage_user_presets.aboutToShow.connect(self._populate_manage_user_presets_menu)
        self.btn_manage_user_presets.setMenu(self.menu_manage_user_presets)
        look_top.addWidget(self.btn_manage_user_presets)
        self._user_presets: list[Any] = []
        look_vbox.addLayout(look_top)

        self.ft_slider_look_amount = self._make_aero_slider(0, 200, 100)
        self.ft_slider_look_amount.setValue(100)
        self.ft_slider_look_amount.setEnabled(False)
        look_vbox.addWidget(self._make_slider_header("Profile amount", self.ft_slider_look_amount))
        look_vbox.addWidget(self.ft_slider_look_amount)
        self.ft_slider_look_amount.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_look_amount.valueChanged.connect(self._emit_fine_tune_look)
        self.ft_slider_look_amount.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Look Profile Amount")
        )
        self._grp_presets.vbox.addWidget(self.look_profile_widget)
        vbox.addWidget(self._grp_presets)

        # Group 1: Adjust exposure
        self._grp_exp = _FineTuneGroup("Adjust exposure", content)
        grp_exp = self._grp_exp
        self.ft_slider_smart_enhance = self._make_aero_slider(0, 100, 0)
        self.ft_slider_smart_enhance.set_track_gradient([(0.0, "#CBD5E1"), (0.5, "#60A5FA"), (1.0, "#2563EB")])
        grp_exp.vbox.addWidget(self._make_slider_header("Smart enhance", self.ft_slider_smart_enhance))
        grp_exp.vbox.addWidget(self.ft_slider_smart_enhance)
        self.ft_slider_smart_enhance.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_smart_enhance.valueChanged.connect(self._emit_fine_tune_smart_enhance)
        self.ft_slider_smart_enhance.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Smart Enhance")
        )

        self.ft_slider_brightness = self._make_aero_slider(-100, 100, 0)
        grp_exp.vbox.addWidget(self._make_slider_header("Brightness", self.ft_slider_brightness))
        grp_exp.vbox.addWidget(self.ft_slider_brightness)

        self.ft_slider_contrast = self._make_aero_slider(-100, 100, 0)
        grp_exp.vbox.addWidget(self._make_slider_header("Contrast", self.ft_slider_contrast))
        grp_exp.vbox.addWidget(self.ft_slider_contrast)

        self.ft_slider_shadows = self._make_aero_slider(-100, 100, 0)
        grp_exp.vbox.addWidget(self._make_slider_header("Shadows", self.ft_slider_shadows))
        grp_exp.vbox.addWidget(self.ft_slider_shadows)

        self.ft_slider_highlights = self._make_aero_slider(-100, 100, 0)
        grp_exp.vbox.addWidget(self._make_slider_header("Highlights", self.ft_slider_highlights))
        grp_exp.vbox.addWidget(self.ft_slider_highlights)

        # Advanced Exposure Controls (Whites & Blacks)
        self.adv_exposure_ext_widget = QWidget(grp_exp)
        adv_exp_layout = QVBoxLayout(self.adv_exposure_ext_widget)
        adv_exp_layout.setContentsMargins(0, 0, 0, 0)
        adv_exp_layout.setSpacing(5)

        self.ft_slider_whites = self._make_aero_slider(-100, 100, 0)
        adv_exp_layout.addWidget(self._make_slider_header("Whites", self.ft_slider_whites))
        adv_exp_layout.addWidget(self.ft_slider_whites)

        self.ft_slider_blacks = self._make_aero_slider(-100, 100, 0)
        adv_exp_layout.addWidget(self._make_slider_header("Blacks", self.ft_slider_blacks))
        adv_exp_layout.addWidget(self.ft_slider_blacks)

        for s_ext in (self.ft_slider_whites, self.ft_slider_blacks):
            s_ext.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s_ext.valueChanged.connect(self._emit_fine_tune_exposure_ext)
            s_ext.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Adjust Exposure")
            )

        self.ft_slider_structure = self._make_aero_slider(-100, 100, 0)
        adv_exp_layout.addWidget(self._make_slider_header("Structure", self.ft_slider_structure))
        adv_exp_layout.addWidget(self.ft_slider_structure)
        self.ft_slider_structure.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_structure.valueChanged.connect(self._emit_fine_tune_structure)
        self.ft_slider_structure.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Structure")
        )
        grp_exp.vbox.addWidget(self.adv_exposure_ext_widget)

        self.ft_slider_clarity = self._make_aero_slider(-100, 100, 0)
        grp_exp.vbox.addWidget(self._make_slider_header("Clarity", self.ft_slider_clarity))
        grp_exp.vbox.addWidget(self.ft_slider_clarity)

        self.histogram_container = QWidget(grp_exp)
        hist_c_vbox = QVBoxLayout(self.histogram_container)
        hist_c_vbox.setContentsMargins(0, 0, 0, 0)
        hist_c_vbox.setSpacing(2)

        hist_header = self._make_slider_header("Histogram")
        self.lbl_hist_levels = hist_header.findChild(QLabel, "val_lbl")
        if self.lbl_hist_levels:
            self.lbl_hist_levels.setText("0 - 255")
        self.btn_pin_histogram = QPushButton("📌", hist_header)
        self.btn_pin_histogram.setObjectName("FineTuneSubBtn")
        self.btn_pin_histogram.setCheckable(True)
        self.btn_pin_histogram.setFixedSize(22, 18)
        self.btn_pin_histogram.setCursor(Qt.PointingHandCursor)
        self.btn_pin_histogram.setToolTip("Pin Histogram to top of Fine Tune pane")
        self.btn_pin_histogram.toggled.connect(lambda c: self.set_histogram_pinned(c))
        if isinstance(hist_header.layout(), QHBoxLayout):
            hist_header.layout().addWidget(self.btn_pin_histogram)
        hist_c_vbox.addWidget(hist_header)

        self.histogram_widget = HistogramWidget(self.histogram_container)
        self.histogram_widget.points_changed.connect(self._on_histogram_points_changed)
        self.histogram_widget.slider_pressed.connect(self.fine_tune_slider_pressed.emit)
        self.histogram_widget.slider_released.connect(self.fine_tune_slider_released.emit)
        hist_c_vbox.addWidget(self.histogram_widget)
        self._exp_hist_insert_idx = grp_exp.vbox.count()
        grp_exp.vbox.addWidget(self.histogram_container)

        # Advanced Drawer: Tone Curve (Coloured circle channels + taller plot + Point Curve presets & Reset below)
        self.drawer_tone_curve = _CollapsibleDrawer("Tone Curve", grp_exp, expanded=False)
        curve_ch_row = QHBoxLayout()
        curve_ch_row.setSpacing(6)
        curve_ch_row.setContentsMargins(2, 2, 2, 2)
        self._curve_ch_buttons: dict[str, QPushButton] = {}
        ch_tips = {
            "rgb": "RGB Master Tone Curve",
            "r": "Red Channel Tone Curve",
            "g": "Green Channel Tone Curve",
            "b": "Blue Channel Tone Curve",
        }
        for ch_key in ("rgb", "r", "g", "b"):
            b_ch = QPushButton("", self.drawer_tone_curve.body)
            b_ch.setObjectName("CurveCircleBtn")
            b_ch.setCheckable(True)
            b_ch.setChecked(ch_key == "rgb")
            b_ch.setFixedSize(26, 24)
            b_ch.setIcon(self._make_curve_channel_icon(ch_key, is_checked=(ch_key == "rgb")))
            b_ch.setIconSize(QSize(18, 20))
            b_ch.setCursor(Qt.PointingHandCursor)
            b_ch.setToolTip(ch_tips[ch_key])
            b_ch.clicked.connect(lambda _=False, k=ch_key: self._select_curve_channel(k))
            curve_ch_row.addWidget(b_ch)
            self._curve_ch_buttons[ch_key] = b_ch
        curve_ch_row.addStretch(1)
        self.drawer_tone_curve.body_layout.addLayout(curve_ch_row)

        self.tone_curve_widget = _ToneCurveCanvas(self.drawer_tone_curve.body)
        self.histogram_widget.histogram_updated.connect(self.tone_curve_widget.set_histogram_counts)
        self.tone_curve_widget.curve_pressed.connect(self.fine_tune_slider_pressed.emit)
        self.tone_curve_widget.curve_changed.connect(self._emit_fine_tune_curve)
        self.tone_curve_widget.curve_released.connect(
            lambda: self._on_fine_tune_slider_released("Tone Curve")
        )
        self.drawer_tone_curve.body_layout.addWidget(self.tone_curve_widget)

        curve_bot_row = QHBoxLayout()
        curve_bot_row.setSpacing(6)
        curve_bot_row.setContentsMargins(2, 2, 2, 0)
        lbl_pt_curve = QLabel("Point Curve", self.drawer_tone_curve.body)
        lbl_pt_curve.setObjectName("SliderHeaderLabel")
        curve_bot_row.addWidget(lbl_pt_curve)

        self.cmb_curve_preset = QComboBox(self.drawer_tone_curve.body)
        self.cmb_curve_preset.setFixedHeight(22)
        self.cmb_curve_preset.addItem("Linear", "linear")
        self.cmb_curve_preset.addItem("Medium Contrast (S-Curve)", "scurve_med")
        self.cmb_curve_preset.addItem("Strong Contrast (S-Curve)", "scurve_strong")
        self.cmb_curve_preset.setToolTip("Choose a Tone Curve preset")
        self.cmb_curve_preset.currentIndexChanged.connect(self._on_curve_preset_changed)
        curve_bot_row.addWidget(self.cmb_curve_preset, 1)

        self.btn_curve_scurve = QPushButton("S-Curve", self.drawer_tone_curve.body)
        self.btn_curve_scurve.setVisible(False)
        self.btn_curve_scurve.clicked.connect(lambda: self.tone_curve_widget.apply_s_curve_preset())

        self.btn_curve_reset = QPushButton("Reset", self.drawer_tone_curve.body)
        self.btn_curve_reset.setObjectName("FineTuneSubBtn")
        self.btn_curve_reset.setFixedHeight(22)
        self.btn_curve_reset.setMinimumWidth(48)
        self.btn_curve_reset.setCursor(Qt.PointingHandCursor)
        self.btn_curve_reset.clicked.connect(self._on_curve_reset_clicked)
        curve_bot_row.addWidget(self.btn_curve_reset)
        self.drawer_tone_curve.body_layout.addLayout(curve_bot_row)
        grp_exp.vbox.addWidget(self.drawer_tone_curve)

        for s in (
            self.ft_slider_brightness,
            self.ft_slider_contrast,
            self.ft_slider_shadows,
            self.ft_slider_highlights,
            self.ft_slider_clarity,
        ):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_fine_tune_exposure)
            s.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Adjust Exposure")
            )

        vbox.addWidget(grp_exp)

        # Group 2: Adjust colour
        self._grp_color = _FineTuneGroup("Adjust colour", content)
        grp_color = self._grp_color
        self._wb_presets = (
            ("as_shot", "As Shot", 0, 0),
            ("daylight", "Daylight (5500K)", 8, 2),
            ("cloudy", "Cloudy (6500K)", 22, 5),
            ("shade", "Shade (7500K)", 35, 8),
            ("tungsten", "Tungsten (2850K)", -42, -4),
            ("fluorescent", "Fluorescent (4000K)", -18, 18),
            ("flash", "Flash (5500K)", 12, 3),
            ("custom", "Custom", None, None),
        )
        wb_row = QHBoxLayout()
        wb_row.setContentsMargins(0, 0, 0, 2)
        wb_row.setSpacing(4)
        lbl_wb = QLabel("White Balance:", grp_color)
        lbl_wb.setObjectName("SliderHeaderLabel")
        wb_row.addWidget(lbl_wb)
        self.cmb_wb_preset = QComboBox(grp_color)
        self.cmb_wb_preset.setFixedHeight(22)
        for wb_key, wb_lbl, _t, _ti in self._wb_presets:
            self.cmb_wb_preset.addItem(wb_lbl, wb_key)
        self.cmb_wb_preset.setToolTip("White Balance lighting preset (As Shot, Daylight, Cloudy, Shade, Tungsten, Fluorescent, Flash)")
        self.cmb_wb_preset.currentIndexChanged.connect(self._on_wb_preset_changed)
        wb_row.addWidget(self.cmb_wb_preset, 1)

        self.btn_wb_eyedropper = QPushButton(grp_color)
        self.btn_wb_eyedropper.setObjectName("FineTuneActionBtn")
        self.btn_wb_eyedropper.setCheckable(True)
        self.btn_wb_eyedropper.setFixedSize(26, 22)
        self.btn_wb_eyedropper.setIcon(make_wlpg_icon("eyedropper", 15))
        self.btn_wb_eyedropper.setIconSize(QSize(15, 15))
        self.btn_wb_eyedropper.setCursor(Qt.PointingHandCursor)
        self.btn_wb_eyedropper.setToolTip(
            "White Balance Eyedropper\nClick any neutral gray or white area on the photo to auto-balance Temperature & Tint"
        )
        self.btn_wb_eyedropper.toggled.connect(self.wb_eyedropper_toggled.emit)
        wb_row.addWidget(self.btn_wb_eyedropper)
        self.wb_picker_row_widget = QWidget(grp_color)
        self.wb_picker_row_widget.setLayout(wb_row)
        grp_color.vbox.addWidget(self.wb_picker_row_widget)

        self.ft_slider_temp = self._make_aero_slider(-100, 100, 0)
        self.ft_slider_temp.set_track_gradient([(0.0, "#4B8BF5"), (0.5, "#E2E8F0"), (1.0, "#F5A623")])
        grp_color.vbox.addWidget(self._make_slider_header("Colour temperature", self.ft_slider_temp))
        grp_color.vbox.addWidget(self.ft_slider_temp)

        self.ft_slider_tint = self._make_aero_slider(-100, 100, 0)
        self.ft_slider_tint.set_track_gradient([(0.0, "#34C759"), (0.5, "#E2E8F0"), (1.0, "#D946EF")])
        grp_color.vbox.addWidget(self._make_slider_header("Tint", self.ft_slider_tint))
        grp_color.vbox.addWidget(self.ft_slider_tint)

        self.ft_slider_sat = self._make_aero_slider(-100, 100, 0)
        self.ft_slider_sat.set_track_gradient([(0.0, "#8E9AAF"), (0.45, "#CBD5E1"), (0.75, "#F97316"), (1.0, "#EC4899")])
        grp_color.vbox.addWidget(self._make_slider_header("Saturation", self.ft_slider_sat))
        grp_color.vbox.addWidget(self.ft_slider_sat)

        self.ft_slider_dehaze = self._make_aero_slider(-100, 100, 0)
        grp_color.vbox.addWidget(self._make_slider_header("Dehaze", self.ft_slider_dehaze))
        grp_color.vbox.addWidget(self.ft_slider_dehaze)

        for s in (self.ft_slider_temp, self.ft_slider_tint, self.ft_slider_sat, self.ft_slider_dehaze):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_fine_tune_color)
            s.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Adjust Color")
            )

        # Advanced Drawer: 8-Band Color Mixer (HSL)
        from src.imaging.recipe_constants import HSL_COLOR_BANDS

        self.drawer_color_mixer = _CollapsibleDrawer("Colour Mixer (HSL)", grp_color, expanded=False)
        hsl_tab_row = QHBoxLayout()
        hsl_tab_row.setSpacing(3)
        self._hsl_mode: str = "sat"
        self._hsl_hue_vals: dict[str, int] = {k: 0 for k, _, _, _ in HSL_COLOR_BANDS}
        self._hsl_sat_vals: dict[str, int] = {k: 0 for k, _, _, _ in HSL_COLOR_BANDS}
        self._hsl_lum_vals: dict[str, int] = {k: 0 for k, _, _, _ in HSL_COLOR_BANDS}
        self._hsl_tab_buttons: dict[str, QPushButton] = {}
        for m_key, m_lbl in (("hue", "Hue"), ("sat", "Saturation"), ("lum", "Luminance")):
            bt = QPushButton(m_lbl, self.drawer_color_mixer.body)
            bt.setObjectName("FineTuneSubBtn")
            bt.setCheckable(True)
            bt.setChecked(m_key == "sat")
            bt.setFixedHeight(20)
            bt.setMinimumWidth(38 if m_key == "hue" else 64)
            bt.setCursor(Qt.PointingHandCursor)
            bt.clicked.connect(lambda _=False, k=m_key: self._select_hsl_mode(k))
            hsl_tab_row.addWidget(bt)
            self._hsl_tab_buttons[m_key] = bt
        hsl_tab_row.addStretch(1)
        self.btn_hsl_reset = QPushButton("Reset", self.drawer_color_mixer.body)
        self.btn_hsl_reset.setObjectName("FineTuneSubBtn")
        self.btn_hsl_reset.setFixedHeight(20)
        self.btn_hsl_reset.setMinimumWidth(44)
        self.btn_hsl_reset.setCursor(Qt.PointingHandCursor)
        self.btn_hsl_reset.clicked.connect(self._reset_hsl_sliders)
        hsl_tab_row.addWidget(self.btn_hsl_reset)
        self.drawer_color_mixer.body_layout.addLayout(hsl_tab_row)

        self._hsl_sliders: dict[str, _AeroFineTuneSlider] = {}
        for band_key, band_name, _, hex_col in HSL_COLOR_BANDS:
            sl = self._make_aero_slider(-100, 100, 0)
            hdr = self._make_slider_header(f"● {band_name}", sl)
            lbl_hdr = hdr.findChild(QLabel, "SliderHeaderLabel")
            if lbl_hdr is not None:
                lbl_hdr.setStyleSheet(f"color: {hex_col}; font-weight: 600;")
            sl.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            sl.valueChanged.connect(lambda val, bk=band_key: self._on_hsl_slider_changed(bk, val))
            sl.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Color Mixer (HSL)")
            )
            self.drawer_color_mixer.body_layout.addWidget(hdr)
            self.drawer_color_mixer.body_layout.addWidget(sl)
            self._hsl_sliders[band_key] = sl
        self._update_hsl_slider_gradients()
        grp_color.vbox.addWidget(self.drawer_color_mixer)

        vbox.addWidget(grp_color)

        # Group 3: Straighten photo
        self._grp_str = _FineTuneGroup("Straighten photo", content)
        grp_str = self._grp_str
        str_row = QHBoxLayout()
        str_row.setSpacing(6)
        self.btn_auto_straighten = QPushButton("Auto straighten", grp_str)
        self.btn_auto_straighten.setObjectName("FineTuneActionBtn")
        self.btn_auto_straighten.setFixedHeight(22)
        self.btn_auto_straighten.setCursor(Qt.PointingHandCursor)
        self.btn_auto_straighten.clicked.connect(self.auto_straighten_requested.emit)
        str_row.addWidget(self.btn_auto_straighten)

        self.btn_draw_straighten = QPushButton("", grp_str)
        self.btn_draw_straighten.setObjectName("FineTuneActionBtn")
        self.btn_draw_straighten.setIcon(make_wlpg_icon("line_straighten", 14))
        self.btn_draw_straighten.setIconSize(QSize(14, 14))
        self.btn_draw_straighten.setFixedSize(26, 22)
        self.btn_draw_straighten.setCursor(Qt.PointingHandCursor)
        self.btn_draw_straighten.setToolTip("Straighten the image by drawing a line on it")
        self.btn_draw_straighten.clicked.connect(self.draw_line_straighten_requested.emit)
        str_row.addWidget(self.btn_draw_straighten)

        str_row.addStretch(1)
        grp_str.vbox.addLayout(str_row)

        self.ft_slider_straighten = self._make_aero_slider(-15, 15, 0)
        self.ft_slider_straighten.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_straighten.valueChanged.connect(self._emit_fine_tune_straighten)
        self.ft_slider_straighten.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Straighten Photo")
        )
        grp_str.vbox.addWidget(self._make_slider_header("Angle", self.ft_slider_straighten, unit="°"))
        grp_str.vbox.addWidget(self.ft_slider_straighten)
        vbox.addWidget(grp_str)

        # Group 4: Adjust detail (Reduce noise first, Sharpen second; each with its Advanced controls directly beneath)
        self._grp_det = _FineTuneGroup("Adjust detail", content)
        grp_det = self._grp_det

        self.ft_slider_denoise = self._make_aero_slider(0, 100, 0)
        grp_det.vbox.addWidget(self._make_slider_header("Reduce noise", self.ft_slider_denoise))
        grp_det.vbox.addWidget(self.ft_slider_denoise)
        self.ft_slider_denoise.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_denoise.valueChanged.connect(self._emit_fine_tune_detail)
        self.ft_slider_denoise.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Adjust Detail")
        )

        # Advanced Noise Reduction Controls (directly below Reduce noise)
        self.adv_denoise_ext_widget = QWidget(grp_det)
        adv_dn_layout = QVBoxLayout(self.adv_denoise_ext_widget)
        adv_dn_layout.setContentsMargins(0, 2, 0, 0)
        adv_dn_layout.setSpacing(5)

        self.ft_slider_denoise_chroma = self._make_aero_slider(0, 100, 0)
        adv_dn_layout.addWidget(self._make_slider_header("Colour noise", self.ft_slider_denoise_chroma))
        adv_dn_layout.addWidget(self.ft_slider_denoise_chroma)
        self.ft_slider_denoise_chroma.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_denoise_chroma.valueChanged.connect(self._emit_fine_tune_detail_ext)
        self.ft_slider_denoise_chroma.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Color Noise Reduction")
        )

        self.ft_slider_denoise_detail = self._make_aero_slider(0, 100, 50)
        self.ft_slider_denoise_detail.setValue(50)
        self.ft_slider_denoise_detail.setEnabled(False)
        adv_dn_layout.addWidget(self._make_slider_header("Detail preservation", self.ft_slider_denoise_detail))
        adv_dn_layout.addWidget(self.ft_slider_denoise_detail)
        self.ft_slider_denoise_detail.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_denoise_detail.valueChanged.connect(self._emit_fine_tune_detail_ext)
        self.ft_slider_denoise_detail.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Denoise Detail")
        )
        grp_det.vbox.addWidget(self.adv_denoise_ext_widget)

        self.ft_slider_sharpen = self._make_aero_slider(0, 100, 0)
        grp_det.vbox.addWidget(self._make_slider_header("Sharpen", self.ft_slider_sharpen))
        grp_det.vbox.addWidget(self.ft_slider_sharpen)
        self.ft_slider_sharpen.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_sharpen.valueChanged.connect(self._emit_fine_tune_detail)
        self.ft_slider_sharpen.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Adjust Detail")
        )

        # Advanced Sharpen Controls (directly below Sharpen)
        self.adv_detail_ext_widget = QWidget(grp_det)
        adv_det_layout = QVBoxLayout(self.adv_detail_ext_widget)
        adv_det_layout.setContentsMargins(0, 2, 0, 0)
        adv_det_layout.setSpacing(5)

        self.ft_slider_sharpen_radius = self._make_aero_slider(0, 100, 25)
        adv_det_layout.addWidget(self._make_slider_header("Sharpen radius", self.ft_slider_sharpen_radius))
        adv_det_layout.addWidget(self.ft_slider_sharpen_radius)
        self.ft_slider_sharpen_radius.setEnabled(False)
        self.ft_slider_sharpen_radius.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_sharpen_radius.valueChanged.connect(self._emit_fine_tune_detail_ext)
        self.ft_slider_sharpen_radius.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Sharpen Radius")
        )

        self.ft_slider_sharpen_masking = self._make_aero_slider(0, 100, 0)
        adv_det_layout.addWidget(self._make_slider_header("Sharpen masking", self.ft_slider_sharpen_masking))
        adv_det_layout.addWidget(self.ft_slider_sharpen_masking)
        self.ft_slider_sharpen_masking.setEnabled(False)
        self.ft_slider_sharpen_masking.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_sharpen_masking.valueChanged.connect(self._emit_fine_tune_detail_ext)
        self.ft_slider_sharpen_masking.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Sharpen Masking")
        )

        self.ft_slider_defringe = self._make_aero_slider(0, 100, 0)
        adv_det_layout.addWidget(self._make_slider_header("Axial defringe", self.ft_slider_defringe))
        adv_det_layout.addWidget(self.ft_slider_defringe)
        self.ft_slider_defringe.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_defringe.valueChanged.connect(self._emit_fine_tune_detail_ext)
        self.ft_slider_defringe.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Axial Defringe")
        )
        grp_det.vbox.addWidget(self.adv_detail_ext_widget)

        vbox.addWidget(grp_det)

        # Group 5: Vignette & Grain (Effects)
        self._grp_optics = _FineTuneGroup("Vignette & optics", content)
        grp_optics = self._grp_optics
        self.ft_slider_vignette = self._make_aero_slider(-100, 100, 0)
        grp_optics.vbox.addWidget(self._make_slider_header("Vignette", self.ft_slider_vignette))
        grp_optics.vbox.addWidget(self.ft_slider_vignette)

        self.ft_slider_vignette.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_vignette.valueChanged.connect(self._emit_fine_tune_optics)
        self.ft_slider_vignette.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Adjust Vignette")
        )

        # Advanced Effects Controls: Vignette Feather + Film Grain
        self.adv_optics_ext_widget = QWidget(grp_optics)
        adv_opt_layout = QVBoxLayout(self.adv_optics_ext_widget)
        adv_opt_layout.setContentsMargins(0, 2, 0, 0)
        adv_opt_layout.setSpacing(5)

        self.ft_slider_vignette_feather = self._make_aero_slider(0, 100, 50)
        self.ft_slider_vignette_feather.setValue(50)
        self.ft_slider_vignette_feather.setEnabled(False)
        adv_opt_layout.addWidget(self._make_slider_header("Vignette feather", self.ft_slider_vignette_feather))
        adv_opt_layout.addWidget(self.ft_slider_vignette_feather)

        self.ft_slider_grain_amount = self._make_aero_slider(0, 100, 0)
        adv_opt_layout.addWidget(self._make_slider_header("Film grain", self.ft_slider_grain_amount))
        adv_opt_layout.addWidget(self.ft_slider_grain_amount)

        self.ft_slider_grain_size = self._make_aero_slider(0, 100, 25)
        self.ft_slider_grain_size.setValue(25)
        self.ft_slider_grain_size.setEnabled(False)
        adv_opt_layout.addWidget(self._make_slider_header("Grain size", self.ft_slider_grain_size))
        adv_opt_layout.addWidget(self.ft_slider_grain_size)

        self.ft_slider_vignette_feather.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.ft_slider_vignette_feather.valueChanged.connect(self._emit_fine_tune_optics)
        self.ft_slider_vignette_feather.sliderReleased.connect(
            lambda: self._on_fine_tune_slider_released("Adjust Vignette Feather")
        )

        for s in (self.ft_slider_grain_amount, self.ft_slider_grain_size):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_fine_tune_detail_ext)
            s.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Film Grain")
            )

        self.ft_slider_orton_glow = self._make_aero_slider(0, 100, 0)
        adv_opt_layout.addWidget(self._make_slider_header("Orton glow", self.ft_slider_orton_glow))
        adv_opt_layout.addWidget(self.ft_slider_orton_glow)

        self.ft_slider_golden_hour = self._make_aero_slider(0, 100, 0)
        self.ft_slider_golden_hour.set_track_gradient([(0.0, "#CBD5E1"), (0.5, "#FBBF24"), (1.0, "#EA580C")])
        adv_opt_layout.addWidget(self._make_slider_header("Golden hour", self.ft_slider_golden_hour))
        adv_opt_layout.addWidget(self.ft_slider_golden_hour)

        for s_glow in (self.ft_slider_orton_glow, self.ft_slider_golden_hour):
            s_glow.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s_glow.valueChanged.connect(self._emit_fine_tune_optics)
            s_glow.sliderReleased.connect(
                lambda: self._on_fine_tune_slider_released("Atmospheric Glow")
            )
        grp_optics.vbox.addWidget(self.adv_optics_ext_widget)

        vbox.addWidget(grp_optics)

        # Bottom Actions: Segmented Compare | Split View bar + subtle full-width Reset
        action_bar = QVBoxLayout()
        action_bar.setSpacing(6)
        action_bar.setContentsMargins(0, 8, 0, 4)

        cmp_bar = QFrame(content)
        cmp_bar.setObjectName("FineTuneCompareBar")
        cmp_lay = QHBoxLayout(cmp_bar)
        cmp_lay.setContentsMargins(0, 0, 0, 0)
        cmp_lay.setSpacing(0)

        self.btn_hold_compare = QPushButton("Compare (B)", cmp_bar)
        self.btn_hold_compare.setObjectName("FineTuneCompareSegLeft")
        self.btn_hold_compare.setFixedHeight(28)
        self.btn_hold_compare.setCursor(Qt.PointingHandCursor)
        self.btn_hold_compare.setToolTip("Click and hold (or hold B) to peek at the original unedited photo")
        self.btn_hold_compare.pressed.connect(self.compare_started.emit)
        self.btn_hold_compare.released.connect(self.compare_ended.emit)
        cmp_lay.addWidget(self.btn_hold_compare, 1)

        self.btn_split_compare = QPushButton("Split View (Y)", cmp_bar)
        self.btn_split_compare.setObjectName("FineTuneCompareSegRight")
        self.btn_split_compare.setIcon(make_wlpg_icon("compare", 13))
        self.btn_split_compare.setIconSize(QSize(13, 13))
        self.btn_split_compare.setCheckable(True)
        self.btn_split_compare.setFixedHeight(28)
        self.btn_split_compare.setCursor(Qt.PointingHandCursor)
        self.btn_split_compare.setToolTip("Toggle interactive before/after split curtain on canvas (Y)")
        self.btn_split_compare.toggled.connect(self.split_compare_toggled.emit)
        cmp_lay.addWidget(self.btn_split_compare, 1)
        action_bar.addWidget(cmp_bar)

        self.btn_reset_default = QPushButton("Reset all adjustments", content)
        self.btn_reset_default.setObjectName("FineTuneResetLinkBtn")
        self.btn_reset_default.setIcon(make_wlpg_icon("restore", 13))
        self.btn_reset_default.setIconSize(QSize(13, 13))
        self.btn_reset_default.setFixedHeight(26)
        self.btn_reset_default.setCursor(Qt.PointingHandCursor)
        self.btn_reset_default.setToolTip("Reset all adjustments and levels back to default")
        self.btn_reset_default.clicked.connect(self.reset_all_adjustments)
        action_bar.addWidget(self.btn_reset_default)

        vbox.addLayout(action_bar)
        vbox.addStretch(1)

        scroll.setWidget(content)

        # Initialize Basic | Advanced visibility from persisted QSettings (default Basic)
        try:
            from PySide6.QtCore import QSettings

            qs = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
            saved_adv = bool(qs.value("ui/fine_tune_advanced", False, type=bool))
            saved_pin = bool(qs.value("ui/fine_tune_pin_histogram", True, type=bool))
        except Exception:
            saved_adv = False
            saved_pin = True
        self._histogram_pinned = saved_pin
        if hasattr(self, "btn_pin_histogram"):
            self.btn_pin_histogram.blockSignals(True)
            self.btn_pin_histogram.setChecked(saved_pin)
            self.btn_pin_histogram.blockSignals(False)
        self.set_fine_tune_advanced_mode(saved_adv, persist=False)

        self._apply_fine_tune_tooltips()
        return page_wrap

    def set_split_compare_checked(self, active: bool) -> None:
        """Keep Fine Tune and Depth & Light Split View buttons synced with SingleMediaViewer."""
        self._pending_split_compare = bool(active)
        for attr in ("btn_split_compare", "btn_dl_split_compare"):
            btn = getattr(self, attr, None)
            if btn is not None and btn.isChecked() != bool(active):
                btn.blockSignals(True)
                btn.setChecked(bool(active))
                btn.blockSignals(False)

    def _apply_fine_tune_tooltips(self) -> None:
        tips = {
            "btn_ft_basic": "Basic Mode: clean, classic exposure, color, detail, and luminance histogram controls",
            "btn_ft_advanced": "Advanced Mode: unlocks RGB histogram, Tone Curve, WB Eyedropper, HSL Color Mixer, Film Grain, and Regional Masking",
            "cmb_look_profile": "Choose a non-destructive color Look Profile or custom .cube 3D LUT",
            "btn_import_cube_lut": "Import a custom .cube 3D LUT file",
            "ft_slider_look_amount": "Blend strength (0–200%) of the active Look Profile or .cube LUT",
            "cmb_wb_preset": "White Balance lighting preset (As Shot, Daylight, Cloudy, Shade, Tungsten, Fluorescent, Flash)",
            "histogram_widget": "Live tonal histogram — drag the bottom black/white point triangles to clip shadows or highlights",
            "tone_curve_widget": "Click to add control points, drag to shape tone response, right-click a point to remove it",
            "drawer_tone_curve": "Expand to shape contrast and color channels with a Tone Curve or 1-click S-Curve preset",
            "drawer_color_mixer": "Expand to adjust Hue, Saturation, and Luminance across 8 individual color bands",
            "ft_slider_smart_enhance": "One-slider adaptive enhance: balances shadows, midtone contrast, and vibrance automatically",
            "ft_slider_brightness": "Exposure: brighten or darken the photo with filmic highlight roll-off (double-click to reset)",
            "ft_slider_contrast": "Contrast: expand or soften tonal separation between shadows and highlights",
            "ft_slider_shadows": "Shadows: recover detail in dark areas without washing out blacks",
            "ft_slider_highlights": "Highlights: pull back bright skies and specular areas to recover detail",
            "ft_slider_whites": "Whites: set the upper white point brightness",
            "ft_slider_blacks": "Blacks: deepen or lift the darkest shadow tones",
            "ft_slider_clarity": "Clarity: boost midtone local contrast for crisp texture and punch",
            "ft_slider_structure": "Structure: enhance architectural and landscape micro-detail while protecting skin tones and skies",
            "ft_slider_temp": "Color temperature: shift white balance cooler (blue) or warmer (amber)",
            "ft_slider_tint": "Tint: fine-tune green vs. magenta white balance cast",
            "ft_slider_sat": "Saturation: boost color richness while protecting natural skin tones",
            "ft_slider_dehaze": "Dehaze: cut through atmospheric haze, fog, and low-contrast veil",
            "ft_slider_straighten": "Straighten angle (-15° to +15°) with automatic edge-free crop",
            "btn_auto_straighten": "Automatically detect the horizon or dominant lines and straighten the photo",
            "ft_slider_sharpen": "Sharpen: enhance fine edge crispness in luminance",
            "ft_slider_sharpen_radius": "Sharpen radius: adjust edge halo width (small for fine detail, larger for soft lenses)",
            "ft_slider_sharpen_masking": "Sharpen masking: restrict sharpening to real edges so smooth skies stay noise-free",
            "ft_slider_denoise": "Reduce noise: smooth luminance grain while preserving sharp edges",
            "ft_slider_denoise_detail": "Detail preservation: keep fine textures crisp while denoising flat areas",
            "ft_slider_defringe": "Axial defringe: suppress purple and green chromatic aberration fringes along high-contrast edges",
            "ft_slider_denoise_chroma": "Color noise: remove red/green/blue chroma blotches from high-ISO shots",
            "ft_slider_vignette": "Vignette: darken or lighten photo corners to draw focus to the center",
            "ft_slider_vignette_feather": "Vignette feather: control how softly the vignette fades toward the center",
            "ft_slider_grain_amount": "Film grain: add organic analog film texture",
            "ft_slider_grain_size": "Grain size: adjust film grain particle coarseness",
            "ft_slider_orton_glow": "Orton glow: add dreamy highlight bloom and soft contrast",
            "ft_slider_golden_hour": "Golden hour: bathe highlights and midtones in warm sunset light",
            "btn_hold_compare": "Click and hold to compare with the original unedited photo (\\)",
            "btn_reset_default": "Reset all Fine Tune adjustments back to their defaults",
        }
        for attr, tip in tips.items():
            w = getattr(self, attr, None)
            if w is not None:
                w.setToolTip(tip)

    def is_fine_tune_advanced_mode(self) -> bool:
        return bool(getattr(self, "_fine_tune_advanced_mode", False))

    def set_fine_tune_advanced_mode(self, enabled: bool, persist: bool = True) -> None:
        adv = bool(enabled)
        self._fine_tune_advanced_mode = adv
        if hasattr(self, "btn_ft_basic"):
            self.btn_ft_basic.blockSignals(True)
            self.btn_ft_basic.setChecked(not adv)
            self.btn_ft_basic.blockSignals(False)
        if hasattr(self, "btn_ft_advanced"):
            self.btn_ft_advanced.blockSignals(True)
            self.btn_ft_advanced.setChecked(adv)
            self.btn_ft_advanced.blockSignals(False)
        if hasattr(self, "histogram_widget"):
            self.histogram_widget.set_rgb_mode(adv)
        for attr in (
            "_grp_mask",
            "btn_import_cube_lut",
            "adv_exposure_ext_widget",
            "drawer_tone_curve",
            "wb_picker_row_widget",
            "drawer_color_mixer",
            "adv_denoise_ext_widget",
            "adv_detail_ext_widget",
            "adv_optics_ext_widget",
        ):
            w = getattr(self, attr, None)
            if w is not None:
                w.setVisible(adv)
        if hasattr(self, "_grp_optics"):
            self._grp_optics.set_title("Vignette & grain" if adv else "Vignette & optics")
        for grp in ("_grp_mask", "_grp_presets", "_grp_exp", "_grp_color", "_grp_str", "_grp_det", "_grp_optics"):
            g = getattr(self, grp, None)
            if g is not None:
                g.set_collapsible(adv)
        if hasattr(self, "btn_pin_histogram"):
            self.btn_pin_histogram.setVisible(adv)
        self._apply_histogram_pin_state()
        if adv:
            if hasattr(self, "_grp_str") and abs(self.ft_slider_straighten.value()) == 0:
                self._grp_str.set_expanded(False)
            if hasattr(self, "_grp_det") and (
                self.ft_slider_sharpen.value() == 0
                and self.ft_slider_denoise.value() == 0
                and self.ft_slider_denoise_chroma.value() == 0
            ):
                self._grp_det.set_expanded(False)
        else:
            self.clear_mask_editing_session()
        if not adv and hasattr(self, "btn_wb_eyedropper") and self.btn_wb_eyedropper.isChecked():
            self.btn_wb_eyedropper.setChecked(False)
        if persist:
            try:
                from PySide6.QtCore import QSettings

                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/fine_tune_advanced", adv)
            except Exception:
                pass

    def set_histogram_pinned(self, pinned: bool, persist: bool = True) -> None:
        self._histogram_pinned = bool(pinned)
        if hasattr(self, "btn_pin_histogram"):
            self.btn_pin_histogram.blockSignals(True)
            self.btn_pin_histogram.setChecked(self._histogram_pinned)
            self.btn_pin_histogram.blockSignals(False)
        self._apply_histogram_pin_state()
        if persist:
            try:
                from PySide6.QtCore import QSettings

                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(
                    "ui/fine_tune_pin_histogram", self._histogram_pinned
                )
            except Exception:
                pass

    def _apply_histogram_pin_state(self) -> None:
        if not hasattr(self, "histogram_container") or not hasattr(self, "ft_pinned_hist_slot"):
            return
        should_pin = bool(getattr(self, "_fine_tune_advanced_mode", False)) and bool(
            getattr(self, "_histogram_pinned", True)
        )
        if should_pin:
            if self.histogram_container.parentWidget() is not self.ft_pinned_hist_slot:
                self._pinned_hist_layout.addWidget(self.histogram_container)
            self.ft_pinned_hist_slot.setVisible(True)
        else:
            self.ft_pinned_hist_slot.setVisible(False)
            if hasattr(self, "_grp_exp") and self.histogram_container.parentWidget() is not self._grp_exp:
                idx = getattr(self, "_exp_hist_insert_idx", -1)
                if 0 <= idx <= self._grp_exp.vbox.count():
                    self._grp_exp.vbox.insertWidget(idx, self.histogram_container)
                else:
                    self._grp_exp.vbox.addWidget(self.histogram_container)

    def _on_mask_invert_clicked(self) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        if reg == "whole":
            self.set_active_region_scope("custom")
            reg = "custom"
        self._set_mask_preview_visible(True)
        self.region_mask_invert_requested.emit(reg)

    def _capture_active_region_sliders(self) -> dict[str, Any]:
        curves = self.tone_curve_widget.get_curves() if hasattr(self, "tone_curve_widget") else {}
        return {
            "brightness": int(self.ft_slider_brightness.value()),
            "contrast": int(self.ft_slider_contrast.value()),
            "shadows": int(self.ft_slider_shadows.value()),
            "highlights": int(self.ft_slider_highlights.value()),
            "whites": int(self.ft_slider_whites.value()) if hasattr(self, "ft_slider_whites") else 0,
            "blacks": int(self.ft_slider_blacks.value()) if hasattr(self, "ft_slider_blacks") else 0,
            "clarity": int(self.ft_slider_clarity.value()),
            "structure": int(self.ft_slider_structure.value()) if hasattr(self, "ft_slider_structure") else 0,
            "temperature": int(self.ft_slider_temp.value()),
            "tint": int(self.ft_slider_tint.value()),
            "saturation": int(self.ft_slider_sat.value()),
            "dehaze": int(self.ft_slider_dehaze.value()),
            "curve_rgb": [tuple(p) for p in curves.get("rgb", [(0.0, 0.0), (1.0, 1.0)])],
            "curve_r": [tuple(p) for p in curves.get("r", [(0.0, 0.0), (1.0, 1.0)])],
            "curve_g": [tuple(p) for p in curves.get("g", [(0.0, 0.0), (1.0, 1.0)])],
            "curve_b": [tuple(p) for p in curves.get("b", [(0.0, 0.0), (1.0, 1.0)])],
        }

    def _load_region_dict_into_sliders(self, data: dict[str, Any]) -> None:
        self._updating_ui = True
        try:
            self.ft_slider_brightness.setValue(int(round(data.get("brightness", 0))))
            self.ft_slider_contrast.setValue(int(round(data.get("contrast", 0))))
            self.ft_slider_shadows.setValue(int(round(data.get("shadows", 0))))
            self.ft_slider_highlights.setValue(int(round(data.get("highlights", 0))))
            if hasattr(self, "ft_slider_whites"):
                self.ft_slider_whites.setValue(int(round(data.get("whites", 0))))
            if hasattr(self, "ft_slider_blacks"):
                self.ft_slider_blacks.setValue(int(round(data.get("blacks", 0))))
            self.ft_slider_clarity.setValue(int(round(data.get("clarity", 0))))
            if hasattr(self, "ft_slider_structure"):
                self.ft_slider_structure.setValue(int(round(data.get("structure", 0))))
            self.ft_slider_temp.setValue(int(round(data.get("temperature", 0))))
            self.ft_slider_tint.setValue(int(round(data.get("tint", 0))))
            self.ft_slider_sat.setValue(int(round(data.get("saturation", 0))))
            self.ft_slider_dehaze.setValue(int(round(data.get("dehaze", 0))))
            if hasattr(self, "tone_curve_widget"):
                self.tone_curve_widget.set_curves(
                    {
                        "rgb": [tuple(p) for p in data.get("curve_rgb", [(0.0, 0.0), (1.0, 1.0)])],
                        "r": [tuple(p) for p in data.get("curve_r", [(0.0, 0.0), (1.0, 1.0)])],
                        "g": [tuple(p) for p in data.get("curve_g", [(0.0, 0.0), (1.0, 1.0)])],
                        "b": [tuple(p) for p in data.get("curve_b", [(0.0, 0.0), (1.0, 1.0)])],
                    }
                )
            self._sync_wb_preset_combo()
            self._update_drawer_indicators()
        finally:
            self._updating_ui = False

    def set_active_region_scope(self, region: str) -> None:
        reg = region if region in ("whole", "subject", "background", "sky", "custom") else "whole"
        prev = getattr(self, "_active_region_scope", "whole")
        if prev != reg:
            if prev == "whole":
                self._global_region_mirror = self._capture_active_region_sliders()
            else:
                self._region_edits[prev] = self._capture_active_region_sliders()
            self._active_region_scope = reg
            if reg == "whole":
                self._load_region_dict_into_sliders(self._global_region_mirror)
            else:
                self._load_region_dict_into_sliders(self._region_edits.get(reg, {}))

        for rk, btn in getattr(self, "_region_scope_buttons", {}).items():
            btn.blockSignals(True)
            btn.setChecked(rk == reg)
            btn.blockSignals(False)

        is_sub = reg != "whole"
        if is_sub:
            self._last_preview_region = reg
        if hasattr(self, "btn_mask_show") and hasattr(self, "btn_mask_hide"):
            self.btn_mask_show.setEnabled(True)
            self.btn_mask_hide.setEnabled(True)
            if prev == "whole" and is_sub:
                # Clicking a specific region (e.g. Sky/Subject/Bg) toggles Show mask on automatically
                self._set_mask_preview_visible(True)
            elif self.btn_mask_show.isChecked():
                preview_reg = reg if is_sub else getattr(self, "_last_preview_region", "subject")
                self.region_mask_preview_toggled.emit(preview_reg)
        if hasattr(self, "region_brush_row_widget"):
            self.region_brush_row_widget.setVisible(is_sub)
            if not is_sub:
                self._clear_region_brush_buttons()
                self.region_brush_mode_changed.emit("", "", self.slider_region_brush_size.value(), True)
            else:
                mode = self._active_region_brush_mode()
                if reg == "custom" and not mode:
                    self.btn_region_paint.blockSignals(True)
                    self.btn_region_paint.setChecked(True)
                    self.btn_region_paint.blockSignals(False)
                    self._set_mask_preview_visible(True)
                    mode = "paint"
                if mode:
                    self.region_brush_mode_changed.emit(reg, mode, self.slider_region_brush_size.value(), True)
        if hasattr(self, "ft_slider_smart_enhance"):
            self.ft_slider_smart_enhance.setEnabled(not is_sub)
        if hasattr(self, "histogram_widget"):
            self.histogram_widget.set_handles_enabled(not is_sub)
        if hasattr(self, "drawer_color_mixer"):
            self.drawer_color_mixer.setEnabled(not is_sub)
        self._refresh_region_indicators()
        self.region_scope_changed.emit(reg)

    def _active_region_brush_mode(self) -> str:
        if hasattr(self, "btn_region_paint") and self.btn_region_paint.isChecked():
            return "paint"
        if hasattr(self, "btn_region_erase") and self.btn_region_erase.isChecked():
            return "erase"
        return ""

    def _set_mask_preview_visible(self, visible: bool) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        vis = bool(visible)
        preview_reg = reg if reg != "whole" else getattr(self, "_last_preview_region", "subject")
        if hasattr(self, "btn_mask_show") and hasattr(self, "btn_mask_hide"):
            self.btn_mask_show.blockSignals(True)
            self.btn_mask_hide.blockSignals(True)
            self.btn_mask_show.setChecked(vis)
            self.btn_mask_hide.setChecked(not vis)
            self.btn_mask_show.blockSignals(False)
            self.btn_mask_hide.blockSignals(False)
        self.region_mask_preview_toggled.emit(preview_reg if vis else "")

    @staticmethod
    def _make_mask_fill_icon(filled: bool, size: int = 16) -> QIcon:
        """Draw a dotted circle icon; filled red when active, hollow dotted circle when off."""
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor("#E13860") if filled else QColor("#475569"), 1.6, Qt.DotLine)
        p.setPen(pen)
        p.setBrush(QColor(225, 56, 96, 170) if filled else Qt.NoBrush)
        p.drawEllipse(QRectF(2.5, 2.5, size - 5.0, size - 5.0))
        p.end()
        return QIcon(pm)

    def _on_mask_fill_toggled(self, checked: bool) -> None:
        if hasattr(self, "btn_mask_fill"):
            self.btn_mask_fill.setIcon(self._make_mask_fill_icon(bool(checked), 16))
        self.region_mask_fill_toggled.emit(bool(checked))

    def _on_brush_tool_clicked(self, *, smart: bool, checked: bool) -> None:
        if not checked:
            self._clear_region_brush_buttons()
            self.region_brush_mode_changed.emit("", "", self.slider_region_brush_size.value(), smart)
            return
        if hasattr(self, "btn_brush_normal") and hasattr(self, "btn_brush_smart"):
            self.btn_brush_normal.blockSignals(True)
            self.btn_brush_smart.blockSignals(True)
            self.btn_brush_normal.setChecked(not smart)
            self.btn_brush_smart.setChecked(smart)
            self.btn_brush_normal.blockSignals(False)
            self.btn_brush_smart.blockSignals(False)
        if getattr(self, "_active_region_scope", "whole") == "whole":
            self.set_active_region_scope("custom")
            return
        if not self._active_region_brush_mode():
            self.btn_region_paint.blockSignals(True)
            self.btn_region_paint.setChecked(True)
            self.btn_region_paint.blockSignals(False)
        self._set_mask_preview_visible(True)
        self.region_brush_mode_changed.emit(
            self._active_region_scope,
            self._active_region_brush_mode() or "paint",
            self.slider_region_brush_size.value(),
            smart,
        )

    def _clear_region_brush_buttons(self) -> None:
        for attr in ("btn_region_paint", "btn_region_erase", "btn_brush_normal", "btn_brush_smart"):
            b = getattr(self, attr, None)
            if b is not None:
                b.blockSignals(True)
                b.setChecked(False)
                b.blockSignals(False)

    def _on_region_brush_toggled(self, mode: str, checked: bool) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        if not checked:
            self._clear_region_brush_buttons()
            self._refresh_region_indicators()
            self.region_brush_mode_changed.emit("", "", self.slider_region_brush_size.value(), True)
            return
        other = self.btn_region_erase if mode == "paint" else self.btn_region_paint
        other.blockSignals(True)
        other.setChecked(False)
        other.blockSignals(False)
        if reg == "whole":
            # Clicking + or - while Whole is selected automatically starts a Custom Smart Brush mask
            self.btn_region_paint.blockSignals(True)
            self.btn_region_erase.blockSignals(True)
            self.btn_region_paint.setChecked(mode == "paint")
            self.btn_region_erase.setChecked(mode == "erase")
            self.btn_region_paint.blockSignals(False)
            self.btn_region_erase.blockSignals(False)
            self.set_active_region_scope("custom")
            self._set_mask_preview_visible(True)
            return
        if hasattr(self, "btn_region_mask_preview") and not self.btn_region_mask_preview.isChecked():
            self._set_mask_preview_visible(True)
        self._refresh_region_indicators()
        self.region_brush_mode_changed.emit(reg, mode, self.slider_region_brush_size.value(), True)

    def _make_mask_tool_icon(
        self,
        kind: str,
        size: int = 20,
        *,
        has_edits: bool = False,
        is_checked: bool = False,
        is_dark: bool | None = None,
    ) -> QIcon:
        """Render bespoke antialiased Photoshop/Lightroom-style vector icons for Auto Mask & Brush tools."""
        dark = getattr(self, "_is_dark", False) if is_dark is None else bool(is_dark)
        fg = QColor("#FFFFFF") if is_checked else (QColor("#E2E8F0") if dark else QColor("#1E395B"))
        accent = QColor("#DBEAFE") if is_checked else (QColor("#60A5FA") if dark else QColor("#2563EB"))
        fill_soft = QColor(255, 255, 255, 55) if is_checked else (QColor(96, 165, 250, 48) if dark else QColor(37, 99, 235, 38))

        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = float(size)

        if kind == "whole":
            # Full photo frame with mountain horizon & sun
            p.setPen(QPen(fg, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(fill_soft)
            p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.5, 2.5)
            p.setBrush(accent)
            p.drawEllipse(QRectF(s * 0.24, s * 0.28, s * 0.14, s * 0.14))
            poly = QPainterPath()
            poly.moveTo(s * 0.15, s * 0.80)
            poly.lineTo(s * 0.42, s * 0.50)
            poly.lineTo(s * 0.58, s * 0.65)
            poly.lineTo(s * 0.72, s * 0.46)
            poly.lineTo(s * 0.85, s * 0.80)
            p.setBrush(Qt.NoBrush)
            p.drawPath(poly)

        elif kind == "subject":
            # Portrait subject silhouette (head + shoulders) inside focus brackets
            p.setPen(QPen(accent, 1.3, Qt.SolidLine, Qt.RoundCap))
            for x0, y0, dx, dy in (
                (0.14, 0.16, 0.12, 0.12),
                (0.86, 0.16, -0.12, 0.12),
                (0.14, 0.84, 0.12, -0.12),
                (0.86, 0.84, -0.12, -0.12),
            ):
                p.drawLine(QPointF(s * x0, s * y0), QPointF(s * (x0 + dx), s * y0))
                p.drawLine(QPointF(s * x0, s * y0), QPointF(s * x0, s * (y0 + dy)))
            p.setPen(QPen(fg, 1.5))
            p.setBrush(fill_soft)
            p.drawEllipse(QRectF(s * 0.36, s * 0.20, s * 0.28, s * 0.28))
            body = QPainterPath()
            body.moveTo(s * 0.24, s * 0.82)
            body.quadTo(s * 0.26, s * 0.54, s * 0.50, s * 0.54)
            body.quadTo(s * 0.74, s * 0.54, s * 0.76, s * 0.82)
            body.closeSubpath()
            p.drawPath(body)

        elif kind == "background":
            # Shaded background frame with dashed cutout person in center
            p.setPen(QPen(fg, 1.4))
            p.setBrush(fill_soft)
            p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.5, 2.5)
            p.setPen(QPen(accent, 1.1, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.16, s * 0.34), QPointF(s * 0.34, s * 0.18))
            p.drawLine(QPointF(s * 0.66, s * 0.18), QPointF(s * 0.84, s * 0.34))
            dash_pen = QPen(fg, 1.3, Qt.DashLine)
            p.setPen(dash_pen)
            p.setBrush(QColor("#1E242E") if dark else QColor("#FFFFFF"))
            p.drawEllipse(QRectF(s * 0.39, s * 0.26, s * 0.22, s * 0.22))
            cut = QPainterPath()
            cut.moveTo(s * 0.30, s * 0.82)
            cut.quadTo(s * 0.32, s * 0.54, s * 0.50, s * 0.54)
            cut.quadTo(s * 0.68, s * 0.54, s * 0.70, s * 0.82)
            p.drawPath(cut)

        elif kind == "sky":
            # Cloud + sun above a crisp horizon line
            p.setPen(QPen(accent, 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.12, s * 0.78), QPointF(s * 0.88, s * 0.78))
            p.setPen(QPen(fg, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(fill_soft)
            cloud = QPainterPath()
            cloud.moveTo(s * 0.26, s * 0.62)
            cloud.cubicTo(s * 0.14, s * 0.62, s * 0.14, s * 0.42, s * 0.28, s * 0.42)
            cloud.cubicTo(s * 0.32, s * 0.24, s * 0.58, s * 0.22, s * 0.64, s * 0.38)
            cloud.cubicTo(s * 0.82, s * 0.38, s * 0.84, s * 0.62, s * 0.68, s * 0.62)
            cloud.closeSubpath()
            p.drawPath(cloud)

        elif kind in ("brush", "smart_brush"):
            # Angled artist paintbrush with soft tip
            p.setPen(QPen(fg, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(fill_soft)
            # Handle
            p.drawLine(QPointF(s * 0.78, s * 0.18), QPointF(s * 0.44, s * 0.52))
            # Bristle tip drop
            tip = QPainterPath()
            tip.moveTo(s * 0.44, s * 0.52)
            tip.quadTo(s * 0.26, s * 0.52, s * 0.18, s * 0.78)
            tip.quadTo(s * 0.44, s * 0.72, s * 0.44, s * 0.52)
            p.drawPath(tip)
            if kind == "smart_brush":
                # Magic 4-point sparkle star + dashed edge-snap arc
                p.setPen(QPen(accent, 1.4, Qt.SolidLine, Qt.RoundCap))
                cx, cy = s * 0.28, s * 0.26
                p.drawLine(QPointF(cx - s * 0.12, cy), QPointF(cx + s * 0.12, cy))
                p.drawLine(QPointF(cx, cy - s * 0.12), QPointF(cx, cy + s * 0.12))
                p.setPen(QPen(accent, 1.2, Qt.DotLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawArc(QRectF(s * 0.12, s * 0.40, s * 0.46, s * 0.46), -110 * 16, 170 * 16)

        elif kind in ("add", "subtract"):
            p.setPen(QPen(fg, 1.5, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(fill_soft)
            p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
            p.setPen(QPen(fg, 1.9, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.33, s * 0.50), QPointF(s * 0.67, s * 0.50))
            if kind == "add":
                p.drawLine(QPointF(s * 0.50, s * 0.33), QPointF(s * 0.50, s * 0.67))

        elif kind == "invert":
            # Split-contrast circle (half filled / half outline) representing Mask Invert
            p.setPen(QPen(fg, 1.5, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            rect = QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68)
            p.drawEllipse(rect)
            half = QPainterPath()
            half.moveTo(s * 0.50, s * 0.16)
            half.arcTo(rect, 90, 180)
            half.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(fg)
            p.drawPath(half)

        elif kind == "eyedropper":
            # Distinct pipette silhouette: hollow glass tube + collar flange + colored bulb + tip droplet
            glass_bg = QColor("#1E242E") if is_dark else QColor("#FFFFFF")
            outline_col = QColor("#FFFFFF") if is_checked else fg
            bulb_col = QColor("#FFFFFF") if is_checked else accent

            # 1. Hollow tapered glass barrel (bottom-left to center)
            barrel = QPainterPath()
            barrel.moveTo(s * 0.14, s * 0.86)
            barrel.lineTo(s * 0.24, s * 0.65)
            barrel.lineTo(s * 0.50, s * 0.39)
            barrel.lineTo(s * 0.61, s * 0.50)
            barrel.lineTo(s * 0.35, s * 0.76)
            barrel.closeSubpath()
            p.setBrush(glass_bg)
            p.setPen(QPen(outline_col, 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(barrel)

            # 2. Perpendicular collar flange
            p.setPen(QPen(outline_col, 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.45, s * 0.34), QPointF(s * 0.66, s * 0.55))

            # 3. Rounded rubber bulb at top-right
            bulb = QPainterPath()
            bulb.moveTo(s * 0.54, s * 0.36)
            bulb.cubicTo(s * 0.68, s * 0.16, s * 0.78, s * 0.14, s * 0.84, s * 0.20)
            bulb.cubicTo(s * 0.90, s * 0.26, s * 0.86, s * 0.36, s * 0.64, s * 0.46)
            bulb.closeSubpath()
            p.setBrush(bulb_col)
            p.setPen(QPen(outline_col, 1.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(bulb)

            # 4. Small sample droplet below tip
            p.setPen(Qt.NoPen)
            p.setBrush(bulb_col)
            p.drawEllipse(QPointF(s * 0.14, s * 0.90), s * 0.06, s * 0.06)

        if has_edits:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#F59E0B") if is_checked else QColor("#2563EB"))
            p.drawEllipse(QRectF(s - 5.5, 1.5, 4.0, 4.0))

        p.end()
        return QIcon(pm)

    def _on_region_brush_size_changed(self, size: int) -> None:
        if hasattr(self, "lbl_brush_size_val"):
            self.lbl_brush_size_val.setText(f"{int(size)}px")
        reg = getattr(self, "_active_region_scope", "whole")
        mode = self._active_region_brush_mode()
        if reg != "whole" and mode:
            self.region_brush_mode_changed.emit(reg, mode, int(size), True)

    def _on_region_brush_clear(self) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        if reg != "whole":
            self.region_brush_cleared.emit(reg)

    def _on_region_mask_preview_toggled(self, checked: bool) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        preview_reg = reg if reg != "whole" else getattr(self, "_last_preview_region", "subject")
        self.region_mask_preview_toggled.emit(preview_reg if checked else "")

    def _reset_active_region(self) -> None:
        reg = getattr(self, "_active_region_scope", "whole")
        if reg == "whole":
            return
        self._region_edits.pop(reg, None)
        self._load_region_dict_into_sliders({})
        self._refresh_region_indicators()
        self.fine_tune_region_changed.emit(reg, {})
        self.fine_tune_slider_released.emit(f"Reset {reg.title()} Region")

    def _refresh_region_indicators(self) -> None:
        from src.imaging.recipe_constants import _region_dict_has_edits

        cur = getattr(self, "_active_region_scope", "whole")
        tips = getattr(self, "_region_scope_tips", {})
        for rk, btn in getattr(self, "_region_scope_buttons", {}).items():
            btn.setText("")
            if rk == "whole":
                has_ed = False
            else:
                data = self._capture_active_region_sliders() if cur == rk else self._region_edits.get(rk, {})
                has_ed = _region_dict_has_edits(data)
            btn.setIcon(self._make_mask_tool_icon(rk, 20, has_edits=has_ed, is_checked=btn.isChecked()))
            base_tip = tips.get(rk, rk.title())
            btn.setToolTip(f"{base_tip}\n(Has active adjustments)" if has_ed else base_tip)
        for t_btn, t_kind in (
            (getattr(self, "btn_region_paint", None), "add"),
            (getattr(self, "btn_region_erase", None), "subtract"),
            (getattr(self, "btn_mask_invert", None), "invert"),
        ):
            if t_btn is not None:
                t_btn.setIcon(self._make_mask_tool_icon(t_kind, 18, is_checked=t_btn.isChecked()))
        if hasattr(self, "btn_region_reset"):
            if cur != "whole":
                has_cur = _region_dict_has_edits(self._capture_active_region_sliders())
                self.btn_region_reset.setVisible(has_cur)
            else:
                self.btn_region_reset.setVisible(False)
        self._refresh_group_indicators()

    def _refresh_group_indicators(self) -> None:
        from src.imaging.recipe_constants import _is_identity_curve

        if hasattr(self, "_grp_exp"):
            exp_sliders = [
                self.ft_slider_brightness,
                self.ft_slider_contrast,
                self.ft_slider_shadows,
                self.ft_slider_highlights,
                self.ft_slider_clarity,
            ]
            for attr in ("ft_slider_smart_enhance", "ft_slider_whites", "ft_slider_blacks", "ft_slider_structure"):
                if hasattr(self, attr):
                    exp_sliders.append(getattr(self, attr))
            exp_active = (
                any(abs(s.value()) > 0 for s in exp_sliders)
                or self.histogram_widget.black_point != 0
                or self.histogram_widget.white_point != 255
                or any(not _is_identity_curve(pts) for pts in self.tone_curve_widget.get_curves().values())
            )
            self._grp_exp.set_active_indicator(exp_active)
        if hasattr(self, "_grp_color"):
            col_active = any(
                abs(s.value()) > 0
                for s in (self.ft_slider_temp, self.ft_slider_tint, self.ft_slider_sat, self.ft_slider_dehaze)
            ) or any(
                abs(v) > 0
                for d in (self._hsl_hue_vals, self._hsl_sat_vals, self._hsl_lum_vals)
                for v in d.values()
            )
            self._grp_color.set_active_indicator(col_active)
        if hasattr(self, "_grp_str"):
            self._grp_str.set_active_indicator(abs(self.ft_slider_straighten.value()) > 0)
        if hasattr(self, "_grp_det"):
            det_active = (
                self.ft_slider_sharpen.value() > 0
                or self.ft_slider_denoise.value() > 0
                or (hasattr(self, "ft_slider_denoise_chroma") and self.ft_slider_denoise_chroma.value() > 0)
                or (hasattr(self, "ft_slider_defringe") and self.ft_slider_defringe.value() > 0)
            )
            self._grp_det.set_active_indicator(det_active)
        if hasattr(self, "_grp_optics"):
            opt_active = (
                abs(self.ft_slider_vignette.value()) > 0
                or (hasattr(self, "ft_slider_grain_amount") and self.ft_slider_grain_amount.value() > 0)
                or (hasattr(self, "ft_slider_orton_glow") and self.ft_slider_orton_glow.value() > 0)
                or (hasattr(self, "ft_slider_golden_hour") and self.ft_slider_golden_hour.value() > 0)
            )
            self._grp_optics.set_active_indicator(opt_active)
        if hasattr(self, "ft_slider_sharpen_radius"):
            self.ft_slider_sharpen_radius.setEnabled(self.ft_slider_sharpen.value() > 0)
        if hasattr(self, "ft_slider_sharpen_masking"):
            self.ft_slider_sharpen_masking.setEnabled(self.ft_slider_sharpen.value() > 0)
        if hasattr(self, "ft_slider_denoise_detail"):
            self.ft_slider_denoise_detail.setEnabled(self.ft_slider_denoise.value() > 0)
        if hasattr(self, "ft_slider_vignette_feather"):
            self.ft_slider_vignette_feather.setEnabled(abs(self.ft_slider_vignette.value()) > 0)
        if hasattr(self, "ft_slider_grain_size"):
            self.ft_slider_grain_size.setEnabled(self.ft_slider_grain_amount.value() > 0)

    def _make_curve_channel_icon(
        self,
        channel: str,
        size: int = 18,
        *,
        is_checked: bool = False,
        is_dark: bool | None = None,
    ) -> QIcon:
        """Render Lightroom-style coloured circle channel icons (RGB concentric / R / G / B)."""
        dark = getattr(self, "_is_dark", False) if is_dark is None else bool(is_dark)
        col_map = {
            "rgb": QColor("#F1F5F9") if dark else QColor("#334155"),
            "r": QColor("#EF4444"),
            "g": QColor("#22C55E"),
            "b": QColor("#3B82F6"),
        }
        ring_col = col_map.get(channel, QColor("#94A3B8"))
        pm = QPixmap(size, size + 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = size / 2.0, size / 2.0 - 0.5
        rad = size * 0.33
        p.setPen(QPen(ring_col, 2.0 if is_checked else 1.7))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        if channel == "rgb":
            p.setPen(Qt.NoPen)
            p.setBrush(ring_col)
            p.drawEllipse(QPointF(cx, cy), rad * 0.42, rad * 0.42)
        if is_checked:
            p.setPen(QPen(ring_col, 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(size * 0.22, size + 0.5), QPointF(size * 0.78, size + 0.5))
        p.end()
        return QIcon(pm)

    def _select_curve_channel(self, channel: str) -> None:
        for k, btn in getattr(self, "_curve_ch_buttons", {}).items():
            btn.blockSignals(True)
            btn.setChecked(k == channel)
            btn.setIcon(self._make_curve_channel_icon(k, is_checked=(k == channel)))
            btn.blockSignals(False)
        if hasattr(self, "tone_curve_widget"):
            self.tone_curve_widget.set_active_channel(channel)

    def _on_curve_preset_changed(self, idx: int) -> None:
        if self._updating_ui or not hasattr(self, "cmb_curve_preset") or not hasattr(self, "tone_curve_widget"):
            return
        preset = str(self.cmb_curve_preset.itemData(idx) or "linear")
        ch = self.tone_curve_widget._active_channel
        if preset == "linear":
            self.tone_curve_widget.reset_active_channel()
        elif preset == "scurve_med":
            self.tone_curve_widget.apply_s_curve_preset()
        elif preset == "scurve_strong":
            self.tone_curve_widget._curves[ch] = [
                (0.0, 0.0),
                (0.22, 0.14),
                (0.50, 0.50),
                (0.78, 0.86),
                (1.0, 1.0),
            ]
            self.tone_curve_widget.update()
            self.tone_curve_widget.curve_changed.emit()
            self.tone_curve_widget.curve_released.emit()

    def _on_curve_reset_clicked(self) -> None:
        if hasattr(self, "cmb_curve_preset"):
            self.cmb_curve_preset.blockSignals(True)
            self.cmb_curve_preset.setCurrentIndex(0)
            self.cmb_curve_preset.blockSignals(False)
        if hasattr(self, "tone_curve_widget"):
            self.tone_curve_widget.reset_active_channel()

    def _update_hsl_slider_gradients(self) -> None:
        from src.imaging.recipe_constants import HSL_COLOR_BANDS

        n = len(HSL_COLOR_BANDS)
        for idx, (band_key, _, _, hex_col) in enumerate(HSL_COLOR_BANDS):
            sl = self._hsl_sliders.get(band_key)
            if sl is None:
                continue
            if self._hsl_mode == "hue":
                prev_col = HSL_COLOR_BANDS[(idx - 1) % n][3]
                next_col = HSL_COLOR_BANDS[(idx + 1) % n][3]
                sl.set_track_gradient([(0.0, prev_col), (0.5, hex_col), (1.0, next_col)])
            elif self._hsl_mode == "sat":
                sl.set_track_gradient([(0.0, "#7A828E"), (0.5, "#C8D0DA"), (1.0, hex_col)])
            else:
                sl.set_track_gradient([(0.0, "#1E242B"), (0.5, hex_col), (1.0, "#F1F5F9")])

    def _select_hsl_mode(self, mode: str) -> None:
        self._hsl_mode = mode
        for k, btn in getattr(self, "_hsl_tab_buttons", {}).items():
            btn.blockSignals(True)
            btn.setChecked(k == mode)
            btn.blockSignals(False)
        self._update_hsl_slider_gradients()
        store = {"hue": self._hsl_hue_vals, "sat": self._hsl_sat_vals, "lum": self._hsl_lum_vals}[mode]
        self._updating_ui = True
        try:
            for band_key, sl in self._hsl_sliders.items():
                sl.setValue(int(store.get(band_key, 0)))
        finally:
            self._updating_ui = False

    def _on_hsl_slider_changed(self, band_key: str, val: int) -> None:
        store = {"hue": self._hsl_hue_vals, "sat": self._hsl_sat_vals, "lum": self._hsl_lum_vals}[self._hsl_mode]
        store[band_key] = int(val)
        self._update_drawer_indicators()
        if self._updating_ui:
            return
        self._emit_fine_tune_hsl()

    def _reset_hsl_sliders(self) -> None:
        for d in (self._hsl_hue_vals, self._hsl_sat_vals, self._hsl_lum_vals):
            for k in d:
                d[k] = 0
        self._updating_ui = True
        try:
            for sl in self._hsl_sliders.values():
                sl.setValue(0)
        finally:
            self._updating_ui = False
        self._update_drawer_indicators()
        self.fine_tune_hsl_changed.emit(
            dict(self._hsl_hue_vals), dict(self._hsl_sat_vals), dict(self._hsl_lum_vals)
        )
        self.fine_tune_slider_released.emit("Reset Color Mixer")

    def _update_drawer_indicators(self) -> None:
        if hasattr(self, "drawer_tone_curve") and hasattr(self, "tone_curve_widget"):
            from src.imaging.opencv_engine import _is_identity_curve

            curves = self.tone_curve_widget.get_curves()
            curve_active = any(not _is_identity_curve(pts) for pts in curves.values())
            self.drawer_tone_curve.set_active_indicator(curve_active)
        if hasattr(self, "drawer_color_mixer"):
            hsl_active = any(
                abs(v) > 0
                for d in (self._hsl_hue_vals, self._hsl_sat_vals, self._hsl_lum_vals)
                for v in d.values()
            )
            self.drawer_color_mixer.set_active_indicator(hsl_active)

    @staticmethod
    def _make_slider_header(
        text: str,
        slider: _AeroFineTuneSlider | None = None,
        unit: str = "",
        signed: bool | None = None,
    ) -> QWidget:
        container = QWidget()
        container.setObjectName(container.objectName() or 'RightTagDock_container')
        container.setStyleSheet("QWidget#" + container.objectName() + " { " + ("background: transparent; border: none;") + " }")
        h_layout = QHBoxLayout(container)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(4)

        lbl = QLabel(text, container)
        lbl.setObjectName("SliderHeaderLabel")
        h_layout.addWidget(lbl)
        h_layout.addStretch(1)

        use_signed = (slider.minimum() < 0) if (slider is not None and signed is None) else bool(signed)

        def _fmt(v: int) -> str:
            prefix = "+" if (use_signed and v > 0) else ""
            return f"{prefix}{v}{unit}"

        init_val = slider.value() if slider is not None else 0
        val_lbl = QLabel(_fmt(init_val), container)
        val_lbl.setObjectName("val_lbl")
        val_lbl.setMinimumWidth(42)
        val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h_layout.addWidget(val_lbl)

        if slider is not None:
            slider._header_widget = container
            container.setEnabled(slider.isEnabled())
            lbl.setToolTip(f"Double-click to reset {text} to default")
            val_lbl.setToolTip(f"Double-click to reset {text} to default")

            def on_double_click(event):
                if slider.isEnabled():
                    slider.setValue(slider.default_val)
                event.accept()

            lbl.mouseDoubleClickEvent = on_double_click
            val_lbl.mouseDoubleClickEvent = on_double_click

            def on_val_changed(val: int):
                val_lbl.setText(_fmt(val))

            slider.valueChanged.connect(on_val_changed)
        return container

    @staticmethod
    def _make_slider_label(text: str, slider: _AeroFineTuneSlider | None = None) -> QWidget:
        return TagAndCaptionDock._make_slider_header(text, slider)

    def _on_histogram_points_changed(self, bp: int, wp: int) -> None:
        if hasattr(self, "lbl_hist_levels") and self.lbl_hist_levels:
            self.lbl_hist_levels.setText(f"{bp} - {wp}")
        if self._updating_ui:
            return
        self.fine_tune_levels_changed.emit(bp, wp)

    def reset_all_adjustments(self) -> None:
        self._updating_ui = True
        try:
            if hasattr(self, "lbl_hist_levels") and self.lbl_hist_levels:
                self.lbl_hist_levels.setText("0 - 255")
            for s in (
                self.ft_slider_brightness,
                self.ft_slider_contrast,
                self.ft_slider_shadows,
                self.ft_slider_highlights,
                self.ft_slider_clarity,
                self.ft_slider_temp,
                self.ft_slider_tint,
                self.ft_slider_sat,
                self.ft_slider_dehaze,
                self.ft_slider_straighten,
                self.ft_slider_sharpen,
                self.ft_slider_denoise,
                self.ft_slider_vignette,
            ):
                s.setValue(s.default_val)
            for attr in (
                "ft_slider_smart_enhance",
                "ft_slider_whites",
                "ft_slider_blacks",
                "ft_slider_structure",
                "ft_slider_sharpen_radius",
                "ft_slider_sharpen_masking",
                "ft_slider_denoise_detail",
                "ft_slider_defringe",
                "ft_slider_denoise_chroma",
                "ft_slider_grain_amount",
                "ft_slider_grain_size",
                "ft_slider_vignette_feather",
                "ft_slider_orton_glow",
                "ft_slider_golden_hour",
            ):
                sl = getattr(self, attr, None)
                if sl is not None:
                    sl.setValue(sl.default_val)
            self._region_edits = {}
            self._global_region_mirror = {
                "brightness": 0, "contrast": 0, "shadows": 0, "highlights": 0,
                "whites": 0, "blacks": 0, "clarity": 0, "structure": 0,
                "temperature": 0, "tint": 0, "saturation": 0, "dehaze": 0,
                "curve_rgb": [(0.0, 0.0), (1.0, 1.0)],
                "curve_r": [(0.0, 0.0), (1.0, 1.0)],
                "curve_g": [(0.0, 0.0), (1.0, 1.0)],
                "curve_b": [(0.0, 0.0), (1.0, 1.0)],
            }
            if getattr(self, "_active_region_scope", "whole") != "whole":
                self._active_region_scope = "whole"
                for rk, btn in getattr(self, "_region_scope_buttons", {}).items():
                    btn.blockSignals(True)
                    btn.setChecked(rk == "whole")
                    btn.blockSignals(False)
                self._set_mask_preview_visible(False)
            if hasattr(self, "tone_curve_widget"):
                self.tone_curve_widget.set_curves({})
            if hasattr(self, "cmb_look_profile"):
                self.cmb_look_profile.blockSignals(True)
                self.cmb_look_profile.setCurrentIndex(0)
                self.cmb_look_profile.blockSignals(False)
            if hasattr(self, "ft_slider_look_amount"):
                self.ft_slider_look_amount.setValue(100)
                self.ft_slider_look_amount.setEnabled(False)
            self._sync_wb_preset_combo()
            for d in (getattr(self, "_hsl_hue_vals", {}), getattr(self, "_hsl_sat_vals", {}), getattr(self, "_hsl_lum_vals", {})):
                for k in d:
                    d[k] = 0
            for sl in getattr(self, "_hsl_sliders", {}).values():
                sl.setValue(0)
            self._update_drawer_indicators()
            self._refresh_region_indicators()
            self.histogram_widget.reset_points()
        finally:
            self._updating_ui = False
        self.fine_tune_reset_requested.emit()

    def _build_depth_light_page(self) -> QWidget:
        scroll = _NoHorizontalScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget(scroll)
        vbox = QVBoxLayout(content)
        vbox.setContentsMargins(6, 2, 6, 8)
        vbox.setSpacing(6)

        self._active_relight_preset_id: str | None = None

        from src.ui.right_dock_widgets import DepthAddonHintBanner

        self._dl_depth_hint = DepthAddonHintBanner(content)
        self._dl_depth_hint.clicked.connect(self.depth_addon_requested.emit)
        self._dl_depth_hint.refresh_visibility()
        vbox.addWidget(self._dl_depth_hint)

        # -------------------------------------------------------------
        # Group 1: Subject Mask & Cutout (Collapsible)
        # -------------------------------------------------------------
        grp_cutout = _FineTuneGroup("Subject Mask & Cutout", content)
        grp_cutout.set_collapsible(True)
        grp_cutout.set_expanded(True)
        self._dl_grp_cutout = grp_cutout

        cutout_row = QHBoxLayout()
        cutout_row.setSpacing(6)
        cutout_row.setContentsMargins(0, 2, 0, 4)

        self.btn_copy_subject = QPushButton("Copy Subject", grp_cutout)
        self.btn_copy_subject.setObjectName("DepthCutoutBtn")
        self.btn_copy_subject.setIcon(make_wlpg_icon("copy_subject", 16))
        self.btn_copy_subject.setIconSize(QSize(16, 16))
        self.btn_copy_subject.setFixedHeight(28)
        self.btn_copy_subject.setCursor(Qt.PointingHandCursor)
        self.btn_copy_subject.setToolTip(
            "Extract the foreground subject with a transparent background (RGBA) and copy to clipboard"
        )
        self.btn_copy_subject.clicked.connect(self.copy_subject_requested.emit)
        cutout_row.addWidget(self.btn_copy_subject, 1)

        self.btn_remove_background = QPushButton("Remove Background", grp_cutout)
        self.btn_remove_background.setObjectName("DepthCutoutBtn")
        self.btn_remove_background.setIcon(make_wlpg_icon("remove_background", 16))
        self.btn_remove_background.setIconSize(QSize(16, 16))
        self.btn_remove_background.setFixedHeight(28)
        self.btn_remove_background.setCursor(Qt.PointingHandCursor)
        self.btn_remove_background.setToolTip(
            "Remove the background from this photo (save as PNG, WebP, AVIF, or JXL to keep transparency)"
        )
        self.btn_remove_background.clicked.connect(self.remove_background_requested.emit)
        cutout_row.addWidget(self.btn_remove_background, 1)

        grp_cutout.vbox.addLayout(cutout_row)

        self.dl_slider_boundary_shift = self._make_aero_slider(-20, 20, 0)
        grp_cutout.vbox.addWidget(
            self._make_slider_header("Boundary shift (shrink / grow)", self.dl_slider_boundary_shift)
        )
        grp_cutout.vbox.addWidget(self.dl_slider_boundary_shift)

        self.dl_slider_boundary_feather = self._make_aero_slider(0, 20, 0)
        grp_cutout.vbox.addWidget(
            self._make_slider_header("Boundary feather", self.dl_slider_boundary_feather)
        )
        grp_cutout.vbox.addWidget(self.dl_slider_boundary_feather)

        mask_row = QHBoxLayout()
        mask_row.setContentsMargins(0, 2, 0, 0)
        self.btn_toggle_mask_preview = QPushButton("Preview Subject Mask", grp_cutout)
        self.btn_toggle_mask_preview.setCheckable(True)
        self.btn_toggle_mask_preview.setFixedHeight(22)
        self.btn_toggle_mask_preview.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_mask_preview.setToolTip(
            "Show semi-transparent ruby mask overlay to verify edge alignment"
        )
        self.btn_toggle_mask_preview.toggled.connect(self.mask_preview_toggled.emit)
        mask_row.addWidget(self.btn_toggle_mask_preview)
        mask_row.addStretch(1)
        grp_cutout.vbox.addLayout(mask_row)

        for s in (self.dl_slider_boundary_shift, self.dl_slider_boundary_feather):
            s.sliderPressed.connect(lambda: (
                self.fine_tune_slider_pressed.emit(),
                self.mask_preview_toggled.emit(True) if not self.btn_toggle_mask_preview.isChecked() else None
            ))
            s.valueChanged.connect(self._emit_depth_bokeh)
            s.sliderReleased.connect(lambda: (
                self._on_depth_slider_released("Adjust Boundary"),
                self.mask_preview_toggled.emit(False) if not self.btn_toggle_mask_preview.isChecked() else None
            ))

        vbox.addWidget(grp_cutout)

        # -------------------------------------------------------------
        # Group 2: Portrait Bokeh & Focus (Collapsible)
        # -------------------------------------------------------------
        grp_bokeh = _FineTuneGroup("Portrait Bokeh & Focus", content)
        grp_bokeh.set_collapsible(True)
        grp_bokeh.set_expanded(False)
        self._dl_grp_bokeh = grp_bokeh

        self.dl_slider_blur = self._make_aero_slider(0, 100, 0)
        grp_bokeh.vbox.addWidget(self._make_slider_header("Bokeh blur strength", self.dl_slider_blur, unit="%"))
        grp_bokeh.vbox.addWidget(self.dl_slider_blur)

        self.dl_slider_focal = self._make_aero_slider(0, 100, 0)
        grp_bokeh.vbox.addWidget(self._make_slider_header("Change focal depth", self.dl_slider_focal, unit="%"))
        grp_bokeh.vbox.addWidget(self.dl_slider_focal)

        self.dl_slider_glow = self._make_aero_slider(0, 100, 0)
        grp_bokeh.vbox.addWidget(self._make_slider_header("Specular highlight bloom", self.dl_slider_glow, unit="%"))
        grp_bokeh.vbox.addWidget(self.dl_slider_glow)

        for s in (self.dl_slider_blur, self.dl_slider_focal, self.dl_slider_glow):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_depth_bokeh)
            s.sliderReleased.connect(lambda: self._on_depth_slider_released("Adjust Bokeh & Focus"))

        vbox.addWidget(grp_bokeh)

        # -------------------------------------------------------------
        # Group 3: Atmospheric Depth Haze (Collapsible)
        # -------------------------------------------------------------
        grp_haze = _FineTuneGroup("Atmospheric Depth Haze", content)
        grp_haze.set_collapsible(True)
        grp_haze.set_expanded(False)
        self._dl_grp_haze = grp_haze

        self.dl_slider_haze = self._make_aero_slider(0, 100, 0)
        grp_haze.vbox.addWidget(self._make_slider_header("Atmospheric haze / mist", self.dl_slider_haze, unit="%"))
        grp_haze.vbox.addWidget(self.dl_slider_haze)

        self.dl_slider_haze_warmth = self._make_aero_slider(-100, 100, 0)
        grp_haze.vbox.addWidget(self._make_slider_header("Haze warmth (Blue ↔ Amber)", self.dl_slider_haze_warmth))
        grp_haze.vbox.addWidget(self.dl_slider_haze_warmth)

        for s in (self.dl_slider_haze, self.dl_slider_haze_warmth):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_depth_haze)
            s.sliderReleased.connect(lambda: self._on_depth_slider_released("Atmospheric Depth Haze"))

        vbox.addWidget(grp_haze)

        # -------------------------------------------------------------
        # Group 4: Near & Far Fill (Separate Collapsible Section above 3D Relight)
        # -------------------------------------------------------------
        grp_near_far = _FineTuneGroup("Near & Far Fill", content)
        grp_near_far.set_collapsible(True)
        grp_near_far.set_expanded(False)
        self._dl_grp_near_far = grp_near_far

        self.dl_slider_near = self._make_aero_slider(-100, 100, 0)
        grp_near_far.vbox.addWidget(self._make_slider_header("Near subject light", self.dl_slider_near))
        grp_near_far.vbox.addWidget(self.dl_slider_near)

        self.dl_slider_far = self._make_aero_slider(-100, 100, 0)
        grp_near_far.vbox.addWidget(self._make_slider_header("Background light", self.dl_slider_far))
        grp_near_far.vbox.addWidget(self.dl_slider_far)

        self.dl_slider_warmth_near = self._make_aero_slider(-100, 100, 0)
        grp_near_far.vbox.addWidget(self._make_slider_header("Near subject warmth", self.dl_slider_warmth_near))
        grp_near_far.vbox.addWidget(self.dl_slider_warmth_near)

        self.dl_slider_warmth_far = self._make_aero_slider(-100, 100, 0)
        grp_near_far.vbox.addWidget(self._make_slider_header("Background warmth", self.dl_slider_warmth_far))
        grp_near_far.vbox.addWidget(self.dl_slider_warmth_far)

        for s in (self.dl_slider_near, self.dl_slider_far, self.dl_slider_warmth_near, self.dl_slider_warmth_far):
            s.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            s.valueChanged.connect(self._emit_depth_relight)
            s.sliderReleased.connect(lambda: self._on_depth_slider_released("Near & Far Fill"))

        vbox.addWidget(grp_near_far)

        # -------------------------------------------------------------
        # Group 5 (LAST): 3D Relight (Collapsible)
        # -------------------------------------------------------------
        grp_relight = _FineTuneGroup("3D Relight", content)
        grp_relight.set_collapsible(True)
        grp_relight.set_expanded(True)
        self._dl_grp_relight = grp_relight

        from src.imaging.relight_presets import RELIGHT_LOOK_PRESETS

        presets_hdr = QHBoxLayout()
        presets_hdr.setSpacing(4)
        lbl_looks = QLabel("Presets", grp_relight)
        set_ui_role(lbl_looks, "muted")
        presets_hdr.addWidget(lbl_looks)
        presets_hdr.addStretch(1)

        self.btn_dl_clear_relight = QPushButton("Clear", grp_relight)
        self.btn_dl_clear_relight.setFixedHeight(22)
        self.btn_dl_clear_relight.setCursor(Qt.PointingHandCursor)
        self.btn_dl_clear_relight.setToolTip("Reset all 3D Relight presets, virtual lights, and near/far fill")
        self.btn_dl_clear_relight.clicked.connect(self._on_clear_relight_clicked)
        presets_hdr.addWidget(self.btn_dl_clear_relight)
        grp_relight.vbox.addLayout(presets_hdr)

        looks_grid = QGridLayout()
        looks_grid.setSpacing(5)
        self.dl_look_buttons: list[_RelightSphereButton] = []
        for idx, preset in enumerate(RELIGHT_LOOK_PRESETS):
            btn_look = _RelightSphereButton(preset, grp_relight)
            btn_look.setToolTip(f"Apply {preset['name']} 3D lighting preset")
            btn_look.clicked.connect(lambda _=False, pr=preset: self._apply_relight_look_preset(pr))
            looks_grid.addWidget(btn_look, idx // 3, idx % 3)
            self.dl_look_buttons.append(btn_look)
        grp_relight.vbox.addLayout(looks_grid)

        self.dl_slider_original_light = self._make_aero_slider(0, 100, 100)
        self.dl_slider_original_light.setToolTip(
            "Original scene brightness (100% = untouched; drag left to darken ambient light)"
        )
        grp_relight.vbox.addWidget(
            self._make_slider_header("Original light", self.dl_slider_original_light, unit="%", signed=False)
        )
        grp_relight.vbox.addWidget(self.dl_slider_original_light)
        self.dl_slider_original_light.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
        self.dl_slider_original_light.valueChanged.connect(self._emit_depth_virtual_lights)
        self.dl_slider_original_light.sliderReleased.connect(
            lambda: self._on_depth_slider_released("3D Relight")
        )

        # Row 1: Light Slots (colored dots) + Add + Gizmos
        slot_btn_qss = """
            QPushButton {
                padding: 2px 8px;
                border-radius: 4px;
                font-size: 8.5pt;
                font-weight: 600;
            }
            QPushButton:checked {
                background: rgba(37, 99, 235, 0.22);
                border: 1.5px solid #2563EB;
            }
        """

        vlight_bar = QHBoxLayout()
        vlight_bar.setSpacing(4)
        self.dl_light_slot_btns: list[QPushButton] = []
        for slot_i in range(3):
            b_slot = QPushButton(f"{slot_i + 1}", grp_relight)
            b_slot.setCheckable(True)
            b_slot.setFixedHeight(26)
            b_slot.setMinimumWidth(42)
            b_slot.setCursor(Qt.PointingHandCursor)
            b_slot.setStyleSheet(slot_btn_qss)
            b_slot.setVisible(False)
            b_slot.clicked.connect(lambda _=False, s_idx=slot_i: self._select_virtual_light_slot(s_idx))
            vlight_bar.addWidget(b_slot)
            self.dl_light_slot_btns.append(b_slot)

        self.btn_dl_add_light = QPushButton("+ Add", grp_relight)
        self.btn_dl_add_light.setFixedHeight(26)
        self.btn_dl_add_light.setMinimumWidth(56)
        self.btn_dl_add_light.setCursor(Qt.PointingHandCursor)
        self.btn_dl_add_light.setToolTip("Add a virtual 3D light (up to 3)")
        self.btn_dl_add_light.clicked.connect(self._on_add_virtual_light_clicked)
        vlight_bar.addWidget(self.btn_dl_add_light)

        vlight_bar.addStretch(1)

        self.btn_dl_show_gizmos = QPushButton("Gizmos", grp_relight)
        self.btn_dl_show_gizmos.setCheckable(True)
        self.btn_dl_show_gizmos.setChecked(True)
        self.btn_dl_show_gizmos.setFixedHeight(26)
        self.btn_dl_show_gizmos.setMinimumWidth(58)
        self.btn_dl_show_gizmos.setStyleSheet(slot_btn_qss)
        self.btn_dl_show_gizmos.setCursor(Qt.PointingHandCursor)
        self.btn_dl_show_gizmos.setToolTip("Show / hide draggable 3D light handles on photo")
        self.btn_dl_show_gizmos.toggled.connect(self.depth_light_gizmos_toggled.emit)
        vlight_bar.addWidget(self.btn_dl_show_gizmos)
        grp_relight.vbox.addLayout(vlight_bar)

        # Active Light Inspector
        self.dl_light_editor_box = QWidget(grp_relight)
        ed_lay = QVBoxLayout(self.dl_light_editor_box)
        ed_lay.setContentsMargins(0, 6, 0, 2)
        ed_lay.setSpacing(6)

        # Row 2: Full-width Type Segmented Control (Point | Spot | Rim)
        type_seg_row = QHBoxLayout()
        type_seg_row.setSpacing(4)
        self.btn_dl_type_point = QPushButton("Point", self.dl_light_editor_box)
        self.btn_dl_type_spot = QPushButton("Spot", self.dl_light_editor_box)
        self.btn_dl_type_rim = QPushButton("Rim", self.dl_light_editor_box)
        self._dl_type_btns = {
            "point": self.btn_dl_type_point,
            "spot": self.btn_dl_type_spot,
            "rim": self.btn_dl_type_rim,
        }
        for key, b_t in self._dl_type_btns.items():
            b_t.setCheckable(True)
            b_t.setFixedHeight(24)
            b_t.setCursor(Qt.PointingHandCursor)
            b_t.setStyleSheet(slot_btn_qss)
            b_t.clicked.connect(lambda _=False, k=key: self._set_active_light_type(k))
            type_seg_row.addWidget(b_t, 1)
        ed_lay.addLayout(type_seg_row)

        # Row 3: Uncramped Light On/Off + Delete Light
        state_row = QHBoxLayout()
        state_row.setSpacing(6)
        self.btn_dl_light_enabled = QPushButton("Light On", self.dl_light_editor_box)
        self.btn_dl_light_enabled.setCheckable(True)
        self.btn_dl_light_enabled.setChecked(True)
        self.btn_dl_light_enabled.setFixedHeight(24)
        self.btn_dl_light_enabled.setStyleSheet(slot_btn_qss)
        self.btn_dl_light_enabled.setCursor(Qt.PointingHandCursor)
        self.btn_dl_light_enabled.setToolTip("Temporarily toggle this light on or off")
        self.btn_dl_light_enabled.clicked.connect(self._on_light_enabled_toggled)
        state_row.addWidget(self.btn_dl_light_enabled, 1)

        self.btn_dl_remove_light = QPushButton("Delete Light", self.dl_light_editor_box)
        self.btn_dl_remove_light.setFixedHeight(24)
        self.btn_dl_remove_light.setCursor(Qt.PointingHandCursor)
        self.btn_dl_remove_light.setToolTip("Remove the selected virtual light")
        self.btn_dl_remove_light.clicked.connect(self._on_remove_virtual_light_clicked)
        state_row.addWidget(self.btn_dl_remove_light, 1)
        ed_lay.addLayout(state_row)

        # Row 4: Color + Swatches + Auto K
        col_row = QHBoxLayout()
        col_row.setSpacing(4)
        lbl_dl_color = QLabel("Colour", self.dl_light_editor_box)
        lbl_dl_color.setObjectName("SliderHeaderLabel")
        col_row.addWidget(lbl_dl_color)
        self.btn_dl_light_color = QPushButton("", self.dl_light_editor_box)
        self.btn_dl_light_color.setFixedSize(26, 20)
        self.btn_dl_light_color.setToolTip("Pick custom light color")
        self.btn_dl_light_color.clicked.connect(self._on_pick_virtual_light_color)
        col_row.addWidget(self.btn_dl_light_color)
        for sw_hex in ("#ff7e28", "#ffb85c", "#ffe8d5", "#ffffff", "#00e5ff", "#ff2a9d"):
            b_sw = QPushButton("", self.dl_light_editor_box)
            b_sw.setFixedSize(16, 16)
            b_sw.setStyleSheet(f"background-color: {sw_hex}; border: 1px solid #64748B; border-radius: 3px;")
            b_sw.setToolTip(f"Set color {sw_hex}")
            b_sw.clicked.connect(lambda _=False, hx=sw_hex: self._apply_swatch_to_active_light(hx))
            col_row.addWidget(b_sw)
        col_row.addStretch(1)
        self.btn_dl_color_kelvin_reset = QPushButton("Auto K", self.dl_light_editor_box)
        self.btn_dl_color_kelvin_reset.setFixedHeight(22)
        self.btn_dl_color_kelvin_reset.setCursor(Qt.PointingHandCursor)
        self.btn_dl_color_kelvin_reset.setToolTip("Clear custom swatch color and use Kelvin temperature")
        self.btn_dl_color_kelvin_reset.clicked.connect(self._on_clear_light_color_override)
        col_row.addWidget(self.btn_dl_color_kelvin_reset)
        ed_lay.addLayout(col_row)

        # Essential Light Sliders (unsigned formatted readouts)
        self.dl_slider_light_kelvin = self._make_aero_slider(1800, 10000, 4500)
        ed_lay.addWidget(self._make_slider_header("Temperature", self.dl_slider_light_kelvin, unit="K", signed=False))
        ed_lay.addWidget(self.dl_slider_light_kelvin)

        self.dl_slider_light_intensity = self._make_aero_slider(0, 100, 70)
        ed_lay.addWidget(self._make_slider_header("Intensity", self.dl_slider_light_intensity, unit="%", signed=False))
        ed_lay.addWidget(self.dl_slider_light_intensity)

        self.dl_slider_light_softness = self._make_aero_slider(0, 100, 45)
        ed_lay.addWidget(self._make_slider_header("Softness", self.dl_slider_light_softness, unit="%", signed=False))
        ed_lay.addWidget(self.dl_slider_light_softness)

        self.dl_slider_light_z = self._make_aero_slider(0, 100, 25)
        ed_lay.addWidget(self._make_slider_header("Distance (Close ↔ Far)", self.dl_slider_light_z, unit="%", signed=False))
        ed_lay.addWidget(self.dl_slider_light_z)

        # Conditional Spot Cone Slider (hidden unless type == "spot")
        self.dl_spot_cone_container = QWidget(self.dl_light_editor_box)
        cone_lay = QVBoxLayout(self.dl_spot_cone_container)
        cone_lay.setContentsMargins(0, 0, 0, 0)
        cone_lay.setSpacing(2)
        self.dl_slider_light_cone = self._make_aero_slider(10, 90, 40)
        cone_lay.addWidget(self._make_slider_header("Spot cone", self.dl_slider_light_cone, unit="°", signed=False))
        cone_lay.addWidget(self.dl_slider_light_cone)
        self.dl_spot_cone_container.setVisible(False)
        ed_lay.addWidget(self.dl_spot_cone_container)

        # Collapsible Fine Shaping Drawer (Gloss, Depth range, Light Pattern)
        self.dl_drawer_shaping = _CollapsibleDrawer("Fine Shaping (Gloss, Depth, Pattern)", self.dl_light_editor_box, expanded=False)
        self.dl_slider_light_gloss = self._make_aero_slider(0, 100, 30)
        self.dl_drawer_shaping.body_layout.addWidget(
            self._make_slider_header("Gloss / Specular", self.dl_slider_light_gloss, unit="%", signed=False)
        )
        self.dl_drawer_shaping.body_layout.addWidget(self.dl_slider_light_gloss)

        self.dl_slider_light_depth_from = self._make_aero_slider(0, 100, 0)
        self.dl_drawer_shaping.body_layout.addWidget(
            self._make_slider_header("Depth range: From", self.dl_slider_light_depth_from, unit="%", signed=False)
        )
        self.dl_drawer_shaping.body_layout.addWidget(self.dl_slider_light_depth_from)

        self.dl_slider_light_depth_to = self._make_aero_slider(0, 100, 100)
        self.dl_drawer_shaping.body_layout.addWidget(
            self._make_slider_header("Depth range: To", self.dl_slider_light_depth_to, unit="%", signed=False)
        )
        self.dl_drawer_shaping.body_layout.addWidget(self.dl_slider_light_depth_to)

        gobo_row = QHBoxLayout()
        gobo_row.setSpacing(6)
        lbl_pattern = QLabel("Pattern:", self.dl_drawer_shaping)
        lbl_pattern.setToolTip("Projects a shaped shadow pattern (like window frames or blinds) from this light")
        gobo_row.addWidget(lbl_pattern)
        self.cmb_dl_light_gobo = QComboBox(self.dl_drawer_shaping)
        self.cmb_dl_light_gobo.setToolTip("Projects a shaped shadow pattern (like window frames or blinds) from this light")
        self.cmb_dl_light_gobo.addItem("None", "none")
        self.cmb_dl_light_gobo.addItem("Venetian Blinds", "blinds")
        self.cmb_dl_light_gobo.addItem("Window Frame", "window")
        self.cmb_dl_light_gobo.addItem("Tree Foliage", "foliage")
        self.cmb_dl_light_gobo.currentIndexChanged.connect(self._on_virtual_light_combo_or_color_changed)
        gobo_row.addWidget(self.cmb_dl_light_gobo, 1)
        self.dl_drawer_shaping.body_layout.addLayout(gobo_row)
        ed_lay.addWidget(self.dl_drawer_shaping)

        for sl in (
            self.dl_slider_light_kelvin,
            self.dl_slider_light_intensity,
            self.dl_slider_light_softness,
            self.dl_slider_light_z,
            self.dl_slider_light_gloss,
            self.dl_slider_light_cone,
            self.dl_slider_light_depth_from,
            self.dl_slider_light_depth_to,
        ):
            sl.sliderPressed.connect(self.fine_tune_slider_pressed.emit)
            sl.valueChanged.connect(self._on_virtual_light_slider_changed)
            sl.sliderReleased.connect(lambda: self._on_depth_slider_released("Adjust Virtual Light"))

        self.dl_light_editor_box.setVisible(False)
        grp_relight.vbox.addWidget(self.dl_light_editor_box)

        vbox.addWidget(grp_relight)

        # Bottom Actions: Segmented Compare | Split View bar + subtle full-width Reset
        action_bar = QVBoxLayout()
        action_bar.setSpacing(6)
        action_bar.setContentsMargins(0, 6, 0, 4)

        dl_cmp_bar = QFrame(content)
        dl_cmp_bar.setObjectName("FineTuneCompareBar")
        dl_cmp_lay = QHBoxLayout(dl_cmp_bar)
        dl_cmp_lay.setContentsMargins(0, 0, 0, 0)
        dl_cmp_lay.setSpacing(0)

        self.btn_dl_hold_compare = QPushButton("Compare (B)", dl_cmp_bar)
        self.btn_dl_hold_compare.setObjectName("FineTuneCompareSegLeft")
        self.btn_dl_hold_compare.setFixedHeight(28)
        self.btn_dl_hold_compare.setCursor(Qt.PointingHandCursor)
        self.btn_dl_hold_compare.setToolTip("Click and hold (or hold B) to peek at the original unedited photo")
        self.btn_dl_hold_compare.pressed.connect(self.compare_started.emit)
        self.btn_dl_hold_compare.released.connect(self.compare_ended.emit)
        dl_cmp_lay.addWidget(self.btn_dl_hold_compare, 1)

        self.btn_dl_split_compare = QPushButton("Split View (Y)", dl_cmp_bar)
        self.btn_dl_split_compare.setObjectName("FineTuneCompareSegRight")
        self.btn_dl_split_compare.setIcon(make_wlpg_icon("compare", 13))
        self.btn_dl_split_compare.setIconSize(QSize(13, 13))
        self.btn_dl_split_compare.setCheckable(True)
        self.btn_dl_split_compare.setFixedHeight(28)
        self.btn_dl_split_compare.setCursor(Qt.PointingHandCursor)
        self.btn_dl_split_compare.setToolTip("Toggle interactive before/after split curtain on canvas (Y)")
        self.btn_dl_split_compare.toggled.connect(self.split_compare_toggled.emit)
        dl_cmp_lay.addWidget(self.btn_dl_split_compare, 1)
        action_bar.addWidget(dl_cmp_bar)

        self.btn_dl_reset = QPushButton("Reset Depth && Light", content)
        self.btn_dl_reset.setIcon(make_wlpg_icon("restore", 13))
        self.btn_dl_reset.setIconSize(QSize(13, 13))
        self.btn_dl_reset.setObjectName("FineTuneResetLinkBtn")
        self.btn_dl_reset.setFixedHeight(26)
        self.btn_dl_reset.setCursor(Qt.PointingHandCursor)
        self.btn_dl_reset.setToolTip("Reset all cutout, bokeh, haze, and 3D Relight adjustments")
        self.btn_dl_reset.clicked.connect(self.depth_reset_requested.emit)
        action_bar.addWidget(self.btn_dl_reset)

        vbox.addLayout(action_bar)
        vbox.addStretch(1)

        scroll.setWidget(content)

        self._apply_fine_tune_tooltips()
        return scroll

    @staticmethod
    def _make_aero_slider(min_val: int, max_val: int, default_val: int) -> _AeroFineTuneSlider:
        return _AeroFineTuneSlider(min_val, max_val, default_val)

    def _emit_fine_tune_exposure(self) -> None:
        self._refresh_region_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self._pending_ft_region = True
        else:
            self._pending_ft_exposure = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_exposure_ext(self) -> None:
        self._refresh_region_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self._pending_ft_region = True
        else:
            self._pending_ft_exposure_ext = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_smart_enhance(self) -> None:
        self._refresh_group_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_smart_enhance = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_structure(self) -> None:
        self._refresh_region_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self._pending_ft_region = True
        else:
            self._pending_ft_structure = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _sync_wb_preset_combo(self) -> None:
        if not hasattr(self, "cmb_wb_preset"):
            return
        cur_t = int(self.ft_slider_temp.value())
        cur_ti = int(self.ft_slider_tint.value())
        matched_key = "custom"
        for wb_key, _lbl, pt, pti in getattr(self, "_wb_presets", ()):
            if pt is not None and pti is not None and pt == cur_t and pti == cur_ti:
                matched_key = wb_key
                break
        self.cmb_wb_preset.blockSignals(True)
        idx = self.cmb_wb_preset.findData(matched_key)
        if idx >= 0:
            self.cmb_wb_preset.setCurrentIndex(idx)
        self.cmb_wb_preset.blockSignals(False)

    def _on_wb_preset_changed(self, idx: int) -> None:
        if self._updating_ui or not hasattr(self, "cmb_wb_preset"):
            return
        key = self.cmb_wb_preset.itemData(idx)
        for wb_key, _lbl, pt, pti in getattr(self, "_wb_presets", ()):
            if wb_key == key and pt is not None and pti is not None:
                self._updating_ui = True
                try:
                    self.ft_slider_temp.setValue(int(pt))
                    self.ft_slider_tint.setValue(int(pti))
                finally:
                    self._updating_ui = False
                self._emit_fine_tune_color()
                self._on_fine_tune_slider_released("White Balance Preset")
                break

    def set_user_presets(self, presets: Sequence[Any]) -> None:
        """Rebuild ``cmb_look_profile`` with built-in looks plus saved user presets."""
        from src.imaging.look_catalog import BUILTIN_LOOKS

        self._user_presets = list(presets)
        if not hasattr(self, "cmb_look_profile"):
            return
        cur_data = str(self.cmb_look_profile.currentData() or "none")
        cube_items: list[tuple[str, str]] = []
        for i in range(self.cmb_look_profile.count()):
            d = str(self.cmb_look_profile.itemData(i) or "")
            if d.startswith("cube:"):
                cube_items.append((self.cmb_look_profile.itemText(i), d))

        self.cmb_look_profile.blockSignals(True)
        self.cmb_look_profile.clear()
        for spec in BUILTIN_LOOKS:
            self.cmb_look_profile.addItem(spec.name, spec.id)
        for lbl_c, key_c in cube_items:
            self.cmb_look_profile.addItem(lbl_c, key_c)
        if self._user_presets:
            self.cmb_look_profile.insertSeparator(self.cmb_look_profile.count())
            for p in self._user_presets:
                self.cmb_look_profile.addItem(f"★ {p.name}", f"preset:{p.id}")
        idx = self.cmb_look_profile.findData(cur_data)
        self.cmb_look_profile.setCurrentIndex(max(0, idx))
        self.cmb_look_profile.blockSignals(False)

    def _populate_manage_user_presets_menu(self) -> None:
        from src.ui.theme_tokens import menu_stylesheet

        theme_mode = getattr(self, "_theme_name", "dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
        menu = self.menu_manage_user_presets
        menu.clear()
        menu.setStyleSheet(menu_stylesheet(theme_mode))

        cur_data = str(self.cmb_look_profile.currentData() or "") if hasattr(self, "cmb_look_profile") else ""
        active_id = cur_data[7:] if cur_data.startswith("preset:") else ""

        act_ren = menu.addAction("Rename selected preset…")
        act_ren.setEnabled(bool(active_id))
        act_ren.triggered.connect(lambda: self._rename_user_preset_ui(active_id))

        act_del = menu.addAction("Delete selected preset…")
        act_del.setEnabled(bool(active_id))
        act_del.triggered.connect(lambda: self._delete_user_preset_ui(active_id))

        if self._user_presets:
            menu.addSeparator()
            del_sub = menu.addMenu("Delete preset")
            del_sub.setStyleSheet(menu_stylesheet(theme_mode))
            for p in self._user_presets:
                a = del_sub.addAction(p.name)
                a.triggered.connect(lambda _c=False, pid=p.id: self._delete_user_preset_ui(pid))

    def _rename_user_preset_ui(self, preset_id: str) -> None:
        from src.core.edit_presets import rename_user_preset
        from src.ui.edit_presets_ui import prompt_preset_name

        if not preset_id:
            return
        cur = next((p for p in self._user_presets if p.id == preset_id), None)
        theme_mode = getattr(self, "_theme_name", "dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
        new_name = prompt_preset_name(
            self,
            "Rename Preset",
            "Enter a new name for this preset:",
            initial_name=cur.name if cur else "",
            theme_mode=theme_mode,
        )
        if new_name and rename_user_preset(preset_id, new_name):
            self.fine_tune_presets_changed.emit()

    def _delete_user_preset_ui(self, preset_id: str) -> None:
        from src.core.edit_presets import delete_user_preset
        from src.ui.edit_presets_ui import confirm_preset_action

        if not preset_id:
            return
        cur = next((p for p in self._user_presets if p.id == preset_id), None)
        label = f"'{cur.name}'" if cur else "this preset"
        theme_mode = getattr(self, "_theme_name", "dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
        if confirm_preset_action(self, "Delete Preset", f"Delete {label}?", theme_mode=theme_mode):
            if delete_user_preset(preset_id):
                self.fine_tune_presets_changed.emit()

    def _on_look_profile_combo_changed(self, idx: int) -> None:
        if self._updating_ui or not hasattr(self, "cmb_look_profile"):
            return
        effect_key = str(self.cmb_look_profile.itemData(idx) or "none")
        if effect_key.startswith("preset:"):
            if hasattr(self, "ft_slider_look_amount"):
                self.ft_slider_look_amount.setEnabled(False)
            self.fine_tune_custom_preset_selected.emit(effect_key[7:])
            return
        if hasattr(self, "ft_slider_look_amount"):
            self.ft_slider_look_amount.setEnabled(effect_key not in ("none", "as_shot", ""))
        intensity = self.ft_slider_look_amount.value() if hasattr(self, "ft_slider_look_amount") else 100
        self.fine_tune_look_profile_changed.emit(effect_key, int(intensity))
        self.fine_tune_slider_released.emit("Look Profile")

    def _on_import_cube_lut_clicked(self) -> None:
        from pathlib import Path
        path, _ = QFileDialog.getOpenFileName(
            self, "Import 3D LUT (.cube)", "", "3D LUT Files (*.cube);;All Files (*)"
        )
        if not path:
            return
        key = f"cube:{path}"
        lbl = f"LUT: {Path(path).stem}"
        idx = self.cmb_look_profile.findData(key)
        if idx < 0:
            self.cmb_look_profile.addItem(lbl, key)
            idx = self.cmb_look_profile.count() - 1
        self.cmb_look_profile.setCurrentIndex(idx)

    def _emit_fine_tune_look(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_look = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_color(self) -> None:
        self._refresh_region_indicators()
        self._sync_wb_preset_combo()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self._pending_ft_region = True
        else:
            self._pending_ft_color = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_optics(self) -> None:
        self._refresh_group_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_optics = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def sync_straighten_angle(self, angle_deg: float) -> None:
        """Synchronize the Fine Tune straighten slider with live Crop & Straighten adjustments."""
        if not hasattr(self, "ft_slider_straighten"):
            return
        val = int(round(max(-15.0, min(15.0, float(angle_deg)))))
        self.ft_slider_straighten.blockSignals(True)
        self.ft_slider_straighten.setValue(val)
        self.ft_slider_straighten.blockSignals(False)
        hdr = getattr(self.ft_slider_straighten, "_header_widget", None)
        if hdr is not None:
            val_lbl = hdr.findChild(QLabel, "val_lbl")
            if val_lbl is not None:
                if abs(float(angle_deg)) < 0.05:
                    val_lbl.setText("0°")
                else:
                    val_lbl.setText(f"{float(angle_deg):+.1f}°")
        if hasattr(self, "_grp_str"):
            self._grp_str.set_active_indicator(abs(float(angle_deg)) >= 0.05)

    def _emit_fine_tune_straighten(self) -> None:
        self._refresh_group_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_straighten = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_detail(self) -> None:
        self._refresh_group_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_detail = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_detail_ext(self) -> None:
        self._refresh_group_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_detail_ext = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_curve(self) -> None:
        self._update_drawer_indicators()
        self._refresh_region_indicators()
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        if getattr(self, "_active_region_scope", "whole") != "whole":
            self._pending_ft_region = True
        else:
            self._pending_ft_curve = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _emit_fine_tune_hsl(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_ft", False):
            self._is_sliding_ft = True
            self.fine_tune_slider_pressed.emit()
        self._pending_ft_hsl = True
        if not self._ft_timer.isActive():
            self._ft_timer.start()

    def _flush_fine_tune_emits(self) -> None:
        if self._updating_ui:
            return
        if self._pending_ft_exposure:
            self._pending_ft_exposure = False
            self.fine_tune_exposure_changed.emit(
                self.ft_slider_brightness.value(),
                self.ft_slider_contrast.value(),
                self.ft_slider_shadows.value(),
                self.ft_slider_highlights.value(),
                self.ft_slider_clarity.value(),
            )
        if self._pending_ft_exposure_ext:
            self._pending_ft_exposure_ext = False
            if hasattr(self, "ft_slider_whites") and hasattr(self, "ft_slider_blacks"):
                self.fine_tune_exposure_ext_changed.emit(
                    self.ft_slider_whites.value(),
                    self.ft_slider_blacks.value(),
                )
        if self._pending_ft_smart_enhance:
            self._pending_ft_smart_enhance = False
            if hasattr(self, "ft_slider_smart_enhance"):
                self.fine_tune_smart_enhance_changed.emit(self.ft_slider_smart_enhance.value())
        if self._pending_ft_structure:
            self._pending_ft_structure = False
            if hasattr(self, "ft_slider_structure"):
                self.fine_tune_structure_changed.emit(self.ft_slider_structure.value())
        if self._pending_ft_color:
            self._pending_ft_color = False
            self.fine_tune_color_changed.emit(
                self.ft_slider_temp.value(),
                self.ft_slider_tint.value(),
                self.ft_slider_sat.value(),
                self.ft_slider_dehaze.value(),
            )
        if getattr(self, "_pending_ft_look", False):
            self._pending_ft_look = False
            if hasattr(self, "cmb_look_profile") and hasattr(self, "ft_slider_look_amount"):
                effect_key = str(self.cmb_look_profile.currentData() or "none")
                self.fine_tune_look_profile_changed.emit(effect_key, int(self.ft_slider_look_amount.value()))
        if self._pending_ft_optics:
            self._pending_ft_optics = False
            self.fine_tune_optics_changed.emit(self.ft_slider_vignette.value())
            if hasattr(self, "ft_slider_vignette_feather"):
                self.fine_tune_optics_ext_changed.emit(
                    self.ft_slider_vignette.value(),
                    self.ft_slider_vignette_feather.value(),
                    self.ft_slider_orton_glow.value() if hasattr(self, "ft_slider_orton_glow") else 0,
                    self.ft_slider_golden_hour.value() if hasattr(self, "ft_slider_golden_hour") else 0,
                )
        if self._pending_ft_region:
            self._pending_ft_region = False
            reg = getattr(self, "_active_region_scope", "whole")
            if reg != "whole":
                data = self._capture_active_region_sliders()
                self._region_edits[reg] = data
                self.fine_tune_region_changed.emit(reg, dict(data))
        if self._pending_ft_straighten:
            self._pending_ft_straighten = False
            self.fine_tune_straighten_changed.emit(float(self.ft_slider_straighten.value()))
        if self._pending_ft_detail:
            self._pending_ft_detail = False
            self.fine_tune_detail_changed.emit(
                self.ft_slider_sharpen.value(),
                self.ft_slider_denoise.value(),
            )
        if self._pending_ft_detail_ext:
            self._pending_ft_detail_ext = False
            self.fine_tune_detail_ext_changed.emit(
                self.ft_slider_denoise_chroma.value(),
                self.ft_slider_grain_amount.value(),
                self.ft_slider_grain_size.value(),
                self.ft_slider_sharpen_masking.value() if hasattr(self, "ft_slider_sharpen_masking") else 0,
                self.ft_slider_sharpen_radius.value() if hasattr(self, "ft_slider_sharpen_radius") else 25,
                self.ft_slider_denoise_detail.value() if hasattr(self, "ft_slider_denoise_detail") else 50,
                self.ft_slider_defringe.value() if hasattr(self, "ft_slider_defringe") else 0,
            )
        if self._pending_ft_curve:
            self._pending_ft_curve = False
            self.fine_tune_curve_changed.emit(self.tone_curve_widget.get_curves())
        if self._pending_ft_hsl:
            self._pending_ft_hsl = False
            self.fine_tune_hsl_changed.emit(
                dict(self._hsl_hue_vals),
                dict(self._hsl_sat_vals),
                dict(self._hsl_lum_vals),
            )

    def _on_fine_tune_slider_released(self, action_name: str) -> None:
        self._is_sliding_ft = False
        if self._ft_timer.isActive():
            self._ft_timer.stop()
        self._flush_fine_tune_emits()
        self.fine_tune_slider_released.emit(action_name)

    def _emit_depth_bokeh(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_depth", False):
            self._is_sliding_depth = True
            self.fine_tune_slider_pressed.emit()
        self._pending_dl_bokeh = True
        if not self._dl_timer.isActive():
            self._dl_timer.start()

    def _emit_depth_relight(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_depth", False):
            self._is_sliding_depth = True
            self.fine_tune_slider_pressed.emit()
        self._pending_dl_relight = True
        if not self._dl_timer.isActive():
            self._dl_timer.start()

    def _emit_depth_virtual_lights(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_depth", False):
            self._is_sliding_depth = True
            self.fine_tune_slider_pressed.emit()
        self._pending_dl_virtual_lights = True
        if not self._dl_timer.isActive():
            self._dl_timer.start()

    @staticmethod
    def _make_color_dot_icon(rgb: tuple[int, int, int]) -> QIcon:
        pix = QPixmap(10, 10)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QBrush(QColor(rgb[0], rgb[1], rgb[2])))
        p.setPen(QPen(QColor(30, 41, 59, 180), 1.0))
        p.drawEllipse(QRectF(1.0, 1.0, 8.0, 8.0))
        p.end()
        return QIcon(pix)

    def _ambient_dim_value(self) -> int:
        if hasattr(self, "dl_slider_original_light"):
            return max(0, min(100, 100 - int(self.dl_slider_original_light.value())))
        return 0

    def _refresh_depth_light_group_indicators(self) -> None:
        if hasattr(self, "_dl_grp_cutout"):
            has_cutout = (
                self.dl_slider_boundary_shift.value() != 0
                or self.dl_slider_boundary_feather.value() != 0
            )
            self._dl_grp_cutout.set_active_indicator(has_cutout)
        if hasattr(self, "_dl_grp_bokeh"):
            has_bokeh = (
                self.dl_slider_blur.value() > 0
                or self.dl_slider_focal.value() > 0
                or self.dl_slider_glow.value() > 0
            )
            self._dl_grp_bokeh.set_active_indicator(has_bokeh)
        if hasattr(self, "_dl_grp_haze"):
            has_haze = self.dl_slider_haze.value() > 0 or self.dl_slider_haze_warmth.value() != 0
            self._dl_grp_haze.set_active_indicator(has_haze)
        has_near_far = any(
            getattr(self, a).value() != 0
            for a in ("dl_slider_near", "dl_slider_far", "dl_slider_warmth_near", "dl_slider_warmth_far")
            if hasattr(self, a)
        )
        if hasattr(self, "_dl_grp_near_far"):
            self._dl_grp_near_far.set_active_indicator(has_near_far)
        has_relight = bool(self._dl_virtual_lights) or self._ambient_dim_value() > 0
        if hasattr(self, "_dl_grp_relight"):
            self._dl_grp_relight.set_active_indicator(has_relight)
        if hasattr(self, "dl_drawer_shaping") and self._dl_virtual_lights:
            lt = self._dl_virtual_lights[self._dl_selected_light_idx]
            has_shape = (
                int(round(float(lt.get("gloss", 30.0)))) != 30
                or int(round(float(lt.get("depth_from", 0.0)) * 100.0)) != 0
                or int(round(float(lt.get("depth_to", 1.0)) * 100.0)) != 100
                or str(lt.get("gobo", "none")).lower() != "none"
            )
            self.dl_drawer_shaping.set_active_indicator(has_shape)

    def _refresh_virtual_lights_ui(self) -> None:
        from src.imaging.creative_effects import light_color_srgb

        lights = self._dl_virtual_lights
        if lights:
            self._dl_selected_light_idx = max(0, min(len(lights) - 1, self._dl_selected_light_idx))
        else:
            self._dl_selected_light_idx = 0

        for idx, btn in enumerate(getattr(self, "dl_light_slot_btns", [])):
            has_slot = idx < len(lights)
            btn.setVisible(has_slot)
            if has_slot:
                btn.blockSignals(True)
                btn.setChecked(idx == self._dl_selected_light_idx)
                btn.setIcon(self._make_color_dot_icon(light_color_srgb(lights[idx])))
                btn.setIconSize(QSize(10, 10))
                btn.setText(f"{idx + 1}")
                btn.blockSignals(False)

        for b_look in getattr(self, "dl_look_buttons", []):
            pid = str(b_look.preset.get("id", ""))
            b_look.blockSignals(True)
            b_look.setChecked(pid == self._active_relight_preset_id and bool(lights))
            b_look.blockSignals(False)

        if hasattr(self, "btn_dl_add_light"):
            self.btn_dl_add_light.setEnabled(len(lights) < 3)
        if hasattr(self, "dl_light_editor_box"):
            self.dl_light_editor_box.setVisible(len(lights) > 0)

        self._refresh_depth_light_group_indicators()
        if not lights:
            return

        lt = lights[self._dl_selected_light_idx]
        prev = self._updating_ui
        self._updating_ui = True
        try:
            ltype = str(lt.get("type", "point")).lower()
            for t_key, b_t in getattr(self, "_dl_type_btns", {}).items():
                b_t.blockSignals(True)
                b_t.setChecked(t_key == ltype)
                b_t.blockSignals(False)

            if hasattr(self, "btn_dl_light_enabled"):
                self.btn_dl_light_enabled.blockSignals(True)
                self.btn_dl_light_enabled.setChecked(bool(lt.get("enabled", True)))
                self.btn_dl_light_enabled.setText("Light On" if lt.get("enabled", True) else "Light Off")
                self.btn_dl_light_enabled.blockSignals(False)

            gobo = str(lt.get("gobo", "none")).lower()
            idx_g = self.cmb_dl_light_gobo.findData(gobo)
            self.cmb_dl_light_gobo.setCurrentIndex(max(0, idx_g))

            self.dl_slider_light_kelvin.setValue(int(round(float(lt.get("kelvin", 4500)))))
            self.dl_slider_light_intensity.setValue(int(round(float(lt.get("intensity", 70.0)))))
            self.dl_slider_light_softness.setValue(int(round(float(lt.get("softness", 45.0)))))
            self.dl_slider_light_z.setValue(int(round(float(lt.get("z", 0.25)) * 100.0)))
            self.dl_slider_light_gloss.setValue(int(round(float(lt.get("gloss", 30.0)))))
            self.dl_slider_light_cone.setValue(int(round(float(lt.get("cone_angle", 40.0)))))
            if hasattr(self, "dl_spot_cone_container"):
                self.dl_spot_cone_container.setVisible(ltype == "spot")
            self.dl_slider_light_depth_from.setValue(int(round(float(lt.get("depth_from", 0.0)) * 100.0)))
            self.dl_slider_light_depth_to.setValue(int(round(float(lt.get("depth_to", 1.0)) * 100.0)))

            r_c, g_c, b_c = light_color_srgb(lt)
            self.btn_dl_light_color.setStyleSheet(
                f"background-color: rgb({r_c}, {g_c}, {b_c}); border: 1px solid #64748B; border-radius: 3px;"
            )
            self._refresh_depth_light_group_indicators()
        finally:
            self._updating_ui = prev

    def _apply_relight_look_preset(self, preset: dict[str, Any]) -> None:
        from src.imaging.creative_effects import make_default_virtual_light

        self._active_relight_preset_id = str(preset.get("id", "")) or None
        self._dl_virtual_lights = [make_default_virtual_light(**lt) for lt in preset.get("lights", [])][:3]
        self._dl_selected_light_idx = 0
        self._updating_ui = True
        try:
            if hasattr(self, "dl_slider_original_light"):
                dim_v = int(round(float(preset.get("ambient_dim", 0.0))))
                self.dl_slider_original_light.setValue(max(0, min(100, 100 - dim_v)))
        finally:
            self._updating_ui = False
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(lt) for lt in self._dl_virtual_lights],
            True,
        )

    def _on_clear_relight_clicked(self) -> None:
        self._active_relight_preset_id = None
        self._dl_virtual_lights = []
        self._dl_selected_light_idx = 0
        self._updating_ui = True
        try:
            if hasattr(self, "dl_slider_original_light"):
                self.dl_slider_original_light.setValue(100)
            for a in ("dl_slider_near", "dl_slider_far", "dl_slider_warmth_near", "dl_slider_warmth_far"):
                if hasattr(self, a):
                    getattr(self, a).setValue(0)
        finally:
            self._updating_ui = False
        self._refresh_virtual_lights_ui()
        self.depth_relight_clear_requested.emit()

    def _on_add_virtual_light_clicked(self) -> None:
        if len(self._dl_virtual_lights) >= 3:
            return
        from src.imaging.creative_effects import make_default_virtual_light

        self._active_relight_preset_id = None
        offsets = [(0.25, 0.25), (0.75, 0.25), (0.50, 0.15)]
        lx, ly = offsets[len(self._dl_virtual_lights) % len(offsets)]
        self._dl_virtual_lights.append(make_default_virtual_light(x=lx, y=ly))
        self._dl_selected_light_idx = len(self._dl_virtual_lights) - 1
        self._refresh_virtual_lights_ui()
        self.depth_selected_light_changed.emit(self._dl_selected_light_idx)
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(lt) for lt in self._dl_virtual_lights],
            True,
        )

    def _on_remove_virtual_light_clicked(self) -> None:
        if not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        idx = max(0, min(len(self._dl_virtual_lights) - 1, self._dl_selected_light_idx))
        self._dl_virtual_lights.pop(idx)
        self._dl_selected_light_idx = max(0, min(len(self._dl_virtual_lights) - 1, idx - 1))
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(lt) for lt in self._dl_virtual_lights],
            True,
        )

    def _select_virtual_light_slot(self, slot_idx: int) -> None:
        if 0 <= slot_idx < len(self._dl_virtual_lights):
            self._dl_selected_light_idx = slot_idx
            self._refresh_virtual_lights_ui()
            self.depth_selected_light_changed.emit(slot_idx)

    def _set_active_light_type(self, ltype: str) -> None:
        if self._updating_ui or not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        self._dl_virtual_lights[self._dl_selected_light_idx]["type"] = ltype
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(x) for x in self._dl_virtual_lights],
            True,
        )

    def _on_light_enabled_toggled(self, checked: bool) -> None:
        if self._updating_ui or not self._dl_virtual_lights:
            return
        self._dl_virtual_lights[self._dl_selected_light_idx]["enabled"] = bool(checked)
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(x) for x in self._dl_virtual_lights],
            True,
        )

    def _on_clear_light_color_override(self) -> None:
        if not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        self._dl_virtual_lights[self._dl_selected_light_idx]["color"] = ""
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(lt) for lt in self._dl_virtual_lights],
            True,
        )

    def _on_virtual_light_slider_changed(self) -> None:
        if self._updating_ui or not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        idx = self._dl_selected_light_idx
        lt = self._dl_virtual_lights[idx]
        old_kelvin = int(round(float(lt.get("kelvin", 4500))))
        new_kelvin = int(self.dl_slider_light_kelvin.value())
        lt["kelvin"] = new_kelvin
        if new_kelvin != old_kelvin and lt.get("color"):
            lt["color"] = ""
        lt["intensity"] = float(self.dl_slider_light_intensity.value())
        lt["softness"] = float(self.dl_slider_light_softness.value())
        lt["z"] = float(self.dl_slider_light_z.value()) / 100.0
        lt["gloss"] = float(self.dl_slider_light_gloss.value())
        lt["cone_angle"] = float(self.dl_slider_light_cone.value())
        lt["depth_from"] = float(self.dl_slider_light_depth_from.value()) / 100.0
        lt["depth_to"] = float(self.dl_slider_light_depth_to.value()) / 100.0

        from src.imaging.creative_effects import light_color_srgb

        rgb = light_color_srgb(lt)
        self.btn_dl_light_color.setStyleSheet(
            f"background-color: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); border: 1px solid #64748B; border-radius: 3px;"
        )
        if 0 <= idx < len(getattr(self, "dl_light_slot_btns", [])):
            self.dl_light_slot_btns[idx].setIcon(self._make_color_dot_icon(rgb))
        for b_look in getattr(self, "dl_look_buttons", []):
            b_look.blockSignals(True)
            b_look.setChecked(False)
            b_look.blockSignals(False)
        self._refresh_depth_light_group_indicators()
        self._emit_depth_virtual_lights()

    def _on_virtual_light_combo_or_color_changed(self) -> None:
        if self._updating_ui or not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        lt = self._dl_virtual_lights[self._dl_selected_light_idx]
        lt["gobo"] = str(self.cmb_dl_light_gobo.currentData() or "none")
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(x) for x in self._dl_virtual_lights],
            True,
        )

    def _apply_swatch_to_active_light(self, hex_col: str) -> None:
        if not self._dl_virtual_lights:
            return
        self._active_relight_preset_id = None
        self._dl_virtual_lights[self._dl_selected_light_idx]["color"] = hex_col
        self._refresh_virtual_lights_ui()
        self.depth_virtual_lights_changed.emit(
            self._ambient_dim_value(),
            [dict(lt) for lt in self._dl_virtual_lights],
            True,
        )

    def _on_pick_virtual_light_color(self) -> None:
        if not self._dl_virtual_lights:
            return
        from src.imaging.creative_effects import light_color_srgb

        lt = self._dl_virtual_lights[self._dl_selected_light_idx]
        r_c, g_c, b_c = light_color_srgb(lt)
        chosen = QColorDialog.getColor(QColor(r_c, g_c, b_c), self, "Select Light Color")
        if chosen.isValid():
            self._apply_swatch_to_active_light(chosen.name())

    def sync_virtual_lights_from_canvas(self, lights: list[dict], selected_idx: int) -> None:
        self._updating_ui = True
        try:
            self._dl_virtual_lights = [dict(lt) for lt in (lights or [])[:3]]
            self._dl_selected_light_idx = max(0, int(selected_idx))
            self._refresh_virtual_lights_ui()
        finally:
            self._updating_ui = False

    def _emit_depth_haze(self) -> None:
        if self._updating_ui:
            return
        if not getattr(self, "_is_sliding_depth", False):
            self._is_sliding_depth = True
            self.fine_tune_slider_pressed.emit()
        self._pending_dl_haze = True
        if not self._dl_timer.isActive():
            self._dl_timer.start()

    def _flush_depth_light_emits(self) -> None:
        if self._updating_ui:
            return
        if self._pending_dl_bokeh:
            self._pending_dl_bokeh = False
            self.depth_bokeh_changed.emit(
                self.dl_slider_blur.value(),
                self.dl_slider_focal.value(),
                self.dl_slider_glow.value(),
                self.dl_slider_boundary_shift.value(),
                self.dl_slider_boundary_feather.value(),
            )
        if self._pending_dl_relight:
            self._pending_dl_relight = False
            self.depth_relight_changed.emit(
                self.dl_slider_near.value(),
                self.dl_slider_far.value(),
                self.dl_slider_warmth_near.value(),
                self.dl_slider_warmth_far.value(),
            )
        if self._pending_dl_virtual_lights:
            self._pending_dl_virtual_lights = False
            self.depth_virtual_lights_changed.emit(
                self._ambient_dim_value(),
                [dict(lt) for lt in self._dl_virtual_lights],
                False,
            )
        if self._pending_dl_haze:
            self._pending_dl_haze = False
            self.depth_haze_changed.emit(
                self.dl_slider_haze.value(),
                self.dl_slider_haze_warmth.value(),
            )

    def _on_depth_slider_released(self, action_name: str) -> None:
        self._is_sliding_depth = False
        if self._dl_timer.isActive():
            self._dl_timer.stop()
        self._flush_depth_light_emits()
        self._refresh_depth_light_group_indicators()
        self.fine_tune_slider_released.emit(action_name)

    def set_denoise_analyzed_value(self, val: float) -> None:
        """Sets the noise reduction slider to the calculated noise analysis value."""
        self._ensure_lazy_page("fine_tune")
        self.ft_slider_denoise.setValue(int(round(val)))

    def sync_recipe(self, recipe: Any) -> None:
        """Synchronizes fine-tune and depth & light sliders with current PhotoAdjustmentRecipe without emitting signals."""
        if not getattr(self, "_fine_tune_built", False): self._pending_ft_recipe = recipe
        if not getattr(self, "_depth_light_built", False): self._pending_dl_recipe = recipe
        if not getattr(self, "_fine_tune_built", False) and not getattr(self, "_depth_light_built", False): return
        self._updating_ui = True
        try:
            if recipe is None:
                b = se = c = s = h = w_val = bl_val = cl = st_val = t = ti = sat = dh = str_deg = sh = sh_mask = dn = vig = og_val = gh_val = 0
                sh_rad = 25
                dn_det = 50
                d_blur = d_focal = d_glow = d_bshift = d_bfeather = d_near = d_far = d_wn = d_wf = d_ambient_dim = d_haze = d_hw = 0
                d_vlights: list[dict[str, Any]] = []
            else:
                b = int(round(getattr(recipe, "brightness", 0.0)))
                se = int(round(getattr(recipe, "smart_enhance", 0.0)))
                c = int(round(getattr(recipe, "contrast", 0.0)))
                s = int(round(getattr(recipe, "shadows", 0.0)))
                h = int(round(getattr(recipe, "highlights", 0.0)))
                w_val = int(round(getattr(recipe, "whites", 0.0)))
                bl_val = int(round(getattr(recipe, "blacks", 0.0)))
                cl = int(round(getattr(recipe, "clarity", 0.0)))
                st_val = int(round(getattr(recipe, "structure", 0.0)))
                t = int(round(getattr(recipe, "temperature", 0.0)))
                ti = int(round(getattr(recipe, "tint", 0.0)))
                sat = int(round(getattr(recipe, "saturation", 0.0)))
                dh = int(round(getattr(recipe, "dehaze", 0.0)))
                str_deg = int(round(getattr(recipe, "straighten_deg", 0.0)))
                sh = int(round(getattr(recipe, "sharpen", 0.0)))
                sh_rad = int(round(getattr(recipe, "sharpen_radius", 25.0)))
                sh_mask = int(round(getattr(recipe, "sharpen_masking", 0.0)))
                dn = int(round(getattr(recipe, "denoise", 0.0)))
                dn_det = int(round(getattr(recipe, "denoise_detail", 50.0)))
                dn_c = int(round(getattr(recipe, "denoise_chroma", 0.0)))
                gr_amt = int(round(getattr(recipe, "grain_amount", 0.0)))
                gr_sz = int(round(getattr(recipe, "grain_size", 25.0)))
                vig = int(round(getattr(recipe, "vignette", 0.0)))
                vig_f = int(round(getattr(recipe, "vignette_feather", 50.0)))
                og_val = int(round(getattr(recipe, "orton_glow", 0.0)))
                gh_val = int(round(getattr(recipe, "golden_hour", 0.0)))

                d_blur = int(round(getattr(recipe, "depth_blur", 0.0)))
                d_focal = int(round(getattr(recipe, "focal_plane", 0.0)))
                d_glow = int(round(getattr(recipe, "bokeh_glow", 0.0)))
                d_bshift = int(round(getattr(recipe, "boundary_shift", 0.0)))
                d_bfeather = int(round(getattr(recipe, "boundary_feather", 0.0)))
                d_near = int(round(getattr(recipe, "relight_near", 0.0)))
                d_far = int(round(getattr(recipe, "relight_far", 0.0)))
                d_wn = int(round(getattr(recipe, "warmth_near", 0.0)))
                d_wf = int(round(getattr(recipe, "warmth_far", 0.0)))
                d_ambient_dim = int(round(getattr(recipe, "relight_ambient_dim", 0.0)))
                d_vlights = [dict(lt) for lt in (getattr(recipe, "virtual_lights", []) or [])[:3]]
                d_haze = int(round(getattr(recipe, "depth_haze", 0.0)))
                d_hw = int(round(getattr(recipe, "depth_haze_warmth", 0.0)))

            if hasattr(self, "ft_slider_brightness"):
                if hasattr(self, "ft_slider_smart_enhance"):
                    self.ft_slider_smart_enhance.setValue(se)
                self.ft_slider_brightness.setValue(b)
                self.ft_slider_contrast.setValue(c)
                self.ft_slider_shadows.setValue(s)
                self.ft_slider_highlights.setValue(h)
                self.ft_slider_clarity.setValue(cl)
                if hasattr(self, "ft_slider_structure"):
                    self.ft_slider_structure.setValue(st_val)
                self.ft_slider_temp.setValue(t)
                self.ft_slider_tint.setValue(ti)
                self.ft_slider_sat.setValue(sat)
                self.ft_slider_dehaze.setValue(dh)
                self.ft_slider_straighten.setValue(str_deg)
                self.ft_slider_sharpen.setValue(sh)
                self.ft_slider_denoise.setValue(dn)
                self.ft_slider_vignette.setValue(vig)
                if hasattr(self, "ft_slider_whites"):
                    self.ft_slider_whites.setValue(w_val)
                    self.ft_slider_blacks.setValue(bl_val)
                if hasattr(self, "ft_slider_vignette_feather"):
                    self.ft_slider_vignette_feather.setValue(50 if recipe is None else vig_f)
                if hasattr(self, "ft_slider_orton_glow"):
                    self.ft_slider_orton_glow.setValue(og_val)
                    self.ft_slider_golden_hour.setValue(gh_val)
                if hasattr(self, "ft_slider_sharpen_radius"):
                    self.ft_slider_sharpen_radius.setValue(sh_rad)
                if hasattr(self, "ft_slider_sharpen_masking"):
                    self.ft_slider_sharpen_masking.setValue(sh_mask)
                if hasattr(self, "ft_slider_denoise_detail"):
                    self.ft_slider_denoise_detail.setValue(dn_det)
                if hasattr(self, "ft_slider_defringe"):
                    self.ft_slider_defringe.setValue(0 if recipe is None else int(round(getattr(recipe, "defringe", 0.0))))
                if hasattr(self, "ft_slider_denoise_chroma"):
                    self.ft_slider_denoise_chroma.setValue(0 if recipe is None else dn_c)
                    self.ft_slider_grain_amount.setValue(0 if recipe is None else gr_amt)
                    self.ft_slider_grain_size.setValue(25 if recipe is None else gr_sz)
                raw_regions = {} if recipe is None else getattr(recipe, "region_edits", {}) or {}
                self._region_edits = {
                    str(rk): {
                        fk: (list(fv) if str(fk).startswith("curve_") or fk == "mask_strokes" else fv)
                        for fk, fv in rd.items()
                    }
                    for rk, rd in raw_regions.items()
                }
                self._global_region_mirror = {
                    "brightness": b,
                    "contrast": c,
                    "shadows": s,
                    "highlights": h,
                    "whites": w_val,
                    "blacks": bl_val,
                    "clarity": cl,
                    "structure": st_val,
                    "temperature": t,
                    "tint": ti,
                    "saturation": sat,
                    "dehaze": dh,
                    "curve_rgb": [(0.0, 0.0), (1.0, 1.0)]
                    if recipe is None
                    else [tuple(p) for p in getattr(recipe, "curve_rgb", [(0.0, 0.0), (1.0, 1.0)])],
                    "curve_r": [(0.0, 0.0), (1.0, 1.0)]
                    if recipe is None
                    else [tuple(p) for p in getattr(recipe, "curve_r", [(0.0, 0.0), (1.0, 1.0)])],
                    "curve_g": [(0.0, 0.0), (1.0, 1.0)]
                    if recipe is None
                    else [tuple(p) for p in getattr(recipe, "curve_g", [(0.0, 0.0), (1.0, 1.0)])],
                    "curve_b": [(0.0, 0.0), (1.0, 1.0)]
                    if recipe is None
                    else [tuple(p) for p in getattr(recipe, "curve_b", [(0.0, 0.0), (1.0, 1.0)])],
                }
                cur_scope = getattr(self, "_active_region_scope", "whole")
                if cur_scope != "whole":
                    self._load_region_dict_into_sliders(self._region_edits.get(cur_scope, {}))
                elif hasattr(self, "tone_curve_widget"):
                    if recipe is None:
                        self.tone_curve_widget.set_curves({})
                    else:
                        self.tone_curve_widget.set_curves(
                            {
                                "rgb": getattr(recipe, "curve_rgb", [(0.0, 0.0), (1.0, 1.0)]),
                                "r": getattr(recipe, "curve_r", [(0.0, 0.0), (1.0, 1.0)]),
                                "g": getattr(recipe, "curve_g", [(0.0, 0.0), (1.0, 1.0)]),
                                "b": getattr(recipe, "curve_b", [(0.0, 0.0), (1.0, 1.0)]),
                            }
                        )
                if hasattr(self, "_hsl_sliders"):
                    src_h = {} if recipe is None else getattr(recipe, "hsl_hue", {})
                    src_s = {} if recipe is None else getattr(recipe, "hsl_sat", {})
                    src_l = {} if recipe is None else getattr(recipe, "hsl_lum", {})
                    for k in self._hsl_hue_vals:
                        self._hsl_hue_vals[k] = int(round(src_h.get(k, 0.0)))
                        self._hsl_sat_vals[k] = int(round(src_s.get(k, 0.0)))
                        self._hsl_lum_vals[k] = int(round(src_l.get(k, 0.0)))
                    active_store = {
                        "hue": self._hsl_hue_vals,
                        "sat": self._hsl_sat_vals,
                        "lum": self._hsl_lum_vals,
                    }[self._hsl_mode]
                    for k, sl in self._hsl_sliders.items():
                        sl.setValue(active_store.get(k, 0))
                self._update_drawer_indicators()
                self._refresh_region_indicators()
                self._sync_wb_preset_combo()
                if hasattr(self, "cmb_look_profile"):
                    from pathlib import Path
                    from src.imaging.look_catalog import canonical_look_id
                    raw_eff = "none" if recipe is None else str(getattr(recipe, "effect", "none") or "none")
                    eff_val = canonical_look_id(raw_eff)
                    eff_int = 100 if recipe is None else int(round(getattr(recipe, "effect_intensity", 100.0)))
                    self.cmb_look_profile.blockSignals(True)
                    idx = self.cmb_look_profile.findData(eff_val)
                    if idx < 0 and eff_val.startswith("cube:"):
                        self.cmb_look_profile.addItem(f"LUT: {Path(eff_val[5:]).stem}", eff_val)
                        idx = self.cmb_look_profile.count() - 1
                    self.cmb_look_profile.setCurrentIndex(max(0, idx))
                    self.cmb_look_profile.blockSignals(False)
                    if hasattr(self, "ft_slider_look_amount"):
                        self.ft_slider_look_amount.setValue(eff_int)
                        self.ft_slider_look_amount.setEnabled(eff_val not in ("none", "as_shot", ""))

            if hasattr(self, "dl_slider_blur"):
                self.dl_slider_blur.setValue(d_blur)
                self.dl_slider_focal.setValue(d_focal)
                self.dl_slider_glow.setValue(d_glow)
                if hasattr(self, "dl_slider_boundary_shift"):
                    self.dl_slider_boundary_shift.setValue(d_bshift)
                if hasattr(self, "dl_slider_boundary_feather"):
                    self.dl_slider_boundary_feather.setValue(d_bfeather)
                self.dl_slider_near.setValue(d_near)
                self.dl_slider_far.setValue(d_far)
                self.dl_slider_warmth_near.setValue(d_wn)
                self.dl_slider_warmth_far.setValue(d_wf)
                if hasattr(self, "dl_slider_original_light"):
                    self.dl_slider_original_light.setValue(max(0, min(100, 100 - d_ambient_dim)))
                    if not d_vlights and d_ambient_dim == 0:
                        self._active_relight_preset_id = None
                    self._dl_virtual_lights = d_vlights
                    self._refresh_virtual_lights_ui()
                self.dl_slider_haze.setValue(d_haze)
                self.dl_slider_haze_warmth.setValue(d_hw)
                self._refresh_depth_light_group_indicators()
                if d_blur > 0 or d_focal > 0 or d_glow > 0:
                    self._dl_grp_bokeh.set_expanded(True)
                if d_haze > 0 or d_hw != 0:
                    self._dl_grp_haze.set_expanded(True)
                if d_near != 0 or d_far != 0 or d_wn != 0 or d_wf != 0:
                    self._dl_grp_near_far.set_expanded(True)
        finally:
            self._updating_ui = False

    # -------------------------------------------------------------------------
    # Public Binding & Selection API
    # -------------------------------------------------------------------------
    def set_people_suggestions(self, people: Sequence[Any]) -> None:
        """Update people autocomplete with (name, photo_count) tuples, person dicts, or names."""
        pairs: list[tuple[str, int]] = []
        for item in people:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                pairs.append((str(item[0]), int(item[1] or 0)))
            elif hasattr(item, "get"):
                pairs.append((str(item.get("name", "")), int(item.get("media_count") or item.get("confirmed_count") or 0)))
            else:
                pairs.append((str(item), 0))
        self._people_completer.set_people_with_counts(pairs)

    def set_autocomplete_lists(
        self,
        tag_paths: Sequence[str],
        people_names: Sequence[Any],
        recent_tags: Sequence[str] | None = None,
    ) -> None:
        self.set_people_suggestions(people_names)
        self.txt_add_tag.set_tag_lists(tag_paths, recent_tags)

    def focus_descriptive_tag_input(self) -> None:
        """Opens the Tag & Caption pane, focuses Add descriptive tags, and shows suggestions (Ctrl+T)."""
        self.set_mode("info")
        self.show()
        self.raise_()
        self.txt_add_tag.setFocus()
        QTimer.singleShot(0, self.txt_add_tag.show_suggestions_popup)

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count() > 0:
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

    def _on_location_in_view_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.UserRole)
        if data and len(data) >= 4:
            mids, label, lat, lon = data[0], data[1], data[2], data[3]
            self.map_location_selected.emit(mids, label, lat, lon)

    def set_map_clusters(self, clusters: Sequence[dict[str, Any]]) -> None:
        """Populates the Locations in View list for Map View."""
        self.list_locations_in_view.clear()
        for c in clusters:
            label = str(c.get("label", ""))
            cnt = int(c.get("count", len(c.get("media_ids", []))))
            item = QListWidgetItem(f"📍 {label} ({cnt})")
            item.setData(
                Qt.UserRole,
                (
                    c.get("media_ids", []),
                    label,
                    float(c.get("lat", 0.0)),
                    float(c.get("lon", 0.0)),
                ),
            )
            self.list_locations_in_view.addItem(item)

    def set_view_mode(self, mode: str) -> None:
        """Toggles between standard 'grid' and 'map' mode in RightTagDock."""
        self._view_mode = mode
        if mode == "map":
            self.locations_in_view_container.show()
        else:
            self.locations_in_view_container.hide()

    @property
    def selected_count(self) -> int:
        """Returns the number of currently selected media items."""
        return len(getattr(self, "_selected_ids", []))

    def set_total_view_count(self, count: int) -> None:
        """Updates total view items count for the Information pane empty state."""
        self._total_view_count = max(0, int(count))
        if not self._selected_ids:
            item_w = "item" if self._total_view_count == 1 else "items"
            self.lbl_view_items_count.setText(f"{self._total_view_count} {item_w} in this view")

    def bind_selection(
        self, media_ids: Sequence[int], summary: dict[str, Any]
    ) -> None:
        new_ids = [int(mid) for mid in media_ids]
        if new_ids != list(getattr(self, "_selected_ids", [])):
            # Selection changed: drop any uncommitted half-typed descriptive tag (never committed to either photo)
            self.txt_add_tag.clear_draft()
        self._updating_ui = True
        try:
            self._selected_ids = new_ids
            count = int(summary.get("count", len(self._selected_ids)))

            self._clear_layout(self.people_chips_layout)
            self._clear_layout(self.tags_chips_layout)

            if count == 0:
                self.info_form_frame.setVisible(False)
                self.lbl_view_items_count.setVisible(True)
                item_w = "item" if self._total_view_count == 1 else "items"
                self.lbl_view_items_count.setText(f"{self._total_view_count} {item_w} in this view")
                self.lbl_selection_header.setText("No items selected")
                self.txt_filename.setText("-")
                self.txt_filename.setEnabled(False)
                self.stack_filename.finish_edit("-")
                self.stack_filename.set_editable(False)
                self._set_folder_display("")
                self.date_edit.setEnabled(False)
                self.time_edit.setEnabled(False)
                self.stack_date_time._on_click_override = None
                self.stack_date_time.finish_edit("-")
                self.stack_date_time.set_editable(False)
                self.btn_date_taken.setText("-")
                self.lbl_size.setText("-")
                self.lbl_size.setToolTip("")
                self.star_rating_widget.set_rating(0)
                self._update_flag_button(0, False)
                self.lbl_dimensions.setText("-")
                self.lbl_published.setText("-")
                self.lbl_camera.setText("-")
                self._set_pivot_link(self.lbl_camera, "", "")
                self._set_pivot_link(self.lbl_lens, "", "")
                self._set_pivot_link(self.lbl_film_mode, "", "")
                self._apply_video_info_rows(None)
                self.txt_author.setText("")
                self.txt_author.setEnabled(False)
                self.stack_author.finish_edit("Add an author")
                self.stack_author.set_editable(False)
                self.lbl_exposure.setText("-")
                self.lbl_aperture.setText("-")
                self.lbl_focal_length.setText("-")
                self.lbl_iso.setText("-")
                self.lbl_lat.setText("Unavailable")
                self.lbl_lon.setText("Unavailable")
                self._set_geotag_coords_display(None, None)
                self.txt_caption.clear()
                self.txt_geotag.clear()
                if hasattr(self, "ocr_section_widget"):
                    self.txt_ocr_preview.clear()
                    self.ocr_section_widget.setVisible(False)
                return

            self.lbl_view_items_count.setVisible(False)
            self.info_form_frame.setVisible(True)

            # Face regions & people tags (confirmed, unconfirmed suggestions, unknown detected faces)
            face_regions = summary.get("face_regions") or summary.get("people", [])
            boxless_names = [
                str(p.get("person_name") or p.get("name") or "").strip()
                for p in face_regions
                if int(p.get("state", 1)) == 1
                and (float(p.get("rect_w") or 0.0) <= 0.005 or float(p.get("rect_h") or 0.0) <= 0.005)
                and (p.get("person_name") or p.get("name"))
            ]
            self._face_crop_gen = int(getattr(self, "_face_crop_gen", 0)) + 1
            self._face_chip_by_id: dict[int, QWidget] = {}
            for p in face_regions:
                pname = str(p.get("person_name") or p.get("name") or "").strip()
                fid = int(p.get("face_id") or p.get("region_id") or p.get("id") or 0)
                pid = int(p.get("person_id") or p.get("id") or 0) if (p.get("person_id") or (p.get("id") and pname)) else None
                st = int(p.get("state", 1 if (pid and not p.get("is_unconfirmed")) else 0))
                rw = float(p.get("rect_w") or 0.0)
                rh = float(p.get("rect_h") or 0.0)
                has_valid_rect = rw > 0.001 and rh > 0.001
                blob = p.get("thumbnail_blob")
                if has_valid_rect:
                    pix = QPixmap()
                    if blob:
                        pix.loadFromData(bytes(blob))
                    if pix.isNull():
                        pix = self._crop_face_pixmap_from_photo(summary, p, face_id=fid, size=34)
                    if pix.isNull():
                        pix = make_person_avatar_pixmap(pname or "Unknown", None, size=34, circular=False)
                else:
                    pix = make_person_avatar_pixmap(pname or "Unknown", blob, size=34, circular=False)

                if st == 0 and not pname:
                    # Detected unknown face ("Who is this?")
                    unknown_chip = _UnknownFaceCardWidget(
                        face_id=fid,
                        icon_pixmap=pix,
                        completer=self._people_completer,
                        unlinked_candidates=boxless_names,
                        parent=self.people_chips_container,
                    )
                    if getattr(self, "_is_dark", False):
                        unknown_chip.set_dark_mode(True)
                    unknown_chip.assign_requested.connect(self.assign_face_requested.emit)
                    unknown_chip.dismiss_requested.connect(self.dismiss_face_requested.emit)
                    unknown_chip.hovered_changed.connect(
                        lambda fid_val, hov: self.face_region_hovered.emit(fid_val if hov else None)
                    )
                    unknown_chip.show()
                    if fid > 0:
                        self._face_chip_by_id[fid] = unknown_chip
                    self.people_chips_layout.addWidget(unknown_chip)
                else:
                    # Confirmed person (state == 1) or unconfirmed suggestion (state == 0 with person_name)
                    is_boxless_val = bool(
                        count == 1
                        and st == 1
                        and (float(p.get("rect_w") or 0.0) <= 0.005 or float(p.get("rect_h") or 0.0) <= 0.005)
                    )
                    chip = _PersonTagCardWidget(
                        pid or fid,
                        pname,
                        icon_pixmap=pix,
                        is_unconfirmed=bool(st == 0 or p.get("is_unconfirmed")),
                        face_id=fid,
                        is_boxless=is_boxless_val,
                        parent=self.people_chips_container,
                    )
                    detected_unassigned = [
                        reg for reg in face_regions
                        if int(reg.get("state", 1)) == 0 and not (reg.get("person_name") or reg.get("name"))
                    ]
                    chip.detected_unassigned_faces = detected_unassigned
                    if getattr(self, "_is_dark", False):
                        chip.set_dark_mode(True)
                    chip.locate_face_clicked.connect(self.person_locate_face_requested.emit)
                    chip.link_face_clicked.connect(self.person_link_face_requested.emit)
                    chip.remove_clicked.connect(lambda pid_val, fid_val=fid: (
                        self.remove_face_requested.emit(fid_val) if fid_val else self.person_removed.emit(pid_val)
                    ))
                    chip.search_clicked.connect(self.person_search_requested.emit)
                    chip.view_suggestions_clicked.connect(self.person_view_suggestions_clicked_slot if hasattr(self, "person_view_suggestions_clicked_slot") else self.person_view_suggestions_requested.emit)
                    chip.tag_as_other_clicked.connect(self.person_tag_as_other_requested.emit)
                    chip.set_display_pic_clicked.connect(self.person_set_display_pic_requested.emit)
                    chip.merge_clicked.connect(self.person_merge_requested.emit)
                    chip.rename_clicked.connect(self.person_rename_requested.emit)
                    chip.confirm_clicked.connect(self.person_confirm_requested.emit)
                    chip.reject_suggestion_clicked.connect(self.person_reject_suggestion_requested.emit)
                    chip.hovered_changed.connect(
                        lambda fid_val, hov: self.face_region_hovered.emit(fid_val if hov else None)
                    )
                    chip.hovered_changed.connect(
                        lambda pid_val, hov: self.person_hovered.emit(pid_val, hov)
                    )
                    chip.show()
                    if has_valid_rect and fid > 0:
                        self._face_chip_by_id[fid] = chip
                    self.people_chips_layout.addWidget(chip)

            # Display-level tag deduplication: if both 'Subject/Occasions/Christmas' and 'Christmas' exist, keep only the hierarchical one
            raw_tags = summary.get("tags", [])
            seen_leaf_hier: set[str] = {
                str(t.get("name") or "").lower()
                for t in raw_tags
                if "/" in str(t.get("full_path") or "")
            }
            deduped_display_tags: list[dict[str, Any]] = []
            seen_display_names: set[str] = set()
            for t in raw_tags:
                t_name = str(t.get("name") or "").strip()
                t_path = str(t.get("full_path") or t_name)
                # If flat tag is already represented as leaf of a hierarchical tag, skip
                if "/" not in t_path and t_name.lower() in seen_leaf_hier:
                    continue
                # Also prevent identical names if multiple tags somehow have identical names
                if t_name.lower() in seen_display_names:
                    continue
                seen_display_names.add(t_name.lower())
                deduped_display_tags.append(t)

            for t in deduped_display_tags:
                t_count = int(t.get("count", 1))
                chip = _DescriptiveTagRowWidget(
                    int(t["id"]),
                    str(t["name"]),
                    tag_count=t_count,
                    total_selection_count=count,
                    tooltip=str(t.get("full_path", t["name"])),
                    parent=self.tags_chips_container,
                )
                if getattr(self, "_is_dark", False):
                    chip.set_dark_mode(True)
                chip.remove_clicked.connect(self.tag_removed.emit)
                chip.tag_clicked.connect(lambda tid, _name: self.tag_filter_requested.emit(tid))
                chip.assign_to_all_clicked.connect(self.tag_assign_to_all_requested.emit)
                chip.manage_tags_clicked.connect(self.manage_tags_requested.emit)
                chip.show()
                self.tags_chips_layout.addWidget(chip)

            if count == 1:
                self.lbl_selection_header.setText("1 item selected")
                fname = str(summary.get("filename", "-"))
                self._original_filename = fname
                self.txt_filename.setText(fname)
                self.txt_filename.setEnabled(True)
                self.stack_filename.set_display_text(fname)
                self.stack_filename.finish_edit()
                self.stack_filename.set_editable(True)
                self._set_folder_display(
                    str(summary.get("folder_path") or ""),
                    str(summary.get("folder_name") or ""),
                    multiple=False,
                )

                self._bind_date_taken_display(
                    summary.get("date_taken"),
                    summary.get("mtime"),
                    click_override=None,
                )

                sz_str = format_file_size(float(summary.get("size") or 0))
                self.lbl_size.setText(sz_str)
                self.lbl_size.setToolTip(sz_str)

                rating_val = int(summary.get("rating") or 0)
                self.star_rating_widget.set_rating(rating_val)
                self._current_rating = rating_val
                fl_val = -1 if int(summary.get("is_rejected") or 0) else int(summary.get("flag") or 0)
                fav_val = bool(summary.get("is_favourite") or 0)
                self._update_flag_button(fl_val, fav_val)

                w = summary.get("width")
                h = summary.get("height")
                dim_txt = f"{w} × {h}" if (w and h) else "-"
                if summary.get("is_hdr"):
                    dim_txt = f"{dim_txt} · Ultra HDR" if dim_txt != "-" else "Ultra HDR"
                self.lbl_dimensions.setText(dim_txt)
                self.lbl_published.setText("No")

                from src.utils.media_metadata import format_camera_display_name

                make = str(summary.get("camera_make") or "").strip()
                model = str(summary.get("camera_model") or "").strip()
                self._set_pivot_link(self.lbl_camera, format_camera_display_name(make, model), "Show all photos taken with this camera")
                lens_val = str(summary.get("lens_model") or "").strip()
                film_val = str(summary.get("film_mode") or "").strip()
                self._set_pivot_link(self.lbl_lens, lens_val, "Show all photos taken with this lens")
                self._set_pivot_link(self.lbl_film_mode, film_val, "Show all photos with this film profile")

                author_val = str(summary.get("author") or "").strip()
                self.txt_author.setText(author_val)
                self.txt_author.setEnabled(True)
                self.stack_author.set_display_text(author_val or "Add an author")
                self.stack_author.finish_edit()
                self.stack_author.set_editable(True)

                self.lbl_exposure.setText(f"{summary.get('exposure_time') or '-'}")
                f_num = summary.get("f_number")
                self.lbl_aperture.setText(f"f/{f_num:.1f}" if f_num else "-")
                fl = summary.get("focal_length")
                fl35 = summary.get("focal_length_35mm")
                if fl:
                    fl_txt = f"{fl:g}" if abs(fl - round(fl)) >= 0.05 else f"{int(round(fl))}"
                    if fl35 and abs(float(fl35) - float(fl)) >= 0.5:
                        eq_txt = f"{fl35:g}" if abs(fl35 - round(fl35)) >= 0.05 else f"{int(round(fl35))}"
                        self.lbl_focal_length.setText(f"{fl_txt} mm ({eq_txt} mm eq.)")
                    else:
                        self.lbl_focal_length.setText(f"{fl_txt} mm")
                elif fl35:
                    eq_txt = f"{fl35:g}" if abs(fl35 - round(fl35)) >= 0.05 else f"{int(round(fl35))}"
                    self.lbl_focal_length.setText(f"{eq_txt} mm eq.")
                else:
                    self.lbl_focal_length.setText("-")
                self.lbl_iso.setText(str(summary.get("iso") or "-"))
                self._apply_video_info_rows(summary)

                lat = summary.get("lat")
                lon = summary.get("lon")
                self.lbl_lat.setText(f"{float(lat):.5f}" if lat is not None else "Unavailable")
                self.lbl_lon.setText(f"{float(lon):.5f}" if lon is not None else "Unavailable")
                self._set_geotag_coords_display(lat, lon)

                cap_val = str(summary.get("caption") or "")
                self.txt_caption.setText(cap_val)
                self._last_caption_text = cap_val.strip()
                loc_name = str(summary.get("location_name") or "").strip()
                if not loc_name and lat is not None and lon is not None:
                    try:
                        rev = reverse_geocode(float(lat), float(lon))
                        if rev and rev.get("formatted_address"):
                            loc_name = rev["formatted_address"]
                    except Exception:
                        pass
                self.txt_geotag.setText(loc_name)
                self._last_valid_geotag = loc_name
                if hasattr(self, "ocr_section_widget"):
                    ocr_val = str(summary.get("ocr_text") or "").strip()
                    self.txt_ocr_preview.setPlainText(ocr_val)
                    self.ocr_section_widget.setVisible(bool(ocr_val))
            else:
                lead = summary.get("lead", {})
                self.lbl_selection_header.setText(f"{count} items selected")
                self.txt_filename.setText(f"Multiple files ({count})")
                self.txt_filename.setEnabled(False)
                self.stack_filename.set_display_text(f"Multiple files ({count})")
                self.stack_filename.finish_edit()
                self.stack_filename.set_editable(False)
                mult_folders = bool(summary.get("multiple_folders", False))
                if mult_folders:
                    self._set_folder_display("", multiple=True)
                else:
                    self._set_folder_display(
                        str(summary.get("folder_path") or lead.get("folder_path") or ""),
                        str(summary.get("folder_name") or lead.get("folder_name") or ""),
                        multiple=False,
                    )

                self._bind_date_taken_display(
                    lead.get("date_taken"),
                    lead.get("mtime"),
                    click_override=self.change_time_requested.emit,
                )

                total_sz = f"{format_file_size(float(summary.get('total_size') or 0))} total"
                self.lbl_size.setText(total_sz)
                self.lbl_size.setToolTip(total_sz)

                common_rating = summary.get("common_rating")
                r_val = int(common_rating) if common_rating is not None else 0
                self.star_rating_widget.set_rating(r_val)
                self._current_rating = r_val

                common_flag = summary.get("common_flag")
                common_fav = summary.get("common_favourite")
                self._update_flag_button(
                    int(common_flag) if common_flag is not None else 0,
                    bool(common_fav) if common_fav is not None else False,
                )

                self.lbl_dimensions.setText("-")
                self.lbl_published.setText("-")
                self._set_pivot_link(self.lbl_camera, "", "")
                self._set_pivot_link(self.lbl_lens, "", "")
                self._set_pivot_link(self.lbl_film_mode, "", "")
                self.txt_author.setText("-")
                self.txt_author.setEnabled(False)
                self.stack_author.set_display_text("-")
                self.stack_author.finish_edit()
                self.stack_author.set_editable(False)
                self.lbl_exposure.setText("-")
                self.lbl_aperture.setText("-")
                self.lbl_focal_length.setText("-")
                self.lbl_iso.setText("-")
                self._apply_video_info_rows(None)
                lead_lat = lead.get("lat")
                lead_lon = lead.get("lon")
                self.lbl_lat.setText(f"{float(lead_lat):.5f}" if lead_lat is not None else "Unavailable")
                self.lbl_lon.setText(f"{float(lead_lon):.5f}" if lead_lon is not None else "Unavailable")
                self._set_geotag_coords_display(lead_lat, lead_lon)

                cap_val = str(lead.get("caption") or "")
                self.txt_caption.setText(cap_val)
                self._last_caption_text = cap_val.strip()
                common_loc = str(summary.get("common_location_name") or lead.get("location_name") or "").strip()
                if not common_loc and lead_lat is not None and lead_lon is not None:
                    try:
                        rev = reverse_geocode(float(lead_lat), float(lead_lon))
                        if rev and rev.get("formatted_address"):
                            common_loc = rev["formatted_address"]
                    except Exception:
                        pass
                self.txt_geotag.setText(common_loc)
                self._last_valid_geotag = common_loc
                if hasattr(self, "ocr_section_widget"):
                    self.txt_ocr_preview.clear()
                    self.ocr_section_widget.setVisible(False)
        finally:
            self._updating_ui = False

    def _apply_video_info_rows(self, summary: dict[str, Any] | None) -> None:
        """Shows Duration/Bitrate/Frame rate for a single video; Camera/Author/Exposure/... otherwise."""
        is_video = bool(summary and summary.get("is_video"))
        form = getattr(self, "_info_form", None)
        if form is None:
            return
        if is_video and summary is not None:
            total = int(round(float(summary.get("duration") or 0.0)))
            hh, rem = divmod(total, 3600)
            mm, ss = divmod(rem, 60)
            self.lbl_duration.setText(f"{hh:02d}:{mm:02d}:{ss:02d}")
            self.lbl_bitrate.setText(f"{int(summary.get('bitrate_kbps') or 0)}kbps")
            self.lbl_frame_rate.setText(f"{float(summary.get('fps') or 0.0):g} frames/sec")
        photo_rows = (
            self.lbl_camera,
            self.stack_author,
            self.lbl_exposure,
            self.lbl_aperture,
            self.lbl_focal_length,
            self.lbl_iso,
        )
        video_rows = (self.lbl_duration, self.lbl_bitrate, self.lbl_frame_rate)
        for w in photo_rows:
            form.setRowVisible(w, not is_video)
        for w in video_rows:
            form.setRowVisible(w, is_video)
        lens_vis = (not is_video) and bool(summary) and bool(str(summary.get("lens_model") or "").strip())
        film_vis = (not is_video) and bool(summary) and bool(str(summary.get("film_mode") or "").strip())
        form.setRowVisible(self.lbl_lens, lens_vis)
        form.setRowVisible(self.lbl_film_mode, film_vis)

    def update_enthusiast_fields(self, media_id: int, enriched: dict[str, Any]) -> None:
        """Refresh conditional Lens / Film Profile / 35mm eq. labels in place after async enrichment."""
        if getattr(self, "_selected_ids", []) != [int(media_id)]:
            return
        form = getattr(self, "_info_form", None)
        if form is None:
            return
        lens_val = str(enriched.get("lens_model") or "").strip()
        if lens_val:
            self._set_pivot_link(self.lbl_lens, lens_val, "Show all photos taken with this lens")
            form.setRowVisible(self.lbl_lens, True)
        film_val = str(enriched.get("film_mode") or "").strip()
        if film_val:
            self._set_pivot_link(self.lbl_film_mode, film_val, "Show all photos with this film profile")
            form.setRowVisible(self.lbl_film_mode, True)
        fl35 = enriched.get("focal_length_35mm")
        if fl35:
            cur_fl = self.lbl_focal_length.text().strip()
            eq_txt = f"{fl35:g}" if abs(fl35 - round(fl35)) >= 0.05 else f"{int(round(fl35))}"
            if cur_fl == "-":
                self.lbl_focal_length.setText(f"{eq_txt} mm eq.")
            elif "eq." not in cur_fl and cur_fl.endswith(" mm"):
                self.lbl_focal_length.setText(f"{cur_fl} ({eq_txt} mm eq.)")

    def _update_star_buttons(self, rating: int) -> None:
        self._current_rating = max(0, min(5, int(rating)))
        self.star_rating_widget.set_rating(self._current_rating)

    def _make_info_cull_icon(self, kind: str, active: bool) -> QIcon:
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QLinearGradient, QPainterPath, QPolygonF

        pm = QPixmap(30, 30)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        muted = QColor("#94A3B8")
        if kind == "pick":
            banner = QPolygonF([QPointF(9.0, 5.5), QPointF(24.5, 10.5), QPointF(9.0, 16.0)])
            if active:
                grad = QLinearGradient(9.0, 5.5, 9.0, 16.5)
                grad.setColorAt(0.0, QColor("#F87171"))
                grad.setColorAt(0.5, QColor("#DC2626"))
                grad.setColorAt(1.0, QColor("#991B1B"))
                p.setPen(QPen(QColor("#7F1D1D"), 1.1))
                p.setBrush(grad)
                p.drawPolygon(banner)
                p.setPen(QPen(QColor("#CBD5E1"), 2.2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(8, 5, 8, 25)
            else:
                p.setPen(QPen(muted, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawLine(8, 5, 8, 25)
                p.drawPolygon(banner)
        elif kind == "reject":
            p.setPen(QPen(QColor("#CBD5E1") if active else muted, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawLine(8, 5, 8, 25)
            banner = QPolygonF([QPointF(8.0, 5.5), QPointF(23.5, 10.5), QPointF(8.0, 16.0)])
            p.drawPolygon(banner)
            p.setPen(QPen(QColor("#EF4444") if active else QColor("#94A3B8"), 2.6 if active else 2.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(5, 24, 25, 5)
        elif kind == "fav":
            from PySide6.QtCore import QRectF
            cx, cy, r = 15.0, 15.0, 7.8
            hpath = QPainterPath()
            hpath.moveTo(cx, cy + 1.0 * r)
            hpath.cubicTo(cx - 1.15 * r, cy + 0.30 * r, cx - 1.20 * r, cy - 0.72 * r, cx - 0.64 * r, cy - 0.96 * r)
            hpath.cubicTo(cx - 0.28 * r, cy - 1.12 * r, cx - 0.06 * r, cy - 0.76 * r, cx, cy - 0.46 * r)
            hpath.cubicTo(cx + 0.06 * r, cy - 0.76 * r, cx + 0.28 * r, cy - 1.12 * r, cx + 0.64 * r, cy - 0.96 * r)
            hpath.cubicTo(cx + 1.20 * r, cy - 0.72 * r, cx + 1.15 * r, cy + 0.30 * r, cx, cy + 1.0 * r)
            if active:
                hgrad = QLinearGradient(cx, cy - r, cx, cy + r)
                hgrad.setColorAt(0.0, QColor("#FB7185"))
                hgrad.setColorAt(1.0, QColor("#E11D48"))
                p.setPen(Qt.NoPen)
                p.setBrush(hgrad)
            else:
                p.setPen(QPen(muted, 2.0))
                p.setBrush(Qt.NoBrush)
            p.drawPath(hpath)
        p.end()
        pm.setDevicePixelRatio(2.0)
        return QIcon(pm)

    def _update_flag_button(self, flag: int, is_favourite: bool | None = None) -> None:
        self._current_flag = int(flag) if int(flag) in (-1, 0, 1) else (1 if flag else 0)
        if is_favourite is not None:
            self._current_favourite = bool(is_favourite)
        if self._current_flag == -1:
            self.btn_flag.setIcon(self._make_info_cull_icon("reject", True))
            self.btn_flag.setToolTip("Rejected — click to clear flag (Z / X / U)")
            flag_bg = "rgba(239, 68, 68, 38)"
        elif self._current_flag == 1:
            self.btn_flag.setIcon(self._make_info_cull_icon("pick", True))
            self.btn_flag.setToolTip("Picked — click to mark Rejected (Z / X / U)")
            flag_bg = "rgba(220, 38, 38, 42)"
        else:
            self.btn_flag.setIcon(self._make_info_cull_icon("pick", False))
            self.btn_flag.setToolTip("Unflagged — click to mark Picked (Z / X / U)")
            flag_bg = "transparent"
        if hasattr(self, "btn_info_fav"):
            self.btn_info_fav.setVisible(True)
            self.btn_info_fav.setIcon(self._make_info_cull_icon("fav", self._current_favourite))
            self.btn_info_fav.setToolTip("Unfavourite (F)" if self._current_favourite else "Favourite (F)")

        for btn in (self.btn_flag, getattr(self, "btn_info_fav", None)):
            if btn is not None:
                btn.setStyleSheet(
                    "QPushButton { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0px; } "
                    "QPushButton:hover { background: rgba(148, 163, 184, 45); border: 1px solid rgba(148, 163, 184, 90); }"
                )

    # -------------------------------------------------------------------------
    # Editing Slots
    # -------------------------------------------------------------------------
    def _on_filename_return(self) -> None:
        if self._updating_ui or not self._selected_ids or len(self._selected_ids) != 1:
            self.stack_filename.finish_edit()
            return
        new_name = self.txt_filename.text().strip()
        self.stack_filename.finish_edit(new_name or self._original_filename or "-")
        if new_name and new_name != self._original_filename:
            self._original_filename = new_name
            self.filename_committed.emit(new_name)

    @staticmethod
    def _format_compact_folder_path(clean_path: str, max_len: int = 34) -> str:
        """Format folder path like 'D:/Users/M...Photos/September trip' for the Info pane."""
        norm = clean_path.replace("\\", "/").rstrip("/")
        if not norm:
            return "-"
        if len(norm) <= max_len:
            return norm
        parts = [p for p in norm.split("/") if p]
        if len(parts) <= 2:
            keep_tail = max(10, max_len - 12)
            return f"{norm[:max_len - keep_tail - 3]}...{norm[-keep_tail:]}"
        # Prefer showing drive/root prefix + '...' + parent/leaf (e.g. 'D:/Users/M...Photos/September trip')
        tail = f"{parts[-2]}/{parts[-1]}"
        if len(tail) > max_len - 8:
            tail = parts[-1]
            if len(tail) > max_len - 10:
                tail = tail[-(max_len - 10):]
        head_budget = max(6, max_len - len(tail) - 3)
        head = norm[:head_budget].rstrip("/")
        return f"{head}...{tail}"

    def _set_geotag_coords_display(self, lat: Any, lon: Any) -> None:
        if lat is not None and lon is not None:
            try:
                coord_txt = f"{float(lat):.5f}, {float(lon):.5f}"
                self._current_coords_str = coord_txt
                if hasattr(self, "txt_geotag"):
                    self.txt_geotag._current_coords_str = coord_txt
                    self.txt_geotag.set_bias_coords(float(lat), float(lon))
                    self.txt_geotag.setToolTip(
                        f"Coordinates: {coord_txt}\nRight-click to copy coordinates"
                    )
                return
            except Exception:
                pass
        self._current_coords_str = ""
        if hasattr(self, "txt_geotag"):
            self.txt_geotag._current_coords_str = ""
            self.txt_geotag.set_bias_coords(None, None)
            self.txt_geotag.setToolTip("Add a geotag location (city, landmark, or address)")

    def _on_geotag_coords_clicked(self) -> None:
        if hasattr(self, "txt_geotag"):
            self.txt_geotag._copy_coordinates()

    def _set_folder_display(self, folder_path: str, folder_name: str = "", *, multiple: bool = False) -> None:
        if not hasattr(self, "folder_breadcrumb"):
            return
        clean_path = (folder_path or "").strip()
        if multiple:
            self._current_folder_path = ""
            self._folder_is_multiple = True
        elif clean_path:
            self._current_folder_path = clean_path
            self._folder_is_multiple = False
        else:
            self._current_folder_path = ""
            self._folder_is_multiple = False
        if clean_path and not multiple:
            win = self.window()
            norm_target = os.path.normcase(os.path.normpath(clean_path))
            cached = getattr(self, "_cached_catalog_folder_paths", None)
            if cached is None or norm_target not in cached:
                dock = getattr(win, "left_nav_dock", None)
                items = getattr(dock, "_folder_items", None) if dock is not None else None
                if items:
                    cached = [str(it.data(0, Qt.ItemDataRole.UserRole + 3) or "") for it in items.values()]
                elif hasattr(win, "catalog_repo") and win.catalog_repo is not None:
                    try:
                        cached = [str(r.get("path") or "") for r in win.catalog_repo.get_folders()]
                    except Exception:
                        cached = None
                if cached is not None:
                    self._cached_catalog_folder_paths = {
                        os.path.normcase(os.path.normpath(p)) for p in cached if p
                    }
                    self.folder_breadcrumb.set_catalog_paths(self._cached_catalog_folder_paths)
        self.folder_breadcrumb.set_folder(clean_path, multiple=multiple)

    def _update_folder_link_style(self) -> None:
        if hasattr(self, "folder_breadcrumb"):
            from src.ui.theme_tokens import get_theme_tokens

            theme_name = getattr(self, "_theme_name", "") or ("dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
            self.folder_breadcrumb.apply_theme_tokens(get_theme_tokens(theme_name))

    def _emit_pivot_filter(self, lbl: _ClickableFolderLabel, sig: Any) -> None:
        val = lbl.text().strip()
        if val and val != "-":
            sig.emit(val)

    def _set_pivot_link(self, lbl: _ClickableFolderLabel, value: str, tooltip: str) -> None:
        clean = str(value or "").strip()
        if clean and clean != "-":
            lbl.setText(clean)
            lbl.setToolTip(tooltip)
            lbl.set_clickable(True)
        else:
            lbl.setText("-" if lbl is getattr(self, "lbl_camera", None) else "")
            lbl.setToolTip("")
            lbl.set_clickable(False)
        self._update_pivot_link_style(lbl)

    def _update_pivot_link_style(self, lbl: _ClickableFolderLabel) -> None:
        is_dark = getattr(self, "_is_dark", False)
        if lbl.is_clickable():
            col, hover_col = ("#60A5FA", "#93C5FD") if is_dark else ("#0066CC", "#004C99")
            lbl.setStyleSheet(
                f"QLabel#InfoPivotLinkLabel {{ color: {col}; font-family: 'Segoe UI'; font-size: 9pt; background: transparent; border: none; }} "
                f"QLabel#InfoPivotLinkLabel:hover {{ color: {hover_col}; text-decoration: underline; }}"
            )
        else:
            col = "#E2E8F0" if is_dark else "#1E293B"
            lbl.setStyleSheet(
                f"QLabel#InfoPivotLinkLabel {{ color: {col}; font-family: 'Segoe UI'; font-size: 9pt; background: transparent; border: none; }}"
            )

    def _bind_date_taken_display(
        self,
        raw_dt: Any,
        raw_mtime: Any,
        *,
        click_override: Callable[[], None] | None,
    ) -> None:
        has_dt = raw_dt is not None and int(raw_dt) != 0
        has_mtime = raw_mtime is not None and int(raw_mtime) != 0
        eff_ts = int(raw_dt) if has_dt else (int(raw_mtime) if has_mtime else None)
        prefill_ts = eff_ts if eff_ts is not None else int(QDateTime.currentSecsSinceEpoch())
        self._current_date_taken_ts = int(raw_dt) if has_dt else 0
        qdt = QDateTime.fromSecsSinceEpoch(prefill_ts, QTimeZone.utc())
        self.date_edit.setDate(qdt.date())
        self.time_edit.setTime(qdt.time())
        self.time_edit.setToolTip(qdt.time().toString("HH:mm"))
        if eff_ts is not None:
            dt_str = qdt.toString("dd/MM/yyyy HH:mm")
            self.btn_date_taken.setText(dt_str)
            self.stack_date_time.set_display_text(dt_str)
            tip = "" if has_dt else "File modified date (no EXIF Date taken — click to set)"
        else:
            self.btn_date_taken.setText("No date taken")
            self.stack_date_time.set_display_text("No date taken")
            tip = "No capture date in file metadata"
        self.stack_date_time.setToolTip(tip)
        self.stack_date_time.view_label.setToolTip(tip)
        self.date_edit.setEnabled(True)
        self.time_edit.setEnabled(True)
        self.stack_date_time._on_click_override = click_override
        self.stack_date_time.finish_edit()
        self.stack_date_time.set_editable(True)
        if eff_ts is None:
            self._apply_undated_label_style()

    def _apply_undated_label_style(self) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens("dark" if getattr(self, "_is_dark", False) else "wlpg_aero")
        self.stack_date_time.view_label.setStyleSheet(
            f"QLabel {{ color: {tok.text_secondary}; font-family: 'Segoe UI'; font-size: 9pt; "
            f"font-style: italic; border: none; margin: 0px; padding: 0px; }} "
            f"QLabel:hover {{ background: {tok.bg_hover}; text-decoration: underline; }}"
        )

    def _on_datetime_committed(self) -> None:
        if self._updating_ui or not self._selected_ids:
            self.stack_date_time.finish_edit()
            return
        qdate = self.date_edit.date()
        qtime = self.time_edit.time()
        qdt = QDateTime(qdate, qtime, QTimeZone.utc())
        ts = int(qdt.toSecsSinceEpoch())
        self.time_edit.setToolTip(qtime.toString("HH:mm"))
        self.stack_date_time.setToolTip("")
        self.stack_date_time.view_label.setToolTip("")
        self.stack_date_time.set_editable(True)
        self.stack_date_time.finish_edit(qdt.toString("dd/MM/yyyy HH:mm"))
        if ts != self._current_date_taken_ts:
            self._current_date_taken_ts = ts
            self.date_taken_edited.emit(ts)

    def _on_author_return(self) -> None:
        if self._updating_ui or not self._selected_ids:
            self.stack_author.finish_edit()
            return
        new_author = self.txt_author.text().strip()
        self.stack_author.finish_edit(new_author or "Add an author")
        self.author_committed.emit(new_author)

    def _on_hover_rating_changed(self, new_rating: int) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        self._current_rating = new_rating
        self.rating_edited.emit(new_rating)

    def _on_star_button_clicked(self, star_idx: int) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        self.star_rating_widget.on_star_clicked(star_idx)

    def _on_flag_button_clicked(self) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        new_flag = 1 if self._current_flag == 0 else (-1 if self._current_flag == 1 else 0)
        self._update_flag_button(new_flag)
        self.flag_edited.emit(new_flag)

    def _on_favourite_button_clicked(self) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        new_fav = not self._current_favourite
        self._update_flag_button(self._current_flag, new_fav)
        self.favourite_edited.emit(new_fav)

    def _on_caption_return_pressed(self) -> None:
        self._on_caption_editing_finished()
        QTimer.singleShot(0, self.txt_caption.clearFocus)

    def _on_caption_editing_finished(self) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        new_cap = self.txt_caption.text().strip()
        if new_cap == getattr(self, "_last_caption_text", ""):
            return
        self._last_caption_text = new_cap
        self.caption_committed.emit(new_cap)

    def commit_caption(self, caption_text: str | None = None) -> None:
        if caption_text is not None:
            self.txt_caption.setText(caption_text)
        new_cap = self.txt_caption.text().strip()
        self._last_caption_text = new_cap
        self.caption_committed.emit(new_cap)

    def _on_geotag_committed(self) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        if getattr(self, "_ignore_next_geotag_return", False):
            self._ignore_next_geotag_return = False
            QTimer.singleShot(0, self.txt_geotag.clearFocus)
            return

        raw = self.txt_geotag.text().strip()
        popup = self.txt_geotag._completer.popup() if hasattr(self.txt_geotag, "_completer") else None
        if popup is not None and popup.isVisible():
            popup.hide()

        if not raw:
            if getattr(self, "_last_valid_geotag", ""):
                self._last_valid_geotag = ""
                self._on_geotag_cleared()
            QTimer.singleShot(0, self.txt_geotag.clearFocus)
            return

        if raw == getattr(self, "_last_valid_geotag", ""):
            QTimer.singleShot(0, self.txt_geotag.clearFocus)
            return

        # Auto-select the first valid item from the autocomplete list if available
        places = getattr(self.txt_geotag, "_current_places", None) or []
        chosen = next(
            (p for p in places if p.get("formatted_address", "").lower() == raw.lower()),
            None,
        )
        if chosen is None and places:
            chosen = next(
                (p for p in places if raw.lower() in p.get("formatted_address", "").lower()),
                places[0],
            )
        if chosen is not None and chosen.get("lat") is not None and chosen.get("lon") is not None:
            fmt = str(chosen["formatted_address"])
            lat, lon = float(chosen["lat"]), float(chosen["lon"])
            self.txt_geotag.setText(fmt)
            self._last_valid_geotag = fmt
            self.lbl_lat.setText(f"{lat:.5f}")
            self.lbl_lon.setText(f"{lon:.5f}")
            self._set_geotag_coords_display(lat, lon)
            if self.lbl_geotag_status is not None:
                self.lbl_geotag_status.setVisible(False)
            self.geotag_edited.emit(fmt)
            QTimer.singleShot(0, self.txt_geotag.clearFocus)
            return

        bias_lat, bias_lon = self.txt_geotag._effective_bias()
        lat, lon, fmt = resolve_location_query(
            raw,
            allow_network=False,
            db_engine=getattr(self.txt_geotag, "_db_engine", None),
            bias_lat=bias_lat,
            bias_lon=bias_lon,
        )
        if lat is not None and lon is not None and fmt:
            self.txt_geotag.setText(fmt)
            self._last_valid_geotag = fmt
            self.lbl_lat.setText(f"{float(lat):.5f}")
            self.lbl_lon.setText(f"{float(lon):.5f}")
            self._set_geotag_coords_display(lat, lon)
            if self.lbl_geotag_status is not None:
                self.lbl_geotag_status.setVisible(False)
            self.geotag_edited.emit(fmt)
            QTimer.singleShot(0, self.txt_geotag.clearFocus)
            return

        # No offline match: let MainWindow try online lookup asynchronously (and resolve status cleanly)
        if self.lbl_geotag_status is not None:
            self.lbl_geotag_status.setText("Searching...")
            self.lbl_geotag_status.setVisible(True)
        self.geotag_edited.emit(raw)
        QTimer.singleShot(0, self.txt_geotag.clearFocus)

    def revert_invalid_geotag(self, invalid_query: str = "", *, status: str = "empty") -> None:
        """Restores the previous valid geotag and resolves the status indicator cleanly."""
        self.txt_geotag.setText(getattr(self, "_last_valid_geotag", ""))
        if self.lbl_geotag_status is not None:
            msg = (
                "Offline — cities only"
                if status == "offline"
                else "Lookup failed"
                if status == "error"
                else "No matches found"
            )
            self.lbl_geotag_status.setText(msg)
            self.lbl_geotag_status.setToolTip("Try adding a town, or click the pin to pick on map")
            self.lbl_geotag_status.setVisible(True)
            QTimer.singleShot(
                3500,
                lambda expected=msg: self.lbl_geotag_status.setVisible(False)
                if self.lbl_geotag_status is not None and self.lbl_geotag_status.text() == expected
                else None,
            )

    def _on_custom_place_selected(self, custom_label: str) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        clean = str(custom_label or "").strip()
        if not clean:
            return
        self._ignore_next_geotag_return = True
        QTimer.singleShot(0, lambda: setattr(self, "_ignore_next_geotag_return", False))
        self._last_valid_geotag = clean
        self.txt_geotag.setText(clean)
        if self.lbl_geotag_status is not None:
            self.lbl_geotag_status.setVisible(False)
        self.custom_geotag_selected.emit(clean)
        QTimer.singleShot(0, self.txt_geotag.clearFocus)

    def _on_place_selected(self, place_name: str, lat: float, lon: float) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        self._ignore_next_geotag_return = True
        QTimer.singleShot(0, lambda: setattr(self, "_ignore_next_geotag_return", False))
        self._last_valid_geotag = place_name
        self.txt_geotag.setCursorPosition(0)
        self.lbl_lat.setText(f"{lat:.5f}")
        self.lbl_lon.setText(f"{lon:.5f}")
        self._set_geotag_coords_display(lat, lon)
        self.geotag_edited.emit(place_name)
        QTimer.singleShot(0, self.txt_geotag.clearFocus)

    def _on_geotag_cleared(self) -> None:
        if self._updating_ui or not self._selected_ids:
            return
        self._last_valid_geotag = ""
        self.lbl_lat.setText("Unavailable")
        self.lbl_lon.setText("Unavailable")
        self._set_geotag_coords_display(None, None)
        self.geotag_edited.emit("")

    def _on_add_tag_return(self) -> None:
        text = self.txt_add_tag.text().strip()
        if text:
            self.txt_add_tag.record_used_tag(text)
            self.txt_add_tag.clear()
            self.tag_added.emit(text)

    def _on_tag_completer_activated(self, text: str) -> None:
        val = text.strip()
        if val:
            self.txt_add_tag.record_used_tag(val)
            self.txt_add_tag.clear()
            QTimer.singleShot(0, self.txt_add_tag.clear)
            self.tag_added.emit(val)

    def add_descriptive_tag_text(self, tag_path: str) -> None:
        self.txt_add_tag.setText(tag_path)
        self._on_add_tag_return()

    def _on_add_person_return(self) -> None:
        text = self.txt_add_person.text().strip()
        if text:
            self.txt_add_person.clear()
            self.person_added.emit(text)

    def _on_person_completer_activated(self, text: str) -> None:
        val = text.strip()
        if val:
            self.txt_add_person.clear()
            self.person_added.emit(val)

    def add_person_tag_text(self, person_name: str) -> None:
        self.txt_add_person.setText(person_name)
        self._on_add_person_return()

    def apply_theme_mode(self, theme_name: str) -> None:
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        if hasattr(self, "_dl_depth_hint"):
            self._dl_depth_hint.apply_theme(tok.name)
        self.set_dark_mode(tok.is_dark)

    def refresh_depth_addon_hint(self) -> None:
        if hasattr(self, "_dl_depth_hint"):
            self._dl_depth_hint.refresh_visibility()

    def set_dark_mode(self, is_dark: bool) -> None:
        """Applies Dark Studio or standard light styling to the Right Tag & Caption / Fine-Tune Dock."""
        from src.ui.theme_tokens import get_theme_tokens, is_dark_theme

        self._is_dark = bool(is_dark)
        cur_name = getattr(self, "_theme_name", "")
        if not cur_name or (is_dark != is_dark_theme(cur_name)):
            self._theme_name = "dark" if is_dark else "wlpg_aero"
        theme_key = (self._is_dark, self._theme_name)
        if getattr(self, "_applied_theme_key", None) == theme_key:
            return
        self._applied_theme_key = theme_key
        self._apply_stylesheet()
        if hasattr(self, "lbl_custom_inspector_title"):
            self.lbl_custom_inspector_title.setStyleSheet(
                f"color: {'#93C5FD' if is_dark else '#0F4C81'}; background: transparent;"
            )
        if hasattr(self, "page_custom_inspector"):
            bg = "#1B1E24" if is_dark else "#FFFFFF"
            self.page_custom_inspector.setStyleSheet(f"QWidget#CustomInspectorPage {{ background-color: {bg}; }}")
        if hasattr(self, "page_video_unavailable"):
            bg = "#1B1E24" if is_dark else "#FFFFFF"
            card_bg = "#22262E" if is_dark else "#F8FAFC"
            card_border = "#2D323B" if is_dark else "#E2E8F0"
            title_c = "#93C5FD" if is_dark else "#0F4C81"
            msg_c = "#E2E8F0" if is_dark else "#1E293B"
            sub_c = "#94A3B8" if is_dark else "#64748B"
            btn_bg = "#262B34" if is_dark else "#FFFFFF"
            btn_border = "#3B4252" if is_dark else "#CBD5E1"
            btn_hover = "#2E3440" if is_dark else "#F1F5F9"
            self.page_video_unavailable.setStyleSheet(f"QWidget#VideoUnavailablePage {{ background-color: {bg}; }}")
            if hasattr(self, "_video_unavail_card"):
                self._video_unavail_card.setStyleSheet(
                    f"QFrame#VideoUnavailableCard {{ background-color: {card_bg}; border: 1px solid {card_border}; border-radius: 8px; }}"
                )
            self.lbl_video_unavail_title.setStyleSheet(f"color: {title_c}; border: none; background: transparent;")
            self.lbl_video_unavail_msg.setStyleSheet(f"color: {msg_c}; border: none; background: transparent;")
            self.lbl_video_unavail_sub.setStyleSheet(f"color: {sub_c}; border: none; background: transparent;")
            self.btn_video_unavail_info.setStyleSheet(
                f"QPushButton {{ background: {btn_bg}; color: {msg_c}; border: 1px solid {btn_border}; border-radius: 4px; padding: 5px 12px; font-weight: 600; }}"
                f"QPushButton:hover {{ background: {btn_hover}; border-color: #3B82F6; }}"
            )
        if hasattr(self, "custom_inspector_scroll"):
            hosted = self.custom_inspector_scroll.widget()
            if hosted is not None and hasattr(hosted, "apply_theme_mode"):
                hosted.apply_theme_mode(self._theme_name)

        # Update splitter handle
        if hasattr(self, "info_splitter"):
            for i in range(self.info_splitter.count()):
                h = self.info_splitter.handle(i)
                if h is not None:
                    h._is_dark = self._is_dark
                    h.update()

        # Update click-to-edit stacks and inputs
        for st in (
            getattr(self, "stack_filename", None),
            getattr(self, "stack_date_time", None),
            getattr(self, "stack_author", None),
        ):
            if st is not None:
                st.set_dark_mode(self._is_dark)

        tok = get_theme_tokens(self._theme_name)
        inp_qss = (
            f"background-color: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 2px; "
            f"padding: 1px 4px; font-family: 'Segoe UI'; font-size: 8.5pt;"
        )
        for inp_attr in ("txt_filename", "txt_author"):
            inp = getattr(self, inp_attr, None)
            if inp is not None:
                inp.setStyleSheet(
                    f"QLineEdit {{ {inp_qss} }} QLineEdit:focus {{ border-color: {tok.accent}; }}"
                )
        for dt_attr, cls_name in (("date_edit", "QDateEdit"), ("time_edit", "QTimeEdit")):
            dt_w = getattr(self, dt_attr, None)
            if dt_w is not None:
                dt_w.setStyleSheet(
                    f"{cls_name} {{ {inp_qss} padding: 1px 2px; }} "
                    f"{cls_name}:focus {{ border-color: {tok.accent}; }}"
                )
        if hasattr(self, "list_locations_in_view"):
            self.list_locations_in_view.setStyleSheet(
                f"QListWidget {{ border: 1px solid {tok.border_subtle}; border-radius: 2px; "
                f"background: {tok.bg_elevated}; color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 9pt; }} "
                f"QListWidget::item {{ padding: 3px 6px; color: {tok.text_primary}; }} "
                f"QListWidget::item:hover {{ background-color: {tok.bg_hover}; }} "
                f"QListWidget::item:selected {{ background-color: {tok.selection_bg}; color: {tok.selection_text}; font-weight: 600; }}"
            )
        if hasattr(self, "_locations_sep"):
            self._locations_sep.setStyleSheet(f"color: {tok.border_subtle};")

        if hasattr(self, "lbl_view_items_count"):
            self.lbl_view_items_count.setStyleSheet(
                f"color: {'#94A3B8' if is_dark else '#475569'}; font-family: 'Segoe UI'; font-size: 9pt; padding-top: 2px;"
            )
        if hasattr(self, "lbl_selection_header"):
            self.lbl_selection_header.setStyleSheet(
                f"color: {'#94A3B8' if is_dark else '#64748B'}; font-family: 'Segoe UI'; font-size: 9pt;"
            )

        # Update form labels inside info_form_frame regardless of current visibility
        if hasattr(self, "info_form_frame") and hasattr(self, "_info_form"):
            form = self._info_form
            for row in range(form.rowCount()):
                lbl_item = form.itemAt(row, QFormLayout.LabelRole)
                if lbl_item and isinstance(lbl_item.widget(), QLabel):
                    lbl_item.widget().setStyleSheet(
                        f"color: {'#94A3B8' if is_dark else '#475569'}; font-family: 'Segoe UI'; font-size: 9pt;"
                    )
                fld_item = form.itemAt(row, QFormLayout.FieldRole)
                if fld_item and isinstance(fld_item.widget(), QLabel):
                    fld_widget = fld_item.widget()
                    if fld_widget in (
                        getattr(self, "lbl_camera", None),
                        getattr(self, "lbl_lens", None),
                        getattr(self, "lbl_film_mode", None),
                    ):
                        continue
                    fld_widget.setStyleSheet(
                        f"color: {'#E2E8F0' if is_dark else '#1E293B'}; font-family: 'Segoe UI'; font-size: 9pt;"
                    )
        if hasattr(self, "folder_breadcrumb"):
            self._update_folder_link_style()
        for _pl in (getattr(self, "lbl_camera", None), getattr(self, "lbl_lens", None), getattr(self, "lbl_film_mode", None)):
            if _pl is not None:
                self._update_pivot_link_style(_pl)

        # Update existing people/tag chips only if visible
        if hasattr(self, "people_chips_layout") and self.isVisible():
            for i in range(self.people_chips_layout.count()):
                w = self.people_chips_layout.itemAt(i).widget()
                if w and hasattr(w, "set_dark_mode"):
                    w.set_dark_mode(self._is_dark)
        if hasattr(self, "tags_chips_layout") and self.isVisible():
            for i in range(self.tags_chips_layout.count()):
                w = self.tags_chips_layout.itemAt(i).widget()
                if w and hasattr(w, "set_dark_mode"):
                    w.set_dark_mode(self._is_dark)

    def _apply_stylesheet(self) -> None:
        is_dark = getattr(self, "_is_dark", False)
        if is_dark:
            self.container.setStyleSheet(
                """
                QFrame#RightSidebarContainer {
                    background-color: #1B1E24;
                    border-left: 1px solid #2D323B;
                }
                """
            )
            if hasattr(self, "page_info"):
                self.page_info.setStyleSheet("QWidget#InfoPage { background-color: #1B1E24; }")
            if hasattr(self, "info_splitter"):
                self.info_splitter.setStyleSheet("QSplitter#InfoSplitter { background-color: #1B1E24; }")
                for i in range(self.info_splitter.count()):
                    w = self.info_splitter.widget(i)
                    if isinstance(w, QScrollArea):
                        w.setStyleSheet("QScrollArea { background-color: #1B1E24; border: none; }")
                        if w.widget():
                            w.widget().setStyleSheet("")
            self.setStyleSheet(
                """
                QDockWidget#TagAndCaptionDock {
                    background: #1B1E24;
                    background-color: #1B1E24;
                }
                QFrame#RightSidebarContainer {
                    background-color: #1B1E24;
                    border-left: 1px solid #2D323B;
                }
                QWidget#InfoPage {
                    background-color: #1B1E24;
                }
                QSplitter#InfoSplitter {
                    background-color: #1B1E24;
                }
                QScrollArea {
                    background-color: #1B1E24;
                    border: none;
                }
                QScrollArea > QWidget > QWidget {
                    background-color: #1B1E24;
                }
                QFrame#FineTuneGroup {
                    background: #22262E;
                    border: 1px solid #2D323B;
                    border-radius: 4px;
                }
                QFrame#FineTuneGroup QLabel {
                    color: #E2E8F0;
                    background: transparent;
                }
                QPushButton#FineTuneGroupTitle {
                    color: #60A5FA;
                    font-family: 'Segoe UI';
                    font-size: 11.5pt;
                    font-weight: 500;
                    border: none;
                    background: transparent;
                    text-align: left;
                    padding: 0 0 2px 0;
                }
                QLabel#SliderHeaderLabel {
                    color: #E2E8F0;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    border: none;
                    background: transparent;
                }
                QLabel#val_lbl {
                    color: #94A3B8;
                    font-family: 'Segoe UI';
                    font-size: 9pt;
                    font-weight: 600;
                    border: none;
                    background: transparent;
                    padding-right: 2px;
                }
                QLabel#SliderHeaderLabel:disabled,
                QLabel#val_lbl:disabled {
                    color: #64748B;
                }
                QPushButton#FineTuneActionBtn,
                QPushButton#FineTuneResetBtn,
                QPushButton#DepthCutoutBtn {
                    background: #262B34;
                    border: 1px solid #3B4252;
                    border-radius: 3px;
                    color: #E2E8F0;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    font-weight: 600;
                    padding: 2px 8px;
                }
                QPushButton#DepthCutoutBtn {
                    padding: 3px 6px;
                    text-align: left;
                }
                QPushButton#FineTuneActionBtn:hover,
                QPushButton#DepthCutoutBtn:hover {
                    background: #2E3440;
                    border-color: #60A5FA;
                }
                QPushButton#FineTuneResetBtn:hover {
                    background: #3B1F24;
                    border-color: #F87171;
                    color: #FCA5A5;
                }
                QFrame#FineTuneCompareBar { background: #22262E; border: 1px solid #3B4252; border-radius: 4px; }
                QPushButton#FineTuneCompareSegLeft, QPushButton#FineTuneCompareSegRight {
                    background: transparent; border: none; color: #E2E8F0; font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600; padding: 0 8px;
                }
                QPushButton#FineTuneCompareSegLeft { border-right: 1px solid #3B4252; border-top-left-radius: 3px; border-bottom-left-radius: 3px; }
                QPushButton#FineTuneCompareSegRight { border-top-right-radius: 3px; border-bottom-right-radius: 3px; }
                QPushButton#FineTuneCompareSegLeft:hover, QPushButton#FineTuneCompareSegRight:hover { background: #2C3340; color: #FFFFFF; }
                QPushButton#FineTuneCompareSegLeft:pressed, QPushButton#FineTuneCompareSegRight:checked { background: #1E3A5F; color: #93C5FD; }
                QPushButton#FineTuneResetLinkBtn { background: transparent; border: 1px solid #2D323B; border-radius: 4px; color: #94A3B8; font-family: 'Segoe UI'; font-size: 8pt; padding: 0 8px; }
                QPushButton#FineTuneResetLinkBtn:hover { background: #3B1F24; border-color: #F87171; color: #FCA5A5; }
                QPushButton#FineTuneActionBtn:pressed,
                QPushButton#DepthCutoutBtn:pressed {
                    background: #1E3A5F;
                    border-color: #3B82F6;
                }
                QPushButton#FineTuneActionBtn:checked {
                    background: #2563EB;
                    border-color: #60A5FA;
                    color: #FFFFFF;
                }
                QFrame#RegionScopeBar {
                    background: #1C2129;
                    border: 1px solid #303846;
                    border-radius: 5px;
                }
                QPushButton#FineTuneSegmentBtn {
                    background: #222730;
                    border: 1px solid #3B4252;
                    border-right: none;
                    color: #CBD5E1;
                    font-family: 'Segoe UI';
                    font-size: 8pt;
                    padding: 2px 4px;
                }
                QPushButton#FineTuneSegmentBtn[seg="first"] {
                    border-top-left-radius: 4px;
                    border-bottom-left-radius: 4px;
                }
                QPushButton#FineTuneSegmentBtn[seg="last"] {
                    border-right: 1px solid #3B4252;
                    border-top-right-radius: 4px;
                    border-bottom-right-radius: 4px;
                }
                QPushButton#FineTuneSegmentBtn:hover {
                    background: #2E3440;
                    color: #F8FAFC;
                }
                QPushButton#FineTuneSegmentBtn:checked {
                    background: #2563EB;
                    color: #FFFFFF;
                    border-color: #3B82F6;
                    font-weight: 600;
                }
                QPushButton#FineTuneMaskToggleBtn {
                    background: #222730;
                    border: 1px solid #3B4252;
                    border-radius: 3px;
                    color: #CBD5E1;
                    font-family: 'Segoe UI';
                    font-size: 7.5pt;
                    padding: 1px 7px;
                }
                QPushButton#FineTuneMaskToggleBtn:hover {
                    background: #2E3440;
                    border-color: #60A5FA;
                    color: #F8FAFC;
                }
                QPushButton#FineTuneMaskToggleBtn:checked {
                    background: #DC2626;
                    border-color: #EF4444;
                    color: #FFFFFF;
                    font-weight: 600;
                }
                QPushButton#FineTuneMaskToggleBtn:disabled {
                    background: transparent;
                    border-color: #2A303C;
                    color: #64748B;
                }
                QPushButton#FineTuneSubBtn {
                    background-color: #252B36;
                    border: 1px solid #3B4252;
                    border-radius: 3px;
                    color: #E2E8F0;
                    padding: 1px 6px;
                    font-size: 11px;
                }
                QPushButton#FineTuneSubBtn:hover {
                    background-color: #2E3440;
                    border-color: #60A5FA;
                    color: #F8FAFC;
                }
                QPushButton#FineTuneSubBtn:checked {
                    background-color: #2563EB;
                    border: 1px solid #3B82F6;
                    color: #FFFFFF;
                    font-weight: 600;
                }
                QPushButton#FineTunePillBtn {
                    padding: 2px 10px;
                    border: 1px solid #3B4252;
                    background: #222730;
                    color: #CBD5E1;
                    border-radius: 3px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                }
                QPushButton#FineTunePillBtn:hover {
                    background: #2E3440;
                    border-color: #60A5FA;
                    color: #F8FAFC;
                }
                QPushButton#FineTunePillBtn:checked {
                    background: #2563EB;
                    color: #FFFFFF;
                    border-color: #1D4ED8;
                    font-weight: 600;
                }
                QToolButton#OcrToggleBtn {
                    border: none;
                    background: transparent;
                    color: #60A5FA;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    font-weight: 600;
                    padding: 0;
                }
                QToolButton#OcrCopyBtn {
                    font-size: 8pt;
                    padding: 1px 16px 1px 8px;
                    border: 1px solid #3B4252;
                    border-radius: 3px;
                    background: #262B34;
                    color: #E2E8F0;
                }
                QToolButton#OcrCopyBtn:hover {
                    background: #2E3440;
                    border-color: #60A5FA;
                }
                QToolButton#OcrCopyBtn::menu-button {
                    border-left: 1px solid #3B4252;
                    width: 14px;
                }
                QToolButton#OcrCopyBtn::menu-button:hover {
                    background: #3B4252;
                }
                QPlainTextEdit#OcrPreviewEdit {
                    background: #14171B;
                    border: 1px solid #333A45;
                    border-radius: 4px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    color: #E2E8F0;
                    padding: 4px;
                }
                QPlainTextEdit#OcrPreviewEdit[readOnly="false"] {
                    background: #181E27;
                    border: 1px solid #60A5FA;
                }
                QLabel#SectionTitle {
                    color: #60A5FA;
                    font-family: 'Segoe UI';
                    font-size: 10.5pt;
                    font-weight: 600;
                    border: none;
                    background: transparent;
                    margin-top: 6px;
                }
                QLineEdit#InlineEdit {
                    background: transparent;
                    border: 1px solid transparent;
                    border-radius: 3px;
                    padding: 3px 6px;
                    font-family: 'Segoe UI';
                    font-size: 8.5pt;
                    color: #E2E8F0;
                }
                QLineEdit#InlineEdit:hover {
                    background: #1E2530;
                    border: 1px solid #475569;
                }
                QLineEdit#InlineEdit:focus {
                    background: #14171B;
                    border: 1px solid #3B82F6;
                }
                """
            )
            self._apply_fine_tune_contrast_styles(True)
            return

        self.container.setStyleSheet(
            """
            QFrame#RightSidebarContainer {
                background-color: #FFFFFF;
                border-left: 1px solid qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #DCE7F5, stop:0.08 #B7D1EE, stop:0.92 #B7D1EE, stop:1 #DCE7F5);
            }
            """
        )
        if hasattr(self, "page_info"):
            self.page_info.setStyleSheet("QWidget#InfoPage { background-color: #FFFFFF; }")
        if hasattr(self, "info_splitter"):
            self.info_splitter.setStyleSheet("QSplitter#InfoSplitter { background-color: #FFFFFF; }")
            for i in range(self.info_splitter.count()):
                w = self.info_splitter.widget(i)
                if isinstance(w, QScrollArea):
                    w.setStyleSheet("QScrollArea { background-color: #FFFFFF; border: none; }")
                    if w.widget():
                        w.widget().setStyleSheet("")
        self.setStyleSheet(
            """
            QDockWidget#TagAndCaptionDock {
                background: #FFFFFF;
                background-color: #FFFFFF;
            }
            QFrame#RightSidebarContainer {
                background-color: #FFFFFF;
                border-left: 1px solid qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #DCE7F5, stop:0.08 #B7D1EE, stop:0.92 #B7D1EE, stop:1 #DCE7F5);
            }
            QWidget#InfoPage {
                background-color: #FFFFFF;
            }
            QSplitter#InfoSplitter {
                background-color: #FFFFFF;
            }
            QScrollArea {
                background-color: #FFFFFF;
                border: none;
            }
            QScrollArea > QWidget > QWidget {
                background-color: #FFFFFF;
            }
            QLabel#SectionTitle {
                color: #1B5E9E;
                font-family: 'Segoe UI';
                font-size: 10.5pt;
                font-weight: 500;
                border: none;
                background: transparent;
                margin-top: 6px;
            }
            QFrame#FineTuneGroup {
                background: #FFFFFF;
                border: 1px solid #D2DFEE;
                border-radius: 4px;
            }
            QPushButton#FineTuneGroupTitle {
                color: #1B5E9E;
                font-family: 'Segoe UI';
                font-size: 11.5pt;
                font-weight: 500;
                border: none;
                background: transparent;
                text-align: left;
                padding: 0 0 2px 0;
            }
            QLabel#SliderHeaderLabel {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 9pt;
                border: none;
                background: transparent;
            }
            QLabel#val_lbl {
                color: #5A7A9E;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 600;
                border: none;
                background: transparent;
                padding-right: 2px;
            }
            QLabel#SliderHeaderLabel:disabled,
            QLabel#val_lbl:disabled {
                color: #94A3B8;
            }
            QPushButton#FineTuneActionBtn,
            QPushButton#FineTuneResetBtn,
            QPushButton#DepthCutoutBtn {
                background-color: #F7FAFD;
                border: 1px solid #B5D2ED;
                border-radius: 3px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
                font-weight: 600;
                padding: 2px 8px;
            }
            QPushButton#DepthCutoutBtn {
                padding: 3px 6px;
                text-align: left;
            }
            QPushButton#FineTuneActionBtn:hover,
            QPushButton#DepthCutoutBtn:hover {
                background: #E4F0FC;
                border-color: #7BA7C9;
            }
            QPushButton#FineTuneResetBtn:hover {
                background: #FFF1F0;
                border-color: #FFA39E;
                color: #CF1322;
            }
            QFrame#FineTuneCompareBar { background: #FFFFFF; border: 1px solid #BFD4EB; border-radius: 4px; }
            QPushButton#FineTuneCompareSegLeft, QPushButton#FineTuneCompareSegRight {
                background: transparent; border: none; color: #1E395B; font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600; padding: 0 8px;
            }
            QPushButton#FineTuneCompareSegLeft { border-right: 1px solid #D3E2F2; border-top-left-radius: 3px; border-bottom-left-radius: 3px; }
            QPushButton#FineTuneCompareSegRight { border-top-right-radius: 3px; border-bottom-right-radius: 3px; }
            QPushButton#FineTuneCompareSegLeft:hover, QPushButton#FineTuneCompareSegRight:hover { background: #EEF5FD; color: #154B87; }
            QPushButton#FineTuneCompareSegLeft:pressed, QPushButton#FineTuneCompareSegRight:checked { background: #DBEAFE; color: #1D4ED8; }
            QPushButton#FineTuneResetLinkBtn { background: transparent; border: 1px solid #DCE7F2; border-radius: 4px; color: #5A7089; font-family: 'Segoe UI'; font-size: 8pt; padding: 0 8px; }
            QPushButton#FineTuneResetLinkBtn:hover { background: #FFF1F0; border-color: #FFA39E; color: #CF1322; }
            QPushButton#FineTuneActionBtn:pressed,
            QPushButton#DepthCutoutBtn:pressed {
                background: #CCE4F7;
                border-color: #3399FF;
            }
            QPushButton#FineTuneActionBtn:checked {
                background: #2563EB;
                border-color: #1D4ED8;
                color: #FFFFFF;
            }
            QFrame#RegionScopeBar {
                background: #F4F8FC;
                border: 1px solid #D2DFEE;
                border-radius: 5px;
            }
            QPushButton#FineTuneSegmentBtn {
                background: #FFFFFF;
                border: 1px solid #B5D2ED;
                border-right: none;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8pt;
                padding: 2px 4px;
            }
            QPushButton#FineTuneSegmentBtn[seg="first"] {
                border-top-left-radius: 4px;
                border-bottom-left-radius: 4px;
            }
            QPushButton#FineTuneSegmentBtn[seg="last"] {
                border-right: 1px solid #B5D2ED;
                border-top-right-radius: 4px;
                border-bottom-right-radius: 4px;
            }
            QPushButton#FineTuneSegmentBtn:hover {
                background: #E4F0FC;
            }
            QPushButton#FineTuneSegmentBtn:checked {
                background: #2563EB;
                color: #FFFFFF;
                border-color: #1D4ED8;
                font-weight: 600;
            }
            QPushButton#FineTuneMaskToggleBtn {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 3px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 7.5pt;
                padding: 1px 7px;
            }
            QPushButton#FineTuneMaskToggleBtn:hover {
                background: #E4F0FC;
                border-color: #7BA7C9;
            }
            QPushButton#FineTuneMaskToggleBtn:checked {
                background: #DC2626;
                border-color: #B91C1C;
                color: #FFFFFF;
                font-weight: 600;
            }
            QPushButton#FineTuneMaskToggleBtn:disabled {
                background: transparent;
                border-color: #DCE5F0;
                color: #94A3B8;
            }
            QPushButton#FineTuneSubBtn {
                background-color: #F1F5F9;
                border: 1px solid #CBD5E1;
                border-radius: 3px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 7.5pt;
                padding: 1px 6px;
            }
            QPushButton#FineTuneSubBtn:hover {
                background-color: #E4F0FC;
                border-color: #7BA7C9;
            }
            QPushButton#FineTuneSubBtn:checked {
                background-color: #2563EB;
                border: 1px solid #1D4ED8;
                color: #FFFFFF;
                font-weight: 600;
            }
            QPushButton#FineTunePillBtn {
                padding: 2px 10px;
                border: 1px solid #B5D2ED;
                background: #F7FAFD;
                color: #1E395B;
                border-radius: 3px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }
            QPushButton#FineTunePillBtn:hover {
                background: #E4F0FC;
                border-color: #7BA7C9;
            }
            QPushButton#FineTunePillBtn:checked {
                background: #2563EB;
                color: #FFFFFF;
                border-color: #1D4ED8;
                font-weight: 600;
            }
            QToolButton#OcrToggleBtn {
                border: none;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 600;
                padding: 0;
            }
            QToolButton#OcrCopyBtn {
                font-size: 8pt;
                padding: 1px 16px 1px 8px;
                border: 1px solid #CBD5E1;
                border-radius: 3px;
                background: #F8FAFC;
                color: #1E395B;
            }
            QToolButton#OcrCopyBtn:hover {
                background: #E2E8F0;
                border-color: #94A3B8;
            }
            QToolButton#OcrCopyBtn::menu-button {
                border-left: 1px solid #CBD5E1;
                width: 14px;
            }
            QToolButton#OcrCopyBtn::menu-button:hover {
                background: #CBD5E1;
            }
            QPlainTextEdit#OcrPreviewEdit {
                background: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 4px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #0F172A;
                padding: 4px;
            }
            QPlainTextEdit#OcrPreviewEdit[readOnly="false"] {
                background: #FFFFFF;
                border: 1px solid #0078D7;
            }
            QLineEdit#InlineEdit {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 3px 6px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                color: #1E395B;
            }
            QLineEdit#InlineEdit:hover {
                background: #EEF5FC;
                border: 1px solid #9EC0E0;
            }
            QLineEdit#InlineEdit:focus {
                background: #FFFFFF;
                border: 1px solid #1E293B;
            }
            """
        )
        self._apply_fine_tune_contrast_styles(is_dark)

    def _apply_fine_tune_contrast_styles(self, is_dark: bool) -> None:
        """Apply explicit widget-level contrast styles so theme QSS never turns buttons white-on-white."""
        sub_css = (
            "QPushButton { background-color: #252B36; border: 1px solid #475569; color: #F1F5F9; "
            "border-radius: 3px; padding: 1px 6px; font-size: 12px; }"
            "QPushButton:hover { background-color: #334155; border-color: #60A5FA; }"
            "QPushButton:checked { background-color: #2563EB; border-color: #3B82F6; color: #FFFFFF; font-weight: 600; }"
            "QPushButton:disabled { background-color: #1E242E; border-color: #2D3542; color: #64748B; }"
            if is_dark
            else "QPushButton { background-color: #F1F5F9; border: 1px solid #CBD5E1; color: #1E293B; "
            "border-radius: 3px; padding: 1px 6px; font-size: 12px; }"
            "QPushButton:hover { background-color: #E4F0FC; border-color: #7BA7C9; color: #0F172A; }"
            "QPushButton:checked { background-color: #2563EB; border-color: #1D4ED8; color: #FFFFFF; font-weight: 600; }"
            "QPushButton:disabled { background-color: #F8FAFC; border-color: #E2E8F0; color: #94A3B8; }"
        )
        widgets: list[Any] = [
            getattr(self, "btn_curve_scurve", None),
            getattr(self, "btn_curve_reset", None),
            getattr(self, "btn_wb_eyedropper", None),
            getattr(self, "btn_import_cube_lut", None),
            getattr(self, "btn_hsl_reset", None),
            getattr(self, "btn_mask_show", None),
            getattr(self, "btn_mask_hide", None),
            getattr(self, "btn_region_brush_clear", None),
            getattr(self, "btn_region_reset", None),
        ]
        widgets.extend(getattr(self, "_hsl_tab_buttons", {}).values())
        for w in widgets:
            if w is not None:
                w.setStyleSheet(sub_css)

        circle_css = (
            "QPushButton { background: transparent; border: none; border-radius: 4px; padding: 2px; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 0.08); }"
            "QPushButton:checked { background: rgba(255, 255, 255, 0.12); }"
            if is_dark
            else "QPushButton { background: transparent; border: none; border-radius: 4px; padding: 2px; }"
            "QPushButton:hover { background: rgba(15, 23, 42, 0.06); }"
            "QPushButton:checked { background: rgba(37, 99, 235, 0.10); }"
        )
        for ch_key, cb in getattr(self, "_curve_ch_buttons", {}).items():
            cb.setStyleSheet(circle_css)
            cb.setIcon(self._make_curve_channel_icon(ch_key, is_checked=cb.isChecked(), is_dark=is_dark))

        if hasattr(self, "btn_wb_eyedropper") and self.btn_wb_eyedropper is not None:
            self.btn_wb_eyedropper.setIcon(
                self._make_mask_tool_icon(
                    "eyedropper", 16, is_checked=self.btn_wb_eyedropper.isChecked(), is_dark=is_dark
                )
            )

        tile_css = (
            "QPushButton { background-color: #252B36; border: 1px solid #475569; border-radius: 5px; padding: 2px; }"
            "QPushButton:hover { background-color: #334155; border-color: #60A5FA; }"
            "QPushButton:checked { background-color: #2563EB; border: 1px solid #3B82F6; }"
            "QPushButton:disabled { background-color: #1E242E; border-color: #2D3542; }"
            if is_dark
            else "QPushButton { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 5px; padding: 2px; }"
            "QPushButton:hover { background-color: #E4F0FC; border-color: #7BA7C9; }"
            "QPushButton:checked { background-color: #2563EB; border: 1px solid #1D4ED8; }"
            "QPushButton:disabled { background-color: #F1F5F9; border-color: #E2E8F0; }"
        )
        tile_widgets: list[Any] = [
            getattr(self, "btn_region_paint", None),
            getattr(self, "btn_region_erase", None),
            getattr(self, "btn_mask_invert", None),
        ]
        tile_widgets.extend(getattr(self, "_region_scope_buttons", {}).values())
        for tw in tile_widgets:
            if tw is not None:
                tw.setStyleSheet(tile_css)
        if hasattr(self, "_refresh_region_indicators"):
            self._refresh_region_indicators()

        if hasattr(self, "btn_mask_fill") and self.btn_mask_fill is not None:
            mask_fill_css = (
                "QPushButton { background-color: #252B36; border: 1px solid #475569; border-radius: 3px; padding: 0px; }"
                "QPushButton:hover { background-color: #334155; border-color: #60A5FA; }"
                "QPushButton:checked { background-color: #252B36; border: 1px solid #475569; }"
                "QPushButton:checked:hover { background-color: #334155; border-color: #60A5FA; }"
                if is_dark
                else "QPushButton { background-color: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 3px; padding: 0px; }"
                "QPushButton:hover { background-color: #E4F0FC; border-color: #7BA7C9; }"
                "QPushButton:checked { background-color: #F1F5F9; border: 1px solid #CBD5E1; }"
                "QPushButton:checked:hover { background-color: #E4F0FC; border-color: #7BA7C9; }"
            )
            self.btn_mask_fill.setStyleSheet(mask_fill_css)

        from src.ui.theme_tokens import build_combobox_qss

        combo_css = build_combobox_qss(is_dark, compact=True)
        view_css = (
            "QAbstractItemView { background-color: #1B1E24; color: #E2E8F0; "
            "selection-background-color: #2563EB; selection-color: #FFFFFF; outline: none; }"
            if is_dark
            else "QAbstractItemView { background-color: #FFFFFF; color: #1E293B; "
            "selection-background-color: #E4F0FC; selection-color: #0F172A; outline: none; }"
        )
        for cmb_attr in ("cmb_look_profile", "cmb_curve_preset", "cmb_wb_preset"):
            cmb = getattr(self, cmb_attr, None)
            if cmb is not None:
                cmb.setStyleSheet(combo_css)
                if cmb.view() is not None:
                    cmb.view().setStyleSheet(view_css)

        from src.ui.theme_tokens import get_theme_tokens, make_chevron_icon

        tok = get_theme_tokens(is_dark=is_dark)
        drawer_css = (
            f"QPushButton {{ text-align: left; background: transparent; border: none; "
            f"border-top: 1px solid {tok.border_subtle}; border-radius: 0px; "
            f"padding: 6px 2px; color: {tok.text_primary}; font-weight: 600; font-size: 12px; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; }}"
        )
        for d_attr in ("drawer_tone_curve", "drawer_color_mixer", "dl_drawer_shaping"):
            drw = getattr(self, d_attr, None)
            if drw is not None and hasattr(drw, "btn_toggle"):
                drw.btn_toggle.setStyleSheet(drawer_css)
                if hasattr(drw, "set_chevron_color"):
                    drw.set_chevron_color(tok.text_secondary)
        ocr_btn = getattr(self, "btn_ocr_toggle", None)
        if ocr_btn is not None:
            ocr_btn.setIcon(make_chevron_icon(expanded=ocr_btn.isChecked(), color=tok.text_secondary, size=12))


RightTagDock = TagAndCaptionDock
