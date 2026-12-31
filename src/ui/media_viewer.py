"""
SingleMediaViewer (QWidget) for Essentials Photo Gallery.
Reuses ImageGraphicsView, CropScene, EditCommand (QUndoCommand), ClickableVideoWidget,
and MouseOverlay from legacy_reference/imgBrowserv13.py.
Implements WLPG's Full-Size Viewer & 'Fix / Fine-Tune' Adjustments Drawer:
- Zoom modes ('fit', 'fill', '100%', 'custom')
- Anchored CropScene rubber-band crop
- Auto adjust, Exposure/Contrast, Saturation/Warmth, Straighten, and Preset Effect tiles
- Non-destructive '.OriginalFiles' backup stashing on save & 'Revert to original'
- Static-image-only (is_video == 0) Face Region tagging rectangle overlay
- Integrated QMediaPlayer + QAudioOutput video playback
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QMovie,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QTransform,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class _MasterRenderSignals(QObject):
    """Signals emitted by _MasterRenderRunnable upon background completion."""

    finished = Signal(int, object, object, object, bool)


class _MasterRenderRunnable(QRunnable):
    """Runs the full-resolution render_adjusted_image pass on a worker thread."""

    def __init__(
        self,
        gen: int,
        media_id: Any,
        master_rgb: np.ndarray,
        master_alpha: np.ndarray | None,
        recipe: PhotoAdjustmentRecipe,
        mask_overlay: bool,
        signals_parent: QObject | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.gen = gen
        self.media_id = media_id
        self.master_rgb = master_rgb
        self.master_alpha = master_alpha
        self.recipe = recipe
        self.mask_overlay = mask_overlay
        self.signals = _MasterRenderSignals(signals_parent)

    def run(self) -> None:
        rendered_np = None
        rendered_alpha = None
        try:
            rendered_np = render_adjusted_image(
                self.master_rgb, self.recipe, media_id=self.media_id
            )
            h, w, _c = rendered_np.shape
            rendered_alpha = (
                transform_alpha_for_recipe(self.master_alpha, self.recipe, target_hw=(h, w))
                if self.master_alpha is not None
                else None
            )
        except Exception:
            rendered_np = None
            rendered_alpha = None
        finally:
            try:
                self.signals.finished.emit(
                    self.gen, self.media_id, rendered_np, rendered_alpha, self.mask_overlay
                )
            except RuntimeError:
                pass

from src.ui.legacy_widgets import ImageGraphicsView
from src.ui.video_playback_helper import (
    BoundedVideoWidget,
    attach_video_player_diagnostics,
    load_viewer_video_source,
    release_media_player_source,
    toggle_viewer_video_playback,
)
from src.imaging.image_loader import (
    decode_raw_to_srgb,
    transform_alpha_for_recipe,
)
from src.ui.crop_tool import (
    CropRatioComboBox,
    CropScene,
)
from src.ui.markup_overlay import (
    MarkupFloatingToolbar,
    MarkupElement,
    get_markup_element_bounds,
    get_markup_element_unrotated_rect,
    scale_markup_element,
    translate_markup_element,
    render_markup_element_pixmap,
    make_round_rotation_cursor,
    _DraggableGripHandle,
)
from src.ui.icon_provider import make_symbol_icon, make_wlpg_icon
from src.ui.tag_someone_dialog import TagSomeoneDialog
from src.imaging.opencv_engine import (
    PhotoAdjustmentRecipe,
    analyze_auto_adjust,
    detect_auto_straighten_angle,
    invalidate_stage_cache,
    render_adjusted_image,
)

from src.ui import viewer_retouch_controller as _retouch_ctrl
from src.ui import viewer_save_helper as _save_helper
from src.ui import viewer_markup_controller as _markup_ctrl
from src.ui import viewer_face_tagging as _face_ctrl
from src.ui.viewer_face_tagging import (
    _InlineFaceNamePopup,
    _FaceNameBadgeItem,
    _FaceHoverRegionItem,
    _FaceAdjustToolbar,
    _FaceTagTargetBoxItem,
    _TagSomeonePopup,
)
from src.ui.viewer_retouch_controller import PixelArrayUndoCommand

def pil_to_qimage(pil_img: Image.Image) -> QImage:
    """Converts a PIL Image (RGB/RGBA) to a standalone QImage copy."""
    if pil_img.mode != "RGBA":
        rgba = pil_img.convert("RGBA")
    else:
        rgba = pil_img
    raw = rgba.tobytes("raw", "RGBA")
    qimg = QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888)
    return qimg.copy()












# _VirtualLightGizmoItem moved to src.ui.viewer_depth_light_controller






from src.ui.viewer_save_helper import RecipeUndoCommand


from src.ui.viewer_save_helper import _AlphaCutoutUndoCommand


class _DraggableFloatingToolbar(QFrame):
    """Floating overlay toolbar with drag handle and viewport boundary clamping."""
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dragging: bool = False
        self._drag_pos: QPoint = QPoint()
        self._user_positioned: bool = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._is_dragging = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if getattr(self, "_is_dragging", False) and (event.buttons() & Qt.LeftButton):
            p = self.parentWidget()
            if p is not None:
                new_pos = event.globalPosition().toPoint() - self._drag_pos
                max_x = max(10, p.width() - self.width() - 10)
                max_y = max(10, p.height() - self.height() - 10)
                self.move(max(10, min(new_pos.x(), max_x)), max(10, min(new_pos.y(), max_y)))
                self._user_positioned = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._is_dragging = False
        super().mouseReleaseEvent(event)


class SingleMediaViewer(QWidget):
    """
    Single-Image / Video Viewer and 'Fix' Adjustments Editor.
    """

    closed = Signal()
    navigate_requested = Signal(int)                              # -1 (prev) or +1 (next)
    rotate_requested = Signal(bool)                               # True = CW, False = CCW
    pixel_edit_saved = Signal(int, str)                           # (media_id, backup_path)
    pixel_edit_saved_as_copy = Signal(int, str)                  # (original_media_id, new_path)
    pixel_edit_reverted = Signal(int)                             # media_id
    face_region_tagged = Signal(int, str, float, float, float, float)  # (media_id, name, rx, ry, rw, rh)
    face_region_named = Signal(int, str)                               # (face_id, person_name)
    face_suggestion_confirmed = Signal(int, int)                       # (person_id, face_id)
    face_suggestion_rejected = Signal(int, int)                        # (person_id, face_id)
    zoom_percent_changed = Signal(int)
    image_changed = Signal(object)                                # emitted with current PIL Image
    recipe_changed = Signal(object)                               # emitted with current PhotoAdjustmentRecipe
    straighten_preview_changed = Signal(float)                    # emitted while adjusting straighten in crop bar
    wb_eyedropper_finished = Signal()                             # emitted when WB eyedropper finishes or cancels
    region_brush_size_shortcut_changed = Signal(int)              # synced back to Fine Tune brush size slider
    virtual_lights_canvas_changed = Signal(list, int)             # (virtual_lights, selected_idx)
    status_message_requested = Signal(str, int)                  # (message, timeout_ms)
    markup_mode_changed = Signal(bool)                           # emitted when markup mode enters/exits
    crop_mode_changed = Signal(bool)                             # emitted when crop mode enters/exits
    video_trim_mode_changed = Signal(bool)                       # emitted when video trim mode enters/exits
    crop_ui_state_changed = Signal()                             # emitted when crop ribbon controls need sync
    split_compare_changed = Signal(bool)                         # emitted when split-curtain compare toggles
    doc_override_requested = Signal(list, object)                # (media_ids, override: None | 0 | 1 | 2)
    markup_saved = Signal()                                      # emitted after markup save succeeds
    markup_rotation_changed = Signal(float)                      # emitted when active markup element rotation changes
    markup_selection_changed = Signal(bool, bool)                # (has_selection, is_text_element)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SingleMediaViewer")
        self.setFocusPolicy(Qt.StrongFocus)

        self.current_media_id: int | None = None
        self._saved_recipe_available: bool = False
        self.current_file_path: Path | None = None
        self.current_is_video: bool = False
        self.master_pil_image: Image.Image | None = None
        self.master_np_rgb: np.ndarray | None = None
        self.master_alpha: np.ndarray | None = None
        self.display_proxy_rgb: np.ndarray | None = None
        self.display_proxy_alpha: np.ndarray | None = None
        self.scrub_proxy_rgb: np.ndarray | None = None
        self.scrub_proxy_alpha: np.ndarray | None = None
        self._is_animated_image: bool = False
        self._anim_movie: QMovie | None = None
        self._proxy_scale: float = 1.0
        self._scrub_proxy_scale: float = 1.0
        self._is_sliding: bool = False
        self._master_render_gen: int = 0
        self._master_render_dirty: bool = False
        self._inflight_master_renders: set[QRunnable] = set()
        self._master_render_timer = QTimer(self)
        self._master_render_timer.setSingleShot(True)
        self._master_render_timer.setInterval(250)
        self._master_render_timer.timeout.connect(self._flush_master_render)
        self.current_pil_image: Image.Image | None = None
        self.current_recipe: PhotoAdjustmentRecipe = PhotoAdjustmentRecipe()
        self._recipe_before_slider: PhotoAdjustmentRecipe | None = None
        self.current_zoom_mode: Literal["fit", "fill", "100", "custom"] = "fit"
        self._zoom_locked: bool = False
        self._logical_image_size: tuple[int, int] | None = None
        from src.ui.viewer_prefetch_cache import ViewerPrefetchCache
        self._prefetch_cache = ViewerPrefetchCache(self)
        self.is_crop_mode: bool = False
        self.is_face_tag_mode: bool = False
        self.is_wb_eyedropper_mode: bool = False
        self._region_brush_region: str = ""
        self._region_brush_mode: str = ""
        self._region_brush_size: int = 40
        self._region_brush_smart: bool = True
        self._is_painting_region_mask: bool = False
        self._region_brush_before_recipe: PhotoAdjustmentRecipe | None = None
        self._depth_light_active: bool = False
        self._virtual_light_gizmos_visible: bool = True
        self._selected_virtual_light_idx: int = 0
        self._virtual_light_gizmo_items: list[_VirtualLightGizmoItem] = []
        self._active_gizmo_drag: tuple[_VirtualLightGizmoItem, str] | None = None
        self._dragging_virtual_light: bool = False

        # Retouch (Magic Eraser) state
        self.is_retouch_mode: bool = False
        self._use_ribbon_markup_controls: bool = False
        self.retouch_radius: int = 20
        self.main_window: Any = None
        self._retouch_active: bool = False
        self._retouch_mask: np.ndarray | None = None
        self._retouch_preview_items: list[Any] = []
        self._retouch_last_master_pt: tuple[int, int] | None = None

        # Red Eye state
        self.is_red_eye_mode: bool = False
        self._red_eye_active: bool = False
        self._red_eye_start_pos: QPointF | None = None
        self._red_eye_item: QGraphicsRectItem | None = None

        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(30)
        self._preserve_undo_on_load: bool = False
        self.undo_stack.canUndoChanged.connect(lambda _: self.update_revert_state())
        self.undo_stack.cleanChanged.connect(lambda _: self.update_revert_state())
        self.undo_stack.indexChanged.connect(lambda _: self.update_revert_state())
        self._face_overlay_items: list[QGraphicsItem] = []
        self._current_people_regions: list[dict] = []
        self._face_target_item: _FaceTagTargetBoxItem | None = None
        self._face_tag_replace_person_id: int | None = None
        self._drawing_face_start_pos: QPointF | None = None
        self._highlighted_person_id: int | None = None
        self._highlighted_region_id: int | None = None

        root_hbox = QHBoxLayout(self)
        root_hbox.setContentsMargins(0, 0, 0, 0)
        root_hbox.setSpacing(0)

        # ---------------------------------------------------------------------
        # 1. Central Stack: Page 0 = ImageGraphicsView + CropScene, Page 1 = Video Player
        # ---------------------------------------------------------------------
        self.media_stack = QStackedWidget(self)
        self.media_stack.setFrameShape(QFrame.NoFrame)

        # Page 0: Image Viewer
        self.graphics_view = ImageGraphicsView(main_window=self, parent=self)
        self.graphics_view.setFrameShape(QFrame.NoFrame)
        self.graphics_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.graphics_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scene = CropScene(self.graphics_view)
        self._alpha_backdrop_item = QGraphicsRectItem()
        self._alpha_backdrop_item.setZValue(-1.0)
        self._alpha_backdrop_item.setPen(Qt.NoPen)
        self._alpha_backdrop_item.setBrush(self._make_checkerboard_brush(False))
        self._alpha_backdrop_item.setVisible(False)
        self.scene.addItem(self._alpha_backdrop_item)
        self.pixmap_item = QGraphicsPixmapItem()
        self.pixmap_item.setTransformationMode(Qt.SmoothTransformation)
        self.scene.addItem(self.pixmap_item)
        self.scene.pixmap_item = self.pixmap_item
        self.scene.crop_applied.connect(self.apply_crop)
        self.scene.crop_cancelled.connect(lambda: self.set_crop_mode(False))
        self.scene.crop_flip_requested.connect(self._on_crop_swap_clicked)
        self.scene.crop_grid_cycle_requested.connect(self._on_crop_grid_clicked)
        self.scene.crop_rect_updated.connect(self._on_crop_scene_updated)
        self.scene.straighten_line_finished.connect(self._on_crop_straighten_line_finished)
        from src.ui.guided_upright_controller import on_guided_upright_lines_changed
        self.scene.guided_upright_lines_changed.connect(lambda lines: on_guided_upright_lines_changed(self, lines))
        self.graphics_view.setScene(self.scene)
        self.graphics_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.graphics_view.customContextMenuRequested.connect(self._show_viewer_context_menu)
        self.graphics_view.zoomChanged.connect(self.zoom_percent_changed.emit)
        from src.imaging.raw_zoom_helper import maybe_upgrade_raw_for_zoom
        from src.ui.viewer_prefetch_cache import maybe_promote_display_proxy_for_zoom
        self.graphics_view.zoomChanged.connect(lambda pct: (maybe_upgrade_raw_for_zoom(self, pct), maybe_promote_display_proxy_for_zoom(self, pct)))
        self.graphics_view.zoomChanged.connect(lambda _: self._position_tag_someone_popup())
        self.graphics_view.zoomChanged.connect(lambda _: self._position_adjust_toolbar())
        self.graphics_view.zoomChanged.connect(lambda _: (self._update_zoom_minimap(), self._split_curtain_overlay.sync_geometry_and_update()))
        self.graphics_view.zoomModeSetToCustom.connect(self._on_custom_zoom_set)
        from src.ui.split_curtain import SplitCurtainGraphicsOverlay
        self._split_curtain_overlay = SplitCurtainGraphicsOverlay(self.graphics_view, self)
        for _sb in (self.graphics_view.horizontalScrollBar(), self.graphics_view.verticalScrollBar()):
            if _sb is not None:
                _sb.valueChanged.connect(lambda _: (self._position_tag_someone_popup(), self._position_adjust_toolbar(), self._update_zoom_minimap(), self._split_curtain_overlay.sync_geometry_and_update()))

        from src.ui.zoom_minimap import ZoomMinimapOverlay

        self._show_af_overlay: bool = False
        self._af_overlay_items: list[Any] = []
        self.zoom_minimap = ZoomMinimapOverlay(self.graphics_view)
        self.zoom_minimap.navigate_requested.connect(self._on_minimap_navigate)
        self.zoom_minimap.zoom_requested.connect(self._on_minimap_zoom)
        self.zoom_minimap.hide()

        self._live_motion_spec: tuple[Path, int] | None = None
        self._is_playing_live_motion: bool = False
        self.btn_live_play = QPushButton(" Motion", self.graphics_view)
        self.btn_live_play.setIcon(self._make_motion_photo_icon())
        self.btn_live_play.setIconSize(QSize(18, 18))
        self.btn_live_play.setCursor(Qt.PointingHandCursor)
        self.btn_live_play.setToolTip("Play Motion Photo (L)")
        self.btn_live_play.setStyleSheet(
            "QPushButton { background-color: rgba(15, 23, 42, 210); color: #F8FAFC; "
            "border: 1px solid #38BDF8; border-radius: 12px; padding: 4px 10px; "
            "font-size: 8.5pt; font-weight: 700; }"
            "QPushButton:hover { background-color: rgba(30, 41, 59, 235); }"
        )
        self.btn_live_play.clicked.connect(self.toggle_live_photo_playback)
        self.btn_live_play.hide()

        self.cull_hud = QFrame(self.graphics_view)
        self.cull_hud.setStyleSheet(
            "QFrame { background-color: rgba(15, 23, 42, 210); border: 1px solid rgba(148, 163, 184, 110); "
            "border-radius: 16px; }"
        )
        hud_lay = QHBoxLayout(self.cull_hud)
        hud_lay.setContentsMargins(6, 3, 6, 3)
        hud_lay.setSpacing(4)
        self._favourites_enabled: bool = True
        self.btn_hud_fav = QPushButton(self.cull_hud)
        self.btn_hud_fav.setToolTip("Favourite (F / Shift+F)")
        self.btn_hud_flag = QPushButton(self.cull_hud)
        self.btn_hud_flag.setToolTip("Cycle Flag: Pick → Reject → Unreviewed (Z / X / U)")
        for b in (self.btn_hud_fav, self.btn_hud_flag):
            b.setFixedSize(28, 28)
            b.setIconSize(QSize(16, 16))
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 14px; }"
                "QPushButton:hover { background: rgba(255, 255, 255, 32); }"
            )
            hud_lay.addWidget(b)
        self.cull_hud.adjustSize()
        self.btn_hud_fav.clicked.connect(self._on_hud_fav_clicked)
        self.btn_hud_flag.clicked.connect(self._on_hud_flag_clicked)
        self.cull_hud.hide()

        self.btn_filmstrip_toggle = QPushButton(self.graphics_view.viewport())
        self.btn_filmstrip_toggle.setCheckable(True)
        self.btn_filmstrip_toggle.setFocusPolicy(Qt.NoFocus)
        self.btn_filmstrip_toggle.setFixedSize(44, 20)
        self.btn_filmstrip_toggle.setIconSize(QSize(18, 12))
        self.btn_filmstrip_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_filmstrip_toggle.setToolTip("Show filmstrip (Ctrl+Shift+F)")
        self.btn_filmstrip_toggle.setStyleSheet(
            "QPushButton { background-color: rgba(24, 29, 38, 235); "
            "border: 1px solid rgba(148, 163, 184, 80); border-bottom: none; "
            "border-top-left-radius: 7px; border-top-right-radius: 7px; "
            "border-bottom-left-radius: 0px; border-bottom-right-radius: 0px; }"
            "QPushButton:hover { background-color: rgba(36, 44, 58, 250); "
            "border-color: rgba(203, 213, 225, 145); }"
        )
        self.btn_filmstrip_toggle.clicked.connect(self._on_filmstrip_toggle_clicked)
        self.btn_filmstrip_toggle.hide()

        self.media_stack.addWidget(self.graphics_view)

        # Page 1: Video Player (Transport Bar & Surface)
        self.video_container = QWidget(self)
        vid_vbox = QVBoxLayout(self.video_container)
        vid_vbox.setContentsMargins(0, 0, 0, 0)
        vid_vbox.setSpacing(0)

        self.video_widget = BoundedVideoWidget(self.video_container)
        self.video_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.video_widget.customContextMenuRequested.connect(self._show_video_context_menu)

        self.media_player: Any = None
        self.audio_output: Any = None
        self.video_widget.clicked.connect(self.toggle_video_playback)
        vid_vbox.addWidget(self.video_widget, 1)

        # Video Transport Bar (styled by media_viewer_theme.video_transport_qss)
        self.video_transport = QFrame(self.video_container)
        self.video_transport.setObjectName("VideoTransportBar")
        transport = self.video_transport
        transport.setFixedHeight(38)
        t_hbox = QHBoxLayout(transport)
        t_hbox.setContentsMargins(8, 2, 8, 2)
        t_hbox.setSpacing(6)

        self.btn_play_pause = QPushButton(transport)
        self.btn_play_pause.setFixedSize(28, 26)
        self.btn_play_pause.setIcon(make_wlpg_icon("play", 16))
        self.btn_play_pause.setIconSize(QSize(16, 16))
        self.btn_play_pause.setToolTip("Play / Pause (Space)")
        self.btn_play_pause.setCursor(Qt.PointingHandCursor)
        self.btn_play_pause.clicked.connect(self.toggle_video_playback)
        t_hbox.addWidget(self.btn_play_pause)

        class _ClickJumpSeekSlider(QSlider):
            """Horizontal seek slider that jumps immediately to any clicked position."""

            def _pos_to_value(self, x: float) -> int:
                opt = QStyleOptionSlider()
                self.initStyleOption(opt)
                groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
                handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
                span = max(1, groove.width() - handle.width())
                pos_x = int(round(x - groove.left() - handle.width() / 2.0))
                return QStyle.sliderValueFromPosition(
                    self.minimum(), self.maximum(), max(0, min(span, pos_x)), span
                )

            def mousePressEvent(self, event) -> None:
                if event.button() == Qt.LeftButton:
                    val = self._pos_to_value(event.position().x())
                    self.setSliderDown(True)
                    self.setValue(val)
                    self.sliderPressed.emit()
                    self.sliderMoved.emit(val)
                    event.accept()
                    return
                super().mousePressEvent(event)

            def mouseMoveEvent(self, event) -> None:
                if event.buttons() & Qt.LeftButton:
                    val = self._pos_to_value(event.position().x())
                    self.setValue(val)
                    self.sliderMoved.emit(val)
                    event.accept()
                    return
                super().mouseMoveEvent(event)

            def mouseReleaseEvent(self, event) -> None:
                if event.button() == Qt.LeftButton and self.isSliderDown():
                    self.setSliderDown(False)
                    self.sliderReleased.emit()
                    event.accept()
                    return
                super().mouseReleaseEvent(event)

        self.slider_position = _ClickJumpSeekSlider(Qt.Horizontal, transport)
        self.slider_position.setRange(0, 1000)
        self.slider_position.setCursor(Qt.PointingHandCursor)
        self.slider_position.setToolTip("Seek video (Ctrl+Left / Ctrl+Right: skip ±5s)")
        self.slider_position.sliderMoved.connect(self._on_video_slider_moved)
        t_hbox.addWidget(self.slider_position, 1)

        self.lbl_video_time = QLabel("00:00 / 00:00", transport)
        t_hbox.addWidget(self.lbl_video_time)

        # Volume control with icon to the right of the seek bar
        self.btn_volume = QPushButton(transport)
        self.btn_volume.setFixedSize(28, 26)
        self.btn_volume.setIcon(make_wlpg_icon("volume", 16))
        self.btn_volume.setIconSize(QSize(16, 16))
        self.btn_volume.setToolTip("Mute / Unmute")
        self.btn_volume.setCursor(Qt.PointingHandCursor)
        self.btn_volume.clicked.connect(self._toggle_mute)
        t_hbox.addWidget(self.btn_volume)

        self.slider_volume = QSlider(Qt.Horizontal, transport)
        self.slider_volume.setRange(0, 100)
        self.slider_volume.setValue(100)
        self.slider_volume.setFixedWidth(65)
        self.slider_volume.setCursor(Qt.SizeHorCursor)
        self.slider_volume.setToolTip("Volume")
        self.slider_volume.valueChanged.connect(self._on_volume_changed)
        t_hbox.addWidget(self.slider_volume)

        self.video_transport_divider = QFrame(transport)
        self.video_transport_divider.setObjectName("VideoTransportDivider")
        self.video_transport_divider.setFixedSize(1, 14)
        t_hbox.addWidget(self.video_transport_divider)

        self.btn_video_filmstrip = QPushButton(transport)
        self.btn_video_filmstrip.setObjectName("VideoFilmstripBtn")
        self.btn_video_filmstrip.setCheckable(True)
        self.btn_video_filmstrip.setFocusPolicy(Qt.NoFocus)
        self.btn_video_filmstrip.setFixedSize(28, 26)
        self.btn_video_filmstrip.setIcon(make_wlpg_icon("filmstrip", 16))
        self.btn_video_filmstrip.setIconSize(QSize(16, 16))
        self.btn_video_filmstrip.setCursor(Qt.PointingHandCursor)
        self.btn_video_filmstrip.setToolTip("Show filmstrip (Ctrl+Shift+F)")
        self.btn_video_filmstrip.clicked.connect(self._on_filmstrip_toggle_clicked)
        t_hbox.addWidget(self.btn_video_filmstrip)

        vid_vbox.addWidget(transport)
        from src.ui.video_trim_controller import setup_video_trim_ui
        setup_video_trim_ui(self, vid_vbox, transport)
        self.media_stack.addWidget(self.video_container)

        root_hbox.addWidget(self.media_stack, 1)

        # Edit/revert state tracked directly (adjustment controls live in the right sidebar dock)
        self.can_revert: bool = False

        # Keyboard Navigation & Shortcut Event Filters
        self.installEventFilter(self)
        self.graphics_view.installEventFilter(self)
        if self.graphics_view.viewport():
            self.graphics_view.viewport().installEventFilter(self)
        self.video_widget.installEventFilter(self)
        from src.ui.video_playback_helper import install_video_wheel_filters
        install_video_wheel_filters(self)

        # Floating toolbars over graphics_view
        self._init_floating_toolbars()
        # Apply theme across canvas, video transport, and floating toolbars once at init
        # (use set_dark_mode so self._theme_name stays unset for direct set_dark_mode(True) callers)
        self.set_dark_mode(bool(getattr(self, "_is_dark", False)))

    # -------------------------------------------------------------------------
    # Floating Contextual Toolbars (Crop Presets, Retouch Size, Red Eye, Tag Someone)
    # -------------------------------------------------------------------------
    def _init_floating_toolbars(self) -> None:
        # 1. Crop Toolbar (Photoshop style Ratio presets, custom W x H, and swap button ⇄)
        self.crop_toolbar = _DraggableFloatingToolbar(self.graphics_view)
        self.crop_toolbar.setObjectName("crop_toolbar")
        ct_layout = QHBoxLayout(self.crop_toolbar)
        ct_layout.setContentsMargins(6, 4, 8, 4)
        ct_layout.setSpacing(6)

        grip_crop = _DraggableGripHandle(self.crop_toolbar)
        self.crop_toolbar.grip_handle = grip_crop
        ct_layout.addWidget(grip_crop)

        self._updating_crop_inputs = False
        self._saved_custom_ratios: list[dict[str, Any]] = self._load_saved_custom_ratios()

        self.combo_crop_ratio = CropRatioComboBox(self.crop_toolbar)
        self.combo_crop_ratio.setObjectName("crop_ratio_combo")
        self._rebuild_crop_ratio_combo()
        self.combo_crop_ratio.currentTextChanged.connect(self._on_crop_ratio_changed)

        self.btn_crop_delete_ratio = QPushButton("🗑", self.crop_toolbar)
        self.btn_crop_delete_ratio.setFixedSize(24, 24)
        self.btn_crop_delete_ratio.setToolTip("Delete selected saved custom aspect ratio")
        self.btn_crop_delete_ratio.clicked.connect(self._on_crop_delete_ratio_clicked)
        self.btn_crop_delete_ratio.hide()

        self.crop_custom_ratio_widget = QWidget(self.crop_toolbar)
        cr_layout = QHBoxLayout(self.crop_custom_ratio_widget)
        cr_layout.setContentsMargins(0, 0, 0, 0)
        cr_layout.setSpacing(3)

        self.txt_crop_w = QLineEdit(self.crop_custom_ratio_widget)
        self.txt_crop_w.setFixedSize(40, 24)
        self.txt_crop_w.setAlignment(Qt.AlignCenter)
        self.txt_crop_w.setPlaceholderText("W")
        self.txt_crop_w.textEdited.connect(self._on_crop_custom_text_edited)

        lbl_colon = QLabel(":", self.crop_custom_ratio_widget)
        self._lbl_crop_colon = lbl_colon

        self.txt_crop_h = QLineEdit(self.crop_custom_ratio_widget)
        self.txt_crop_h.setFixedSize(40, 24)
        self.txt_crop_h.setAlignment(Qt.AlignCenter)
        self.txt_crop_h.setPlaceholderText("H")
        self.txt_crop_h.textEdited.connect(self._on_crop_custom_text_edited)

        self.btn_crop_save_ratio = QPushButton("+ Save", self.crop_custom_ratio_widget)
        self.btn_crop_save_ratio.setFixedHeight(24)
        self.btn_crop_save_ratio.setToolTip("Save custom W:H aspect ratio to presets")
        self.btn_crop_save_ratio.clicked.connect(self._on_crop_save_ratio_clicked)

        cr_layout.addWidget(self.txt_crop_w)
        cr_layout.addWidget(lbl_colon)
        cr_layout.addWidget(self.txt_crop_h)
        cr_layout.addWidget(self.btn_crop_save_ratio)
        self.crop_custom_ratio_widget.hide()

        self.btn_crop_swap = QPushButton("Flip", self.crop_toolbar)
        self.btn_crop_swap.setIcon(make_wlpg_icon("rotate_cw", 14))
        self.btn_crop_swap.setIconSize(QSize(14, 14))
        self.btn_crop_swap.setFixedHeight(24)
        self.btn_crop_swap.setToolTip("Flip crop orientation: Portrait ↔ Landscape (X)")
        self.btn_crop_swap.clicked.connect(self._on_crop_swap_clicked)

        self.btn_crop_grid = QPushButton("Grid: 3×3 ▾", self.crop_toolbar)
        self.btn_crop_grid.setIcon(make_wlpg_icon("pixelate", 14))
        self.btn_crop_grid.setIconSize(QSize(14, 14))
        self.btn_crop_grid.setFixedHeight(24)
        self.btn_crop_grid.setToolTip("Cycle composition grid: Rule of Thirds → Golden Ratio → Diagonals → Crosshair → None (G)")
        self.btn_crop_grid.clicked.connect(self._on_crop_grid_clicked)

        # Subtle vertical separator
        sep = QFrame(self.crop_toolbar)
        sep.setFrameShape(QFrame.VLine)

        btn_crop_apply = QPushButton("Apply", self.crop_toolbar)
        btn_crop_apply.setIcon(make_symbol_icon("check", 14))
        btn_crop_apply.setIconSize(QSize(14, 14))
        btn_crop_apply.setToolTip("Apply Crop (Enter)")
        btn_crop_apply.clicked.connect(self.apply_crop)
        self.btn_crop_toolbar_apply = btn_crop_apply

        btn_crop_cancel = QPushButton("Cancel", self.crop_toolbar)
        btn_crop_cancel.setIcon(make_symbol_icon("cross", 14))
        btn_crop_cancel.setIconSize(QSize(14, 14))
        btn_crop_cancel.setToolTip("Cancel Crop (Esc)")
        btn_crop_cancel.clicked.connect(lambda: self.set_crop_mode(False))
        self.btn_crop_toolbar_cancel = btn_crop_cancel

        sep_str = QFrame(self.crop_toolbar)
        sep_str.setFrameShape(QFrame.VLine)
        self._crop_seps = [sep, sep_str]

        self.btn_crop_straighten_line = QPushButton("Straighten", self.crop_toolbar)
        self.btn_crop_straighten_line.setCheckable(True)
        self.btn_crop_straighten_line.setChecked(False)
        self.btn_crop_straighten_line.setFixedHeight(24)
        self.btn_crop_straighten_line.setIcon(make_wlpg_icon("line_straighten", 14))
        self.btn_crop_straighten_line.setIconSize(QSize(14, 14))
        self.btn_crop_straighten_line.setToolTip(
            "Straighten the image by drawing a line on it"
        )
        self.btn_crop_straighten_line.toggled.connect(self._on_crop_straighten_line_toggled)

        self.btn_crop_auto_straighten = QPushButton("Auto", self.crop_toolbar)
        self.btn_crop_auto_straighten.setIcon(make_wlpg_icon("auto_adjust", 14))
        self.btn_crop_auto_straighten.setIconSize(QSize(14, 14))
        self.btn_crop_auto_straighten.setFixedHeight(24)
        self.btn_crop_auto_straighten.setToolTip("Auto-detect horizon / vertical straighten angle")
        self.btn_crop_auto_straighten.clicked.connect(self._on_crop_auto_straighten_clicked)

        self.slider_crop_straighten = QSlider(Qt.Horizontal, self.crop_toolbar)
        self.slider_crop_straighten.setRange(-150, 150)
        self.slider_crop_straighten.setValue(0)
        self.slider_crop_straighten.setFixedWidth(84)
        self.slider_crop_straighten.setToolTip("Straighten angle (-15.0° to +15.0°) — double-click to reset")
        self.slider_crop_straighten.valueChanged.connect(self._on_crop_straighten_slider_changed)
        self.slider_crop_straighten.sliderPressed.connect(
            lambda: self.scene.crop_rect_item.set_fine_grid_active(True)
        )
        self.slider_crop_straighten.sliderReleased.connect(
            lambda: self.scene.crop_rect_item.set_fine_grid_active(False)
        )
        self.slider_crop_straighten.installEventFilter(self)

        self.lbl_crop_straighten = QLabel("0.0°", self.crop_toolbar)
        self.lbl_crop_straighten.setFixedWidth(40)
        self.lbl_crop_straighten.setAlignment(Qt.AlignCenter)
        self.lbl_crop_straighten.setToolTip("Straighten angle (double-click to reset to 0.0°)")
        self.lbl_crop_straighten.installEventFilter(self)

        self.btn_crop_ai_expand = QPushButton("AI Expand", self.crop_toolbar)
        self.btn_crop_ai_expand.setIcon(make_wlpg_icon("resize_photo", 14))
        self.btn_crop_ai_expand.setIconSize(QSize(14, 14))
        self.btn_crop_ai_expand.setCheckable(True)
        self.btn_crop_ai_expand.setChecked(False)
        self.btn_crop_ai_expand.setFixedHeight(24)
        self.btn_crop_ai_expand.setToolTip(
            "Allow dragging outside image bounds or rotating without cropping; fills new margins with AI texture."
        )
        self.btn_crop_ai_expand.toggled.connect(self._on_crop_ai_expand_toggled)

        self.btn_crop_split_compare = QPushButton("Split (Y)", self.crop_toolbar)
        self.btn_crop_split_compare.setCheckable(True)
        self.btn_crop_split_compare.setFixedHeight(24)
        self.btn_crop_split_compare.setToolTip("Toggle interactive before/after split curtain on canvas (Y)")
        self.btn_crop_split_compare.toggled.connect(self.set_split_compare_mode)

        ct_layout.addWidget(self.combo_crop_ratio)
        ct_layout.addWidget(self.btn_crop_delete_ratio)
        ct_layout.addWidget(self.crop_custom_ratio_widget)
        ct_layout.addWidget(self.btn_crop_swap)
        ct_layout.addWidget(self.btn_crop_grid)
        ct_layout.addWidget(self.btn_crop_split_compare)
        ct_layout.addWidget(sep_str)
        ct_layout.addWidget(self.btn_crop_straighten_line)
        ct_layout.addWidget(self.btn_crop_auto_straighten)
        ct_layout.addWidget(self.slider_crop_straighten)
        ct_layout.addWidget(self.lbl_crop_straighten)
        ct_layout.addWidget(self.btn_crop_ai_expand)
        ct_layout.addWidget(sep)
        ct_layout.addWidget(btn_crop_apply)
        ct_layout.addWidget(btn_crop_cancel)
        self.crop_toolbar.hide()

        # 2. Spot Fix Toolbar (Shared by Retouch / Blemish, Object Eraser & Red Eye)
        self.spot_fix_sub_mode: Literal["retouch", "erase", "red_eye"] = "retouch"
        self.retouch_toolbar = _DraggableFloatingToolbar(self.graphics_view)
        rt_layout = QHBoxLayout(self.retouch_toolbar)
        rt_layout.setSizeConstraint(rt_layout.SizeConstraint.SetFixedSize)
        rt_layout.setContentsMargins(6, 4, 8, 4)
        rt_layout.setSpacing(6)

        # Drag grip handle
        grip_retouch = _DraggableGripHandle(self.retouch_toolbar)
        self.retouch_toolbar.grip_handle = grip_retouch
        rt_layout.addWidget(grip_retouch)

        # Mode toggle buttons (Blemish vs Object eraser vs Red eye)
        self.btn_spot_retouch = QPushButton("Blemish", self.retouch_toolbar)
        self.btn_spot_retouch.setIcon(make_wlpg_icon("retouch", 16))
        self.btn_spot_retouch.setIconSize(QSize(16, 16))
        self.btn_spot_retouch.setCheckable(True)
        self.btn_spot_retouch.setChecked(True)
        self.btn_spot_retouch.setToolTip("Heal small skin blemishes and sensor dust with frequency-separated texture transfer")
        self.btn_spot_retouch.clicked.connect(lambda: self.set_spot_fix_sub_mode("retouch"))

        self.btn_spot_erase = QPushButton("Object eraser", self.retouch_toolbar)
        self.btn_spot_erase.setIcon(make_wlpg_icon("auto_adjust", 16))
        self.btn_spot_erase.setIconSize(QSize(16, 16))
        self.btn_spot_erase.setCheckable(True)
        self.btn_spot_erase.setChecked(False)
        self.btn_spot_erase.setToolTip("Erase larger unwanted objects, wires, or photobombers using LaMa AI inpainting")
        self.btn_spot_erase.clicked.connect(lambda: self.set_spot_fix_sub_mode("erase"))

        self.btn_spot_red_eye = QPushButton("Red eye", self.retouch_toolbar)
        self.btn_spot_red_eye.setIcon(make_wlpg_icon("red_eye", 16))
        self.btn_spot_red_eye.setIconSize(QSize(16, 16))
        self.btn_spot_red_eye.setCheckable(True)
        self.btn_spot_red_eye.setChecked(False)
        self.btn_spot_red_eye.setToolTip("Neutralize flash red-eye glare while preserving natural corneal catchlights")
        self.btn_spot_red_eye.clicked.connect(lambda: self.set_spot_fix_sub_mode("red_eye"))

        lbl_brush = QLabel("Size:", self.retouch_toolbar)
        self.slider_retouch_size = QSlider(Qt.Horizontal, self.retouch_toolbar)
        self.slider_retouch_size.setRange(6, 80)
        self.slider_retouch_size.setValue(20)
        self.slider_retouch_size.setFixedWidth(85)
        self.slider_retouch_size.setCursor(Qt.SizeHorCursor)
        self.slider_retouch_size.valueChanged.connect(self._on_retouch_size_changed)

        self.btn_lama_model = QPushButton("Enable AI (208 MB)", self.retouch_toolbar)
        self.btn_lama_model.setToolTip(
            "Download optional LaMa neural inpainting model (~208 MB) to AppData, or uninstall it"
        )
        self.btn_lama_model.clicked.connect(self._on_lama_model_clicked)
        self.btn_lama_model.setVisible(False)
        self._lama_dl_thread = None

        self.btn_spot_compare = QPushButton("Compare (B)", self.retouch_toolbar)
        self.btn_spot_compare.setToolTip("Click and hold (or hold B) to compare with the original unedited photo")
        self.btn_spot_compare.setCursor(Qt.PointingHandCursor)
        self.btn_spot_compare.pressed.connect(lambda: self.set_compare_mode(True))
        self.btn_spot_compare.released.connect(lambda: self.set_compare_mode(False))

        btn_retouch_done = QPushButton("Done (Esc)", self.retouch_toolbar)
        btn_retouch_done.setIcon(make_symbol_icon("check", 14))
        btn_retouch_done.setIconSize(QSize(14, 14))
        btn_retouch_done.clicked.connect(self._close_spot_fix_toolbar)

        rt_layout.addWidget(self.btn_spot_retouch)
        rt_layout.addWidget(self.btn_spot_erase)
        rt_layout.addWidget(self.btn_spot_red_eye)
        rt_layout.addWidget(lbl_brush)
        rt_layout.addWidget(self.slider_retouch_size)
        rt_layout.addWidget(self.btn_lama_model)
        rt_layout.addWidget(self.btn_spot_compare)
        rt_layout.addWidget(btn_retouch_done)
        self.retouch_toolbar.hide()

        # Backward compatibility alias
        self.red_eye_toolbar = self.retouch_toolbar

        # 4. WLPG Floating "Tag someone" Popup
        self._tag_someone_popup = _TagSomeonePopup(self.graphics_view)
        self._tag_someone_popup.person_selected.connect(self._on_tag_someone_selected)
        self._tag_someone_popup.cancelled.connect(self.stop_face_tagging_mode)
        self._tag_someone_popup.hide()

        # 5. Floating Face Adjust Toolbar
        self.is_face_adjust_mode: bool = False
        self._adjusting_face_info: dict = {}
        self._face_adjust_box_item: _FaceTagTargetBoxItem | None = None
        self._adjust_toolbar = _FaceAdjustToolbar(self.graphics_view)
        self._adjust_toolbar.saved.connect(self.save_face_adjust)
        self._adjust_toolbar.cancelled.connect(self.stop_face_adjust_mode)
        self._adjust_toolbar.hide()

        # 6. Markup & Privacy Redact Toolbar
        self.is_markup_mode: bool = False
        self._markup_elements: list[MarkupElement] = []
        self._markup_preview_items: list[Any] = []
        self._markup_active: bool = False
        self._markup_start_pt: QPointF | None = None
        self._markup_current_item: Any | None = None
        self._markup_current_element: MarkupElement | None = None
        self._magnify_hover_item: QGraphicsPixmapItem | None = None
        self._session_markup_command_count: int = 0
        self._markup_session_start_master: np.ndarray | None = None
        self._markup_session_start_undo_idx: int = 0
        self._inline_text_input: QLineEdit | None = None
        self._inline_text_scene_pos: QPointF | None = None
        self._active_movable_element: MarkupElement | None = None
        self._active_movable_before_master: np.ndarray | None = None
        self._pending_markup_item: QGraphicsPixmapItem | None = None
        self._pending_selection_box_item: QGraphicsRectItem | None = None
        self._is_moving_pending_markup: bool = False
        self._move_markup_last_pt: QPointF | None = None

        self.markup_toolbar = MarkupFloatingToolbar(self.graphics_view)
        self.markup_toolbar.apply_requested.connect(self._commit_markup)
        self.markup_toolbar.cancel_requested.connect(lambda: self.set_markup_mode(False))
        self.markup_toolbar.undo_requested.connect(self._undo_markup)
        self.markup_toolbar.clear_requested.connect(self._clear_markup_overlays)
        if hasattr(self.markup_toolbar, "save_requested"):
            self.markup_toolbar.save_requested.connect(self._on_markup_save_requested)
        self.markup_toolbar.tool_changed.connect(self._on_markup_tool_changed)
        self.markup_toolbar.stroke_width_changed.connect(lambda _: self._on_markup_settings_changed())
        self.markup_toolbar.color_changed.connect(lambda _: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "secondary_color_changed"):
            self.markup_toolbar.secondary_color_changed.connect(lambda _: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "colors_swapped"):
            self.markup_toolbar.colors_swapped.connect(lambda _p, _s: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "font_family_changed"):
            self.markup_toolbar.font_family_changed.connect(self._on_markup_font_family_changed)
        if hasattr(self.markup_toolbar, "text_format_changed"):
            self.markup_toolbar.text_format_changed.connect(self._on_text_format_changed)
        if hasattr(self.markup_toolbar, "text_style_changed"):
            self.markup_toolbar.text_style_changed.connect(lambda _s: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "text_align_changed"):
            self.markup_toolbar.text_align_changed.connect(lambda _a: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "opacity_changed"):
            self.markup_toolbar.opacity_changed.connect(lambda _o: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "shape_filled_changed"):
            self.markup_toolbar.shape_filled_changed.connect(lambda _f: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "line_style_changed"):
            self.markup_toolbar.line_style_changed.connect(lambda _s: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "dash_style_changed"):
            self.markup_toolbar.dash_style_changed.connect(lambda _d: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "obscure_mode_changed"):
            self.markup_toolbar.obscure_mode_changed.connect(lambda _m: self._update_markup_cursor())
        if hasattr(self.markup_toolbar, "obscure_strength_changed"):
            self.markup_toolbar.obscure_strength_changed.connect(lambda _st: self._on_markup_settings_changed())
        if hasattr(self.markup_toolbar, "magnifier_zoom_changed"):
            self.markup_toolbar.magnifier_zoom_changed.connect(self._on_magnifier_zoom_changed)
        if hasattr(self.markup_toolbar, "btn_undo"):
            self.undo_stack.canUndoChanged.connect(self.markup_toolbar.btn_undo.setEnabled)
        self.markup_toolbar.hide()

        # 7. Inline Face Naming Popup directly below face box
        self._inline_name_popup = _InlineFaceNamePopup(self.graphics_view)
        self._inline_name_popup.name_committed.connect(self._on_inline_name_committed)
        self._inline_name_popup.hide()

        self._apply_floating_toolbar_theme(getattr(self, "_is_dark", False))

    def _show_status(self, msg: str, timeout: int = 4000) -> None:
        """Surfaces brief status bar feedback to MainWindow."""
        self.status_message_requested.emit(msg, timeout)

    def _on_markup_tool_changed(self, tool_id: str) -> None:
        return _markup_ctrl._on_markup_tool_changed(self, tool_id)

    def _on_magnifier_zoom_changed(self, zoom: float) -> None:
        return _markup_ctrl._on_magnifier_zoom_changed(self, zoom)

    def _on_markup_font_family_changed(self, _family: str) -> None:
        return _markup_ctrl._on_markup_font_family_changed(self, _family)

    def _on_text_format_changed(self, is_bold: bool, is_italic: bool) -> None:
        return _markup_ctrl._on_text_format_changed(self, is_bold, is_italic)

    def _update_inline_text_style(self) -> None:
        return _markup_ctrl._update_inline_text_style(self)

    def _position_floating_toolbars(self) -> None:
        gw = self.graphics_view.width()
        gh = self.graphics_view.height()
        compact_markup = gw < 1180
        ultra_markup = gw < 760
        if hasattr(self, "markup_toolbar") and hasattr(self.markup_toolbar, "set_compact_mode"):
            self.markup_toolbar.set_compact_mode(compact_markup, ultra_compact=ultra_markup)
        for tb in (self.crop_toolbar, self.retouch_toolbar, self.markup_toolbar):
            if tb.isVisible():
                tb.adjustSize()
                sh = tb.sizeHint()
                if (
                    tb is self.markup_toolbar
                    and sh.width() > max(200, gw - 16)
                    and hasattr(self.markup_toolbar, "set_compact_mode")
                ):
                    self.markup_toolbar.set_compact_mode(True, ultra_compact=ultra_markup)
                    tb.adjustSize()
                    sh = tb.sizeHint()
                    if sh.width() > max(200, gw - 16):
                        self.markup_toolbar.set_compact_mode(True, ultra_compact=True)
                        tb.adjustSize()
                        sh = tb.sizeHint()
                if getattr(tb, "_user_positioned", False):
                    cur_x = tb.x()
                    cur_y = tb.y()
                    max_x = max(10, gw - sh.width() - 10)
                    max_y = max(10, gh - sh.height() - 10)
                    tb.setGeometry(max(10, min(cur_x, max_x)), max(10, min(cur_y, max_y)), sh.width(), sh.height())
                else:
                    tb.setGeometry(max(10, (gw - sh.width()) // 2), 12, sh.width(), sh.height())
        self._position_tag_someone_popup()
        self._position_adjust_toolbar()
        from src.ui.media_viewer_theme import position_hdr_badge
        position_hdr_badge(self)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        mode = getattr(self, "current_zoom_mode", "fit")
        if (
            not getattr(self, "current_is_video", False)
            and not self.is_zoom_locked()
            and hasattr(self, "pixmap_item")
            and self.pixmap_item is not None
            and not self.pixmap_item.pixmap().isNull()
        ):
            if mode == "fit":
                self.fit_to_window()
            elif mode == "fit_window":
                self.set_zoom_mode("fit_window")
            elif mode == "fill":
                self.set_zoom_mode("fill")
        self._position_floating_toolbars()
        self._update_filmstrip_toggle()
        self._update_zoom_minimap()
        hud = getattr(self, "_cull_flash_hud", None)
        if hud is not None:
            hud.recenter()

    def flash_cull_hud(self, kind: str, value: Any) -> None:
        """Show a brief (~500 ms) center-screen HUD flash for rating / favourite / flag changes."""
        hud = getattr(self, "_cull_flash_hud", None)
        if hud is None:
            from src.ui.quick_preview_dialog import CullFlashHud

            hud = CullFlashHud(self)
            self._cull_flash_hud = hud
        hud.flash(kind, value)

    @staticmethod
    def _make_checkerboard_brush(dark_mode: bool) -> QBrush:
        from src.ui.media_viewer_theme import _make_checkerboard_brush
        return _make_checkerboard_brush(dark_mode)

    @staticmethod
    def _build_pixmap_from_rgb_and_alpha(
        rgb_np: np.ndarray, alpha_np: np.ndarray | None
    ) -> QPixmap:
        h, w = rgb_np.shape[:2]
        if alpha_np is not None:
            if alpha_np.shape[:2] != (h, w):
                alpha_np = cv2.resize(alpha_np, (w, h), interpolation=cv2.INTER_LINEAR)
            rgba = np.ascontiguousarray(np.dstack([rgb_np, alpha_np]))
            qimg = QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy()
            return QPixmap.fromImage(qimg)
        rgb_c = np.ascontiguousarray(rgb_np)
        qimg = QImage(rgb_c.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        return QPixmap.fromImage(qimg)

    def _update_alpha_backdrop(self, w: int, h: int, visible: bool) -> None:
        if hasattr(self, "_alpha_backdrop_item") and self._alpha_backdrop_item is not None:
            self._alpha_backdrop_item.setRect(QRectF(0.0, 0.0, float(w), float(h)))
            self._alpha_backdrop_item.setVisible(bool(visible))
        self._update_zoom_minimap()
        self._refresh_af_overlay()
        self._update_live_badge()
        self._update_cull_hud()

    def _update_cull_hud(self) -> None:
        from src.ui.media_viewer_theme import _update_cull_hud
        return _update_cull_hud(self)

    def _update_filmstrip_toggle(self) -> None:
        from src.ui.media_viewer_theme import _update_filmstrip_toggle
        return _update_filmstrip_toggle(self)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        from src.ui.video_trim_controller import reset_video_trim_mode
        reset_video_trim_mode(self, cancel_worker=True)
        self.release_video_source()
        self._stop_animated_image()
        btn = getattr(self, "btn_filmstrip_toggle", None)
        if btn is not None:
            btn.hide()

    def closeEvent(self, event) -> None:
        from src.ui.video_trim_controller import reset_video_trim_mode
        reset_video_trim_mode(self, cancel_worker=True)
        super().closeEvent(event)

    def _on_filmstrip_toggle_clicked(self) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if hasattr(mw, "toggle_filmstrip_dock"):
            mw.toggle_filmstrip_dock()
        self._update_filmstrip_toggle()

    def _get_current_cull_state(self) -> tuple[bool, int]:
        if self.current_media_id is None:
            return (False, 0)
        mid = int(self.current_media_id)
        mw = getattr(self, "main_window", None) or self.window()
        cm = getattr(mw, "catalog_model", None)
        if cm is not None and hasattr(cm, "record_by_id"):
            rec = cm.record_by_id(mid)
            if rec is not None:
                return (bool(getattr(rec, "is_favourite", 0)), int(getattr(rec, "flag", 0) or 0))
        repo = getattr(mw, "catalog_repo", None)
        if repo is not None:
            try:
                det = repo.get_media_detail(mid)
                if det:
                    rej = int(det.get("is_rejected") or 0)
                    flg = -1 if rej else int(det.get("flag") or 0)
                    return (bool(det.get("is_favourite", 0)), flg)
            except Exception:
                pass
        return (False, 0)

    def _on_hud_fav_clicked(self) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if self.current_media_id is not None and hasattr(mw, "toggle_favourite_selection"):
            mw.toggle_favourite_selection()
            self._update_cull_hud()

    def _on_hud_flag_clicked(self) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if self.current_media_id is not None and hasattr(mw, "apply_flag_to_selection"):
            _, cur_flag = self._get_current_cull_state()
            # Cycle: Unreviewed (0) -> Picked (1) -> Rejected (-1) -> Unreviewed (0)
            nxt = 1 if cur_flag == 0 else (-1 if cur_flag == 1 else 0)
            mw.apply_flag_to_selection(nxt)
            self._update_cull_hud()

    @staticmethod
    def _make_motion_photo_icon(size: int = 18, color: str = "#F8FAFC") -> QIcon:
        from src.ui.video_playback_helper import _make_motion_photo_icon
        return _make_motion_photo_icon(size, color)

    def _update_live_badge(self) -> None:
        from src.ui.video_playback_helper import _update_live_badge
        return _update_live_badge(self)

    def _ensure_media_player(self) -> Any:
        from src.ui.video_playback_helper import _ensure_media_player
        return _ensure_media_player(self)

    def release_video_source(self) -> bool:
        from src.ui.video_playback_helper import release_video_source
        return release_video_source(self)

    def _on_video_slider_moved(self, pos: int) -> None:
        from src.ui.video_playback_helper import _on_video_slider_moved
        return _on_video_slider_moved(self, pos)

    def toggle_live_photo_playback(self) -> bool:
        from src.ui.video_playback_helper import toggle_live_photo_playback
        return toggle_live_photo_playback(self)

    def _update_zoom_minimap(self) -> None:
        """Update ZoomMinimapOverlay visibility, thumbnail, and viewport rectangle."""
        mm = getattr(self, "zoom_minimap", None)
        if mm is None:
            return
        if (
            getattr(self, "current_is_video", False)
            or self.is_in_edit_mode()
            or self.media_stack.currentWidget() != self.graphics_view
            or self.pixmap_item is None
        ):
            mm.hide()
            return
        pix = self.pixmap_item.pixmap()
        if pix.isNull() or pix.width() <= 0 or pix.height() <= 0:
            mm.hide()
            return
        vp = self.graphics_view.viewport()
        if vp is None or vp.width() < 240 or vp.height() < 180:
            mm.hide()
            return
        scene_vis = self.graphics_view.mapToScene(vp.rect()).boundingRect()
        img_rect = self.pixmap_item.sceneBoundingRect()
        if img_rect.width() <= 0 or img_rect.height() <= 0:
            mm.hide()
            return
        t = self.graphics_view.transform()
        mapped_w = img_rect.width() * abs(t.m11())
        mapped_h = img_rect.height() * abs(t.m22())
        if mapped_w <= vp.width() + 2.0 and mapped_h <= vp.height() + 2.0:
            mm.hide()
            return
        x0 = max(0.0, (scene_vis.left() - img_rect.left()) / img_rect.width())
        y0 = max(0.0, (scene_vis.top() - img_rect.top()) / img_rect.height())
        x1 = min(1.0, (scene_vis.right() - img_rect.left()) / img_rect.width())
        y1 = min(1.0, (scene_vis.bottom() - img_rect.top()) / img_rect.height())
        is_zoomed = (x0 > 0.01 or y0 > 0.01 or x1 < 0.99 or y1 < 0.99)
        if not is_zoomed:
            mm.hide()
            return
        mm.set_image(pix, source_key=(self.current_media_id, pix.width(), pix.height()))
        mm.set_viewport_norm(x0, y0, x1, y1)
        margin = 14
        mm.move(max(margin, vp.width() - mm.width() - margin), max(margin, vp.height() - mm.height() - margin))
        mm.show()
        mm.raise_()

    def _on_minimap_navigate(self, nx: float, ny: float) -> None:
        if self.pixmap_item is None or self.pixmap_item.pixmap().isNull():
            return
        img_rect = self.pixmap_item.sceneBoundingRect()
        self.graphics_view.centerOn(
            img_rect.left() + nx * img_rect.width(),
            img_rect.top() + ny * img_rect.height(),
        )
        self._update_zoom_minimap()

    def _on_minimap_zoom(self, factor: float) -> None:
        if factor == 0.0:
            self.set_zoom_mode("fit")
        else:
            self.current_zoom_mode = "custom"
            self.graphics_view.zoom(factor)
        self._update_zoom_minimap()

    def toggle_af_overlay(self) -> bool:
        """Toggle the on-demand Camera Autofocus (AF) area overlay."""
        self._show_af_overlay = not bool(getattr(self, "_show_af_overlay", False))
        self._refresh_af_overlay()
        count = len(getattr(self, "_af_overlay_items", [])) // 2 if self._show_af_overlay else 0
        if self._show_af_overlay:
            msg = (
                f"AF Focus Overlay: ON ({count} point{'s' if count != 1 else ''})"
                if count > 0
                else "AF Focus Overlay: ON (no AF point metadata in this file)"
            )
        else:
            msg = "AF Focus Overlay: OFF"
        self.status_message_requested.emit(msg, 3000)
        return self._show_af_overlay

    def _clear_af_overlay(self) -> None:
        for item in getattr(self, "_af_overlay_items", []):
            try:
                if item.scene() is self.scene:
                    self.scene.removeItem(item)
            except Exception:
                pass
        self._af_overlay_items = []

    def _refresh_af_overlay(self) -> None:
        self._clear_af_overlay()
        if (
            not getattr(self, "_show_af_overlay", False)
            or getattr(self, "current_is_video", False)
            or self.is_in_edit_mode()
            or not self.current_file_path
            or self.pixmap_item is None
            or self.pixmap_item.pixmap().isNull()
        ):
            return
        from src.core.af_area_parser import get_af_areas
        from src.ui.media_viewer_theme import build_af_bracket_path

        areas = get_af_areas(self.current_file_path)
        if not areas:
            return
        img_rect = self.pixmap_item.sceneBoundingRect()
        if img_rect.width() <= 0 or img_rect.height() <= 0:
            return
        halo_pen = QPen(QColor(0, 0, 0, 185), 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
        halo_pen.setCosmetic(True)
        for area in areas:
            path = build_af_bracket_path(img_rect, area)
            halo_item = self.scene.addPath(path, halo_pen, Qt.BrushStyle.NoBrush)
            halo_item.setZValue(950.0)
            self._af_overlay_items.append(halo_item)

            fg_pen = QPen(
                QColor("#22C55E" if area.focused else "#F59E0B"),
                1.7,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.SquareCap,
                Qt.PenJoinStyle.MiterJoin,
            )
            fg_pen.setCosmetic(True)
            fg_item = self.scene.addPath(path, fg_pen, Qt.BrushStyle.NoBrush)
            fg_item.setZValue(951.0)
            self._af_overlay_items.append(fg_item)

    def _should_play_animation(self) -> bool:
        try:
            has_undo = hasattr(self, "undo_stack") and self.undo_stack is not None and self.undo_stack.canUndo()
        except RuntimeError:
            has_undo = False
        return bool(
            self._is_animated_image
            and not self.current_is_video
            and self.current_recipe.is_default()
            and not self.is_in_edit_mode()
            and not has_undo
        )

    def _start_animated_image(self, file_path: Path) -> None:
        self._stop_animated_image()
        movie = QMovie(str(file_path), parent=self)
        if not movie.isValid():
            movie.deleteLater()
            return
        self._is_animated_image = True
        self._anim_movie = movie
        movie.frameChanged.connect(self._on_anim_frame_changed)
        self._sync_animation_playback()

    def _stop_animated_image(self) -> None:
        movie = getattr(self, "_anim_movie", None)
        self._anim_movie = None
        self._is_animated_image = False
        if movie is not None:
            try:
                movie.stop()
                movie.setFileName("")
                movie.deleteLater()
            except RuntimeError:
                pass

    def _on_anim_frame_changed(self, _frame_idx: int) -> None:
        if self._anim_movie is None or not self._should_play_animation():
            return
        pix = self._anim_movie.currentPixmap()
        if not pix.isNull():
            self.pixmap_item.setPixmap(pix)
            self._update_alpha_backdrop(pix.width(), pix.height(), pix.hasAlphaChannel())

    def _sync_animation_playback(self) -> None:
        if self._anim_movie is None:
            return
        if self._should_play_animation():
            if self._anim_movie.state() != QMovie.MovieState.Running:
                self._anim_movie.start()
            pix = self._anim_movie.currentPixmap()
            if not pix.isNull():
                self.pixmap_item.setPixmap(pix)
                self._update_alpha_backdrop(pix.width(), pix.height(), pix.hasAlphaChannel())
        else:
            if self._anim_movie.state() == QMovie.MovieState.Running:
                self._anim_movie.setPaused(True)
            if getattr(self, "_adjusted_pixmap", None) is not None:
                self.pixmap_item.setPixmap(self._adjusted_pixmap)
                self._update_alpha_backdrop(
                    self._adjusted_pixmap.width(),
                    self._adjusted_pixmap.height(),
                    self.master_alpha is not None,
                )

    def _update_display_proxy(self) -> None:
        invalidate_stage_cache(self.current_media_id)
        self._master_render_gen += 1
        self._master_render_dirty = False
        if self.master_np_rgb is None:
            self.display_proxy_rgb = None
            self.display_proxy_alpha = None
            self.scrub_proxy_rgb = None
            self.scrub_proxy_alpha = None
            self._proxy_scale = 1.0
            self._scrub_proxy_scale = 1.0
            return
        h, w = self.master_np_rgb.shape[:2]
        max_dim = 1280
        if max(h, w) > max_dim:
            self._proxy_scale = max_dim / float(max(h, w))
            pw = max(1, int(round(w * self._proxy_scale)))
            ph = max(1, int(round(h * self._proxy_scale)))
            self.display_proxy_rgb = cv2.resize(self.master_np_rgb, (pw, ph), interpolation=cv2.INTER_AREA)
            if self.master_alpha is not None:
                self.display_proxy_alpha = cv2.resize(
                    self.master_alpha, (pw, ph), interpolation=cv2.INTER_AREA
                )
            else:
                self.display_proxy_alpha = None
        else:
            self.display_proxy_rgb = self.master_np_rgb
            self.display_proxy_alpha = self.master_alpha
            self._proxy_scale = 1.0

        # Fast 960px scrub proxy for 120 FPS active slider dragging
        scrub_dim = 960
        if max(h, w) > scrub_dim:
            self._scrub_proxy_scale = scrub_dim / float(max(h, w))
            sw = max(1, int(round(w * self._scrub_proxy_scale)))
            sh = max(1, int(round(h * self._scrub_proxy_scale)))
            self.scrub_proxy_rgb = cv2.resize(self.display_proxy_rgb, (sw, sh), interpolation=cv2.INTER_AREA)
            if self.display_proxy_alpha is not None:
                self.scrub_proxy_alpha = cv2.resize(
                    self.display_proxy_alpha, (sw, sh), interpolation=cv2.INTER_AREA
                )
            else:
                self.scrub_proxy_alpha = None
        else:
            self.scrub_proxy_rgb = self.display_proxy_rgb
            self.scrub_proxy_alpha = self.display_proxy_alpha
            self._scrub_proxy_scale = self._proxy_scale

    def _scene_to_master(self, sx: float, sy: float) -> tuple[int, int]:
        if self.master_np_rgb is None:
            return int(sx), int(sy)
        mh, mw = self.master_np_rgb.shape[:2]
        if self.current_recipe.crop_rect is not None:
            l, t, r, b = self.current_recipe.crop_rect
            mx = int(round(l + sx))
            my = int(round(t + sy))
        else:
            mx = int(round(sx))
            my = int(round(sy))
        return max(0, min(mw - 1, mx)), max(0, min(mh - 1, my))

    def rotate_media(self, clockwise: bool = True) -> None:
        """Rotates the media currently viewed in the SingleMediaViewer."""
        self.rotate_requested.emit(clockwise)

    def apply_in_memory_rotation(self, clockwise: bool = True) -> None:
        """Immediately rotates current master image in memory (0ms lag, no disk reload)."""
        if self.master_np_rgb is None or self.current_is_video:
            return
        self._has_destructive_pixel_edits = True
        self._stop_animated_image()
        k = -1 if clockwise else 1
        self.master_np_rgb = np.ascontiguousarray(np.rot90(self.master_np_rgb, k))
        if self.master_alpha is not None:
            self.master_alpha = np.ascontiguousarray(np.rot90(self.master_alpha, k))
        self.master_pil_image = Image.fromarray(self.master_np_rgb)
        self.current_recipe.crop_rect = None
        self._update_display_proxy()
        self._render_current_recipe()

        # Update in-memory orientation tracking
        cw_orient = {1: 6, 6: 3, 3: 8, 8: 1, 2: 7, 7: 4, 4: 5, 5: 2}
        ccw_orient = {1: 8, 8: 3, 3: 6, 6: 1, 2: 5, 5: 4, 4: 7, 7: 2}
        cur_orient = getattr(self, "current_orientation", 1)
        self.current_orientation = (cw_orient if clockwise else ccw_orient).get(cur_orient, 1)

        # Transform and re-render face tags for rotated geometry
        if hasattr(self, "_current_people_regions") and self._current_people_regions:
            updated_regions = []
            for reg in self._current_people_regions:
                reg_copy = dict(reg)
                rx = float(reg.get("rect_x") or 0.0)
                ry = float(reg.get("rect_y") or 0.0)
                rw = float(reg.get("rect_w") or 0.0)
                rh = float(reg.get("rect_h") or 0.0)
                if clockwise:
                    nx = 1.0 - (ry + rh)
                    ny = rx
                    nw = rh
                    nh = rw
                else:
                    nx = ry
                    ny = 1.0 - (rx + rw)
                    nw = rh
                    nh = rw
                nx = max(0.0, min(1.0, nx))
                ny = max(0.0, min(1.0, ny))
                nw = max(0.0, min(1.0 - nx, nw))
                nh = max(0.0, min(1.0 - ny, nh))
                reg_copy["rect_x"] = nx
                reg_copy["rect_y"] = ny
                reg_copy["rect_w"] = nw
                reg_copy["rect_h"] = nh
                updated_regions.append(reg_copy)
            self._current_people_regions = updated_regions
            self.render_face_regions(self._current_people_regions)

        # When an image is rotated if it wouldn't fit in window after rotate, Fit to Window
        vp_size = self.graphics_view.viewport().size()
        scene_rect = self.scene.sceneRect()
        cur_zoom = getattr(self.graphics_view, "zoom_level", 1.0)
        disp_w = scene_rect.width() * cur_zoom
        disp_h = scene_rect.height() * cur_zoom
        if (
            self.current_zoom_mode == "fit"
            or disp_w > vp_size.width()
            or disp_h > vp_size.height()
        ):
            self.set_zoom_mode("fit")

    # -------------------------------------------------------------------------
    # Loading & Display
    # -------------------------------------------------------------------------
    def _reset_viewer_modes_for_new_media(self, people_regions: list[dict] | None, *, is_video: bool) -> None:
        """Clears active editing modes, overlays, and transient scene items before loading media."""
        self._stop_animated_image()
        from src.ui.video_trim_controller import reset_video_trim_mode
        reset_video_trim_mode(self)
        self._update_alpha_backdrop(0, 0, False)
        if not getattr(self, "_preserve_undo_on_load", False):
            self.undo_stack.clear()
        self.stop_face_tagging_mode()
        self.set_crop_mode(False, rerender=False)
        self.set_retouch_mode(False)
        self.set_red_eye_mode(False)
        self.set_markup_mode(False)
        self._highlighted_person_id = None
        self._highlighted_region_id = None
        if hasattr(self, "_temp_faces_timer") and self._temp_faces_timer.isActive():
            self._temp_faces_timer.stop()
        self._current_people_regions = list(people_regions or []) if not is_video else []
        self._clear_face_overlays()
        self._purge_all_transient_scene_items()

    def load_media(
        self,
        media_id: int | None,
        file_path: str | Path,
        is_video: bool = False,
        people_regions: list[dict] | None = None,
        orientation: int = 1,
        metadata_dirty: int = 0,
    ) -> bool:
        """Loads a static image or video into the SingleMediaViewer."""
        from src.ui.viewer_prefetch_cache import (
            apply_locked_zoom_state,
            capture_locked_zoom_state,
            decode_still_image_frame,
            try_apply_prefetched_frame,
        )
        _locked_zoom = capture_locked_zoom_state(self)
        self.current_media_id = int(media_id) if media_id is not None else None
        self.current_file_path = Path(file_path)
        self.current_is_video = bool(is_video)
        self.is_offline_preview = False
        self.is_ultra_hdr = False
        if hasattr(self, "lbl_hdr_badge") and self.lbl_hdr_badge is not None:
            self.lbl_hdr_badge.hide()
        if hasattr(self, "_offline_pill") and self._offline_pill is not None:
            self._offline_pill.hide()
        self.set_split_compare_enabled(False)
        self.current_orientation = int(orientation or 1)
        self._reset_viewer_modes_for_new_media(people_regions, is_video=self.current_is_video)

        if self.current_is_video:
            return load_viewer_video_source(self, self.current_file_path)

        self.release_video_source()
        self.media_stack.setCurrentIndex(0)

        if not self.current_file_path.exists():
            return False

        self._raw_needs_full_demosaic = False
        self._raw_sensor_size = None
        self._raw_upgrade_in_progress = False
        self._pre_cutout_rgb = None
        self._pre_cutout_alpha = None
        loaded, is_anim, delta_angle = try_apply_prefetched_frame(
            self, self.current_file_path, orientation, metadata_dirty
        )
        if not loaded:
            frame = decode_still_image_frame(
                self.current_file_path, orientation=orientation, metadata_dirty=metadata_dirty
            )
            if frame is None:
                return False
            self.master_np_rgb = frame.rgb
            self.master_alpha = frame.alpha
            self.master_pil_image = Image.fromarray(self.master_np_rgb)
            self._raw_needs_full_demosaic = frame.raw_needs_full_demosaic
            self._raw_sensor_size = frame.raw_sensor_size
            self.current_orientation = frame.effective_orient
            is_anim, delta_angle = frame.is_anim, frame.delta_angle
            self._update_display_proxy()
        elif getattr(self, "display_proxy_rgb", None) is None:
            self._update_display_proxy()

        self._original_pixmap = None
        self._adjusted_pixmap = None
        self._is_comparing = False
        self._pre_compare_pixmap = None
        self._using_display_proxy_pixmap = False
        self._is_thumbnail_preview_only = False
        self._has_destructive_pixel_edits = False
        self._recipe_hydrated = False
        self._hydrated_recipe_baseline = None
        self._saved_recipe_orig_face_rects = None
        self._is_dirty = False
        self._saved_recipe_available = False
        if self.current_media_id is not None and getattr(self, "catalog_repo", None) is not None:
            try:
                r_json, _r_sig = self.catalog_repo.get_media_recipe(int(self.current_media_id))
                self._saved_recipe_available = bool(r_json)
            except Exception:
                pass
        self.current_recipe = PhotoAdjustmentRecipe()
        if not getattr(self, "_preserve_undo_on_load", False):
            self.undo_stack.clear()
        from src.ui.viewer_prefetch_cache import render_display_proxy_fast
        if not (loaded and not is_anim and render_display_proxy_fast(self)):
            self._render_current_recipe()
        if is_anim and delta_angle == 0:
            self._start_animated_image(self.current_file_path)
        if not apply_locked_zoom_state(self, _locked_zoom):
            self.set_zoom_mode("fit")
        self.recipe_changed.emit(self.current_recipe)
        if self._saved_recipe_available:
            try:
                mw = self.window()
                dock = getattr(mw, "right_tag_dock", None)
                if (
                    dock is not None
                    and not dock.isHidden()
                    and dock.current_mode() in ("fine_tune", "depth_light")
                ):
                    self.hydrate_saved_recipe_if_needed()
            except Exception:
                pass

        # Draw face regions strictly for static images (is_video == 0)
        if not self.current_is_video:
            self.render_face_regions(people_regions or [])
        from src.ui.media_viewer_theme import update_hdr_badge_for_media
        update_hdr_badge_for_media(self)
        self.update_revert_state()
        return True

    def _apply_region_mask_overlay(self, rendered_np: np.ndarray) -> np.ndarray:
        from src.ui.viewer_depth_light_controller import _apply_region_mask_overlay
        return _apply_region_mask_overlay(self, rendered_np)

    def _render_proxy_to_viewport(
        self,
        proxy_rgb: np.ndarray,
        proxy_alpha_src: np.ndarray | None,
        proxy_scale: float,
    ) -> None:
        proxy_rec = self.current_recipe.copy()
        if proxy_rec.crop_rect is not None and proxy_scale < 0.999:
            l, t, r, b = proxy_rec.crop_rect
            proxy_rec.crop_rect = (
                int(round(l * proxy_scale)),
                int(round(t * proxy_scale)),
                int(round(r * proxy_scale)),
                int(round(b * proxy_scale)),
            )
        rendered_np = render_adjusted_image(
            proxy_rgb, proxy_rec, media_id=self.current_media_id
        )
        h, w = rendered_np.shape[:2]
        proxy_alpha = (
            transform_alpha_for_recipe(proxy_alpha_src, proxy_rec, target_hw=(h, w))
            if proxy_alpha_src is not None
            else None
        )
        # Apply ruby mask overlay if currently previewing subject boundary
        if getattr(self, "_mask_overlay_preview", False):
            try:
                from src.imaging.creative_effects import (
                    get_depth_and_matte_engine,
                    apply_boundary_shift_and_feather,
                )
                engine = get_depth_and_matte_engine()
                _, alpha_matte = engine.get_depth_and_matte(rendered_np, media_id=self.current_media_id)
                if alpha_matte is not None:
                    alpha_matte = apply_boundary_shift_and_feather(
                        alpha_matte,
                        boundary_shift=getattr(self.current_recipe, "boundary_shift", 0.0),
                        boundary_feather=getattr(self.current_recipe, "boundary_feather", 0.0),
                    )
                    bg_mask = (1.0 - np.clip(alpha_matte, 0.0, 1.0))[:, :, None]
                    overlay_color = np.array([220.0, 20.0, 60.0], dtype=np.float32)
                    blended = rendered_np.astype(np.float32) * (1.0 - bg_mask * 0.45) + overlay_color * (bg_mask * 0.45)
                    rendered_np = np.clip(blended, 0.0, 255.0).astype(np.uint8)
            except Exception:
                pass
        elif getattr(self, "_region_mask_preview", ""):
            rendered_np = self._apply_region_mask_overlay(rendered_np)

        pix = self._build_pixmap_from_rgb_and_alpha(rendered_np, proxy_alpha)
        target_w = int(round(w / proxy_scale))
        target_h = int(round(h / proxy_scale))
        if target_w != w or target_h != h:
            pix = pix.scaled(target_w, target_h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        prev_sz = self.pixmap_item.pixmap().size()
        self.pixmap_item.setPixmap(pix)
        self._update_alpha_backdrop(pix.width(), pix.height(), proxy_alpha is not None)
        self._refit_viewport_after_pixmap_resize(prev_sz, pix.size())
        self._sync_animation_playback()
        if hasattr(self, "_split_curtain_overlay"):
            self._split_curtain_overlay.sync_geometry_and_update()

    def _refit_viewport_after_pixmap_resize(self, prev_size: QSize, new_size: QSize) -> None:
        """Keeps straightened/cropped images centered and fitted when rendered dimensions change."""
        if new_size.isEmpty() or new_size == prev_size:
            return
        rect = QRectF(0, 0, new_size.width(), new_size.height())
        self.scene.setSceneRect(rect)
        if hasattr(self.scene, "crop_rect_item"):
            self.scene.crop_rect_item.set_image_rect(rect)
        mode = getattr(self, "current_zoom_mode", "fit")
        if mode in ("fit", "fit_window"):
            self.graphics_view.fit_in_view_with_zoom(allow_upscale=(mode == "fit_window"))
            self._update_zoom_minimap()
        else:
            self.graphics_view.centerOn(self.pixmap_item)

    def _render_current_recipe(self) -> None:
        """Renders self.master_np_rgb with self.current_recipe using OpenCV/NumPy float pipeline."""
        if self.master_np_rgb is None:
            return

        if self._is_sliding and (self.scrub_proxy_rgb is not None or self.display_proxy_rgb is not None):
            self._master_render_dirty = True
            self._master_render_gen += 1
            use_scrub = self.scrub_proxy_rgb is not None
            proxy_rgb = self.scrub_proxy_rgb if use_scrub else self.display_proxy_rgb
            proxy_alpha_src = self.scrub_proxy_alpha if use_scrub else self.display_proxy_alpha
            proxy_scale = self._scrub_proxy_scale if use_scrub else self._proxy_scale
            assert proxy_rgb is not None
            self._render_proxy_to_viewport(proxy_rgb, proxy_alpha_src, proxy_scale)
            return

        self._master_render_gen += 1
        self._master_render_dirty = False
        rendered_np = render_adjusted_image(
            self.master_np_rgb, self.current_recipe, media_id=self.current_media_id
        )
        self.current_pil_image = Image.fromarray(rendered_np)

        h, w, _c = rendered_np.shape
        rendered_alpha = (
            transform_alpha_for_recipe(self.master_alpha, self.current_recipe, target_hw=(h, w))
            if self.master_alpha is not None
            else None
        )
        # Apply ruby mask overlay if currently previewing subject boundary
        if getattr(self, "_mask_overlay_preview", False):
            try:
                from src.imaging.creative_effects import (
                    get_depth_and_matte_engine,
                    apply_boundary_shift_and_feather,
                )
                engine = get_depth_and_matte_engine()
                _, alpha_matte = engine.get_depth_and_matte(rendered_np, media_id=self.current_media_id)
                if alpha_matte is not None:
                    alpha_matte = apply_boundary_shift_and_feather(
                        alpha_matte,
                        boundary_shift=getattr(self.current_recipe, "boundary_shift", 0.0),
                        boundary_feather=getattr(self.current_recipe, "boundary_feather", 0.0),
                    )
                    bg_mask = (1.0 - np.clip(alpha_matte, 0.0, 1.0))[:, :, None]
                    overlay_color = np.array([220.0, 20.0, 60.0], dtype=np.float32)
                    blended = rendered_np.astype(np.float32) * (1.0 - bg_mask * 0.45) + overlay_color * (bg_mask * 0.45)
                    rendered_np = np.clip(blended, 0.0, 255.0).astype(np.uint8)
            except Exception:
                pass
        elif getattr(self, "_region_mask_preview", ""):
            rendered_np = self._apply_region_mask_overlay(rendered_np)

        pix = self._build_pixmap_from_rgb_and_alpha(rendered_np, rendered_alpha)
        self._adjusted_pixmap = pix
        prev_sz = self.pixmap_item.pixmap().size()
        if abs(self.pixmap_item.scale() - 1.0) > 1e-4:
            self.pixmap_item.setScale(1.0)
        self.pixmap_item.setPixmap(pix)
        self._logical_image_size = (pix.width(), pix.height())
        self._update_alpha_backdrop(pix.width(), pix.height(), rendered_alpha is not None)
        self.scene.setSceneRect(QRectF(0, 0, pix.width(), pix.height()))
        self.scene.crop_rect_item.set_image_rect(QRectF(0, 0, pix.width(), pix.height()))
        self._refit_viewport_after_pixmap_resize(prev_sz, pix.size())
        self.image_changed.emit(self.current_pil_image)

        # Update face overlays for current static image (clears overlays when empty)
        if hasattr(self, "_current_people_regions") and not self.current_is_video:
            self.render_face_regions(self._current_people_regions)
        self._sync_virtual_light_gizmos()

        # Cache unedited original pixmap once per loaded image for instantaneous compare (\\)
        if self.current_recipe.is_default() and getattr(self, "_original_pixmap", None) is None:
            self._original_pixmap = self._adjusted_pixmap
        elif getattr(self, "_original_pixmap", None) is None:
            default_rec = PhotoAdjustmentRecipe(crop_rect=self.current_recipe.crop_rect)
            orig_np = render_adjusted_image(
                self.master_np_rgb, default_rec, media_id=self.current_media_id
            )
            oh, ow = orig_np.shape[:2]
            orig_alpha = (
                transform_alpha_for_recipe(self.master_alpha, default_rec, target_hw=(oh, ow))
                if self.master_alpha is not None
                else None
            )
            self._original_pixmap = self._build_pixmap_from_rgb_and_alpha(orig_np, orig_alpha)

        self._sync_animation_playback()
        if hasattr(self, "_split_curtain_overlay"):
            self._split_curtain_overlay.sync_geometry_and_update()

    def update_image_display(self) -> None:
        """Legacy helper for test compatibility."""
        self._render_current_recipe()

    def apply_theme_mode(self, theme_name: str) -> None:
        """Apply a named theme across the viewer canvas, popups, and video transport."""
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self.set_dark_mode(tok.is_dark)

    def set_dark_mode(self, is_dark: bool) -> None:
        """Toggles dark theme for canvas, background scene, video player, and popups."""
        from src.ui.media_viewer_theme import video_transport_qss
        from src.ui.theme_tokens import get_theme_tokens

        theme_state = (bool(is_dark), getattr(self, "_theme_name", None))
        if getattr(self, "_applied_theme_state", None) == theme_state:
            return
        self._applied_theme_state = theme_state
        tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(is_dark))
        self._is_dark = tok.is_dark
        bg_col = "#14171C" if tok.is_dark else "#FFFFFF"
        self.graphics_view.setStyleSheet(f"QGraphicsView {{ background-color: {bg_col}; border: none; }}")
        self.scene.setBackgroundBrush(QBrush(QColor(bg_col)))
        if hasattr(self, "_split_curtain_overlay"): self._split_curtain_overlay.set_dark_mode(tok.is_dark)
        if hasattr(self, "_alpha_backdrop_item") and self._alpha_backdrop_item is not None:
            self._alpha_backdrop_item.setBrush(self._make_checkerboard_brush(tok.is_dark))
        self.video_container.setObjectName(self.video_container.objectName() or 'MediaViewer_video_container')
        self.video_container.setStyleSheet("QWidget#" + self.video_container.objectName() + " { " + (f"background-color: {bg_col}; border: none;") + " }")
        self.video_widget.setObjectName(self.video_widget.objectName() or 'MediaViewer_video_widget')
        self.video_widget.setStyleSheet("QWidget#" + self.video_widget.objectName() + " { " + (f"background-color: {bg_col}; border: none;") + " }")
        pal = self.video_widget.palette()
        pal.setColor(QPalette.Window, QColor(bg_col))
        self.video_widget.setPalette(pal)
        from src.ui.video_playback_helper import style_video_volume_hud
        style_video_volume_hud(self, tok)
        if hasattr(self, "_inline_name_popup") and hasattr(self._inline_name_popup, "set_dark_mode"):
            self._inline_name_popup.set_dark_mode(tok.is_dark, theme_name=tok.name)
        if hasattr(self, "_tag_someone_popup") and hasattr(self._tag_someone_popup, "apply_theme_mode"):
            self._tag_someone_popup.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        if hasattr(self, "_adjust_toolbar") and hasattr(self._adjust_toolbar, "apply_theme_mode"):
            self._adjust_toolbar.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        if hasattr(self, "markup_toolbar") and hasattr(self.markup_toolbar, "set_dark_mode"):
            self.markup_toolbar.set_dark_mode(tok.is_dark)
        if hasattr(self, "_offline_pill") and self._offline_pill is not None:
            self._style_offline_pill(tok)
        if hasattr(self, "lbl_hdr_badge") and self.lbl_hdr_badge is not None:
            from src.ui.media_viewer_theme import style_hdr_badge
            style_hdr_badge(self, tok)
        if hasattr(self, "video_transport"):
            transport_ss, time_ss = video_transport_qss(tok)
            self.video_transport.setStyleSheet(transport_ss)
            if hasattr(self, "lbl_video_time"):
                self.lbl_video_time.setStyleSheet(time_ss)
        if getattr(self, "video_trim_bar", None) is not None:
            self.video_trim_bar.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        self._apply_floating_toolbar_theme(tok.is_dark, theme_name=tok.name)

    def _style_offline_pill(self, tok: Any) -> None:
        from src.ui.media_viewer_theme import _style_offline_pill
        return _style_offline_pill(self, tok)

    def _ensure_offline_pill(self) -> QLabel:
        pill = getattr(self, "_offline_pill", None)
        if pill is None:
            from src.ui.theme_tokens import get_theme_tokens

            pill = QLabel("", self.graphics_view)
            pill.setObjectName("ViewerOfflinePreviewPill")
            pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.hide()
            self._offline_pill = pill
            tok = get_theme_tokens(getattr(self, "_theme_name", None), is_dark=bool(getattr(self, "_is_dark", False)))
            self._style_offline_pill(tok)
        return pill

    def load_offline_preview(
        self,
        media_id: int | None,
        file_path: str | Path,
        pixmap: QPixmap,
        *,
        is_video: bool = False,
        people_regions: list[dict] | None = None,
        drive_label: str = "",
    ) -> bool:
        """Displays a cached thumbnail in SingleMediaViewer when the source file/drive is offline."""
        if pixmap is None or pixmap.isNull():
            return False
        self.current_media_id = int(media_id) if media_id is not None else None
        self.current_file_path = Path(file_path)
        self.current_is_video = bool(is_video)
        self.is_offline_preview = True
        self.is_ultra_hdr = False
        if hasattr(self, "lbl_hdr_badge") and self.lbl_hdr_badge is not None:
            self.lbl_hdr_badge.hide()
        self.set_split_compare_enabled(False)
        self._reset_viewer_modes_for_new_media(people_regions, is_video=is_video)
        self.release_video_source()
        self.media_stack.setCurrentIndex(0)

        self.scene.clear()
        self._alpha_backdrop_item = None
        self._base_pixmap_item = self.scene.addPixmap(pixmap)
        self._base_pixmap_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
        self.graphics_view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

        pill = self._ensure_offline_pill()
        if drive_label:
            pill.setText(f"Offline preview — connect '{drive_label}' for full resolution")
        else:
            pill.setText("Offline preview — reconnect drive for full resolution")
        pill.adjustSize()
        gv_w = max(pill.width() + 24, self.graphics_view.width())
        pill.move(max(12, (gv_w - pill.width()) // 2), 14)
        pill.show()
        pill.raise_()
        return True

    def _apply_floating_toolbar_theme(self, is_dark: bool, theme_name: str | None = None) -> None:
        from src.ui.media_viewer_theme import _apply_floating_toolbar_theme
        return _apply_floating_toolbar_theme(self, is_dark, theme_name)

    # -------------------------------------------------------------------------
    # Zoom & Crop Modes
    # -------------------------------------------------------------------------
    def _on_custom_zoom_set(self) -> None:
        self.current_zoom_mode = "custom"

    def compute_fit_scale(self, *, allow_upscale: bool = False) -> float:
        """Return the true Fit-to-Window scale from logical image dims and viewport size."""
        sr = self.scene.sceneRect() if hasattr(self, "scene") else QRectF()
        img_w = float(sr.width())
        img_h = float(sr.height())
        if img_w <= 0.0 or img_h <= 0.0:
            log_sz = getattr(self, "_logical_image_size", None)
            if log_sz and log_sz[0] > 0 and log_sz[1] > 0:
                img_w, img_h = float(log_sz[0]), float(log_sz[1])
            elif self.pixmap_item is not None and not self.pixmap_item.pixmap().isNull():
                br = self.pixmap_item.sceneBoundingRect()
                img_w, img_h = float(br.width()), float(br.height())
        if img_w <= 0.0 or img_h <= 0.0:
            return 1.0
        vp = self.graphics_view.viewport().size()
        vp_w = float(vp.width())
        vp_h = float(vp.height())
        if vp_w <= 0.0 or vp_h <= 0.0:
            return 1.0
        scale = min(vp_w / img_w, vp_h / img_h)
        return scale if allow_upscale else min(1.0, scale)

    def fit_to_window(self) -> None:
        """Fit the full image inside the viewport (capped at 1:1 for small images)."""
        self.set_zoom_mode("fit")

    def set_zoom_mode(self, mode: Literal["fit", "fit_window", "fill", "100", "custom"]) -> None:
        self.current_zoom_mode = mode
        if mode == "fit":
            self.graphics_view.fit_in_view_with_zoom(allow_upscale=False)
            self._update_zoom_minimap()
        elif mode == "fit_window":
            self.graphics_view.fit_in_view_with_zoom(allow_upscale=True)
            self._update_zoom_minimap()
        elif mode == "fill":
            self.graphics_view.fill_in_view_with_zoom()
        elif mode == "100":
            self.graphics_view.set_zoom(1.0)

    def set_zoom_locked(self, locked: bool) -> None:
        self._zoom_locked = bool(locked)

    def is_zoom_locked(self) -> bool:
        return bool(getattr(self, "_zoom_locked", False))

    def zoom_in(self) -> None:
        self.current_zoom_mode = "custom"
        self.graphics_view.zoom(1.25)

    def zoom_out(self) -> None:
        fit_scale = self.compute_fit_scale()
        cur_zoom = float(getattr(self.graphics_view, "zoom_level", 1.0) or 1.0)
        if cur_zoom * 0.8 <= fit_scale * 1.005:
            self.fit_to_window()
            return
        self.current_zoom_mode = "custom"
        self.graphics_view.zoom(0.8)

    def set_suppress_face_overlays(self, suppress: bool) -> None:
        self._suppress_face_overlays = bool(suppress)
        if not self._suppress_face_overlays and not getattr(self, "is_crop_mode", False): self.set_split_compare_enabled(False)
        self._update_face_overlays_visibility()

    def is_in_edit_mode(self) -> bool:
        return bool(
            getattr(self, "is_crop_mode", False)
            or getattr(self, "is_retouch_mode", False)
            or getattr(self, "is_red_eye_mode", False)
            or getattr(self, "is_straighten_active", False)
            or getattr(self, "is_markup_mode", False)
            or getattr(self, "_suppress_face_overlays", False)
        )

    def _update_face_overlays_visibility(self) -> None:
        in_edit = self.is_in_edit_mode()
        if in_edit and getattr(self, "_using_display_proxy_pixmap", False):
            from src.ui.viewer_prefetch_cache import ensure_full_res_pixmap
            ensure_full_res_pixmap(self)
        for item in getattr(self, "_face_overlay_items", []):
            if isinstance(item, _FaceHoverRegionItem):
                item.setEnabled(not in_edit)
            else:
                if in_edit:
                    item.setVisible(False)
        self._sync_animation_playback()

    def _dismiss_depth_light_pane_if_active(self, *, keep_fine_tune: bool = False) -> None:
        mw = self.window()
        if hasattr(mw, "right_tag_dock") and hasattr(mw.right_tag_dock, "current_mode"):
            modes_to_dismiss = ("depth_light",) if keep_fine_tune else ("depth_light", "fine_tune")
            if mw.right_tag_dock.current_mode() in modes_to_dismiss:
                mw.right_tag_dock.set_mode("info")

    def set_crop_mode(self, enabled: bool, *, focus_straighten: bool = False, rerender: bool = True) -> None:
        from src.ui.viewer_crop_controller import set_crop_mode
        return set_crop_mode(self, enabled, focus_straighten=focus_straighten, rerender=rerender)

    def _load_saved_custom_ratios(self) -> list[dict[str, Any]]:
        from src.ui.viewer_crop_controller import _load_saved_custom_ratios
        return _load_saved_custom_ratios(self)

    def _save_custom_ratios_to_settings(self) -> None:
        from src.ui.viewer_crop_controller import _save_custom_ratios_to_settings
        return _save_custom_ratios_to_settings(self)

    def _rebuild_crop_ratio_combo(self, select_text: str | None = None) -> None:
        from src.ui.viewer_crop_controller import _rebuild_crop_ratio_combo
        return _rebuild_crop_ratio_combo(self, select_text)

    def _update_crop_custom_disclosure(self) -> None:
        from src.ui.viewer_crop_controller import _update_crop_custom_disclosure
        return _update_crop_custom_disclosure(self)

    def _on_crop_save_ratio_clicked(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_save_ratio_clicked
        return _on_crop_save_ratio_clicked(self)

    def _on_crop_delete_ratio_clicked(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_delete_ratio_clicked
        return _on_crop_delete_ratio_clicked(self)

    def _on_crop_grid_clicked(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_grid_clicked
        return _on_crop_grid_clicked(self)

    def set_crop_grid_mode(self, mode: str) -> None:
        from src.ui.viewer_crop_controller import set_crop_grid_mode
        return set_crop_grid_mode(self, mode)

    def set_crop_ratio_text(self, text: str) -> None:
        from src.ui.viewer_crop_controller import set_crop_ratio_text
        return set_crop_ratio_text(self, text)

    def set_crop_custom_ratio(self, w: float, h: float) -> None:
        from src.ui.viewer_crop_controller import set_crop_custom_ratio
        return set_crop_custom_ratio(self, w, h)

    def set_crop_straighten_deg(self, deg: float) -> None:
        from src.ui.viewer_crop_controller import set_crop_straighten_deg
        return set_crop_straighten_deg(self, deg)

    def set_crop_perspective_v(self, val: float) -> None:
        from src.ui.viewer_crop_controller import set_crop_perspective_v
        return set_crop_perspective_v(self, val)

    def set_crop_perspective_h(self, val: float) -> None:
        from src.ui.viewer_crop_controller import set_crop_perspective_h
        return set_crop_perspective_h(self, val)

    def set_crop_flip_h(self, enabled: bool) -> None:
        from src.ui.viewer_crop_controller import set_crop_flip_h
        return set_crop_flip_h(self, enabled)

    def set_crop_flip_v(self, enabled: bool) -> None:
        from src.ui.viewer_crop_controller import set_crop_flip_v
        return set_crop_flip_v(self, enabled)

    def set_crop_perspective_dragging(self, active: bool) -> None:
        from src.ui.viewer_crop_controller import set_crop_perspective_dragging
        return set_crop_perspective_dragging(self, active)

    def _update_crop_geometry_preview(self, *, fast_preview: bool = True, clamp_crop_box: bool = True) -> None:
        from src.ui.viewer_crop_controller import _update_crop_geometry_preview
        return _update_crop_geometry_preview(self, fast_preview=fast_preview, clamp_crop_box=clamp_crop_box)

    def run_crop_auto_perspective(self, mode: str = "vertical") -> tuple[float, float, float]:
        from src.ui.viewer_crop_controller import run_crop_auto_perspective
        return run_crop_auto_perspective(self, mode)

    def reset_crop_geometry(self) -> None:
        from src.ui.viewer_crop_controller import reset_crop_geometry
        return reset_crop_geometry(self)

    def get_crop_ribbon_state(self) -> dict[str, Any]:
        from src.ui.viewer_crop_controller import get_crop_ribbon_state
        return get_crop_ribbon_state(self)

    def _on_crop_ratio_changed(self, text: str) -> None:
        from src.ui.viewer_crop_controller import _on_crop_ratio_changed
        return _on_crop_ratio_changed(self, text)

    def _on_crop_swap_clicked(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_swap_clicked
        return _on_crop_swap_clicked(self)

    def _on_crop_custom_text_edited(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_custom_text_edited
        return _on_crop_custom_text_edited(self)

    def _sync_crop_ratio_from_rect(self, rect: QRectF) -> None:
        from src.ui.viewer_crop_controller import _sync_crop_ratio_from_rect
        return _sync_crop_ratio_from_rect(self, rect)

    def _match_crop_combo_to_inputs(self, w_val: float, h_val: float) -> None:
        from src.ui.viewer_crop_controller import _match_crop_combo_to_inputs
        return _match_crop_combo_to_inputs(self, w_val, h_val)

    def _sync_crop_straighten_ui(self, deg: float, *, emit_signal: bool = True) -> None:
        from src.ui.viewer_crop_controller import _sync_crop_straighten_ui
        return _sync_crop_straighten_ui(self, deg, emit_signal=emit_signal)

    def _on_crop_straighten_slider_changed(self, value: int) -> None:
        from src.ui.viewer_crop_controller import _on_crop_straighten_slider_changed
        return _on_crop_straighten_slider_changed(self, value)

    def _on_crop_straighten_line_toggled(self, checked: bool) -> None:
        from src.ui.viewer_crop_controller import _on_crop_straighten_line_toggled
        return _on_crop_straighten_line_toggled(self, checked)

    def _on_crop_straighten_line_finished(self, new_deg: float) -> None:
        from src.ui.viewer_crop_controller import _on_crop_straighten_line_finished
        return _on_crop_straighten_line_finished(self, new_deg)

    def _reset_crop_straighten(self) -> None:
        from src.ui.viewer_crop_controller import _reset_crop_straighten
        return _reset_crop_straighten(self)

    def _on_crop_auto_straighten_clicked(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_auto_straighten_clicked
        return _on_crop_auto_straighten_clicked(self)

    def _on_crop_scene_updated(self) -> None:
        from src.ui.viewer_crop_controller import _on_crop_scene_updated
        return _on_crop_scene_updated(self)

    def _update_crop_apply_button_text(self) -> None:
        from src.ui.viewer_crop_controller import _update_crop_apply_button_text
        return _update_crop_apply_button_text(self)

    def _on_crop_ai_expand_toggled(self, checked: bool) -> None:
        from src.ui.viewer_crop_controller import _on_crop_ai_expand_toggled
        return _on_crop_ai_expand_toggled(self, checked)

    def apply_crop(self) -> bool:
        from src.ui.viewer_crop_controller import apply_crop
        return apply_crop(self)

    # -------------------------------------------------------------------------
    # Spot Fix: Retouch (Blemish Healing) & Red Eye Removal
    # -------------------------------------------------------------------------
    def _close_spot_fix_toolbar(self) -> None:
        _retouch_ctrl.close_spot_fix_toolbar(self)

    def _get_effective_brush_radius(self) -> tuple[float, int]:
        return _retouch_ctrl.get_effective_brush_radius(self)

    def set_spot_fix_sub_mode(self, mode: Literal["retouch", "erase", "red_eye"]) -> None:
        _retouch_ctrl.set_spot_fix_sub_mode(self, mode)

    def _warmup_lama_async(self) -> None:
        _retouch_ctrl.warmup_lama_async(self)

    @Slot()
    def _on_lama_warmup_finished(self) -> None:
        _retouch_ctrl.on_lama_warmup_finished(self)

    def _refresh_lama_model_button(self) -> None:
        _retouch_ctrl.refresh_lama_model_button(self)

    def _attach_lama_dl_thread(self, worker: Any) -> None:
        _retouch_ctrl.attach_lama_dl_thread(self, worker)

    def _on_lama_model_clicked(self) -> None:
        _retouch_ctrl.on_lama_model_clicked(self)

    def set_retouch_mode(self, enabled: bool) -> None:
        _retouch_ctrl.set_retouch_mode(self, enabled)

    def _update_retouch_cursor(self, scene_pos: QPointF | None = None) -> None:
        _retouch_ctrl.update_retouch_cursor(self, scene_pos)

    def _on_retouch_size_changed(self, val: int) -> None:
        _retouch_ctrl.on_retouch_size_changed(self, val)

    def _clear_retouch_overlay(self) -> None:
        _retouch_ctrl.clear_retouch_overlay(self)

    def _is_scene_pos_on_canvas(self, scene_pos: QPointF) -> bool:
        return _retouch_ctrl.is_scene_pos_on_canvas(self, scene_pos)

    def _start_retouch(self, scene_pos: QPointF, straight_line: bool = False) -> None:
        _retouch_ctrl.start_retouch(self, scene_pos, straight_line)

    def _drag_retouch(self, scene_pos: QPointF) -> None:
        _retouch_ctrl.drag_retouch(self, scene_pos)

    def _finish_retouch(self) -> None:
        _retouch_ctrl.finish_retouch(self)

    # -------------------------------------------------------------------------
    # Red Eye Removal
    # -------------------------------------------------------------------------
    def set_red_eye_mode(self, enabled: bool) -> None:
        _retouch_ctrl.set_red_eye_mode(self, enabled)

    @staticmethod
    def _neutralize_red_eye_patch(
        patch: np.ndarray,
        in_region: np.ndarray,
        center_yx: tuple[float, float],
    ) -> np.ndarray | None:
        return _retouch_ctrl.neutralize_red_eye_patch(patch, in_region, center_yx)

    def _apply_brush_red_eye(self, scene_pos: QPointF) -> None:
        _retouch_ctrl.apply_brush_red_eye(self, scene_pos)

    def _start_red_eye(self, scene_pos: QPointF) -> None:
        _retouch_ctrl.start_red_eye(self, scene_pos)

    def _drag_red_eye(self, scene_pos: QPointF) -> None:
        _retouch_ctrl.drag_red_eye(self, scene_pos)

    def _finish_red_eye(self) -> None:
        _retouch_ctrl.finish_red_eye(self)

    # -------------------------------------------------------------------------
    # Quick Markup, Callouts & Privacy Redaction Tool
    # -------------------------------------------------------------------------
    def set_markup_mode(self, enabled: bool) -> None:
        return _markup_ctrl.set_markup_mode(self, enabled)

    def _on_markup_save_requested(self) -> None:
        return _markup_ctrl._on_markup_save_requested(self)

    def _update_markup_cursor(self) -> None:
        return _markup_ctrl._update_markup_cursor(self)

    def _on_markup_settings_changed(self) -> None:
        return _markup_ctrl._on_markup_settings_changed(self)

    def _get_magnifier_scene_radius(self) -> float:
        return _markup_ctrl._get_magnifier_scene_radius(self)

    def _cleanup_magnify_preview(self) -> None:
        return _markup_ctrl._cleanup_magnify_preview(self)

    def _clear_markup_selection_handles(self) -> None:
        return _markup_ctrl._clear_markup_selection_handles(self)

    def _get_markup_oriented_geometry(
        self, el: MarkupElement
    ) -> tuple[QRectF, QPolygonF, dict[str, QPointF], QPointF, QPointF]:
        return _markup_ctrl._get_markup_oriented_geometry(self, el)

    def _update_active_markup_selection_handles(self, *, show_angle_badge: bool = False) -> None:
        return _markup_ctrl._update_active_markup_selection_handles(self, show_angle_badge=show_angle_badge)

    def _hit_test_markup_handles(self, sp: QPointF) -> str | None:
        return _markup_ctrl._hit_test_markup_handles(self, sp)

    def _refresh_viewport_after_master_roi(
        self, bbox: tuple[int, int, int, int] | None
    ) -> None:
        """Fast in-place full-res QPixmap ROI patch after an edit on master_np_rgb.
        Never swaps pixmap dimensions or item scale, so viewport zoom/pan never shifts or flashes."""
        invalidate_stage_cache(self.current_media_id)
        if (
            bbox is not None
            and self.master_np_rgb is not None
            and self.current_recipe.is_default()
            and self.current_recipe.crop_rect is None
            and getattr(self, "master_alpha", None) is None
        ):
            y0, y1, x0, x1 = bbox
            mh, mw = self.master_np_rgb.shape[:2]
            y0 = max(0, min(mh, int(y0)))
            y1 = max(y0, min(mh, int(y1)))
            x0 = max(0, min(mw, int(x0)))
            x1 = max(x0, min(mw, int(x1)))
            cur_pm = self.pixmap_item.pixmap()
            if (
                y1 > y0
                and x1 > x0
                and not cur_pm.isNull()
                and cur_pm.width() == mw
                and cur_pm.height() == mh
                and abs(self.pixmap_item.scale() - 1.0) < 1e-4
            ):
                roi_rgb = np.ascontiguousarray(self.master_np_rgb[y0:y1, x0:x1])
                rh, rw = roi_rgb.shape[:2]
                roi_qimg = QImage(roi_rgb.data, rw, rh, rw * 3, QImage.Format_RGB888)
                patched_pm = cur_pm.copy()
                painter = QPainter(patched_pm)
                painter.drawImage(x0, y0, roi_qimg)
                painter.end()
                self.pixmap_item.setPixmap(patched_pm)
                self._adjusted_pixmap = patched_pm
                if self.current_recipe.is_default() and getattr(self, "_original_pixmap", None) is None:
                    self._original_pixmap = patched_pm

                # Silently keep display_proxy_rgb in sync in memory (without touching pixmap_item scale)
                if self.display_proxy_rgb is not None:
                    ph, pw = self.display_proxy_rgb.shape[:2]
                    if ph == mh and pw == mw:
                        self.display_proxy_rgb[y0:y1, x0:x1] = self.master_np_rgb[y0:y1, x0:x1]
                    elif ph > 0 and pw > 0 and mh > 0 and mw > 0:
                        sx = pw / float(mw)
                        sy = ph / float(mh)
                        px0 = max(0, int(math.floor(x0 * sx)))
                        py0 = max(0, int(math.floor(y0 * sy)))
                        px1 = min(pw, int(math.ceil(x1 * sx)))
                        py1 = min(ph, int(math.ceil(y1 * sy)))
                        if px1 > px0 and py1 > py0:
                            mx0 = max(0, int(math.floor(px0 / sx)))
                            my0 = max(0, int(math.floor(py0 / sy)))
                            mx1 = min(mw, int(math.ceil(px1 / sx)))
                            my1 = min(mh, int(math.ceil(py1 / sy)))
                            roi_src = self.master_np_rgb[my0:my1, mx0:mx1]
                            if roi_src.size > 0:
                                self.display_proxy_rgb[py0:py1, px0:px1] = cv2.resize(
                                    roi_src, (px1 - px0, py1 - py0), interpolation=cv2.INTER_AREA
                                )
                self._master_render_gen += 1
                self._master_render_dirty = False
                if getattr(self, "scrub_proxy_rgb", None) is not self.display_proxy_rgb:
                    self.scrub_proxy_rgb = None
                return
        self._update_display_proxy()
        self._render_current_recipe()

    def _restore_active_movable_before_state(self) -> None:
        """Restores master_np_rgb to the pre-element state using fast ROI patch when available."""
        roi_info = getattr(self, "_active_movable_before_roi", None)
        if roi_info is not None and self.master_np_rgb is not None:
            bbox, before_patch = roi_info
            y0, y1, x0, x1 = bbox
            if y1 > y0 and x1 > x0:
                self.master_np_rgb[y0:y1, x0:x1] = before_patch
                self._refresh_viewport_after_master_roi(bbox)
                return
        if getattr(self, "_active_movable_before_master", None) is not None:
            self.master_np_rgb = self._active_movable_before_master.copy()
            self._update_display_proxy()
            self._render_current_recipe()

    def _begin_pending_markup_preview(self, el_obj: MarkupElement, *, for_rotation: bool = False) -> None:
        return _markup_ctrl._begin_pending_markup_preview(self, el_obj, for_rotation=for_rotation)

    def preview_active_markup_rotation(self, deg: float) -> None:
        return _markup_ctrl.preview_active_markup_rotation(self, deg)

    def set_active_markup_rotation(self, deg: float) -> None:
        return _markup_ctrl.set_active_markup_rotation(self, deg)

    def _finalize_movable_markup(self) -> None:
        return _markup_ctrl._finalize_movable_markup(self)

    def _snapshot_markup_elements(self) -> list[MarkupElement]:
        return _markup_ctrl._snapshot_markup_elements(self)

    def _hit_test_markup_text_at(self, sp: QPointF) -> MarkupElement | None:
        return _markup_ctrl._hit_test_markup_text_at(self, sp)

    def _commit_active_movable_edit(
        self,
        el: MarkupElement,
        before_elements: list[MarkupElement] | None,
        before_master: np.ndarray | None,
        desc: str,
    ) -> None:
        return _markup_ctrl._commit_active_movable_edit(self, el, before_elements, before_master, desc)

    def _shift_markup_element_for_crop(self, el: MarkupElement) -> MarkupElement:
        return _markup_ctrl._shift_markup_element_for_crop(self, el)

    def _rebuild_master_from_session_base(self, elements: list[MarkupElement]) -> np.ndarray | None:
        return _markup_ctrl._rebuild_master_from_session_base(self, elements)

    def _select_markup_element_at(self, sp: QPointF) -> bool:
        return _markup_ctrl._select_markup_element_at(self, sp)

    def _clone_markup_element(self, el: MarkupElement) -> MarkupElement:
        return _markup_ctrl._clone_markup_element(self, el)

    def copy_active_markup_element(self) -> bool:
        return _markup_ctrl.copy_active_markup_element(self)

    def paste_markup_element(self) -> MarkupElement | None:
        return _markup_ctrl.paste_markup_element(self)

    def delete_active_markup_element(self) -> bool:
        return _markup_ctrl.delete_active_markup_element(self)

    def duplicate_active_markup_element(self) -> MarkupElement | None:
        return _markup_ctrl.duplicate_active_markup_element(self)

    def edit_active_markup_text(self) -> bool:
        return _markup_ctrl.edit_active_markup_text(self)

    def _commit_magnifier_callout(self, p_src: QPointF, p_tgt: QPointF) -> None:
        return _markup_ctrl._commit_magnifier_callout(self, p_src, p_tgt)

    def _update_magnify_hover(self, sp: QPointF | None) -> None:
        return _markup_ctrl._update_magnify_hover(self, sp)

    def _remove_scene_item(self, item: Any) -> None:
        if item is not None:
            try:
                if item.scene() is self.scene:
                    self.scene.removeItem(item)
            except Exception:
                pass

    def _cleanup_inline_text_rotate_gizmo(self) -> None:
        return _markup_ctrl._cleanup_inline_text_rotate_gizmo(self)

    def _update_inline_text_rotate_gizmo(self) -> None:
        return _markup_ctrl._update_inline_text_rotate_gizmo(self)

    def _hit_test_inline_rotate_knob(self, sp: QPointF) -> bool:
        return _markup_ctrl._hit_test_inline_rotate_knob(self, sp)

    def _hit_test_inline_text_border(
        self, vp_pt: QPoint, *, outer_pad: int = 7, inner_pad: int = 8
    ) -> bool:
        return _markup_ctrl._hit_test_inline_text_border(self, vp_pt, outer_pad=outer_pad, inner_pad=inner_pad)

    def _move_inline_text_box_to(self, new_vp_pos: QPoint) -> None:
        return _markup_ctrl._move_inline_text_box_to(self, new_vp_pos)

    def _commit_inline_text(self) -> None:
        return _markup_ctrl._commit_inline_text(self)

    def _cancel_inline_text(self) -> None:
        return _markup_ctrl._cancel_inline_text(self)

    def _adjust_inline_text_size(self) -> None:
        return _markup_ctrl._adjust_inline_text_size(self)

    def _commit_single_markup_element(self, el: MarkupElement, desc: str = "Markup") -> None:
        return _markup_ctrl._commit_single_markup_element(self, el, desc)

    def _clamp_point_to_image(self, pt: QPointF) -> QPointF:
        if self.master_np_rgb is not None:
            h, w = self.master_np_rgb.shape[:2]
        elif self.current_pil_image is not None:
            w, h = self.current_pil_image.size
        else:
            return pt
        cx = max(0.0, min(float(w), pt.x()))
        cy = max(0.0, min(float(h), pt.y()))
        return QPointF(cx, cy)

    def insert_markup_sticker(self, sticker_id: str, scene_pos: QPointF | None = None) -> MarkupElement | None:
        return _markup_ctrl.insert_markup_sticker(self, sticker_id, scene_pos)

    def resolve_markup_stamp_text(self, stamp_kind: str, custom_text: str = "") -> str:
        return _markup_ctrl.resolve_markup_stamp_text(self, stamp_kind, custom_text)

    def insert_markup_stamp(self, stamp_kind: str, custom_text: str = "") -> MarkupElement | None:
        return _markup_ctrl.insert_markup_stamp(self, stamp_kind, custom_text)

    def _open_inline_text_editor(
        self,
        sp: QPointF,
        initial_text: str = "",
        preserve_rotation: float = 0.0,
    ) -> None:
        return _markup_ctrl._open_inline_text_editor(self, sp, initial_text, preserve_rotation)

    @staticmethod
    def _constrain_markup_point(p1: QPointF, sp: QPointF, tool: str, obscure_mode: str = "box") -> QPointF:
        return _markup_ctrl._constrain_markup_point(p1, sp, tool, obscure_mode)

    def _start_markup(self, sp: QPointF) -> None:
        return _markup_ctrl._start_markup(self, sp)

    def _drag_markup(self, sp: QPointF) -> None:
        return _markup_ctrl._drag_markup(self, sp)

    def _finish_markup(self, sp: QPointF) -> None:
        return _markup_ctrl._finish_markup(self, sp)

    def _undo_markup(self) -> None:
        return _markup_ctrl._undo_markup(self)

    def _redo_markup(self) -> None:
        return _markup_ctrl._redo_markup(self)

    def _cleanup_markup_temp_items(self, *, clear_committed: bool = True) -> None:
        return _markup_ctrl._cleanup_markup_temp_items(self, clear_committed=clear_committed)

    def _purge_all_transient_scene_items(self) -> None:
        """Purges any loose, orphaned, or abandoned graphics items from the scene."""
        self._cleanup_markup_temp_items()
        self._markup_step_counter = 1
        self._clear_virtual_light_gizmos()
        protected = {
            getattr(self, "pixmap_item", None),
            getattr(self, "_alpha_backdrop_item", None),
            getattr(self.scene, "crop_rect_item", None),
            getattr(self, "_face_target_item", None),
            getattr(self, "_face_adjust_box_item", None),
            getattr(getattr(self, "_split_curtain_overlay", None), "_orig_item", None),
        }
        if hasattr(self, "_face_overlay_items"):
            protected.update(self._face_overlay_items)

        for item in list(self.scene.items()):
            if item not in protected:
                try:
                    self.scene.removeItem(item)
                except Exception:
                    pass

    def _clear_markup_overlays(self) -> None:
        return _markup_ctrl._clear_markup_overlays(self)

    def _commit_markup(self) -> None:
        return _markup_ctrl._commit_markup(self)

    # -------------------------------------------------------------------------
    # OpenCV-Powered High-Fidelity Adjustments
    # -------------------------------------------------------------------------
    def begin_slider_adjustment(self) -> None:
        self._is_sliding = True
        self._master_render_dirty = True
        self._master_render_gen += 1
        if hasattr(self, "_master_render_timer") and self._master_render_timer.isActive():
            self._master_render_timer.stop()
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()

    def commit_slider_adjustment(self, action_name: str = "Adjust Parameters") -> None:
        self._is_sliding = False
        if getattr(self, "_recipe_before_slider", None) is not None:
            if self._recipe_before_slider != self.current_recipe:
                cmd = RecipeUndoCommand(
                    self, self._recipe_before_slider, self.current_recipe.copy(), action_name
                )
                self.undo_stack.push(cmd)
                self.recipe_changed.emit(self.current_recipe)
            self._recipe_before_slider = None

        # Immediately snap viewport to the crisp 1280px display proxy on slider release,
        # then schedule the full-resolution master pass off the GUI thread after 250ms.
        if self.display_proxy_rgb is not None and self.master_np_rgb is not None and not self.current_is_video:
            self._render_proxy_to_viewport(
                self.display_proxy_rgb, self.display_proxy_alpha, self._proxy_scale
            )
            self._master_render_dirty = True

        if hasattr(self, "_master_render_timer"):
            self._master_render_timer.start(250)
        else:
            self._render_current_recipe()

    def _apply_rendered_master_to_viewport(
        self,
        rendered_np: np.ndarray,
        rendered_alpha: np.ndarray | None,
        mask_overlay: bool,
    ) -> None:
        self.current_pil_image = Image.fromarray(rendered_np)
        if mask_overlay:
            try:
                from src.imaging.creative_effects import (
                    get_depth_and_matte_engine,
                    apply_boundary_shift_and_feather,
                )
                engine = get_depth_and_matte_engine()
                _, alpha_matte = engine.get_depth_and_matte(rendered_np, media_id=self.current_media_id)
                if alpha_matte is not None:
                    alpha_matte = apply_boundary_shift_and_feather(
                        alpha_matte,
                        boundary_shift=getattr(self.current_recipe, "boundary_shift", 0.0),
                        boundary_feather=getattr(self.current_recipe, "boundary_feather", 0.0),
                    )
                    bg_mask = (1.0 - np.clip(alpha_matte, 0.0, 1.0))[:, :, None]
                    overlay_color = np.array([220.0, 20.0, 60.0], dtype=np.float32)
                    blended = rendered_np.astype(np.float32) * (1.0 - bg_mask * 0.45) + overlay_color * (bg_mask * 0.45)
                    rendered_np = np.clip(blended, 0.0, 255.0).astype(np.uint8)
            except Exception:
                pass
        elif getattr(self, "_region_mask_preview", ""):
            rendered_np = self._apply_region_mask_overlay(rendered_np)

        pix = self._build_pixmap_from_rgb_and_alpha(rendered_np, rendered_alpha)
        self._adjusted_pixmap = pix
        prev_sz = self.pixmap_item.pixmap().size()
        if abs(self.pixmap_item.scale() - 1.0) > 1e-4:
            self.pixmap_item.setScale(1.0)
        self.pixmap_item.setPixmap(pix)
        self._logical_image_size = (pix.width(), pix.height())
        self._update_alpha_backdrop(pix.width(), pix.height(), rendered_alpha is not None)
        self.scene.setSceneRect(QRectF(0, 0, pix.width(), pix.height()))
        self.scene.crop_rect_item.set_image_rect(QRectF(0, 0, pix.width(), pix.height()))
        self._refit_viewport_after_pixmap_resize(prev_sz, pix.size())
        self.image_changed.emit(self.current_pil_image)

        # Update face overlays for current static image (clears overlays when empty)
        if hasattr(self, "_current_people_regions") and not self.current_is_video:
            self.render_face_regions(self._current_people_regions)
        self._sync_virtual_light_gizmos()
        self._sync_animation_playback()

    def _on_master_render_finished(
        self,
        gen: int,
        media_id: Any,
        rendered_np: np.ndarray | None,
        rendered_alpha: np.ndarray | None,
        mask_overlay: bool,
    ) -> None:
        if rendered_np is None:
            return
        if gen != self._master_render_gen or media_id != self.current_media_id:
            return
        if self.master_np_rgb is None or self.current_is_video:
            return
        self._master_render_dirty = False
        self._apply_rendered_master_to_viewport(rendered_np, rendered_alpha, mask_overlay)

    def _retire_master_render(self, runnable: _MasterRenderRunnable) -> None:
        if hasattr(self, "_inflight_master_renders"):
            self._inflight_master_renders.discard(runnable)
        try:
            runnable.signals.deleteLater()
        except RuntimeError:
            pass

    def ensure_master_rendered(self) -> None:
        """Synchronously ensures current_pil_image reflects the full-res master render before Save/Export."""
        if hasattr(self, "_master_render_timer") and self._master_render_timer.isActive():
            self._master_render_timer.stop()
        if self.master_np_rgb is None or self.current_is_video:
            return
        if not getattr(self, "_master_render_dirty", False) and self.current_pil_image is not None:
            return
        self._master_render_gen += 1
        self._master_render_dirty = False
        rendered_np = render_adjusted_image(
            self.master_np_rgb, self.current_recipe, media_id=self.current_media_id
        )
        h, w, _c = rendered_np.shape
        rendered_alpha = (
            transform_alpha_for_recipe(self.master_alpha, self.current_recipe, target_hw=(h, w))
            if self.master_alpha is not None
            else None
        )
        self._apply_rendered_master_to_viewport(
            rendered_np, rendered_alpha, getattr(self, "_mask_overlay_preview", False)
        )

    def _upgrade_raw_to_full_demosaic_async(self) -> None:
        """Upgrades an embedded-JPEG RAW preview to full 16-bit/8-bit linear demosaic in the background."""
        if not getattr(self, "_raw_needs_full_demosaic", False) or getattr(self, "_raw_upgrade_in_progress", False):
            return
        target_path = self.current_file_path
        if target_path is None:
            return
        self._raw_upgrade_in_progress = True
        import threading

        def _worker() -> None:
            rgb_full = None
            try:
                from src.utils.paths import is_cloud_only_stat

                if not is_cloud_only_stat(os.stat(target_path)):
                    rgb_full = decode_raw_to_srgb(target_path)
            except Exception:
                rgb_full = None

            def _apply_on_ui() -> None:
                try:
                    self._raw_upgrade_in_progress = False
                    if rgb_full is not None and self.current_file_path == target_path:
                        self.master_np_rgb = rgb_full
                        self.master_pil_image = Image.fromarray(rgb_full)
                        self._raw_needs_full_demosaic = False
                        self._update_display_proxy()
                        self._render_current_recipe()
                except RuntimeError:
                    return

            QTimer.singleShot(0, _apply_on_ui)

        threading.Thread(target=_worker, daemon=True, name="RawFullDemosaic").start()

    def _flush_master_render(self) -> None:
        if hasattr(self, "_master_render_timer") and self._master_render_timer.isActive():
            self._master_render_timer.stop()
        if self.master_np_rgb is None or self.current_is_video:
            return
        if getattr(self, "_raw_needs_full_demosaic", False):
            self._upgrade_raw_to_full_demosaic_async()
        self._master_render_gen += 1
        self._master_render_dirty = True
        runnable = _MasterRenderRunnable(
            gen=self._master_render_gen,
            media_id=self.current_media_id,
            master_rgb=self.master_np_rgb,
            master_alpha=self.master_alpha,
            recipe=self.current_recipe.copy(),
            mask_overlay=getattr(self, "_mask_overlay_preview", False),
            signals_parent=self,
        )
        self._inflight_master_renders.add(runnable)
        runnable.signals.finished.connect(
            self._on_master_render_finished, Qt.ConnectionType.QueuedConnection
        )
        runnable.signals.finished.connect(
            lambda *_args, r=runnable: self._retire_master_render(r),
            Qt.ConnectionType.QueuedConnection,
        )
        QThreadPool.globalInstance().start(runnable)

    def set_exposure_parameters(
        self, brightness: int, contrast: int, shadows: int, highlights: int, clarity: int = 0
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.brightness = float(brightness)
        self.current_recipe.contrast = float(contrast)
        self.current_recipe.shadows = float(shadows)
        self.current_recipe.highlights = float(highlights)
        self.current_recipe.clarity = float(clarity)
        self._render_current_recipe()

    def set_exposure_ext_parameters(self, whites: int, blacks: int) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.whites = float(whites)
        self.current_recipe.blacks = float(blacks)
        self._render_current_recipe()

    def set_smart_enhance_parameters(self, smart_enhance: int) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.smart_enhance = float(smart_enhance)
        self._render_current_recipe()

    def set_structure_parameters(self, structure: int) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.structure = float(structure)
        self._render_current_recipe()

    def set_color_parameters(
        self, temperature: int, tint: int, saturation: int, dehaze: int = 0
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.temperature = float(temperature)
        self.current_recipe.tint = float(tint)
        self.current_recipe.saturation = float(saturation)
        self.current_recipe.dehaze = float(dehaze)
        self._render_current_recipe()

    def set_optics_parameters(self, vignette: int = 0) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.vignette = float(vignette)
        self._render_current_recipe()

    def set_optics_ext_parameters(
        self,
        vignette: int = 0,
        vignette_feather: int = 50,
        orton_glow: int = 0,
        golden_hour: int = 0,
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.vignette = float(vignette)
        self.current_recipe.vignette_feather = float(vignette_feather)
        self.current_recipe.orton_glow = float(orton_glow)
        self.current_recipe.golden_hour = float(golden_hour)
        self._render_current_recipe()

    def set_look_profile_parameters(self, effect: str, intensity: int = 100) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.effect = str(effect or "none")
        self.current_recipe.effect_intensity = float(intensity)
        self._render_current_recipe()

    def set_region_parameters(self, region: str, data: dict[str, Any]) -> None:
        from src.imaging.opencv_engine import _region_dict_has_edits

        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        reg = str(region).lower()
        existing_strokes = list(self.current_recipe.region_edits.get(reg, {}).get("mask_strokes", []))
        if _region_dict_has_edits(data):
            new_dict: dict[str, Any] = {
                k: ([tuple(p) for p in v] if str(k).startswith("curve_") else (list(v) if k == "mask_strokes" else float(v)))
                for k, v in data.items()
            }
            if existing_strokes and "mask_strokes" not in new_dict:
                new_dict["mask_strokes"] = existing_strokes
            self.current_recipe.region_edits[reg] = new_dict
        else:
            self.current_recipe.region_edits.pop(reg, None)
        self._render_current_recipe()

    @staticmethod
    def _make_round_brush_cursor(radius_px: int, mode: str) -> QCursor:
        from src.ui.viewer_depth_light_controller import _make_round_brush_cursor
        return _make_round_brush_cursor(radius_px, mode)

    def set_region_brush_mode(
        self, region: str, mode: str, size: int = 40, smart: bool = True
    ) -> None:
        from src.ui.viewer_depth_light_controller import set_region_brush_mode
        return set_region_brush_mode(self, region, mode, size, smart)

    def clear_region_mask_strokes(self, region: str) -> None:
        from src.ui.viewer_depth_light_controller import clear_region_mask_strokes
        return clear_region_mask_strokes(self, region)

    def invert_region_mask(self, region: str) -> None:
        from src.ui.viewer_depth_light_controller import invert_region_mask
        return invert_region_mask(self, region)

    def _apply_region_mask_brush_at(self, scene_pos: QPointF, *, cont: bool = False) -> None:
        from src.ui.viewer_depth_light_controller import _apply_region_mask_brush_at
        return _apply_region_mask_brush_at(self, scene_pos, cont=cont)

    def set_region_mask_preview(self, region: str) -> None:
        from src.ui.viewer_depth_light_controller import set_region_mask_preview
        return set_region_mask_preview(self, region)

    def set_region_mask_fill(self, fill: bool) -> None:
        from src.ui.viewer_depth_light_controller import set_region_mask_fill
        return set_region_mask_fill(self, fill)

    def set_levels(self, black_point: int = 0, white_point: int = 255) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.black_point = float(black_point)
        self.current_recipe.white_point = float(white_point)
        self._render_current_recipe()

    def set_depth_bokeh_parameters(
        self,
        blur: int,
        focal_plane: int,
        glow: int = 0,
        boundary_shift: int = 0,
        boundary_feather: int = 0,
    ) -> None:
        from src.ui.viewer_depth_light_controller import set_depth_bokeh_parameters
        return set_depth_bokeh_parameters(self, blur, focal_plane, glow, boundary_shift, boundary_feather)

    def _render_proxy_and_schedule_master(self) -> None:
        """Renders the fast display proxy immediately on GUI thread and defers full-res master off-thread."""
        if self.master_np_rgb is None:
            return
        if self.display_proxy_rgb is not None:
            self._master_render_dirty = True
            self._master_render_gen += 1
            self._render_proxy_to_viewport(
                self.display_proxy_rgb, self.display_proxy_alpha, self._proxy_scale
            )
            if hasattr(self, "_master_render_timer"):
                self._master_render_timer.start(80)
            else:
                self._flush_master_render()
            return
        self._render_current_recipe()

    def set_mask_overlay_preview(self, enabled: bool) -> None:
        from src.ui.viewer_depth_light_controller import set_mask_overlay_preview
        return set_mask_overlay_preview(self, enabled)

    def set_depth_relight_parameters(
        self, near: int, far: int, warmth_near: int = 0, warmth_far: int = 0
    ) -> None:
        from src.ui.viewer_depth_light_controller import set_depth_relight_parameters
        return set_depth_relight_parameters(self, near, far, warmth_near, warmth_far)

    def set_depth_haze_parameters(self, haze: int, haze_warmth: int = 0) -> None:
        from src.ui.viewer_depth_light_controller import set_depth_haze_parameters
        return set_depth_haze_parameters(self, haze, haze_warmth)

    def set_depth_light_active(self, active: bool) -> None:
        from src.ui.viewer_depth_light_controller import set_depth_light_active
        return set_depth_light_active(self, active)

    def set_virtual_light_gizmos_visible(self, visible: bool) -> None:
        from src.ui.viewer_depth_light_controller import set_virtual_light_gizmos_visible
        return set_virtual_light_gizmos_visible(self, visible)

    def set_selected_virtual_light(self, idx: int) -> None:
        from src.ui.viewer_depth_light_controller import set_selected_virtual_light
        return set_selected_virtual_light(self, idx)

    def set_virtual_lights_parameters(
        self,
        ambient_dim: int,
        virtual_lights: list[dict],
        commit: bool = False,
    ) -> None:
        from src.ui.viewer_depth_light_controller import set_virtual_lights_parameters
        return set_virtual_lights_parameters(self, ambient_dim, virtual_lights, commit)

    def _clear_virtual_light_gizmos(self) -> None:
        from src.ui.viewer_depth_light_controller import _clear_virtual_light_gizmos
        return _clear_virtual_light_gizmos(self)

    def _on_gizmo_press(self, idx: int, _part: str) -> None:
        from src.ui.viewer_depth_light_controller import _on_gizmo_press
        return _on_gizmo_press(self, idx, _part)

    def _on_gizmo_move(self, idx: int, part: str, nx: float, ny: float) -> None:
        from src.ui.viewer_depth_light_controller import _on_gizmo_move
        return _on_gizmo_move(self, idx, part, nx, ny)

    def _on_gizmo_release(self, _idx: int) -> None:
        from src.ui.viewer_depth_light_controller import _on_gizmo_release
        return _on_gizmo_release(self, _idx)

    def _sync_virtual_light_gizmos(self) -> None:
        from src.ui.viewer_depth_light_controller import _sync_virtual_light_gizmos
        return _sync_virtual_light_gizmos(self)

    def clear_relight_only(self) -> None:
        from src.ui.viewer_depth_light_controller import clear_relight_only
        return clear_relight_only(self)

    def reset_depth_light(self) -> None:
        from src.ui.viewer_depth_light_controller import reset_depth_light
        return reset_depth_light(self)

    def apply_quick_depth_light_preset(self, preset_key: str) -> str | None:
        from src.ui.viewer_depth_light_controller import apply_quick_depth_light_preset
        return apply_quick_depth_light_preset(self, preset_key)

    def copy_subject_to_clipboard(self) -> bool:
        from src.ui.viewer_depth_light_controller import copy_subject_to_clipboard
        return copy_subject_to_clipboard(self)

    def remove_background_cutout(self) -> bool:
        from src.ui.viewer_depth_light_controller import remove_background_cutout
        return remove_background_cutout(self)

    def reset_recipe(self) -> None:
        """Resets all non-crop visual adjustments and levels back to default."""
        before = self.current_recipe.copy()
        new_rec = PhotoAdjustmentRecipe(crop_rect=self.current_recipe.crop_rect)
        cmd = RecipeUndoCommand(self, before, new_rec, "Reset to Default")
        self.undo_stack.push(cmd)
        self.current_recipe = new_rec
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def is_split_compare_enabled(self) -> bool: return bool(hasattr(self, "_split_curtain_overlay") and self._split_curtain_overlay.is_active())
    def set_edit_pane_mode(self, mode: str) -> None: self._split_curtain_overlay.set_viewer_edit_pane_mode(self, mode) if hasattr(self, "_split_curtain_overlay") else None
    def is_split_compare_allowed(self) -> bool: return hasattr(self, "_split_curtain_overlay") and self._split_curtain_overlay.is_viewer_split_allowed(self)
    def hydrate_saved_recipe_if_needed(self) -> bool:
        from src.ui.viewer_save_helper import hydrate_saved_recipe_if_needed
        return hydrate_saved_recipe_if_needed(self)

    def set_split_compare_mode(self, active: bool) -> None:
        if active:
            self.hydrate_saved_recipe_if_needed()
        if hasattr(self, "_split_curtain_overlay"):
            self.split_compare_changed.emit(self._split_curtain_overlay.apply_viewer_mode(self, active))
    set_split_compare_enabled = set_split_compare_mode
    def toggle_split_compare_mode(self) -> None:
        if not self.is_split_compare_enabled():
            self.hydrate_saved_recipe_if_needed()
        if hasattr(self, "_split_curtain_overlay"): self._split_curtain_overlay.toggle_viewer_mode(self)

    def set_compare_mode(self, active: bool) -> None:
        """Temporarily toggles between adjusted view and unedited original view."""
        if active and getattr(self, "_is_comparing", False):
            return
        if not active and not getattr(self, "_is_comparing", False):
            return
        if active:
            if getattr(self, "_adjusted_pixmap", None) is not None:
                self._pre_compare_pixmap = self._adjusted_pixmap
            elif hasattr(self, "pixmap_item") and self.pixmap_item is not None:
                self._pre_compare_pixmap = self.pixmap_item.pixmap()
            else:
                self._pre_compare_pixmap = None
            self.hydrate_saved_recipe_if_needed()
            if hasattr(self, "_split_curtain_overlay") and self._split_curtain_overlay.is_active():
                self.set_split_compare_mode(False)
            self._is_comparing = True
            if getattr(self, "_original_pixmap", None) is not None:
                self.pixmap_item.setPixmap(self._original_pixmap)
            else:
                target_np = self.master_np_rgb
                if target_np is not None:
                    h, w = target_np.shape[:2]
                    qimg = QImage(target_np.data, w, h, 3 * w, QImage.Format_RGB888).copy()
                    self.pixmap_item.setPixmap(QPixmap.fromImage(qimg))
        else:
            self._is_comparing = False
            restored_pm = getattr(self, "_adjusted_pixmap", None)
            if restored_pm is None or restored_pm.isNull():
                restored_pm = getattr(self, "_pre_compare_pixmap", None)
            self._pre_compare_pixmap = None
            if restored_pm is not None and not restored_pm.isNull():
                self.pixmap_item.setPixmap(restored_pm)
            else:
                self._render_current_recipe()
        self._sync_virtual_light_gizmos()

    def get_effect_preview_pixmaps(self, width: int = 46, height: int = 64) -> dict[str, QPixmap]:
        """Generates live mini-thumbnails of the current photo for each of the ribbon effect buttons."""
        if self.master_np_rgb is None or self.current_is_video:
            return {}
        target_np = self.display_proxy_rgb if self.display_proxy_rgb is not None else self.master_np_rgb
        return self.build_effect_preview_pixmaps_from_rgb(target_np, width=width, height=height)

    @staticmethod
    def build_effect_preview_pixmaps_from_rgb(
        target_np: np.ndarray, width: int = 46, height: int = 64
    ) -> dict[str, QPixmap]:
        """Generates live mini-thumbnails from an RGB uint8 array for ribbon effect buttons."""
        if target_np is None or target_np.size == 0:
            return {}
        th, tw = target_np.shape[:2]
        if th <= 0 or tw <= 0 or width <= 0 or height <= 0:
            return {}

        render_w = max(width * 2, 92)
        render_h = max(height * 2, 128)
        target_aspect = render_w / float(render_h)
        src_aspect = tw / float(th)
        if src_aspect > target_aspect:
            crop_w = max(1, int(round(th * target_aspect)))
            x0 = max(0, (tw - crop_w) // 2)
            cropped = target_np[:, x0 : x0 + crop_w]
        else:
            crop_h = max(1, int(round(tw / target_aspect)))
            y0 = max(0, (th - crop_h) // 2)
            cropped = target_np[y0 : y0 + crop_h, :]

        from src.imaging.look_catalog import BUILTIN_LOOKS

        thumb = cv2.resize(cropped, (render_w, render_h), interpolation=cv2.INTER_AREA)
        effect_keys = [spec.id for spec in BUILTIN_LOOKS]
        result: dict[str, QPixmap] = {}
        for eff in effect_keys:
            rec = PhotoAdjustmentRecipe(effect=eff)
            rendered = render_adjusted_image(thumb, rec)
            rh, rw = rendered.shape[:2]
            qimg = QImage(rendered.data, rw, rh, 3 * rw, QImage.Format_RGB888).copy()
            result[eff] = QPixmap.fromImage(qimg)
        return result

    def apply_pixelate_redact(
        self, rect: tuple[int, int, int, int], block_size: int = 16
    ) -> None:
        """Pixelates a region of the image for privacy redaction, recorded onto the undo stack."""
        if self.master_np_rgb is None or self.current_is_video:
            return
        l, t, r, b = rect
        h, w = self.master_np_rgb.shape[:2]
        l = max(0, min(w - 1, int(l)))
        t = max(0, min(h - 1, int(t)))
        r = max(l + 1, min(w, int(r)))
        b = max(t + 1, min(h, int(b)))
        if r <= l or b <= t:
            return
        before_arr = self.master_np_rgb.copy()
        patch = self.master_np_rgb[t:b, l:r]
        ph, pw = patch.shape[:2]
        down_w = max(1, pw // block_size)
        down_h = max(1, ph // block_size)
        small_patch = cv2.resize(patch, (down_w, down_h), interpolation=cv2.INTER_LINEAR)
        pixelated = cv2.resize(small_patch, (pw, ph), interpolation=cv2.INTER_NEAREST)
        self.master_np_rgb[t:b, l:r] = pixelated
        cmd = PixelArrayUndoCommand(self, before_arr, self.master_np_rgb.copy(), "Redact / Pixelate")
        self.undo_stack.push(cmd)
        self._update_display_proxy()
        self._render_current_recipe()
        if self.current_media_id is not None:
            if self.current_media_id is not None: self.pixel_edit_saved.emit(int(self.current_media_id), "")

    def set_straighten(self, angle_deg: float) -> None:
        if getattr(self, "is_crop_mode", False):
            clamped = max(-15.0, min(15.0, float(angle_deg)))
            self._sync_crop_straighten_ui(clamped, emit_signal=False)
            self.scene.set_straighten_deg(clamped)
            self._update_crop_apply_button_text()
            return
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.straighten_deg = float(angle_deg)
        self._render_current_recipe()

    def set_detail(self, sharpen: int, denoise: int) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.sharpen = float(sharpen)
        self.current_recipe.denoise = float(denoise)
        self._render_current_recipe()

    def set_detail_ext(
        self,
        denoise_chroma: int,
        grain_amount: int,
        grain_size: int,
        sharpen_masking: int = 0,
        sharpen_radius: int = 25,
        denoise_detail: int = 50,
        defringe: int = 0,
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.denoise_chroma = float(denoise_chroma)
        self.current_recipe.grain_amount = float(grain_amount)
        self.current_recipe.grain_size = float(grain_size)
        self.current_recipe.sharpen_masking = float(sharpen_masking)
        self.current_recipe.sharpen_radius = float(sharpen_radius)
        self.current_recipe.denoise_detail = float(denoise_detail)
        self.current_recipe.defringe = float(defringe)
        self._render_current_recipe()

    def set_tone_curves(self, curves: dict[str, list[tuple[float, float]]]) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        if "rgb" in curves:
            self.current_recipe.curve_rgb = [tuple(p) for p in curves["rgb"]]
        if "r" in curves:
            self.current_recipe.curve_r = [tuple(p) for p in curves["r"]]
        if "g" in curves:
            self.current_recipe.curve_g = [tuple(p) for p in curves["g"]]
        if "b" in curves:
            self.current_recipe.curve_b = [tuple(p) for p in curves["b"]]
        self._render_current_recipe()

    def set_hsl_parameters(
        self, hsl_hue: dict[str, int | float], hsl_sat: dict[str, int | float], hsl_lum: dict[str, int | float]
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.hsl_hue = {str(k): float(v) for k, v in hsl_hue.items() if abs(float(v)) >= 0.1}
        self.current_recipe.hsl_sat = {str(k): float(v) for k, v in hsl_sat.items() if abs(float(v)) >= 0.1}
        self.current_recipe.hsl_lum = {str(k): float(v) for k, v in hsl_lum.items() if abs(float(v)) >= 0.1}
        self._render_current_recipe()

    @staticmethod
    def _make_wb_eyedropper_cursor() -> QCursor:
        from PySide6.QtGui import QPainterPath

        pix = QPixmap(24, 24)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        # Dropper tip at bottom-left (3, 20)
        # Rubber bulb (top-right)
        p.setPen(QPen(QColor("#1E293B"), 1.4))
        p.setBrush(QColor("#3B82F6"))
        bulb = QPainterPath()
        bulb.moveTo(13.5, 5.5)
        bulb.lineTo(17.5, 1.8)
        bulb.quadTo(20.5, 1.5, 21.8, 4.2)
        bulb.quadTo(22.2, 6.2, 18.5, 10.5)
        bulb.closeSubpath()
        p.drawPath(bulb)
        # Collar ring
        p.setPen(QPen(QColor("#0F172A"), 1.6))
        p.drawLine(QPointF(11.5, 4.5), QPointF(19.5, 12.5))
        # Glass barrel & tapered tip
        barrel = QPainterPath()
        barrel.moveTo(12.5, 6.5)
        barrel.lineTo(5.2, 13.8)
        barrel.lineTo(3.2, 19.6)
        barrel.lineTo(4.4, 20.8)
        barrel.lineTo(10.2, 18.8)
        barrel.lineTo(17.5, 11.5)
        barrel.closeSubpath()
        p.setPen(QPen(QColor("#0F172A"), 1.3))
        p.setBrush(QColor(255, 255, 255, 225))
        p.drawPath(barrel)
        # Precise 1px sample target dot at tip hotspot (3, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(QPointF(3.0, 20.0), 1.3, 1.3)
        p.end()
        return QCursor(pix, 3, 20)

    def set_wb_eyedropper_mode(self, enabled: bool) -> None:
        self.is_wb_eyedropper_mode = bool(enabled)
        if self.is_wb_eyedropper_mode:
            self.graphics_view.viewport().setCursor(self._make_wb_eyedropper_cursor())
            self._show_status("White Balance Picker: Click a neutral gray or white area on the photo • Esc to cancel", 5000)
        else:
            self.graphics_view.viewport().unsetCursor()

    def _apply_wb_eyedropper_at(self, scene_pos: QPointF) -> None:
        if self.master_np_rgb is None or not self._is_scene_pos_on_canvas(scene_pos):
            self.set_wb_eyedropper_mode(False)
            self.wb_eyedropper_finished.emit()
            return
        from src.imaging.opencv_engine import compute_wb_from_rgb_sample

        mx, my = self._scene_to_master(scene_pos.x(), scene_pos.y())
        h, w = self.master_np_rgb.shape[:2]
        x1, x2 = max(0, mx - 2), min(w, mx + 3)
        y1, y2 = max(0, my - 2), min(h, my + 3)
        patch = self.master_np_rgb[y1:y2, x1:x2]
        if patch.size == 0:
            self.set_wb_eyedropper_mode(False)
            self.wb_eyedropper_finished.emit()
            return
        mean_rgb = patch.reshape(-1, 3).mean(axis=0)
        temp, tint = compute_wb_from_rgb_sample(float(mean_rgb[0]), float(mean_rgb[1]), float(mean_rgb[2]))

        before = self.current_recipe.copy()
        after = self.current_recipe.copy()
        after.temperature = temp
        after.tint = tint
        cmd = RecipeUndoCommand(self, before, after, "White Balance Picker")
        self.current_recipe = after
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
        self.set_wb_eyedropper_mode(False)
        self.wb_eyedropper_finished.emit()
        self._show_status(f"White Balance updated (Temp {int(round(temp)):+d}, Tint {int(round(tint)):+d})", 3000)

    def set_auto_adjust_options(self, options: dict[str, bool] | None) -> None:
        self._auto_adjust_options = dict(options) if options else None

    def apply_auto_adjust(self, options: dict[str, bool] | None = None) -> None:
        """Analyzes scene dynamic range, color cast, and selected auto options, applying balanced parameters."""
        if self.master_np_rgb is None:
            return
        self.hydrate_saved_recipe_if_needed()
        eff_opts = options if options is not None else getattr(self, "_auto_adjust_options", None)
        auto_rec = analyze_auto_adjust(self.master_np_rgb, options=eff_opts)
        auto_rec.crop_rect = self.current_recipe.crop_rect
        if not (eff_opts and eff_opts.get("straighten", False)):
            auto_rec.straighten_deg = self.current_recipe.straighten_deg
        if not (eff_opts and eff_opts.get("perspective", False)):
            auto_rec.perspective_v = getattr(self.current_recipe, "perspective_v", 0.0)
        auto_rec.perspective_h = getattr(self.current_recipe, "perspective_h", 0.0)
        auto_rec.flip_h = getattr(self.current_recipe, "flip_h", False)
        auto_rec.flip_v = getattr(self.current_recipe, "flip_v", False)
        cmd = RecipeUndoCommand(self, self.current_recipe.copy(), auto_rec.copy(), "Auto Adjust")
        self.current_recipe = auto_rec
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)

    def apply_pasted_recipe(
        self,
        source: PhotoAdjustmentRecipe,
        *,
        exposure: bool = True,
        color: bool = True,
        detail: bool = True,
        geometry: bool = False,
    ) -> bool:
        """Applies selected adjustment groups from a copied recipe as a single undoable step."""
        if self.master_np_rgb is None or source is None:
            return False
        self.hydrate_saved_recipe_if_needed()
        from src.imaging.opencv_engine import merge_recipe_groups

        before = self.current_recipe.copy()
        merged = merge_recipe_groups(
            before,
            source,
            exposure=exposure,
            color=color,
            detail=detail,
            geometry=geometry,
        )
        cmd = RecipeUndoCommand(self, before, merged.copy(), "Paste Adjustments")
        self.current_recipe = merged
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
        self.update_revert_state()
        return True
    def apply_auto_straighten(self) -> float:
        """Detects dominant horizon/vertical tilt using Canny & Hough line transforms."""
        if self.master_np_rgb is None:
            return 0.0
        if getattr(self, "is_crop_mode", False):
            self._on_crop_auto_straighten_clicked()
            return float(getattr(self.scene, "crop_rotation_deg", 0.0))
        angle = detect_auto_straighten_angle(self.master_np_rgb)
        before = self.current_recipe.copy()
        self.current_recipe.straighten_deg = angle
        self.current_recipe.straighten_ai_fill = bool(getattr(self, "_straighten_ai_fill", False))
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), "Auto Straighten")
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
        return float(angle)

    def apply_exposure_contrast(self, brightness: int, contrast: int) -> None:
        before = self.current_recipe.copy()
        self.current_recipe.brightness = float(brightness)
        self.current_recipe.contrast = float(contrast)
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), "Adjust Exposure")
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def apply_color_saturation(self, saturation: int) -> None:
        before = self.current_recipe.copy()
        self.current_recipe.saturation = float(saturation)
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), "Adjust Color")
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def apply_straighten(self, angle_deg: float) -> None:
        before = self.current_recipe.copy()
        self.current_recipe.straighten_deg = float(angle_deg)
        self.current_recipe.straighten_ai_fill = bool(getattr(self, "_straighten_ai_fill", False))
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), "Straighten Photo")
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def apply_preset_effect(
        self, effect: str
    ) -> None:
        self.hydrate_saved_recipe_if_needed()
        before = self.current_recipe.copy()
        self.current_recipe.effect = effect
        label = "Original" if effect == "none" else effect.replace("_", " ").capitalize()
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), f"Effect: {label}")
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def preview_recipe(self, recipe: PhotoAdjustmentRecipe | None) -> None:
        """Previews an adjustment recipe in real-time on the viewer without modifying undo stack or current_recipe."""
        if self.master_np_rgb is None or self.current_is_video:
            return
        if getattr(self, "_raw_needs_full_demosaic", False) and recipe is not None and not recipe.is_default():
            self._upgrade_raw_to_full_demosaic_async()
            return
        if recipe is None:
            self._render_current_recipe()
            return
        target_np = self.display_proxy_rgb if self.display_proxy_rgb is not None else self.master_np_rgb
        scale = getattr(self, "_proxy_scale", 1.0)
        proxy_rec = recipe.copy()
        if proxy_rec.crop_rect is not None and scale < 0.999:
            l, t, r, b = proxy_rec.crop_rect
            proxy_rec.crop_rect = (
                int(round(l * scale)),
                int(round(t * scale)),
                int(round(r * scale)),
                int(round(b * scale)),
            )
        rendered_np = render_adjusted_image(
            target_np, proxy_rec, media_id=self.current_media_id
        )
        h, w = rendered_np.shape[:2]
        qimg = QImage(rendered_np.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        pix = QPixmap.fromImage(qimg)
        if scale < 0.999:
            target_w = int(round(w / scale))
            target_h = int(round(h / scale))
            if target_w != w or target_h != h:
                pix = pix.scaled(target_w, target_h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        self.pixmap_item.setPixmap(pix)

    def apply_recipe_adjustment(
        self, new_recipe: PhotoAdjustmentRecipe, action_name: str = "Adjust Photo"
    ) -> None:
        """Commits a new recipe to the undo stack and updates the display."""
        if self.master_np_rgb is None:
            return
        self.hydrate_saved_recipe_if_needed()
        cmd = RecipeUndoCommand(self, self.current_recipe.copy(), new_recipe.copy(), action_name)
        self.current_recipe = new_recipe.copy()
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)
    def apply_auto_exposure(self) -> None:
        """Analyzes and applies balanced exposure parameters without changing color or effects."""
        if self.master_np_rgb is None:
            return
        self.hydrate_saved_recipe_if_needed()
        auto_rec = analyze_auto_adjust(self.master_np_rgb)
        new_rec = self.current_recipe.copy()
        new_rec.brightness = auto_rec.brightness
        new_rec.contrast = auto_rec.contrast
        new_rec.highlights = auto_rec.highlights
        new_rec.shadows = auto_rec.shadows
        self.apply_recipe_adjustment(new_rec, "Auto Exposure")

    def apply_auto_color(self) -> None:
        """Analyzes and applies balanced color parameters without changing exposure or effects."""
        if self.master_np_rgb is None:
            return
        self.hydrate_saved_recipe_if_needed()
        auto_rec = analyze_auto_adjust(self.master_np_rgb)
        new_rec = self.current_recipe.copy()
        new_rec.temperature = auto_rec.temperature
        new_rec.tint = auto_rec.tint
        new_rec.saturation = auto_rec.saturation
        self.apply_recipe_adjustment(new_rec, "Auto Color")

    def get_preview_thumbnail(self, width: int = 54, height: int = 38) -> np.ndarray | None:
        """Returns a small RGB numpy array of the current image for popup variation menus."""
        if self.master_np_rgb is None or self.current_is_video:
            return None
        target = self.display_proxy_rgb if self.display_proxy_rgb is not None else self.master_np_rgb
        h, w = target.shape[:2]
        if h <= 0 or w <= 0:
            return None
        target_aspect = width / float(height)
        img_aspect = w / float(h)
        if img_aspect > target_aspect:
            crop_w = int(h * target_aspect)
            x1 = (w - crop_w) // 2
            crop = target[:, x1 : x1 + crop_w]
        else:
            crop_h = int(w / target_aspect)
            y1 = (h - crop_h) // 2
            crop = target[y1 : y1 + crop_h, :]
        return cv2.resize(crop, (width, height), interpolation=cv2.INTER_AREA)

    # -------------------------------------------------------------------------
    # Non-Destructive '.OriginalFiles' Backup Stash & Revert
    # -------------------------------------------------------------------------
    def has_unsaved_adjustments(self) -> bool:
        """Returns True if the current photo has uncommitted recipe adjustments or undoable edits."""
        return _save_helper.has_unsaved_adjustments(self)

    def save_current_image_with_backup(self) -> str | None:
        return _save_helper.save_current_image_with_backup(self)

    def save_as_resized_copy(self) -> list[Path]:
        return _save_helper.save_as_resized_copy(self)

    def save_as_copy(self, forced_target: str | None = None) -> str | None:
        return _save_helper.save_as_copy(self, forced_target=forced_target)

    def _discard_unsaved_edits(self) -> None:
        _save_helper.discard_unsaved_edits(self)

    def prompt_save_changes_if_needed(self, action_name: str = "navigate") -> bool:
        return _save_helper.prompt_save_changes_if_needed(self, action_name=action_name)

    def handle_escape_key(self) -> bool:
        from src.ui.viewer_event_handler import handle_escape_key
        return handle_escape_key(self)

    def request_close(self) -> None:
        """Prompts to save uncommitted edits before closing the single image viewer."""
        if self.prompt_save_changes_if_needed("close"):
            self.closed.emit()

    def request_navigate(self, delta: int) -> None:
        """Prompts to save uncommitted edits before navigating to previous or next photo."""
        if self.prompt_save_changes_if_needed("navigate"):
            self.navigate_requested.emit(delta)

    def update_revert_state(self) -> None:
        _save_helper.update_revert_state(self)

    def _execute_revert_to_original(
        self,
        backup_path: Path | None = None,
        original_file_bytes: bytes | None = None,
    ) -> bool:
        return _save_helper.execute_revert_to_original(
            self, backup_path=backup_path, original_file_bytes=original_file_bytes
        )

    def revert_to_original(self, backup_path: str | Path | None = None) -> bool:
        return _save_helper.revert_to_original(self, backup_path=backup_path)

    # -------------------------------------------------------------------------
    # Static-Image Face Region Overlay & Interactive WLPG Face Tagging
    # -------------------------------------------------------------------------
    def _clear_face_overlays(self) -> None:
        return _face_ctrl._clear_face_overlays(self)

    def reload_faces(self, highlight_new: bool = False) -> None:
        return _face_ctrl.reload_faces(self, highlight_new)

    def temporarily_show_face_overlays(self, duration_ms: int = 6000) -> None:
        from src.ui.viewer_face_tagging import temporarily_show_face_overlays
        return temporarily_show_face_overlays(self, duration_ms)

    def _hide_temp_face_overlays(self) -> None:
        from src.ui.viewer_face_tagging import _hide_temp_face_overlays
        return _hide_temp_face_overlays(self)

    def render_face_regions(self, people_regions: list[dict]) -> None:
        return _face_ctrl.render_face_regions(self, people_regions)

    def prompt_inline_name_face(
        self,
        face_id: int,
        pos_view: QPoint,
        initial_text: str = "",
        target_badge: Any | None = None,
    ) -> None:
        return _face_ctrl.prompt_inline_name_face(self, face_id, pos_view, initial_text, target_badge)

    def _on_inline_name_committed(self, face_id: int, name: str) -> None:
        return _face_ctrl._on_inline_name_committed(self, face_id, name)

    def highlight_face_region(self, region_id: int | None) -> None:
        return _face_ctrl.highlight_face_region(self, region_id)

    @property
    def is_face_tagging_mode(self) -> bool:
        return self.is_face_tag_mode

    @property
    def _face_tag_target_item(self) -> _FaceTagTargetBoxItem | None:
        return self._face_target_item

    @property
    def image_scene(self):
        return self.scene

    def highlight_person_face(self, person_id: int | None) -> None:
        return _face_ctrl.highlight_person_face(self, person_id)

    def start_face_tagging_mode(
        self,
        initial_rect: tuple[float, float, float, float] | None = None,
        replace_person_id: int | None = None,
        prefill_name: str | None = None,
    ) -> bool:
        return _face_ctrl.start_face_tagging_mode(self, initial_rect, replace_person_id, prefill_name)

    def start_face_tag_mode_for_person(
        self,
        person_id: int,
        person_name: str,
        initial_rect: QRectF | tuple[float, float, float, float] | None = None,
    ) -> bool:
        return _face_ctrl.start_face_tag_mode_for_person(self, person_id, person_name, initial_rect)

    def stop_face_tagging_mode(self) -> None:
        return _face_ctrl.stop_face_tagging_mode(self)

    def _position_tag_someone_popup(self) -> None:
        return _face_ctrl._position_tag_someone_popup(self)

    def _on_tag_someone_selected(self, person_name: str) -> None:
        return _face_ctrl._on_tag_someone_selected(self, person_name)

    def tag_selected_crop_as_face(self, person_name: str | None = None) -> bool:
        from src.ui.viewer_face_tagging import tag_selected_crop_as_face
        return tag_selected_crop_as_face(self, person_name)

    def show_face_region_context_menu(
        self, screen_pos: QPoint, region_data: dict, person_id: int | None
    ) -> QMenu:
        return _face_ctrl.show_face_region_context_menu(self, screen_pos, region_data, person_id)

    def _on_face_region_dismiss(self, face_id: int) -> None:
        from src.ui.viewer_face_tagging import _on_face_region_dismiss
        return _on_face_region_dismiss(self, face_id)

    def start_face_adjust_mode(
        self,
        region_data: dict,
        face_id: int | None = None,
        person_id: int | None = None,
    ) -> bool:
        return _face_ctrl.start_face_adjust_mode(self, region_data, face_id, person_id)

    def stop_face_adjust_mode(self) -> None:
        return _face_ctrl.stop_face_adjust_mode(self)

    def save_face_adjust(self) -> None:
        return _face_ctrl.save_face_adjust(self)

    def _position_adjust_toolbar(self) -> None:
        return _face_ctrl._position_adjust_toolbar(self)

    def _on_face_region_tag_as_someone_else(
        self,
        region_data: dict,
        person_id: int | None,
        face_id: int | None = None,
        screen_pos: QPoint | None = None,
    ) -> None:
        from src.ui.viewer_face_tagging import _on_face_region_tag_as_someone_else
        return _on_face_region_tag_as_someone_else(self, region_data, person_id, face_id, screen_pos)

    def _on_face_region_not_this_person(self, region_data: dict, person_id: int, face_id: int) -> None:
        from src.ui.viewer_face_tagging import _on_face_region_not_this_person
        return _on_face_region_not_this_person(self, region_data, person_id, face_id)

    def _on_face_region_not_a_face(self, region_data: dict, person_id: int | None, face_id: int) -> None:
        from src.ui.viewer_face_tagging import _on_face_region_not_a_face
        return _on_face_region_not_a_face(self, region_data, person_id, face_id)

    def _on_face_region_set_display_pic(self, person_id: int, face_id: int) -> None:
        from src.ui.viewer_face_tagging import _on_face_region_set_display_pic
        return _on_face_region_set_display_pic(self, person_id, face_id)

    # -------------------------------------------------------------------------
    # Video Playback Controls & Keyboard Shortcuts
    # -------------------------------------------------------------------------
    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        from src.ui.video_playback_helper import _on_playback_state_changed
        return _on_playback_state_changed(self, state)

    def toggle_video_playback(self) -> None:
        from src.ui.video_playback_helper import toggle_video_playback
        return toggle_video_playback(self)

    def stop_video_playback(self) -> None:
        from src.ui.video_playback_helper import stop_video_playback
        return stop_video_playback(self)

    def toggle_video_trim_mode(self, enabled: bool | None = None) -> bool:
        from src.ui.video_trim_controller import toggle_video_trim_mode
        return toggle_video_trim_mode(self, enabled)

    def seek_video_relative(self, delta_ms: int) -> bool:
        from src.ui.video_playback_helper import seek_video_relative
        return seek_video_relative(self, delta_ms)

    def _adjust_video_volume_by_wheel(self, angle_y: int, pixel_y: int = 0) -> bool:
        from src.ui.video_playback_helper import _adjust_video_volume_by_wheel
        return _adjust_video_volume_by_wheel(self, angle_y, pixel_y)

    def _on_volume_changed(self, val: int) -> None:
        from src.ui.video_playback_helper import _on_volume_changed
        return _on_volume_changed(self, val)

    def _toggle_mute(self) -> None:
        from src.ui.video_playback_helper import _toggle_mute
        return _toggle_mute(self)

    def save_current_video_frame(self) -> Path | None:
        from src.ui.video_playback_helper import save_current_video_frame
        return save_current_video_frame(self)

    def _show_video_context_menu(self, pos: QPoint) -> QMenu:
        from src.ui.video_playback_helper import _show_video_context_menu
        return _show_video_context_menu(self, pos)

    def _on_video_position_changed(self, pos_ms: int) -> None:
        from src.ui.video_playback_helper import _on_video_position_changed
        return _on_video_position_changed(self, pos_ms)

    def _on_video_duration_changed(self, dur_ms: int) -> None:
        from src.ui.video_playback_helper import _on_video_duration_changed
        return _on_video_duration_changed(self, dur_ms)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        from src.ui.viewer_event_handler import eventFilter as _ef
        res = _ef(self, watched, event)
        if res is None:
            return super().eventFilter(watched, event)
        return bool(res)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.eventFilter(self, event):
            return
        super().keyPressEvent(event)

    def _show_viewer_context_menu(self, pos: QPoint) -> QMenu | None:
        from src.ui.viewer_event_handler import _show_viewer_context_menu
        return _show_viewer_context_menu(self, pos)

    def _build_viewer_context_menu(self) -> QMenu | None:
        from src.ui.viewer_event_handler import _build_viewer_context_menu
        return _build_viewer_context_menu(self)
