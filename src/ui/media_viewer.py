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
import shutil
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

import cv2
import numpy as np
from PIL import Image, ImageOps
from PySide6.QtCore import (
    QEvent,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QRunnable,
    QSize,
    QStringListModel,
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
    QFontMetrics,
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
    QTextBlockFormat,
    QTextCursor,
    QTransform,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFrame,
    QGraphicsItem,
    QGraphicsItemGroup,
    QGraphicsLineItem,
    QGraphicsOpacityEffect,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QGraphicsEllipseItem,
    QGraphicsDropShadowEffect,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
    QGraphicsTextItem,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QStackedWidget,
    QTextEdit,
    QToolButton,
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

from src.ui.legacy_widgets import (
    EditCommand,
    ImageGraphicsView,
)
from src.ui.video_playback_helper import (
    BoundedVideoWidget,
    attach_video_player_diagnostics,
    load_viewer_video_source,
    release_media_player_source,
    toggle_viewer_video_playback,
)
from src.imaging.image_loader import (
    ALPHA_SAVE_DOT_EXT_SET,
    RAW_DOT_EXT_SET,
    RAW_EXT_SET,
    build_save_pil_image,
    decode_pil_to_srgb_and_alpha,
    decode_raw_embedded_preview_with_sensor_size,
    decode_raw_to_srgb,
    is_animated_image_file,
    transform_alpha_for_recipe,
)
from src.ui.crop_tool import (
    CropOverlayItem,
    CropRatioComboBox,
    CropScene,
    get_rotation_cursor,
    make_curved_rotation_cursor,
)
from src.ui.markup_overlay import (
    ALL_LINE_KINDS,
    ALL_SHAPE_KINDS,
    ALL_STICKER_IDS,
    MarkupFloatingToolbar,
    MarkupElement,
    flatten_markup_onto_image,
    flatten_markup_onto_rgb_image,
    flatten_markup_element_roi,
    build_arrow_geometry,
    build_heart_path_in_rect,
    build_regular_polygon_in_rect,
    build_speech_bubble_path_in_rect,
    create_magnifier_pixmap,
    build_star_polygon_in_rect,
    compute_circle_tangent_lines,
    get_markup_element_bounds,
    get_markup_element_unrotated_rect,
    scale_markup_element,
    translate_markup_element,
    render_markup_element_pixmap,
    make_round_rotation_cursor,
    _DraggableGripHandle,
)
from src.imaging.creative_effects import apply_blur_redact, apply_pixelate
from src.ui.icon_provider import make_person_avatar_pixmap, make_symbol_icon, make_wlpg_icon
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
    _PersonPopupRowButton,
    _TagSomeonePopup,
)
from src.ui.viewer_retouch_controller import PixelArrayUndoCommand
from src.ui.viewer_save_helper import RevertToOriginalUndoCommand

def pil_to_qimage(pil_img: Image.Image) -> QImage:
    """Converts a PIL Image (RGB/RGBA) to a standalone QImage copy."""
    if pil_img.mode != "RGBA":
        rgba = pil_img.convert("RGBA")
    else:
        rgba = pil_img
    raw = rgba.tobytes("raw", "RGBA")
    qimg = QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888)
    return qimg.copy()












class _VirtualLightGizmoItem(QGraphicsItem):
    """
    On-canvas 3D Virtual Light Gizmo supporting draggable Light Source (orb)
    and Aim Point (reticle) for Point / Spot / Rim lights in Depth & Light 2.0.
    """

    def __init__(
        self,
        light_index: int,
        light_dict: dict[str, Any],
        master_wh: tuple[int, int],
        crop_rect: tuple[int, int, int, int] | None = None,
        selected: bool = False,
        on_press=None,
        on_move=None,
        on_release=None,
    ) -> None:
        super().__init__()
        self.light_index = int(light_index)
        self.light_dict = dict(light_dict)
        self._master_w = max(1, int(master_wh[0]))
        self._master_h = max(1, int(master_wh[1]))
        self._crop_rect = crop_rect
        self._selected = bool(selected)
        self._on_press = on_press
        self._on_move = on_move
        self._on_release = on_release
        self._drag_part: str | None = None
        self.setZValue(35)
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.LeftButton)

    def _inv_scale(self) -> float:
        if self.scene() and self.scene().views():
            m11 = self.scene().views()[0].transform().m11()
            if m11 > 1e-4:
                return 1.0 / m11
        return 1.0

    def norm_to_scene(self, nx: float, ny: float) -> QPointF:
        mx = float(nx) * self._master_w
        my = float(ny) * self._master_h
        if self._crop_rect is not None:
            l, t, _r, _b = self._crop_rect
            return QPointF(mx - float(l), my - float(t))
        return QPointF(mx, my)

    def scene_to_norm(self, sp: QPointF) -> tuple[float, float]:
        if self._crop_rect is not None:
            l, t, _r, _b = self._crop_rect
            mx = sp.x() + float(l)
            my = sp.y() + float(t)
        else:
            mx = sp.x()
            my = sp.y()
        nx = max(-0.15, min(1.15, mx / float(self._master_w)))
        ny = max(-0.15, min(1.15, my / float(self._master_h)))
        return nx, ny

    def source_scene_pos(self) -> QPointF:
        return self.norm_to_scene(float(self.light_dict.get("x", 0.25)), float(self.light_dict.get("y", 0.25)))

    def aim_scene_pos(self) -> QPointF:
        return self.norm_to_scene(float(self.light_dict.get("aim_x", 0.50)), float(self.light_dict.get("aim_y", 0.50)))

    def has_aim(self) -> bool:
        return str(self.light_dict.get("type", "point")).lower() in ("spot", "rim")

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self.update()

    def set_position_norm(self, part: str, nx: float, ny: float) -> None:
        self.prepareGeometryChange()
        if part == "aim":
            self.light_dict["aim_x"] = float(nx)
            self.light_dict["aim_y"] = float(ny)
        else:
            self.light_dict["x"] = float(nx)
            self.light_dict["y"] = float(ny)
        self.update()

    def hit_test(self, sp: QPointF) -> str | None:
        inv = self._inv_scale()
        src_r = 16.0 * inv
        s_pt = self.source_scene_pos()
        if math.hypot(sp.x() - s_pt.x(), sp.y() - s_pt.y()) <= src_r:
            return "source"
        if self.has_aim():
            a_pt = self.aim_scene_pos()
            if math.hypot(sp.x() - a_pt.x(), sp.y() - a_pt.y()) <= 13.0 * inv:
                return "aim"
        return None

    def boundingRect(self) -> QRectF:
        inv = self._inv_scale()
        pad = 36.0 * inv
        s_pt = self.source_scene_pos()
        rect = QRectF(s_pt, s_pt)
        if self.has_aim():
            a_pt = self.aim_scene_pos()
            rect = rect.united(QRectF(a_pt, a_pt))
        return rect.adjusted(-pad, -pad, pad, pad)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            part = self.hit_test(event.pos())
            if part is not None:
                self._drag_part = part
                if self._on_press is not None:
                    self._on_press(self.light_index, part)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_part is not None:
            nx, ny = self.scene_to_norm(event.scenePos())
            self.set_position_norm(self._drag_part, nx, ny)
            if self._on_move is not None:
                self._on_move(self.light_index, self._drag_part, nx, ny)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_part is not None and event.button() == Qt.LeftButton:
            self._drag_part = None
            if self._on_release is not None:
                self._on_release(self.light_index)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        if not bool(self.light_dict.get("enabled", True)):
            return
        from src.imaging.creative_effects import light_color_srgb

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        inv = self._inv_scale()
        s_pt = self.source_scene_pos()
        r_col, g_col, b_col = light_color_srgb(self.light_dict)
        orb_col = QColor(r_col, g_col, b_col)

        if self.has_aim():
            a_pt = self.aim_scene_pos()
            beam_shadow = QPen(QColor(0, 0, 0, 150), 3.0 * inv, Qt.DashLine)
            beam_pen = QPen(QColor(r_col, g_col, b_col, 210), 1.6 * inv, Qt.DashLine)
            painter.setPen(beam_shadow)
            painter.drawLine(s_pt, a_pt)
            painter.setPen(beam_pen)
            painter.drawLine(s_pt, a_pt)

            # Translucent spot-cone boundary rays when Spot light is selected
            if self._selected and str(self.light_dict.get("type", "")).lower() == "spot":
                b_dx = a_pt.x() - s_pt.x()
                b_dy = a_pt.y() - s_pt.y()
                b_len = math.hypot(b_dx, b_dy)
                if b_len > 8.0:
                    half_rad = math.radians(max(5.0, float(self.light_dict.get("cone_angle", 40.0))) * 0.5)
                    base_ang = math.atan2(b_dy, b_dx)
                    cone_len = b_len * 1.15
                    cone_pen = QPen(QColor(r_col, g_col, b_col, 130), 1.2 * inv, Qt.DotLine)
                    painter.setPen(cone_pen)
                    for sign in (-1.0, 1.0):
                        ang = base_ang + sign * half_rad
                        ep = QPointF(s_pt.x() + cone_len * math.cos(ang), s_pt.y() + cone_len * math.sin(ang))
                        painter.drawLine(s_pt, ep)

            # Aim reticle
            ar = 7.0 * inv
            painter.setBrush(QColor(15, 18, 24, 170))
            painter.setPen(QPen(QColor(255, 255, 255, 240), 1.6 * inv))
            painter.drawEllipse(a_pt, ar, ar)
            painter.drawLine(QPointF(a_pt.x() - ar * 1.3, a_pt.y()), QPointF(a_pt.x() + ar * 1.3, a_pt.y()))
            painter.drawLine(QPointF(a_pt.x(), a_pt.y() - ar * 1.3), QPointF(a_pt.x(), a_pt.y() + ar * 1.3))

        # Source orb
        sr = (12.5 if self._selected else 10.5) * inv
        if self._selected:
            painter.setPen(QPen(QColor(56, 189, 248, 220), 2.5 * inv))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(s_pt, sr + 4.0 * inv, sr + 4.0 * inv)

        painter.setPen(QPen(QColor(0, 0, 0, 210), 3.2 * inv))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(s_pt, sr, sr)

        painter.setPen(QPen(QColor(255, 255, 255, 250), 1.8 * inv))
        painter.setBrush(orb_col)
        painter.drawEllipse(s_pt, sr, sr)

        # Crisp light number label
        font = QFont("Segoe UI")
        font.setPixelSize(max(9, int(round(10.5 * inv))))
        font.setBold(True)
        painter.setFont(font)
        lum = 0.299 * r_col + 0.587 * g_col + 0.114 * b_col
        painter.setPen(QColor(15, 18, 24) if lum > 150 else QColor(255, 255, 255))
        painter.drawText(
            QRectF(s_pt.x() - sr, s_pt.y() - sr, sr * 2.0, sr * 2.0),
            Qt.AlignCenter,
            str(self.light_index + 1),
        )
        painter.restore()






class RecipeUndoCommand(QUndoCommand):
    """A lightweight command storing before and after PhotoAdjustmentRecipe states."""

    def __init__(
        self,
        viewer: SingleMediaViewer,
        before_recipe: PhotoAdjustmentRecipe,
        after_recipe: PhotoAdjustmentRecipe,
        description: str,
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        self.before_recipe = before_recipe.copy()
        self.after_recipe = after_recipe.copy()
        self._first_redo = True

    def undo(self) -> None:
        was_crop = (self.after_recipe.crop_rect != self.before_recipe.crop_rect)
        self.viewer.current_recipe = self.before_recipe.copy()
        self.viewer._render_current_recipe()
        if was_crop:
            self.viewer.set_zoom_mode("fit")
        self.viewer.recipe_changed.emit(self.viewer.current_recipe)

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        was_crop = (self.after_recipe.crop_rect != self.before_recipe.crop_rect)
        self.viewer.current_recipe = self.after_recipe.copy()
        self.viewer._render_current_recipe()
        if was_crop:
            self.viewer.set_zoom_mode("fit")
        self.viewer.recipe_changed.emit(self.viewer.current_recipe)


class _AlphaCutoutUndoCommand(QUndoCommand):
    """Undo/Redo command for 1-click Background Removal (updates both master_np_rgb and master_alpha)."""

    def __init__(
        self,
        viewer: SingleMediaViewer,
        before_rgb: np.ndarray,
        before_alpha: np.ndarray | None,
        after_rgb: np.ndarray,
        after_alpha: np.ndarray | None,
        description: str = "Remove Background",
        parent=None,
    ) -> None:
        super().__init__(description, parent)
        self.viewer = viewer
        self.before_rgb = before_rgb.copy()
        self.before_alpha = before_alpha.copy() if before_alpha is not None else None
        self.after_rgb = after_rgb.copy()
        self.after_alpha = after_alpha.copy() if after_alpha is not None else None
        self._first_redo = True

    def undo(self) -> None:
        self._first_redo = False
        self.viewer.master_np_rgb = self.before_rgb.copy()
        self.viewer.master_alpha = self.before_alpha.copy() if self.before_alpha is not None else None
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()

    def redo(self) -> None:
        if self._first_redo:
            self._first_redo = False
            return
        self.viewer.master_np_rgb = self.after_rgb.copy()
        self.viewer.master_alpha = self.after_alpha.copy() if self.after_alpha is not None else None
        self.viewer._update_display_proxy()
        self.viewer._render_current_recipe()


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
        self.graphics_view.setStyleSheet("background-color: #FFFFFF; border: none;")
        self.graphics_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.graphics_view.customContextMenuRequested.connect(self._show_viewer_context_menu)
        self.scene.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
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
        self.video_container.setStyleSheet("background-color: #FFFFFF; border: none;")
        vid_vbox = QVBoxLayout(self.video_container)
        vid_vbox.setContentsMargins(0, 0, 0, 0)
        vid_vbox.setSpacing(0)

        self.video_widget = BoundedVideoWidget(self.video_container)
        pal = self.video_widget.palette()
        pal.setColor(QPalette.Window, QColor("#FFFFFF"))
        self.video_widget.setPalette(pal)
        self.video_widget.setStyleSheet("background-color: #FFFFFF; border: none;")
        self.video_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.video_widget.customContextMenuRequested.connect(self._show_video_context_menu)

        self.media_player: Any = None
        self.audio_output: Any = None
        self.video_widget.clicked.connect(self.toggle_video_playback)
        vid_vbox.addWidget(self.video_widget, 1)

        # Video Transport Bar (WLPG Aero Styling)
        self.video_transport = QFrame(self.video_container)
        transport = self.video_transport
        transport.setFixedHeight(38)
        transport.setStyleSheet(
            """
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F5F8FC, stop:1 #E4ECF5);
                border-top: 1px solid #B8CDE3;
                color: #1E395B;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #EBF1F8);
                border: 1px solid #B6C7DC;
                border-radius: 3px;
                padding: 2px 10px;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
            }
            QPushButton:hover {
                background: #EBF4FD;
                border: 1px solid #7AC1FF;
            }
            QLabel {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                background: transparent;
                border: none;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #CAD8E6;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #509BE6;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #0078D7;
                border: 1px solid #005A9E;
                width: 10px;
                margin: -5px 0;
                border-radius: 2px;
            }
            """
        )
        t_hbox = QHBoxLayout(transport)
        t_hbox.setContentsMargins(8, 2, 8, 2)
        t_hbox.setSpacing(6)

        self.btn_play_pause = QPushButton(transport)
        self.btn_play_pause.setFixedSize(28, 24)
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
        self.lbl_video_time.setStyleSheet("font-size: 11px; color: #1E395B; margin: 0 4px; background: transparent;")
        t_hbox.addWidget(self.lbl_video_time)

        # Volume control with icon to the right of the seek bar
        self.btn_volume = QPushButton(transport)
        self.btn_volume.setFixedSize(24, 24)
        self.btn_volume.setIcon(make_wlpg_icon("volume", 14))
        self.btn_volume.setIconSize(QSize(14, 14))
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

        self.btn_video_filmstrip = QPushButton(transport)
        self.btn_video_filmstrip.setObjectName("VideoFilmstripBtn")
        self.btn_video_filmstrip.setCheckable(True)
        self.btn_video_filmstrip.setFocusPolicy(Qt.NoFocus)
        self.btn_video_filmstrip.setFixedSize(24, 24)
        self.btn_video_filmstrip.setIcon(make_wlpg_icon("filmstrip", 16))
        self.btn_video_filmstrip.setIconSize(QSize(16, 16))
        self.btn_video_filmstrip.setCursor(Qt.PointingHandCursor)
        self.btn_video_filmstrip.setToolTip("Show filmstrip (Ctrl+Shift+F)")
        self.btn_video_filmstrip.clicked.connect(self._on_filmstrip_toggle_clicked)
        t_hbox.addWidget(self.btn_video_filmstrip)

        vid_vbox.addWidget(transport)
        self.media_stack.addWidget(self.video_container)

        root_hbox.addWidget(self.media_stack, 1)

        # ---------------------------------------------------------------------
        # 2. Right Collapsible 'Fix / Fine-Tune' Adjustments Drawer
        # ---------------------------------------------------------------------
        self.fix_pane = QFrame(self)
        self.fix_pane.setObjectName("FixAdjustmentsDrawer")
        self.fix_pane.setFixedWidth(255)
        self.fix_pane.setStyleSheet(
            """
            QFrame#FixAdjustmentsDrawer {
                background-color: #F5F7FA;
                border-left: 1px solid #C8D2E0;
            }
            """
        )
        fix_vbox = QVBoxLayout(self.fix_pane)
        fix_vbox.setContentsMargins(10, 10, 10, 10)
        fix_vbox.setSpacing(8)

        lbl_fix_title = QLabel("Fine-Tune & Fix", self.fix_pane)
        lbl_fix_title.setFont(QFont("Segoe UI", 11, QFont.Bold))
        lbl_fix_title.setStyleSheet("color: #1E395B;")
        fix_vbox.addWidget(lbl_fix_title)

        # Auto Adjust
        self.btn_auto_adjust = QPushButton("✨ Auto adjust", self.fix_pane)
        self.btn_auto_adjust.clicked.connect(self.apply_auto_adjust)
        fix_vbox.addWidget(self.btn_auto_adjust)

        # Crop Controls
        crop_row = QHBoxLayout()
        self.btn_crop_start = QPushButton("Crop photo", self.fix_pane)
        self.btn_crop_start.setCheckable(True)
        self.btn_crop_start.toggled.connect(self.set_crop_mode)
        crop_row.addWidget(self.btn_crop_start)

        self.btn_crop_apply = QPushButton("Apply crop", self.fix_pane)
        self.btn_crop_apply.clicked.connect(self.apply_crop)
        self.btn_crop_apply.setEnabled(False)
        crop_row.addWidget(self.btn_crop_apply)
        fix_vbox.addLayout(crop_row)

        # Exposure & Contrast Sliders
        fix_vbox.addWidget(QLabel("Brightness:", self.fix_pane))
        self.slider_brightness = QSlider(Qt.Horizontal, self.fix_pane)
        self.slider_brightness.setRange(-100, 100)
        self.slider_brightness.setValue(0)
        self.slider_brightness.setCursor(Qt.SizeHorCursor)
        fix_vbox.addWidget(self.slider_brightness)

        fix_vbox.addWidget(QLabel("Contrast:", self.fix_pane))
        self.slider_contrast = QSlider(Qt.Horizontal, self.fix_pane)
        self.slider_contrast.setRange(-100, 100)
        self.slider_contrast.setValue(0)
        self.slider_contrast.setCursor(Qt.SizeHorCursor)
        fix_vbox.addWidget(self.slider_contrast)

        self.btn_apply_exposure = QPushButton("Apply exposure", self.fix_pane)
        self.btn_apply_exposure.clicked.connect(
            lambda: self.apply_exposure_contrast(
                self.slider_brightness.value(), self.slider_contrast.value()
            )
        )
        fix_vbox.addWidget(self.btn_apply_exposure)

        # Color Saturation Slider
        fix_vbox.addWidget(QLabel("Saturation:", self.fix_pane))
        self.slider_saturation = QSlider(Qt.Horizontal, self.fix_pane)
        self.slider_saturation.setRange(-100, 100)
        self.slider_saturation.setValue(0)
        self.slider_saturation.setCursor(Qt.SizeHorCursor)
        fix_vbox.addWidget(self.slider_saturation)

        self.btn_apply_color = QPushButton("Apply color", self.fix_pane)
        self.btn_apply_color.clicked.connect(
            lambda: self.apply_color_saturation(self.slider_saturation.value())
        )
        fix_vbox.addWidget(self.btn_apply_color)

        # Straighten Slider (-15..+15 deg)
        fix_vbox.addWidget(QLabel("Straighten (-15° to +15°):", self.fix_pane))
        self.slider_straighten = QSlider(Qt.Horizontal, self.fix_pane)
        self.slider_straighten.setRange(-15, 15)
        self.slider_straighten.setValue(0)
        self.slider_straighten.setCursor(Qt.SizeHorCursor)
        fix_vbox.addWidget(self.slider_straighten)

        self.chk_straighten_ai_fill = QCheckBox("Fill rotated corners (AI)", self.fix_pane)
        self.chk_straighten_ai_fill.setChecked(False)
        self.chk_straighten_ai_fill.setToolTip(
            "Optional: Keep the full frame and fill rotated corner wedges with AI "
            "(or built-in texture fill if the AI model is not installed) instead of cropping inward."
        )
        fix_vbox.addWidget(self.chk_straighten_ai_fill)

        self.btn_apply_straighten = QPushButton("Apply straighten", self.fix_pane)
        self.btn_apply_straighten.clicked.connect(
            lambda: self.apply_straighten(float(self.slider_straighten.value()))
        )
        fix_vbox.addWidget(self.btn_apply_straighten)

        # Preset Effects (B&W, Sepia, Warm, Cool)
        fix_vbox.addWidget(QLabel("Effects:", self.fix_pane))
        fx_row1 = QHBoxLayout()
        for fx_key, fx_lbl in [("bw", "B&W"), ("sepia", "Sepia"), ("warm", "Warm"), ("cool", "Cool")]:
            b_fx = QPushButton(fx_lbl, self.fix_pane)
            b_fx.clicked.connect(lambda _c=False, k=fx_key: self.apply_preset_effect(k))
            fx_row1.addWidget(b_fx)
        fix_vbox.addLayout(fx_row1)

        # Undo / Redo Row
        undo_row = QHBoxLayout()
        self.btn_undo = QPushButton("↶ Undo", self.fix_pane)
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self.undo_stack.undo)
        self.undo_stack.canUndoChanged.connect(self.btn_undo.setEnabled)
        undo_row.addWidget(self.btn_undo)

        self.btn_redo = QPushButton("↷ Redo", self.fix_pane)
        self.btn_redo.setEnabled(False)
        self.btn_redo.clicked.connect(self.undo_stack.redo)
        self.undo_stack.canRedoChanged.connect(self.btn_redo.setEnabled)
        undo_row.addWidget(self.btn_redo)
        fix_vbox.addLayout(undo_row)

        # Save Pixel Edit (with .OriginalFiles backup) & Revert to Original
        self.btn_save_edit = QPushButton("💾 Save changes", self.fix_pane)
        self.btn_save_edit.setStyleSheet("font-weight: bold; color: #005A9E;")
        self.btn_save_edit.clicked.connect(self.save_current_image_with_backup)
        fix_vbox.addWidget(self.btn_save_edit)

        self.btn_revert = QPushButton("Revert to original", self.fix_pane)
        self.btn_revert.setEnabled(False)
        self.btn_revert.clicked.connect(lambda: self.revert_to_original())
        fix_vbox.addWidget(self.btn_revert)

        fix_vbox.addStretch(1)

        self.btn_close_viewer = QPushButton("✕ Close file (Esc)", self.fix_pane)
        self.btn_close_viewer.clicked.connect(self.request_close)
        fix_vbox.addWidget(self.btn_close_viewer)

        # (Fix pane controls are hosted exclusively in the right sidebar dock under Ctrl+F)
        # root_hbox contains only media_stack to give the photo/video the full viewport width
        self.fix_pane.hide()

        # Keyboard Navigation & Shortcut Event Filters
        self.installEventFilter(self)
        self.graphics_view.installEventFilter(self)
        if self.graphics_view.viewport():
            self.graphics_view.viewport().installEventFilter(self)
        self.video_widget.installEventFilter(self)

        # Floating toolbars over graphics_view
        self._init_floating_toolbars()

    # -------------------------------------------------------------------------
    # Floating Contextual Toolbars (Crop Presets, Retouch Size, Red Eye, Tag Someone)
    # -------------------------------------------------------------------------
    def _init_floating_toolbars(self) -> None:
        tb_style = """
            _DraggableFloatingToolbar, #crop_toolbar {
                background-color: rgba(245, 248, 252, 245);
                border: 1px solid #7DA2CE;
                border-radius: 6px;
                padding: 2px 6px;
            }
            _DraggableGripHandle, #DraggableGripHandle {
                background: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }
            QLabel {
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 11px;
                font-weight: bold;
            }
            QComboBox {
                background: #FFFFFF;
                border: 1px solid #7DA2CE;
                border-radius: 3px;
                padding: 2px 6px;
                color: #1E395B;
                font-size: 11px;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FBFDFF, stop:1 #E0ECF8);
                border: 1px solid #7DA2CE;
                border-radius: 3px;
                color: #1E395B;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #EAF4FD, stop:1 #C6E0F8);
                border: 1px solid #3C7FB1;
            }
        """

        # 1. Crop Toolbar (Photoshop style Ratio presets, custom W x H, and swap button ⇄)
        self.crop_toolbar = _DraggableFloatingToolbar(self.graphics_view)
        self.crop_toolbar.setObjectName("crop_toolbar")
        self.crop_toolbar.setStyleSheet(tb_style)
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
        btn_crop_apply.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3D8CE2, stop:1 #246CB8);
                color: #FFFFFF;
                font-weight: bold;
                border: 1px solid #1A5494;
                border-radius: 3px;
                padding: 3px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #4E9BF0, stop:1 #2F78C8);
            }
        """)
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
        self.retouch_toolbar.setStyleSheet(tb_style)
        rt_layout = QHBoxLayout(self.retouch_toolbar)
        rt_layout.setSizeConstraint(rt_layout.SizeConstraint.SetFixedSize)
        rt_layout.setContentsMargins(6, 4, 8, 4)
        rt_layout.setSpacing(6)

        # Drag grip handle
        grip_retouch = _DraggableGripHandle(self.retouch_toolbar)
        self.retouch_toolbar.grip_handle = grip_retouch
        rt_layout.addWidget(grip_retouch)

        spot_btn_style = """
            QPushButton {
                background: #F0F4F9;
                border: 1px solid #70A6E8;
                border-radius: 3px;
                padding: 2px 8px;
                font-size: 8.5pt;
                font-weight: bold;
                color: #1E395B;
            }
            QPushButton:checked {
                background: #CBE2F8;
                border: 1px solid #3388E8;
                color: #0E294B;
            }
        """

        # Mode toggle buttons (Blemish vs Object eraser vs Red eye)
        self.btn_spot_retouch = QPushButton("Blemish", self.retouch_toolbar)
        self.btn_spot_retouch.setIcon(make_wlpg_icon("retouch", 16))
        self.btn_spot_retouch.setIconSize(QSize(16, 16))
        self.btn_spot_retouch.setCheckable(True)
        self.btn_spot_retouch.setChecked(True)
        self.btn_spot_retouch.setToolTip("Heal small skin blemishes and sensor dust with frequency-separated texture transfer")
        self.btn_spot_retouch.setStyleSheet(spot_btn_style)
        self.btn_spot_retouch.clicked.connect(lambda: self.set_spot_fix_sub_mode("retouch"))

        self.btn_spot_erase = QPushButton("Object eraser", self.retouch_toolbar)
        self.btn_spot_erase.setIcon(make_wlpg_icon("auto_adjust", 16))
        self.btn_spot_erase.setIconSize(QSize(16, 16))
        self.btn_spot_erase.setCheckable(True)
        self.btn_spot_erase.setChecked(False)
        self.btn_spot_erase.setToolTip("Erase larger unwanted objects, wires, or photobombers using LaMa AI inpainting")
        self.btn_spot_erase.setStyleSheet(spot_btn_style)
        self.btn_spot_erase.clicked.connect(lambda: self.set_spot_fix_sub_mode("erase"))

        self.btn_spot_red_eye = QPushButton("Red eye", self.retouch_toolbar)
        self.btn_spot_red_eye.setIcon(make_wlpg_icon("red_eye", 16))
        self.btn_spot_red_eye.setIconSize(QSize(16, 16))
        self.btn_spot_red_eye.setCheckable(True)
        self.btn_spot_red_eye.setChecked(False)
        self.btn_spot_red_eye.setToolTip("Neutralize flash red-eye glare while preserving natural corneal catchlights")
        self.btn_spot_red_eye.setStyleSheet(spot_btn_style)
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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_floating_toolbars()
        self._update_filmstrip_toggle()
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
        tile = QPixmap(16, 16)
        c1 = QColor("#1E222A") if dark_mode else QColor("#FFFFFF")
        c2 = QColor("#2A303B") if dark_mode else QColor("#E6E9EE")
        tile.fill(c1)
        painter = QPainter(tile)
        painter.fillRect(0, 0, 8, 8, c2)
        painter.fillRect(8, 8, 8, 8, c2)
        painter.end()
        return QBrush(tile)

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
        hud = getattr(self, "cull_hud", None)
        if hud is None:
            return
        vp = self.graphics_view.viewport()
        in_canvas_tool = bool(
            getattr(self, "is_crop_mode", False)
            or getattr(self, "is_retouch_mode", False)
            or getattr(self, "is_red_eye_mode", False)
            or getattr(self, "is_straighten_active", False)
            or getattr(self, "is_markup_mode", False)
        )
        if (
            self.current_media_id is None
            or in_canvas_tool
            or self.media_stack.currentWidget() != self.graphics_view
            or vp is None
            or vp.width() < 160
        ):
            hud.hide()
            return
        is_fav, flag = self._get_current_cull_state()
        hud_key = (bool(is_fav), int(flag))
        if getattr(self, "_cull_hud_style_key", None) != hud_key:
            self._cull_hud_style_key = hud_key

            def _make_hud_icon(kind: str, color_hex: str, filled: bool = False) -> QIcon:
                pm = QPixmap(32, 32)
                pm.fill(Qt.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing, True)
                col = QColor(color_hex)
                pen = QPen(col, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(QBrush(col) if filled else Qt.NoBrush)
                if kind == "heart":
                    path = QPainterPath()
                    path.moveTo(16.0, 26.0)
                    path.cubicTo(6.0, 19.5, 4.5, 11.5, 9.0, 7.5)
                    path.cubicTo(12.2, 4.8, 15.0, 6.8, 16.0, 9.2)
                    path.cubicTo(17.0, 6.8, 19.8, 4.8, 23.0, 7.5)
                    path.cubicTo(27.5, 11.5, 26.0, 19.5, 16.0, 26.0)
                    p.drawPath(path)
                elif kind == "flag":
                    p.drawLine(8, 5, 8, 27)
                    poly = QPolygonF([QPointF(8, 6), QPointF(25, 10.5), QPointF(8, 16)])
                    p.drawPolygon(poly)
                elif kind == "flag_rejected":
                    p.setPen(QPen(QColor("#CBD5E1"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.setBrush(Qt.NoBrush)
                    p.drawLine(8, 5, 8, 27)
                    poly = QPolygonF([QPointF(8, 6), QPointF(25, 10.5), QPointF(8, 16)])
                    p.drawPolygon(poly)
                    slash_pen = QPen(QColor("#EF4444"), 3.0, Qt.SolidLine, Qt.RoundCap)
                    p.setPen(slash_pen)
                    p.drawLine(5, 25, 27, 6)
                p.end()
                pm.setDevicePixelRatio(2.0)
                return QIcon(pm)

            self.btn_hud_fav.setVisible(True)
            self.btn_hud_fav.setIcon(_make_hud_icon("heart", "#F43F5E" if is_fav else "#CBD5E1", filled=is_fav))
            if flag == 1:
                self.btn_hud_flag.setIcon(_make_hud_icon("flag", "#E81123", filled=True))
                flag_bg = "rgba(232, 17, 35, 48)"
            elif flag == -1:
                self.btn_hud_flag.setIcon(_make_hud_icon("flag_rejected", "#CBD5E1", filled=False))
                flag_bg = "rgba(239, 68, 68, 42)"
            else:
                self.btn_hud_flag.setIcon(_make_hud_icon("flag", "#CBD5E1", filled=False))
                flag_bg = "transparent"

            for btn, active_bg in (
                (self.btn_hud_fav, "rgba(244, 63, 94, 48)" if is_fav else "transparent"),
                (self.btn_hud_flag, flag_bg),
            ):
                btn.setStyleSheet(
                    f"QPushButton {{ background: {active_bg}; border: none; border-radius: 14px; }}"
                    "QPushButton:hover { background: rgba(255, 255, 255, 36); }"
                )
            hud.adjustSize()
        hud.move(max(14, vp.width() - hud.width() - 14), 14)
        hud.show()
        hud.raise_()
        self._update_filmstrip_toggle()

    def _update_filmstrip_toggle(self) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        enabled = bool(getattr(mw, "_filmstrip_viewer_enabled", False))
        vbtn = getattr(self, "btn_video_filmstrip", None)
        if vbtn is not None:
            vbtn.blockSignals(True)
            vbtn.setChecked(enabled)
            vbtn.setToolTip("Hide filmstrip (Ctrl+Shift+F)" if enabled else "Show filmstrip (Ctrl+Shift+F)")
            vbtn.blockSignals(False)
        btn = getattr(self, "btn_filmstrip_toggle", None)
        if btn is None:
            return
        vp = self.graphics_view.viewport()
        in_viewer = (
            self.isVisible()
            and self.current_media_id is not None
            and not self.is_in_edit_mode()
            and not getattr(self, "_is_playing_live_motion", False)
            and self.media_stack.currentWidget() == self.graphics_view
            and vp is not None
            and vp.width() >= 160
            and vp.height() >= 120
        )
        if not in_viewer:
            btn.hide()
            return

        # Attached pull-tab welded flush onto the top of the filmstrip (bridging any QMainWindow dock separator)
        target_parent = mw if (mw is not None and mw is not self) else vp
        if btn.parentWidget() is not target_parent:
            btn.setParent(target_parent)

        from src.ui.theme_tokens import is_dark_theme as _is_dark_theme
        is_dark = _is_dark_theme(getattr(mw, "current_theme", "dark"))
        style_key = (is_dark, enabled)
        if getattr(self, "_filmstrip_toggle_style_key", None) != style_key:
            self._filmstrip_toggle_style_key = style_key
            if is_dark:
                btn.setStyleSheet(
                    "QPushButton { background-color: rgba(27, 30, 36, 240); "
                    "border: 1px solid rgba(100, 116, 139, 110); border-bottom: none; "
                    "border-top-left-radius: 7px; border-top-right-radius: 7px; "
                    "border-bottom-left-radius: 0px; border-bottom-right-radius: 0px; }"
                    "QPushButton:hover { background-color: rgba(42, 48, 60, 252); "
                    "border-color: rgba(148, 163, 184, 180); }"
                )
                col = QColor("#E2E8F0")
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: rgba(241, 245, 249, 242); "
                    "border: 1px solid rgba(148, 163, 184, 150); border-bottom: none; "
                    "border-top-left-radius: 7px; border-top-right-radius: 7px; "
                    "border-bottom-left-radius: 0px; border-bottom-right-radius: 0px; }"
                    "QPushButton:hover { background-color: rgba(226, 232, 240, 252); "
                    "border-color: rgba(100, 116, 139, 200); }"
                )
                col = QColor("#334155")

            pm = QPixmap(36, 24)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(col, 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            if enabled:
                # Filmstrip open -> downward collapse chevron (hide)
                p.drawPolyline([QPointF(11.0, 9.0), QPointF(18.0, 15.5), QPointF(25.0, 9.0)])
            else:
                # Filmstrip hidden -> upward expand chevron (show)
                p.drawPolyline([QPointF(11.0, 15.5), QPointF(18.0, 9.0), QPointF(25.0, 15.5)])
            p.end()
            pm.setDevicePixelRatio(2.0)

            btn.blockSignals(True)
            btn.setChecked(enabled)
            btn.setIcon(QIcon(pm))
            btn.setToolTip("Hide filmstrip (Ctrl+Shift+F)" if enabled else "Show filmstrip (Ctrl+Shift+F)")
            btn.blockSignals(False)
        if target_parent is mw:
            vp_bl = vp.mapTo(mw, QPoint(10, vp.height()))
            dock = getattr(mw, "bottom_dock", None)
            if dock is not None and dock.isVisible() and dock.height() > 0:
                dock_top_y = dock.mapTo(mw, QPoint(0, 0)).y()
                y_pos = max(0, dock_top_y - btn.height() + 1)
            else:
                y_pos = max(0, vp_bl.y() - btn.height())
            btn.move(vp_bl.x(), y_pos)
        else:
            btn.move(10, max(0, vp.height() - btn.height()))
        btn.show()
        btn.raise_()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.release_video_source()
        self._stop_animated_image()
        btn = getattr(self, "btn_filmstrip_toggle", None)
        if btn is not None:
            btn.hide()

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
        """Draw crisp Motion Photo icon (3 staggered horizontal motion lines + circle ring)."""
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(2, 2, size * 2 - 4, size * 2 - 4)
        cx = rect.right() - rect.width() * 0.30
        cy = rect.center().y()
        r = min(rect.width(), rect.height()) * 0.28
        stroke_w = max(2.2, r * 0.28)
        p.setPen(QPen(QColor(color), stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)
        x_end = cx - r - stroke_w * 0.85
        for y_off, length_frac in ((-0.58, 1.45), (0.0, 1.0), (0.58, 0.58)):
            ly = cy + y_off * r
            p.drawLine(QPointF(x_end - r * length_frac, ly), QPointF(x_end, ly))
        p.end()
        pm.setDevicePixelRatio(2.0)
        return QIcon(pm)

    def _update_live_badge(self) -> None:
        btn = getattr(self, "btn_live_play", None)
        if btn is None:
            return
        if (
            getattr(self, "current_is_video", False)
            or self.is_in_edit_mode()
            or not self.current_file_path
            or self.media_stack.currentWidget() != self.graphics_view
        ):
            self._live_motion_spec = None
            btn.hide()
            return
        from src.imaging.live_photo import detect_motion_photo_offset, find_paired_live_video

        paired = find_paired_live_video(self.current_file_path)
        if paired is not None:
            self._live_motion_spec = (paired, 0)
        else:
            off = detect_motion_photo_offset(self.current_file_path)
            self._live_motion_spec = (self.current_file_path, off) if off is not None else None

        if self._live_motion_spec is not None:
            btn.move(14, 14)
            btn.show()
            btn.raise_()
        else:
            btn.hide()

    def _ensure_media_player(self) -> Any:
        """Lazily initialize QMediaPlayer & QAudioOutput (defers FFmpeg load until first video/motion photo)."""
        if self.media_player is None:
            self.media_player = QMediaPlayer(self)
            self.audio_output = QAudioOutput(self)
            self.media_player.setAudioOutput(self.audio_output)
            self.media_player.setVideoOutput(self.video_widget)
            self.media_player.playbackStateChanged.connect(self._on_playback_state_changed)
            self.media_player.positionChanged.connect(self._on_video_position_changed)
            self.media_player.durationChanged.connect(self._on_video_duration_changed)
            if hasattr(self, "slider_volume"):
                self.audio_output.setVolume(max(0.0, min(1.0, self.slider_volume.value() / 100.0)))
        attach_video_player_diagnostics(self, self.media_player)
        return self.media_player

    def release_video_source(self) -> bool:
        """Stop playback and release QMediaPlayer's open OS/FFmpeg file handle."""
        self._is_playing_live_motion = False
        released = release_media_player_source(self.media_player)
        if hasattr(self, "btn_play_pause"):
            self.btn_play_pause.setIcon(make_wlpg_icon("play", 16))
            self.btn_play_pause.setToolTip("Play (Space)")
        return released

    def _on_video_slider_moved(self, pos: int) -> None:
        if self.media_player is not None:
            self.media_player.setPosition(pos)

    def toggle_live_photo_playback(self) -> bool:
        """Plays or stops the paired Live Photo .MOV or embedded Motion Photo MP4."""
        if getattr(self, "_is_playing_live_motion", False):
            self.release_video_source()
            self.media_stack.setCurrentIndex(0)
            self._update_filmstrip_toggle()
            return False
        spec = getattr(self, "_live_motion_spec", None)
        if spec is None:
            return False
        src_path, offset = spec
        if offset > 0:
            from src.imaging.live_photo import extract_motion_mp4_to_temp

            play_path = extract_motion_mp4_to_temp(src_path, offset)
        else:
            play_path = src_path
        if play_path is None or not play_path.exists():
            return False
        self._is_playing_live_motion = True
        self.media_stack.setCurrentIndex(1)
        self._update_filmstrip_toggle()
        mp = self._ensure_media_player()
        mp.setSource(QUrl.fromLocalFile(str(play_path)))
        mp.play()
        return True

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
        self.set_split_compare_enabled(False)
        self.current_orientation = int(orientation or 1)
        self._stop_animated_image()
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
        self._current_people_regions = list(people_regions or []) if not self.current_is_video else []
        self._clear_face_overlays()
        self._purge_all_transient_scene_items()

        if self.current_is_video:
            return load_viewer_video_source(self, self.current_file_path)

        self.release_video_source()
        self.media_stack.setCurrentIndex(0)
        self.fix_pane.setVisible(False)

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
        self.update_revert_state()
        return True

    def _apply_region_mask_overlay(self, rendered_np: np.ndarray) -> np.ndarray:
        """Render a high-contrast tint + dashed black/white contour outline for the active region mask."""
        try:
            from src.imaging.creative_effects import (
                apply_region_mask_strokes,
                get_depth_and_matte_engine,
            )

            engine = get_depth_and_matte_engine()
            # Evaluate mask against the unadjusted proxy so slider scrubs hit _STROKE_MASK_CACHE 100%
            scrub = getattr(self, "scrub_proxy_rgb", None)
            disp = getattr(self, "display_proxy_rgb", None)
            if scrub is not None and scrub.shape[:2] == rendered_np.shape[:2]:
                src_rgb = scrub
            elif disp is not None and disp.shape[:2] == rendered_np.shape[:2]:
                src_rgb = disp
            else:
                src_rgb = rendered_np
            raw_reg = engine.get_region_mask(
                src_rgb, self._region_mask_preview, media_id=self.current_media_id
            )
            reg_strokes = (
                self.current_recipe.region_edits.get(self._region_mask_preview, {}).get("mask_strokes")
                if hasattr(self.current_recipe, "region_edits")
                else None
            )
            if reg_strokes:
                raw_reg = apply_region_mask_strokes(
                    raw_reg, cv2.cvtColor(src_rgb, cv2.COLOR_RGB2BGR), reg_strokes
                )
            hide_fill_for_adjust = getattr(self, "_is_sliding", False) and not getattr(
                self, "_is_painting_region_mask", False
            )
            if getattr(self, "_region_mask_fill", True) and not hide_fill_for_adjust:
                reg_mask = raw_reg[:, :, None]
                overlay_color = np.array([225.0, 56.0, 96.0], dtype=np.float32)
                blended = rendered_np.astype(np.float32) * (1.0 - reg_mask * 0.32) + overlay_color * (reg_mask * 0.32)
                out = np.clip(blended, 0.0, 255.0).astype(np.uint8)
            else:
                out = rendered_np.copy()

            # High-contrast dotted/dashed boundary outline (visible over blue sky & white clouds)
            binary = (raw_reg >= 0.45).astype(np.uint8)
            kernel = np.ones((3, 3), dtype=np.uint8)
            edge = cv2.morphologyEx(binary, cv2.MORPH_GRADIENT, kernel) > 0
            if np.any(edge):
                h, w = out.shape[:2]
                yy, xx = np.ogrid[:h, :w]
                dash_white = ((xx + yy) // 5) % 2 == 0
                out[edge & dash_white] = (255, 255, 255)
                out[edge & (~dash_white)] = (24, 24, 28)
            return out
        except Exception:
            return rendered_np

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
            self.graphics_view.fitInView(self.pixmap_item, Qt.KeepAspectRatio)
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
        self.video_container.setStyleSheet(f"background-color: {bg_col}; border: none;")
        self.video_widget.setStyleSheet(f"background-color: {bg_col}; border: none;")
        pal = self.video_widget.palette()
        pal.setColor(QPalette.Window, QColor(bg_col))
        self.video_widget.setPalette(pal)
        if hasattr(self, "_inline_name_popup") and hasattr(self._inline_name_popup, "set_dark_mode"):
            self._inline_name_popup.set_dark_mode(tok.is_dark, theme_name=tok.name)
        if hasattr(self, "_tag_someone_popup") and hasattr(self._tag_someone_popup, "apply_theme_mode"):
            self._tag_someone_popup.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        if hasattr(self, "_adjust_toolbar") and hasattr(self._adjust_toolbar, "apply_theme_mode"):
            self._adjust_toolbar.apply_theme_mode(tok.name, is_dark=tok.is_dark)
        if hasattr(self, "markup_toolbar") and hasattr(self.markup_toolbar, "set_dark_mode"):
            self.markup_toolbar.set_dark_mode(tok.is_dark)
        self._apply_floating_toolbar_theme(tok.is_dark, theme_name=tok.name)

        if hasattr(self, "video_transport"):
            transport_ss, time_ss = video_transport_qss(tok)
            self.video_transport.setStyleSheet(transport_ss)
            if hasattr(self, "lbl_video_time"):
                self.lbl_video_time.setStyleSheet(time_ss)

    def _apply_floating_toolbar_theme(self, is_dark: bool, theme_name: str | None = None) -> None:
        from src.ui.media_viewer_theme import floating_toolbar_qss
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(theme_name or getattr(self, "_theme_name", None), is_dark=bool(is_dark))
        theme_key = (tok.name, tok.is_dark)
        if getattr(self, "_applied_toolbar_theme_key", None) == theme_key:
            return
        self._applied_toolbar_theme_key = theme_key
        styles = floating_toolbar_qss(tok)
        tb_style = styles["toolbar"]
        spot_btn_style = styles["spot_btn"]
        delete_ratio_style = styles["delete_ratio"]
        sep_style = styles["sep"]
        combo_text_color = QColor(styles["combo_text_color"])

        if hasattr(self, "crop_toolbar"):
            self.crop_toolbar.setStyleSheet(tb_style)
        if hasattr(self, "combo_crop_ratio"):
            pal = self.combo_crop_ratio.palette()
            pal.setColor(QPalette.ColorRole.Text, combo_text_color)
            self.combo_crop_ratio.setPalette(pal)
        if hasattr(self, "btn_crop_delete_ratio"):
            self.btn_crop_delete_ratio.setStyleSheet(delete_ratio_style)
        for sep_w in getattr(self, "_crop_seps", ()):
            sep_w.setStyleSheet(sep_style)
        if hasattr(self, "retouch_toolbar"):
            self.retouch_toolbar.setStyleSheet(tb_style)
        for b_name in ("btn_spot_retouch", "btn_spot_erase", "btn_spot_red_eye"):
            btn = getattr(self, b_name, None)
            if btn is not None:
                btn.setStyleSheet(spot_btn_style)

    # -------------------------------------------------------------------------
    # Zoom & Crop Modes
    # -------------------------------------------------------------------------
    def _on_custom_zoom_set(self) -> None:
        self.current_zoom_mode = "custom"

    def set_zoom_mode(self, mode: Literal["fit", "fit_window", "fill", "100", "custom"]) -> None:
        self.current_zoom_mode = mode
        if mode == "fit":
            self.graphics_view.fit_in_view_with_zoom(allow_upscale=False)
        elif mode == "fit_window":
            self.graphics_view.fit_in_view_with_zoom(allow_upscale=True)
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
        was_crop_mode = bool(getattr(self, "is_crop_mode", False))
        self.is_crop_mode = bool(enabled)
        if hasattr(self, "scene") and hasattr(self.scene, "set_crop_mode"):
            self.scene.set_crop_mode(self.is_crop_mode)
        self.btn_crop_start.blockSignals(True)
        self.btn_crop_start.setChecked(self.is_crop_mode)
        self.btn_crop_start.blockSignals(False)
        self.btn_crop_apply.setEnabled(self.is_crop_mode)

        if self.is_crop_mode:
            self.hydrate_saved_recipe_if_needed()
            self._dismiss_depth_light_pane_if_active(keep_fine_tune=focus_straighten)
            self._crop_pre_existing_rect = self.current_recipe.crop_rect
            self._crop_pre_existing_straighten_deg = float(getattr(self.current_recipe, "straighten_deg", 0.0))
            self._crop_pre_existing_persp_v = float(getattr(self.current_recipe, "perspective_v", 0.0))
            self._crop_pre_existing_persp_h = float(getattr(self.current_recipe, "perspective_h", 0.0))
            self._crop_pre_existing_flip_h = bool(getattr(self.current_recipe, "flip_h", False))
            self._crop_pre_existing_flip_v = bool(getattr(self.current_recipe, "flip_v", False))
            self._crop_perspective_v = self._crop_pre_existing_persp_v
            self._crop_perspective_h = self._crop_pre_existing_persp_h
            self._crop_flip_h = self._crop_pre_existing_flip_h
            self._crop_flip_v = self._crop_pre_existing_flip_v
            self._crop_valid_inscribed_rect = None
            self._crop_committed = False

            self.stop_face_tagging_mode()
            self.set_retouch_mode(False)
            self.set_red_eye_mode(False)
            self.set_markup_mode(False)
            self._update_face_overlays_visibility()
            self.graphics_view.setDragMode(ImageGraphicsView.NoDrag)
            if not getattr(self, "_use_ribbon_crop_controls", False):
                self.crop_toolbar.show()
                self._position_floating_toolbars()
                self.crop_toolbar.raise_()
            else:
                self.crop_toolbar.hide()

            # WLPG behavior: if image was already cropped/straightened/warped, temporarily display
            # the uncropped/unrotated image with the crop/straighten overlay placed on top!
            has_pre_geo = (
                self._crop_pre_existing_rect is not None
                or abs(self._crop_pre_existing_straighten_deg) >= 0.05
                or abs(self._crop_pre_existing_persp_v) >= 0.1
                or abs(self._crop_pre_existing_persp_h) >= 0.1
                or self._crop_pre_existing_flip_h
                or self._crop_pre_existing_flip_v
            )
            if has_pre_geo:
                self.current_recipe.crop_rect = None
                self.current_recipe.straighten_deg = 0.0
                self.current_recipe.perspective_v = 0.0
                self.current_recipe.perspective_h = 0.0
                self.current_recipe.flip_h = False
                self.current_recipe.flip_v = False
                self._original_pixmap = None
                self._render_current_recipe()
            self.set_zoom_mode("fit")

            # Capture a clean base RGB for ultra-fast 60 FPS live perspective/flip preview
            if self.display_proxy_rgb is not None:
                self._crop_preview_base_rgb = self.display_proxy_rgb.copy()
            elif self.master_np_rgb is not None:
                self._crop_preview_base_rgb = self.master_np_rgb.copy()
            else:
                self._crop_preview_base_rgb = None

            self.scene.crop_rect_item.set_master_scale(1.0)

            if self._crop_pre_existing_rect is not None:
                ml, mt, mr, mb = self._crop_pre_existing_rect
                pw = max(4.0, float(mr - ml))
                ph = max(4.0, float(mb - mt))
                self.scene.crop_rect_item.setRect(QRectF(float(ml), float(mt), pw, ph))
                self.scene.crop_rect_item.show()
                self._sync_crop_ratio_from_rect(self.scene.crop_rect_item.rect())
                self._show_status("Crop & Straighten: Drag handles or corners • X swap, G grid, B compare, Enter apply, Esc cancel", 5000)
            else:
                if self.current_pil_image is not None:
                    w, h = self.current_pil_image.size
                    cw, ch = w * 0.85, h * 0.85
                    self.scene.crop_rect_item.setRect(QRectF((w - cw) / 2.0, (h - ch) / 2.0, cw, ch))
                    self.scene.crop_rect_item.show()
                    self._sync_crop_ratio_from_rect(self.scene.crop_rect_item.rect())
                self._show_status("Crop & Straighten: Drag handles to frame or corners to rotate • X swap, G grid, B compare, Enter apply, Esc cancel", 5000)

            self._sync_crop_straighten_ui(self._crop_pre_existing_straighten_deg)
            if abs(self._crop_pre_existing_straighten_deg) >= 0.05:
                self.scene.set_straighten_deg(self._crop_pre_existing_straighten_deg)
            if (
                abs(self._crop_perspective_v) >= 0.1
                or abs(self._crop_perspective_h) >= 0.1
                or self._crop_flip_h
                or self._crop_flip_v
            ):
                self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)

            self._update_crop_custom_disclosure()
            self._update_crop_apply_button_text()
            if focus_straighten and hasattr(self, "btn_crop_straighten_line"):
                self.btn_crop_straighten_line.setChecked(True)
            self.crop_mode_changed.emit(True)
            self.crop_ui_state_changed.emit()
        else:
            self.set_split_compare_enabled(False)
            self.crop_toolbar.hide()
            self._crop_preview_base_rgb = None
            self._crop_valid_inscribed_rect = None
            self._crop_perspective_v = 0.0
            self._crop_perspective_h = 0.0
            self._crop_flip_h = False
            self._crop_flip_v = False
            if hasattr(self, "btn_crop_ai_expand"):
                self.btn_crop_ai_expand.setChecked(False)
            if hasattr(self, "btn_crop_straighten_line"):
                self.btn_crop_straighten_line.blockSignals(True)
                self.btn_crop_straighten_line.setChecked(False)
                self.btn_crop_straighten_line.blockSignals(False)
            self._sync_crop_straighten_ui(0.0, emit_signal=False)
            self.scene.set_allow_ai_expand(False)
            self.scene.perspective_preview_active = False
            self.scene.crop_rect_item.set_fine_grid_active(False)
            self.scene.clear_crop_rect()
            if self.pixmap_item:
                self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
                self.pixmap_item.setRotation(0.0)
                if abs(self.pixmap_item.scale() - 1.0) > 1e-4:
                    self.pixmap_item.setScale(1.0)
            self._update_face_overlays_visibility()
            if not self.is_retouch_mode and not self.is_red_eye_mode and not self.is_face_tag_mode:
                self.graphics_view.viewport().unsetCursor()
                self.graphics_view.setDragMode(ImageGraphicsView.ScrollHandDrag)

            # If user exited without committing (e.g. Cancel button or Esc), restore previous crop/geometry
            had_pre_geo = (
                getattr(self, "_crop_pre_existing_rect", None) is not None
                or abs(getattr(self, "_crop_pre_existing_straighten_deg", 0.0)) >= 0.05
                or abs(getattr(self, "_crop_pre_existing_persp_v", 0.0)) >= 0.1
                or abs(getattr(self, "_crop_pre_existing_persp_h", 0.0)) >= 0.1
                or bool(getattr(self, "_crop_pre_existing_flip_h", False))
                or bool(getattr(self, "_crop_pre_existing_flip_v", False))
            )
            if not getattr(self, "_crop_committed", False):
                if had_pre_geo:
                    self.current_recipe.crop_rect = self._crop_pre_existing_rect
                    self.current_recipe.straighten_deg = float(getattr(self, "_crop_pre_existing_straighten_deg", 0.0))
                    self.current_recipe.perspective_v = float(getattr(self, "_crop_pre_existing_persp_v", 0.0))
                    self.current_recipe.perspective_h = float(getattr(self, "_crop_pre_existing_persp_h", 0.0))
                    self.current_recipe.flip_h = bool(getattr(self, "_crop_pre_existing_flip_h", False))
                    self.current_recipe.flip_v = bool(getattr(self, "_crop_pre_existing_flip_v", False))
                    self._original_pixmap = None
                if rerender and (was_crop_mode or had_pre_geo) and self.master_np_rgb is not None:
                    self._render_current_recipe()
                    self.set_zoom_mode("fit")
                self.recipe_changed.emit(self.current_recipe)

            self._crop_pre_existing_rect = None
            self._crop_pre_existing_straighten_deg = 0.0
            self._crop_pre_existing_persp_v = 0.0
            self._crop_pre_existing_persp_h = 0.0
            self._crop_pre_existing_flip_h = False
            self._crop_pre_existing_flip_v = False
            self._crop_committed = False
            self._show_status("", 0)
            self.crop_mode_changed.emit(False)

    def _load_saved_custom_ratios(self) -> list[dict[str, Any]]:
        import json
        from PySide6.QtCore import QSettings

        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        raw = settings.value("crop/custom_ratios", "[]")
        try:
            items = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except Exception:
            items = []
        valid: list[dict[str, Any]] = []
        for it in items:
            if isinstance(it, dict) and "name" in it and "w" in it and "h" in it:
                try:
                    w_v = float(it["w"])
                    h_v = float(it["h"])
                    if w_v > 0 and h_v > 0:
                        valid.append({"name": str(it["name"]), "w": w_v, "h": h_v})
                except (TypeError, ValueError):
                    pass
        return valid

    def _save_custom_ratios_to_settings(self) -> None:
        import json
        from PySide6.QtCore import QSettings

        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("crop/custom_ratios", json.dumps(self._saved_custom_ratios))

    def _rebuild_crop_ratio_combo(self, select_text: str | None = None) -> None:
        self._updating_crop_inputs = True
        try:
            current = select_text if select_text is not None else self.combo_crop_ratio.currentText()
            self.combo_crop_ratio.clear()
            standard_items = [
                "Free",
                "Original",
                "1:1 (Square)",
                "4:3",
                "3:2",
                "5:4",
                "16:9",
                "Full Image (Uncrop)",
                "Custom",
            ]
            self.combo_crop_ratio.addItems(standard_items)
            for item in self._saved_custom_ratios:
                self.combo_crop_ratio.addItem(item["name"])
            idx = self.combo_crop_ratio.findText(current)
            self.combo_crop_ratio.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._updating_crop_inputs = False

    def _update_crop_custom_disclosure(self) -> None:
        text = self.combo_crop_ratio.currentText()
        is_custom = text == "Custom"
        is_saved = any(it["name"] == text for it in getattr(self, "_saved_custom_ratios", []))
        if hasattr(self, "crop_custom_ratio_widget"):
            self.crop_custom_ratio_widget.setVisible(is_custom)
        if hasattr(self, "btn_crop_delete_ratio"):
            self.btn_crop_delete_ratio.setVisible(is_saved)
        if hasattr(self, "crop_toolbar"):
            self.crop_toolbar.adjustSize()
            self._position_floating_toolbars()

    def _on_crop_save_ratio_clicked(self) -> None:
        w_str = self.txt_crop_w.text().strip()
        h_str = self.txt_crop_h.text().strip()
        try:
            w_val = float(w_str)
            h_val = float(h_str)
        except ValueError:
            self._show_status("Enter valid positive W and H values before saving.", 3000)
            return
        if w_val <= 0 or h_val <= 0:
            self._show_status("Enter positive W and H values before saving.", 3000)
            return

        w_disp = str(int(w_val) if w_val.is_integer() else w_val)
        h_disp = str(int(h_val) if h_val.is_integer() else h_val)
        base_name = f"{w_disp}:{h_disp}"
        existing_names = {self.combo_crop_ratio.itemText(i) for i in range(self.combo_crop_ratio.count())}
        name = base_name
        if name in existing_names:
            name = f"{base_name} (Saved)"
            idx = 2
            while name in existing_names:
                name = f"{base_name} ({idx})"
                idx += 1

        self._saved_custom_ratios.append({"name": name, "w": w_val, "h": h_val})
        self._save_custom_ratios_to_settings()
        self._rebuild_crop_ratio_combo(select_text=name)
        self._update_crop_custom_disclosure()
        self._show_status(f"Saved custom crop ratio: {name}", 2500)

    def _on_crop_delete_ratio_clicked(self) -> None:
        name = self.combo_crop_ratio.currentText()
        before_len = len(self._saved_custom_ratios)
        self._saved_custom_ratios = [it for it in self._saved_custom_ratios if it["name"] != name]
        if len(self._saved_custom_ratios) != before_len:
            self._save_custom_ratios_to_settings()
            self._rebuild_crop_ratio_combo(select_text="Free")
            self._on_crop_ratio_changed("Free")
            self._show_status(f"Removed custom crop ratio: {name}", 2500)

    def _on_crop_grid_clicked(self) -> None:
        mode = self.scene.crop_rect_item.cycle_grid_mode()
        self.set_crop_grid_mode(mode)

    def set_crop_grid_mode(self, mode: str) -> None:
        self.scene.crop_rect_item.set_grid_mode(mode)
        labels = {
            "thirds": ("Grid: 3×3 ▾", "Rule of Thirds (3×3)"),
            "fine": ("Grid: 9×9 ▾", "Fine Grid (9×9)"),
            "golden": ("Grid: Phi ▾", "Golden Ratio (Phi)"),
            "diagonals": ("Grid: Diag ▾", "Diagonals"),
            "crosshair": ("Grid: + ▾", "Center Crosshair"),
            "none": ("Grid: Off ▾", "No Grid"),
        }
        btn_text, desc = labels.get(mode, ("Grid ▾", mode))
        if hasattr(self, "btn_crop_grid"):
            self.btn_crop_grid.setText(btn_text)
        self._show_status(f"Crop grid: {desc} (G to cycle)", 2000)
        self.crop_ui_state_changed.emit()

    def set_crop_ratio_text(self, text: str) -> None:
        if hasattr(self, "combo_crop_ratio"):
            idx = self.combo_crop_ratio.findText(text)
            if idx >= 0 and self.combo_crop_ratio.currentIndex() != idx:
                self.combo_crop_ratio.setCurrentIndex(idx)
            else:
                self._on_crop_ratio_changed(text)
        self.crop_ui_state_changed.emit()

    def set_crop_custom_ratio(self, w: float, h: float) -> None:
        if hasattr(self, "txt_crop_w") and hasattr(self, "txt_crop_h"):
            self.txt_crop_w.setText(f"{w:g}")
            self.txt_crop_h.setText(f"{h:g}")
            self._on_crop_custom_text_edited()
        self.crop_ui_state_changed.emit()

    def set_crop_straighten_deg(self, deg: float) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        clamped = max(-15.0, min(15.0, float(deg)))
        self._sync_crop_straighten_ui(clamped)
        self.scene.set_straighten_deg(clamped)
        if (
            abs(getattr(self, "_crop_perspective_v", 0.0)) >= 0.1
            or abs(getattr(self, "_crop_perspective_h", 0.0)) >= 0.1
            or getattr(self, "_crop_flip_h", False)
            or getattr(self, "_crop_flip_v", False)
        ):
            self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def set_crop_perspective_v(self, val: float) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._crop_perspective_v = max(-100.0, min(100.0, float(val)))
        self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def set_crop_perspective_h(self, val: float) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._crop_perspective_h = max(-100.0, min(100.0, float(val)))
        self._update_crop_geometry_preview(fast_preview=True, clamp_crop_box=True)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def set_crop_flip_h(self, enabled: bool) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._crop_flip_h = bool(enabled)
        self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def set_crop_flip_v(self, enabled: bool) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._crop_flip_v = bool(enabled)
        self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def set_crop_perspective_dragging(self, active: bool) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self.scene.crop_rect_item.set_fine_grid_active(bool(active))
        if not active:
            self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)

    def _update_crop_geometry_preview(self, *, fast_preview: bool = True, clamp_crop_box: bool = True) -> None:
        """Warps the cached display proxy live at 60 FPS for interactive Perspective & Flip preview."""
        if not getattr(self, "is_crop_mode", False) or self.master_np_rgb is None or self.pixmap_item is None:
            return
        from src.imaging.opencv_engine import apply_geometry_transform

        pv = float(getattr(self, "_crop_perspective_v", 0.0))
        ph = float(getattr(self, "_crop_perspective_h", 0.0))
        fh = bool(getattr(self, "_crop_flip_h", False))
        fv = bool(getattr(self, "_crop_flip_v", False))
        rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
        mh, mw = self.master_np_rgb.shape[:2]

        has_persp_or_flip = abs(pv) >= 0.1 or abs(ph) >= 0.1 or fh or fv
        self.scene.perspective_preview_active = has_persp_or_flip
        if not has_persp_or_flip:
            self._crop_valid_inscribed_rect = None
            if getattr(self, "_adjusted_pixmap", None) is not None:
                self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
                self.pixmap_item.setScale(1.0)
                self.pixmap_item.setPixmap(self._adjusted_pixmap)
                self.pixmap_item.setTransformOriginPoint(self._adjusted_pixmap.width() / 2.0, self._adjusted_pixmap.height() / 2.0)
                self.pixmap_item.setRotation(rot_deg)
            return

        base_rgb = getattr(self, "_crop_preview_base_rgb", None)
        if base_rgb is None:
            base_rgb = self.master_np_rgb
        bh, bw = base_rgb.shape[:2]
        warped, valid_sub = apply_geometry_transform(
            base_rgb,
            straighten_deg=rot_deg,
            perspective_v=pv,
            perspective_h=ph,
            flip_h=fh,
            flip_v=fv,
            auto_crop=False,
            ai_fill=False,
            fast_preview=fast_preview,
        )
        wh, ww = warped.shape[:2]
        qimg = QImage(warped.data, ww, wh, ww * 3, QImage.Format_RGB888).copy()
        pix = QPixmap.fromImage(qimg)
        # Rotation is baked into the homography; anchor origin at (0, 0) so scaling proxy -> master stays centered at (0, 0, mw, mh)!
        self.pixmap_item.setTransformOriginPoint(0.0, 0.0)
        self.pixmap_item.setRotation(0.0)
        self.pixmap_item.setPixmap(pix)
        if ww > 0 and ww != mw:
            self.pixmap_item.setScale(float(mw) / float(ww))
        else:
            self.pixmap_item.setScale(1.0)

        if valid_sub is not None and bw > 0 and bh > 0:
            sx = float(mw) / float(bw)
            sy = float(mh) / float(bh)
            vl = max(0, min(mw - 2, int(round(valid_sub[0] * sx))))
            vt = max(0, min(mh - 2, int(round(valid_sub[1] * sy))))
            vr = max(vl + 2, min(mw, int(round(valid_sub[2] * sx))))
            vb = max(vt + 2, min(mh, int(round(valid_sub[3] * sy))))
            self._crop_valid_inscribed_rect = (vl, vt, vr, vb)

            ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
            if clamp_crop_box and not ai_on and (abs(pv) >= 0.1 or abs(ph) >= 0.1):
                cur_r = self.scene.get_crop_rect()
                if cur_r is not None:
                    nl = max(float(vl), cur_r.left())
                    nt = max(float(vt), cur_r.top())
                    nr = min(float(vr), cur_r.right())
                    nb = min(float(vb), cur_r.bottom())
                    if nr - nl >= 16.0 and nb - nt >= 16.0:
                        self.scene.crop_rect_item.setRect(QRectF(nl, nt, nr - nl, nb - nt))
                    else:
                        self.scene.crop_rect_item.setRect(QRectF(float(vl), float(vt), float(vr - vl), float(vb - vt)))
        else:
            self._crop_valid_inscribed_rect = None

    def run_crop_auto_perspective(self, mode: str = "vertical") -> tuple[float, float, float]:
        if self.master_np_rgb is None or not getattr(self, "is_crop_mode", False):
            return (0.0, 0.0, 0.0)
        from src.imaging.opencv_engine import estimate_auto_perspective

        deg, pv, ph = estimate_auto_perspective(self.master_np_rgb, mode=mode)
        self._sync_crop_straighten_ui(deg)
        self.scene.set_straighten_deg(deg)
        self._crop_perspective_v = pv
        self._crop_perspective_h = ph
        self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=True)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

        parts = [
            txt
            for cond, txt in (
                (abs(deg) >= 0.1, f"{deg:+.1f}° tilt"),
                (abs(pv) >= 0.5, f"{int(round(pv)):+d} Vertical"),
                (abs(ph) >= 0.5, f"{int(round(ph)):+d} Horizontal"),
            )
            if cond
        ]
        if parts:
            self._show_status("Auto Perspective: " + ", ".join(parts) + " (Enter to apply)", 3500)
        else:
            self._show_status("No strong vertical/horizontal lines detected", 3000)
        return (deg, pv, ph)

    def reset_crop_geometry(self) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._crop_perspective_v = 0.0
        self._crop_perspective_h = 0.0
        self._crop_flip_h = False
        self._crop_flip_v = False
        self._sync_crop_straighten_ui(0.0)
        self.scene.set_straighten_deg(0.0)
        self._update_crop_geometry_preview(fast_preview=False, clamp_crop_box=False)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()
        self._show_status("Straighten, Perspective & Flip reset", 2200)

    def get_crop_ribbon_state(self) -> dict[str, Any]:
        items: list[str] = []
        cur_txt = "Free"
        if hasattr(self, "combo_crop_ratio"):
            items = [self.combo_crop_ratio.itemText(i) for i in range(self.combo_crop_ratio.count())]
            cur_txt = self.combo_crop_ratio.currentText() or "Free"
        rect = self.scene.get_crop_rect() if hasattr(self, "scene") else None
        dims_txt = ""
        if rect is not None and rect.width() > 0 and rect.height() > 0:
            dims_txt = f"{int(round(rect.width()))} × {int(round(rect.height()))} px"
        try:
            cw = float(self.txt_crop_w.text().strip()) if hasattr(self, "txt_crop_w") and self.txt_crop_w.text().strip() else 4.0
            ch = float(self.txt_crop_h.text().strip()) if hasattr(self, "txt_crop_h") and self.txt_crop_h.text().strip() else 3.0
        except ValueError:
            cw, ch = 4.0, 3.0
        ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
        will_fill = bool(
            hasattr(self, "btn_crop_toolbar_apply")
            and "Fill" in self.btn_crop_toolbar_apply.text()
        )
        return {
            "ratio_items": items,
            "ratio_text": cur_txt,
            "show_delete_ratio": bool(hasattr(self, "btn_crop_delete_ratio") and self.btn_crop_delete_ratio.isVisible()),
            "show_custom_ratio": cur_txt == "Custom",
            "custom_w": cw,
            "custom_h": ch,
            "dims_text": dims_txt,
            "flip_h": bool(getattr(self, "_crop_flip_h", False)),
            "flip_v": bool(getattr(self, "_crop_flip_v", False)),
            "grid_mode": self.scene.crop_rect_item.grid_mode() if hasattr(self, "scene") else "thirds",
            "straighten_deg": float(getattr(self.scene, "crop_rotation_deg", 0.0)),
            "straighten_line_checked": bool(hasattr(self, "btn_crop_straighten_line") and self.btn_crop_straighten_line.isChecked()),
            "guided_upright_checked": bool(getattr(self.scene, "guided_upright_mode", False)),
            "perspective_v": float(getattr(self, "_crop_perspective_v", 0.0)),
            "perspective_h": float(getattr(self, "_crop_perspective_h", 0.0)),
            "ai_expand": ai_on,
            "will_fill": will_fill,
        }

    def _on_crop_ratio_changed(self, text: str) -> None:
        if getattr(self, "_updating_crop_inputs", False):
            return
        self._update_crop_custom_disclosure()
        if self.current_pil_image is None:
            return
        img_w, img_h = self.current_pil_image.size
        if img_w <= 0 or img_h <= 0:
            return

        self._updating_crop_inputs = True
        try:
            if text in ("Free", "Ratio"):
                self.txt_crop_w.setText("")
                self.txt_crop_h.setText("")
                self.scene.crop_rect_item.set_aspect_ratio(None)
                self.scene.crop_rect_updated.emit()
                return

            if text == "Custom":
                w_str = self.txt_crop_w.text().strip()
                h_str = self.txt_crop_h.text().strip()
                try:
                    w_v = float(w_str)
                    h_v = float(h_str)
                    if w_v > 0 and h_v > 0:
                        self.scene.crop_rect_item.set_aspect_ratio(w_v / h_v)
                        self.scene.crop_rect_updated.emit()
                        return
                except ValueError:
                    pass
                self.scene.crop_rect_item.set_aspect_ratio(None)
                self.scene.crop_rect_updated.emit()
                return

            if text == "Full Image (Uncrop)":
                self.txt_crop_w.setText("")
                self.txt_crop_h.setText("")
                self.scene.crop_rect_item.set_aspect_ratio(None)
                self.scene.crop_rect_item.setRect(QRectF(0, 0, float(img_w), float(img_h)))
                self.scene.crop_rect_updated.emit()
                return

            w_val: float
            h_val: float
            saved_match = next(
                (it for it in getattr(self, "_saved_custom_ratios", []) if it["name"] == text),
                None,
            )
            if saved_match is not None:
                w_val = float(saved_match["w"])
                h_val = float(saved_match["h"])
            elif text == "Original":
                import math
                g = math.gcd(img_w, img_h)
                if g > 1 and img_w // g < 100:
                    w_val = float(img_w // g)
                    h_val = float(img_h // g)
                else:
                    w_val = round(float(img_w) / float(img_h), 2)
                    h_val = 1.0
            elif text == "1:1 (Square)":
                w_val, h_val = 1.0, 1.0
            elif text == "4:3":
                w_val, h_val = 4.0, 3.0
            elif text == "3:4":
                w_val, h_val = 3.0, 4.0
            elif text == "3:2":
                w_val, h_val = 3.0, 2.0
            elif text == "2:3":
                w_val, h_val = 2.0, 3.0
            elif text == "5:4":
                w_val, h_val = 5.0, 4.0
            elif text == "4:5":
                w_val, h_val = 4.0, 5.0
            elif text == "16:9":
                w_val, h_val = 16.0, 9.0
            elif text == "9:16":
                w_val, h_val = 9.0, 16.0
            else:
                return

            self.txt_crop_w.setText(str(int(w_val) if w_val.is_integer() else w_val))
            self.txt_crop_h.setText(str(int(h_val) if h_val.is_integer() else h_val))
            target_ratio = float(w_val) / float(h_val)
            self.scene.crop_rect_item.set_aspect_ratio(target_ratio)
            self.scene.crop_rect_updated.emit()
        finally:
            self._updating_crop_inputs = False

    def _on_crop_swap_clicked(self) -> None:
        """Flips crop orientation (Portrait <-> Landscape) for both the active crop box and ratio."""
        rect = self.scene.get_crop_rect()
        cur_ratio = self.scene.crop_rect_item.aspect_ratio()

        w_str = self.txt_crop_w.text().strip()
        h_str = self.txt_crop_h.text().strip()

        self._updating_crop_inputs = True
        try:
            if cur_ratio is not None and cur_ratio > 0:
                new_ratio = 1.0 / cur_ratio
                if w_str and h_str:
                    self.txt_crop_w.setText(h_str)
                    self.txt_crop_h.setText(w_str)
                    try:
                        self._match_crop_combo_to_inputs(float(h_str), float(w_str))
                    except ValueError:
                        pass
                self.scene.crop_rect_item.set_aspect_ratio(new_ratio)
                if rect is not None and not rect.isEmpty():
                    self.scene.crop_rect_item.setRect(
                        self.scene._clamp_rect_to_scene(self.scene.crop_rect_item.rect())
                    )
                self.scene.crop_rect_updated.emit()
            elif rect is not None and not rect.isEmpty():
                cx, cy = rect.center().x(), rect.center().y()
                nw, nh = rect.height(), rect.width()
                bounds = self.scene._crop_bounds_rect()
                if not bounds.isEmpty() and nw > 0 and nh > 0:
                    scale = min(1.0, bounds.width() / nw, bounds.height() / nh)
                    nw *= scale
                    nh *= scale
                flipped = QRectF(cx - nw / 2.0, cy - nh / 2.0, nw, nh)
                self.scene.crop_rect_item.setRect(self.scene._clamp_rect_to_scene(flipped))
                self.scene.crop_rect_updated.emit()
            self._update_crop_custom_disclosure()
        finally:
            self._updating_crop_inputs = False

    def _on_crop_custom_text_edited(self) -> None:
        """Applies custom aspect ratio as user types in Width or Height boxes."""
        if getattr(self, "_updating_crop_inputs", False):
            return
        w_str = self.txt_crop_w.text().strip()
        h_str = self.txt_crop_h.text().strip()
        if not w_str or not h_str:
            self._updating_crop_inputs = True
            try:
                self.scene.crop_rect_item.set_aspect_ratio(None)
                self.scene.crop_rect_updated.emit()
                self.combo_crop_ratio.setCurrentText("Custom")
            finally:
                self._updating_crop_inputs = False
            return

        try:
            w_val = float(w_str)
            h_val = float(h_str)
        except ValueError:
            return

        if w_val <= 0 or h_val <= 0:
            return

        self._updating_crop_inputs = True
        try:
            target_ratio = w_val / h_val
            self.scene.crop_rect_item.set_aspect_ratio(target_ratio)
            self.scene.crop_rect_updated.emit()
            self._match_crop_combo_to_inputs(w_val, h_val)
        finally:
            self._updating_crop_inputs = False

    def _sync_crop_ratio_from_rect(self, rect: QRectF) -> None:
        if self.scene.crop_rect_item.aspect_ratio() is None:
            self._updating_crop_inputs = True
            try:
                self.combo_crop_ratio.setCurrentText("Free")
            finally:
                self._updating_crop_inputs = False
            return
        if rect.width() > 0 and rect.height() > 0:
            self._match_crop_combo_to_inputs(rect.width(), rect.height())

    def _match_crop_combo_to_inputs(self, w_val: float, h_val: float) -> None:
        """Updates combo box selection if the ratio matches one of the presets."""
        ratio = w_val / h_val
        presets = [
            ("1:1 (Square)", 1.0),
            ("4:3", 4.0 / 3.0),
            ("3:2", 3.0 / 2.0),
            ("5:4", 5.0 / 4.0),
            ("16:9", 16.0 / 9.0),
        ]
        for it in getattr(self, "_saved_custom_ratios", []):
            presets.append((it["name"], float(it["w"]) / float(it["h"])))
        for name, r in presets:
            if abs(ratio - r) < 0.005 or abs(ratio - (1.0 / r)) < 0.005:
                self.combo_crop_ratio.setCurrentText(name)
                return
        self.combo_crop_ratio.setCurrentText("Custom")

    def _sync_crop_straighten_ui(self, deg: float, *, emit_signal: bool = True) -> None:
        clamped = max(-15.0, min(15.0, float(deg)))
        if hasattr(self, "slider_crop_straighten"):
            self.slider_crop_straighten.blockSignals(True)
            self.slider_crop_straighten.setValue(int(round(clamped * 10.0)))
            self.slider_crop_straighten.blockSignals(False)
        if hasattr(self, "lbl_crop_straighten"):
            self.lbl_crop_straighten.setText(f"{float(deg):.1f}°")
        if emit_signal:
            self.straighten_preview_changed.emit(clamped)

    def _on_crop_straighten_slider_changed(self, value: int) -> None:
        if getattr(self, "_updating_crop_inputs", False) or not getattr(self, "is_crop_mode", False):
            return
        deg = float(value) / 10.0
        if hasattr(self, "lbl_crop_straighten"):
            self.lbl_crop_straighten.setText(f"{deg:.1f}°")
        self.scene.set_straighten_deg(deg)
        self._update_crop_apply_button_text()
        self.straighten_preview_changed.emit(deg)

    def _on_crop_straighten_line_toggled(self, checked: bool) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self.scene.set_straighten_line_mode(bool(checked))
        if checked:
            self._show_status(
                "Straighten: Click and drag along a horizon or vertical edge to level the photo",
                4500,
            )

    def _on_crop_straighten_line_finished(self, new_deg: float) -> None:
        if hasattr(self, "btn_crop_straighten_line"):
            self.btn_crop_straighten_line.blockSignals(True)
            self.btn_crop_straighten_line.setChecked(False)
            self.btn_crop_straighten_line.blockSignals(False)
        self._sync_crop_straighten_ui(new_deg)
        self._update_crop_apply_button_text()
        self._show_status(f"Straightened to {new_deg:+.1f}°", 2500)

    def _reset_crop_straighten(self) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        self._sync_crop_straighten_ui(0.0)
        self.scene.set_straighten_deg(0.0)
        self._update_crop_apply_button_text()
        self._show_status("Straighten reset to 0.0°", 2000)

    def _on_crop_auto_straighten_clicked(self) -> None:
        if self.master_np_rgb is None or not getattr(self, "is_crop_mode", False):
            return
        angle = max(-15.0, min(15.0, float(detect_auto_straighten_angle(self.master_np_rgb))))
        self._sync_crop_straighten_ui(angle)
        self.scene.set_straighten_deg(angle)
        self._update_crop_apply_button_text()
        self._show_status(f"Auto straighten: {angle:+.1f}° (click Apply to commit)", 3000)

    def _on_crop_scene_updated(self) -> None:
        if not getattr(self, "is_crop_mode", False):
            return
        rot = float(getattr(self.scene, "crop_rotation_deg", 0.0))
        self._sync_crop_straighten_ui(rot)
        self._update_crop_apply_button_text()
        self.crop_ui_state_changed.emit()

    def _update_crop_apply_button_text(self) -> None:
        if not hasattr(self, "btn_crop_toolbar_apply"):
            return
        ai_on = bool(hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked())
        will_fill = False
        if ai_on:
            rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
            pv = float(getattr(self, "_crop_perspective_v", 0.0))
            ph = float(getattr(self, "_crop_perspective_h", 0.0))
            rect = self.scene.get_crop_rect()
            extends_outside = False
            if rect is not None and self.master_np_rgb is not None:
                mh, mw = self.master_np_rgb.shape[:2]
                extends_outside = (
                    rect.left() < -0.5
                    or rect.top() < -0.5
                    or rect.right() > mw + 0.5
                    or rect.bottom() > mh + 0.5
                )
            will_fill = extends_outside or abs(rot_deg) >= 0.05 or abs(pv) >= 0.1 or abs(ph) >= 0.1
        self.btn_crop_toolbar_apply.setText("Apply & Fill" if will_fill else "Apply")

    def _on_crop_ai_expand_toggled(self, checked: bool) -> None:
        if checked:
            from src.ui.dialogs import prompt_and_download_lama_addon
            if not prompt_and_download_lama_addon(self, "Crop AI Expand"):
                if hasattr(self, "btn_crop_ai_expand"):
                    self.btn_crop_ai_expand.blockSignals(True)
                    self.btn_crop_ai_expand.setChecked(False)
                    self.btn_crop_ai_expand.blockSignals(False)
                self.scene.set_allow_ai_expand(False)
                self._update_crop_apply_button_text()
                return
        self.scene.set_allow_ai_expand(bool(checked))
        self._update_crop_apply_button_text()
        if checked:
            self._show_status(
                "AI Expand enabled: drag crop handles outside the photo (up to 25%) or rotate to fill margins.",
                4500,
            )

    def apply_crop(self) -> bool:
        """Applies the active CropScene rectangle and rotation angle non-destructively to the recipe."""
        if self.master_np_rgb is None:
            return False
        rect = self.scene.get_crop_rect()
        if rect is None or rect.width() < 4 or rect.height() < 4:
            return False

        # Reset any live preview rotation/scale on pixmap item
        rot_deg = float(getattr(self.scene, "crop_rotation_deg", 0.0))
        persp_v = float(getattr(self, "_crop_perspective_v", 0.0))
        persp_h = float(getattr(self, "_crop_perspective_h", 0.0))
        flip_h = bool(getattr(self, "_crop_flip_h", False))
        flip_v = bool(getattr(self, "_crop_flip_v", False))
        if self.pixmap_item:
            self.pixmap_item.setRotation(0.0)
            self.pixmap_item.setScale(1.0)

        master_h, master_w = self.master_np_rgb.shape[:2]
        raw_l = int(round(rect.left()))
        raw_t = int(round(rect.top()))
        raw_r = int(round(rect.right()))
        raw_b = int(round(rect.bottom()))

        ai_expand_on = bool(
            hasattr(self, "btn_crop_ai_expand") and self.btn_crop_ai_expand.isChecked()
        )
        extends_outside = raw_l < 0 or raw_t < 0 or raw_r > master_w or raw_b > master_h
        has_warp = abs(rot_deg) >= 0.05 or abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1

        if ai_expand_on and (extends_outside or has_warp):
            import os
            max_px_x = max(16, master_w // 4)
            max_px_y = max(16, master_h // 4)
            el = max(-max_px_x, min(master_w - 1, raw_l))
            et = max(-max_px_y, min(master_h - 1, raw_t))
            er = max(el + 4, min(master_w + max_px_x, raw_r))
            eb = max(et + 4, min(master_h + max_px_y, raw_b))

            from src.imaging.opencv_engine import (
                apply_geometry_transform,
                expand_canvas_with_ai_fill,
                straighten_with_ai_fill,
            )

            before_px = self.master_np_rgb.copy()

            def _compute_ai_expand(src_rgb: np.ndarray) -> np.ndarray:
                work_rgb = src_rgb
                if abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1 or flip_h or flip_v:
                    work_rgb, _ = apply_geometry_transform(
                        work_rgb,
                        straighten_deg=rot_deg,
                        perspective_v=persp_v,
                        perspective_h=persp_h,
                        flip_h=flip_h,
                        flip_v=flip_v,
                        auto_crop=False,
                        ai_fill=True,
                        fast_preview=False,
                    )
                elif abs(rot_deg) >= 0.05:
                    work_rgb = straighten_with_ai_fill(work_rgb, rot_deg)
                if extends_outside:
                    return expand_canvas_with_ai_fill(work_rgb, el, et, er, eb)
                if not (el <= 3 and et <= 3 and er >= master_w - 3 and eb >= master_h - 3):
                    return work_rgb[max(0, et):min(master_h, eb), max(0, el):min(master_w, er)].copy()
                return work_rgb

            def _apply_ai_expand_result(result_rgb: np.ndarray | None, err: Exception | None) -> None:
                self._ai_expand_in_progress = False
                if err is not None or result_rgb is None:
                    self._show_status("AI Expand / Straighten failed — please try again", 3500)
                    return
                self.master_np_rgb = result_rgb
                self.current_recipe.crop_rect = None
                self.current_recipe.straighten_deg = 0.0
                self._crop_committed = True
                self._original_pixmap = None
                cmd = PixelArrayUndoCommand(self, before_px, self.master_np_rgb.copy(), "AI Expand Canvas")
                self.undo_stack.push(cmd)
                self.set_crop_mode(False)
                self._update_display_proxy()
                self._render_current_recipe()
                self.set_zoom_mode("fit")
                if self.current_media_id is not None:
                    self.pixel_edit_saved.emit(self.current_media_id, "")
                self._show_status("✓ AI Expand applied", 3000)

            if "PYTEST_CURRENT_TEST" in os.environ:
                try:
                    _apply_ai_expand_result(_compute_ai_expand(before_px), None)
                except Exception as exc:
                    _apply_ai_expand_result(None, exc)
                return True

            if getattr(self, "_ai_expand_in_progress", False):
                return False
            self._ai_expand_in_progress = True
            self._show_status("Applying AI Expand / Straighten Fill...", 0)
            req_media_id = self.current_media_id
            req_gen = self._master_render_gen

            pool = getattr(self, "_ai_expand_pool", None)
            if pool is None:
                from PySide6.QtCore import QThreadPool
                pool = QThreadPool(self)
                pool.setMaxThreadCount(1)
                self._ai_expand_pool = pool
                self._ai_expand_workers: set[Any] = set()

            class _AiExpandSig(QObject):
                done = Signal(object, object)

            class _AiExpandWorker(QRunnable):
                def __init__(self, img_arr: np.ndarray, sig: _AiExpandSig) -> None:
                    super().__init__()
                    self.setAutoDelete(False)
                    self._img = img_arr
                    self._sig = sig

                def run(self) -> None:
                    try:
                        res = _compute_ai_expand(self._img)
                        self._sig.done.emit(res, None)
                    except Exception as exc:
                        self._sig.done.emit(None, exc)

            sig = _AiExpandSig(self)
            worker = _AiExpandWorker(before_px, sig)
            self._ai_expand_workers.add(worker)

            def _on_done(res_rgb: Any, err: Any, w: Any = worker, s: Any = sig) -> None:
                try:
                    self._ai_expand_workers.discard(w)
                except RuntimeError:
                    return
                try:
                    s.deleteLater()
                except RuntimeError:
                    pass
                try:
                    if self.current_media_id != req_media_id or self._master_render_gen != req_gen:
                        self._ai_expand_in_progress = False
                        return
                    _apply_ai_expand_result(res_rgb, err)
                except RuntimeError:
                    return

            sig.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
            pool.start(worker)
            return True

        ml = max(0, min(master_w - 1, raw_l))
        mt = max(0, min(master_h - 1, raw_t))
        mr = max(ml + 1, min(master_w, raw_r))
        mb = max(mt + 1, min(master_h, raw_b))

        # Check if crop covers virtually the entire image (within 3px margin): Uncrop!
        if ml <= 3 and mt <= 3 and mr >= master_w - 3 and mb >= master_h - 3:
            new_crop = None
        else:
            new_crop = (ml, mt, mr, mb)

        before = self.current_recipe.copy()
        before.crop_rect = getattr(self, "_crop_pre_existing_rect", None)
        before.straighten_deg = float(getattr(self, "_crop_pre_existing_straighten_deg", before.straighten_deg))
        before.perspective_v = float(getattr(self, "_crop_pre_existing_persp_v", before.perspective_v))
        before.perspective_h = float(getattr(self, "_crop_pre_existing_persp_h", before.perspective_h))
        before.flip_h = bool(getattr(self, "_crop_pre_existing_flip_h", before.flip_h))
        before.flip_v = bool(getattr(self, "_crop_pre_existing_flip_v", before.flip_v))

        self.current_recipe.straighten_deg = float(rot_deg) if abs(rot_deg) >= 0.05 else 0.0
        self.current_recipe.perspective_v = float(persp_v) if abs(persp_v) >= 0.1 else 0.0
        self.current_recipe.perspective_h = float(persp_h) if abs(persp_h) >= 0.1 else 0.0
        self.current_recipe.flip_h = bool(flip_h)
        self.current_recipe.flip_v = bool(flip_v)

        if (abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1) and not getattr(self.current_recipe, "straighten_ai_fill", False):
            from src.imaging.opencv_engine import (
                build_perspective_homography,
                compute_inscribed_rect_for_homography,
            )
            H_fin = build_perspective_homography(
                master_w, master_h,
                straighten_deg=self.current_recipe.straighten_deg,
                perspective_v=self.current_recipe.perspective_v,
                perspective_h=self.current_recipe.perspective_h,
            )
            ix1, iy1, ix2, iy2 = compute_inscribed_rect_for_homography(master_w, master_h, H_fin)
            if new_crop is not None:
                cl = max(ix1, new_crop[0])
                ct = max(iy1, new_crop[1])
                cr = min(ix2, new_crop[2])
                cb = min(iy2, new_crop[3])
                if cr > cl + 4 and cb > ct + 4:
                    new_crop = (cl, ct, cr, cb)
                else:
                    new_crop = (ix1, iy1, ix2, iy2)
            else:
                new_crop = (ix1, iy1, ix2, iy2)
        elif abs(rot_deg) >= 0.05:
            # Without AI Expand, clamp any explicit crop box inside the rotated inscribed rect
            # so mirrored/blank corner wedges never leak into the cropped result.
            if new_crop is not None and not getattr(self.current_recipe, "straighten_ai_fill", False):
                import math
                rad = math.radians(abs(self.current_recipe.straighten_deg))
                sin_a = math.sin(rad)
                cos_a = math.cos(rad)
                fw, fh = float(master_w), float(master_h)
                factor = 1.0 / (cos_a + (fw / fh) * sin_a if fw > fh else cos_a + (fh / fw) * sin_a)
                in_w = max(10, int(fw * factor * 0.985))
                in_h = max(10, int(fh * factor * 0.985))
                ix1 = max(0, (master_w - in_w) // 2)
                iy1 = max(0, (master_h - in_h) // 2)
                ix2 = min(master_w, ix1 + in_w)
                iy2 = min(master_h, iy1 + in_h)
                cl = max(ix1, new_crop[0])
                ct = max(iy1, new_crop[1])
                cr = min(ix2, new_crop[2])
                cb = min(iy2, new_crop[3])
                if cr > cl + 4 and cb > ct + 4:
                    new_crop = (cl, ct, cr, cb)
                else:
                    new_crop = None

        self.current_recipe.crop_rect = new_crop
        self._crop_committed = True
        self._original_pixmap = None

        if abs(persp_v) >= 0.1 or abs(persp_h) >= 0.1:
            action_name = "Crop & Perspective"
        elif flip_h or flip_v:
            action_name = "Crop & Flip"
        else:
            action_name = "Crop Photo" if new_crop is not None else "Uncrop Photo"
        cmd = RecipeUndoCommand(self, before, self.current_recipe.copy(), action_name)
        self.undo_stack.push(cmd)
        self.set_crop_mode(False)
        self._render_current_recipe()
        self.set_zoom_mode("fit")
        self.recipe_changed.emit(self.current_recipe)
        self._show_status(f"{action_name} applied", 2500)
        return True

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
        runnable.signals.finished.connect(self._on_master_render_finished)
        runnable.signals.finished.connect(
            lambda *_args, r=runnable: self._retire_master_render(r)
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
        r = max(6, min(48, int(radius_px)))
        sz = r * 2 + 8
        pix = QPixmap(sz, sz)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = cy = sz / 2.0
        # Outer white halo + inner dark ring for visibility on any photo
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 210), 2.0))
        p.drawEllipse(QPointF(cx, cy), float(r), float(r))
        ring_col = QColor("#2563EB") if mode == "paint" else QColor("#DC2626")
        p.setPen(QPen(ring_col, 1.3))
        p.drawEllipse(QPointF(cx, cy), float(r), float(r))
        # Center + (paint) or - (erase)
        p.setPen(QPen(QColor(255, 255, 255, 230), 2.2))
        p.drawLine(QPointF(cx - 3.5, cy), QPointF(cx + 3.5, cy))
        if mode == "paint":
            p.drawLine(QPointF(cx, cy - 3.5), QPointF(cx, cy + 3.5))
        p.setPen(QPen(QColor("#0F172A"), 1.1))
        p.drawLine(QPointF(cx - 3.0, cy), QPointF(cx + 3.0, cy))
        if mode == "paint":
            p.drawLine(QPointF(cx, cy - 3.0), QPointF(cx, cy + 3.0))
        p.end()
        return QCursor(pix, int(cx), int(cy))

    def set_region_brush_mode(
        self, region: str, mode: str, size: int = 40, smart: bool = True
    ) -> None:
        self._region_brush_region = str(region or "").lower()
        self._region_brush_mode = str(mode or "").lower()
        self._region_brush_size = max(8, int(size))
        self._region_brush_smart = bool(smart)
        if self._region_brush_region and self._region_brush_mode in ("paint", "erase"):
            self.graphics_view.viewport().setCursor(
                self._make_round_brush_cursor(self._region_brush_size // 2, self._region_brush_mode)
            )
            smart_lbl = "Smart Select" if self._region_brush_smart else "Soft Brush"
            self._show_status(
                f"Region Mask ({self._region_brush_mode.title()} • {smart_lbl} on {self._region_brush_region.title()}) • Drag on photo",
                4000,
            )
        else:
            self._is_painting_region_mask = False
            if not getattr(self, "is_wb_eyedropper_mode", False):
                self.graphics_view.viewport().unsetCursor()

    def clear_region_mask_strokes(self, region: str) -> None:
        reg = str(region or "").lower()
        if reg not in self.current_recipe.region_edits:
            return
        if "mask_strokes" not in self.current_recipe.region_edits[reg]:
            return
        before = self.current_recipe.copy()
        after = self.current_recipe.copy()
        after.region_edits[reg].pop("mask_strokes", None)
        cmd = RecipeUndoCommand(self, before, after, f"Clear {reg.title()} Mask Brush")
        self.current_recipe = after
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)

    def invert_region_mask(self, region: str) -> None:
        reg = str(region or "").lower()
        if not reg or reg == "whole":
            return
        before = self.current_recipe.copy()
        after = self.current_recipe.copy()
        reg_dict = dict(after.region_edits.get(reg, {}))
        strokes = list(reg_dict.get("mask_strokes", []))
        strokes.append({"mode": "invert"})
        reg_dict["mask_strokes"] = strokes
        after.region_edits[reg] = reg_dict
        cmd = RecipeUndoCommand(self, before, after, f"Invert {reg.title()} Mask")
        self.current_recipe = after
        self.undo_stack.push(cmd)
        self._render_current_recipe()
        self.recipe_changed.emit(self.current_recipe)

    def _apply_region_mask_brush_at(self, scene_pos: QPointF, *, cont: bool = False) -> None:
        if (
            self.master_np_rgb is None
            or not self._region_brush_region
            or self._region_brush_mode not in ("paint", "erase")
            or not self._is_scene_pos_on_canvas(scene_pos)
        ):
            return
        mx, my = self._scene_to_master(scene_pos.x(), scene_pos.y())
        h, w = self.master_np_rgb.shape[:2]
        nx = float(np.clip(mx / max(1.0, float(w - 1)), 0.0, 1.0))
        ny = float(np.clip(my / max(1.0, float(h - 1)), 0.0, 1.0))
        nr = float(self._region_brush_size) / max(1.0, float(max(h, w)))
        reg = self._region_brush_region
        rdict = self.current_recipe.region_edits.setdefault(reg, {})
        strokes = rdict.setdefault("mask_strokes", [])
        if cont and strokes:
            last = strokes[-1]
            if (
                last.get("mode") == self._region_brush_mode
                and ((last.get("x", 0.0) - nx) ** 2 + (last.get("y", 0.0) - ny) ** 2) < (nr * 0.15) ** 2
            ):
                return
        strokes.append(
            {
                "x": nx,
                "y": ny,
                "r": nr,
                "mode": self._region_brush_mode,
                "smart": bool(getattr(self, "_region_brush_smart", True)),
                "cont": bool(cont),
            }
        )
        self._render_current_recipe()

    def set_region_mask_preview(self, region: str) -> None:
        self._region_mask_preview = str(region or "")
        self._render_current_recipe()

    def set_region_mask_fill(self, fill: bool) -> None:
        self._region_mask_fill = bool(fill)
        if getattr(self, "_region_mask_preview", ""):
            self._render_current_recipe()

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
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.depth_blur = float(blur)
        self.current_recipe.focal_plane = float(focal_plane)
        self.current_recipe.bokeh_glow = float(glow)
        self.current_recipe.boundary_shift = float(boundary_shift)
        self.current_recipe.boundary_feather = float(boundary_feather)
        self._render_current_recipe()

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
        """Toggles a semi-transparent ruby mask overlay over background pixels to visualize boundary adjustments."""
        self._mask_overlay_preview = bool(enabled)
        self._render_proxy_and_schedule_master()

    def set_depth_relight_parameters(
        self, near: int, far: int, warmth_near: int = 0, warmth_far: int = 0
    ) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.relight_near = float(near)
        self.current_recipe.relight_far = float(far)
        self.current_recipe.warmth_near = float(warmth_near)
        self.current_recipe.warmth_far = float(warmth_far)
        self._render_current_recipe()

    def set_depth_haze_parameters(self, haze: int, haze_warmth: int = 0) -> None:
        if self._recipe_before_slider is None:
            self._recipe_before_slider = self.current_recipe.copy()
        self._is_sliding = True
        self.current_recipe.depth_haze = float(haze)
        self.current_recipe.depth_haze_warmth = float(haze_warmth)
        self._render_current_recipe()

    def set_depth_light_active(self, active: bool) -> None:
        self._depth_light_active = bool(active)
        self._sync_virtual_light_gizmos()

    def set_virtual_light_gizmos_visible(self, visible: bool) -> None:
        self._virtual_light_gizmos_visible = bool(visible)
        if not self._virtual_light_gizmos_visible:
            self._dragging_virtual_light = False
        self._sync_virtual_light_gizmos()
        if hasattr(self, "scene") and self.scene is not None:
            self.scene.update()
        if hasattr(self, "graphics_view") and self.graphics_view is not None and self.graphics_view.viewport() is not None:
            self.graphics_view.viewport().update()

    def set_selected_virtual_light(self, idx: int) -> None:
        self._selected_virtual_light_idx = max(0, int(idx))
        for it in getattr(self, "_virtual_light_gizmo_items", []):
            it.set_selected(it.light_index == self._selected_virtual_light_idx)

    def set_virtual_lights_parameters(
        self,
        ambient_dim: int,
        virtual_lights: list[dict],
        commit: bool = False,
    ) -> None:
        lights_copy = [dict(lt) for lt in (virtual_lights or [])[:3]]
        if commit:
            before = self.current_recipe.copy()
            new_rec = self.current_recipe.copy()
            new_rec.relight_ambient_dim = float(ambient_dim)
            new_rec.virtual_lights = lights_copy
            if new_rec != before:
                cmd = RecipeUndoCommand(self, before, new_rec, "Virtual Light Studio")
                self.undo_stack.push(cmd)
            self.current_recipe = new_rec
            self._render_proxy_and_schedule_master()
            self.recipe_changed.emit(self.current_recipe)
        else:
            if self._recipe_before_slider is None:
                self._recipe_before_slider = self.current_recipe.copy()
            self._is_sliding = True
            self.current_recipe.relight_ambient_dim = float(ambient_dim)
            self.current_recipe.virtual_lights = lights_copy
            self._render_current_recipe()
        self._sync_virtual_light_gizmos()

    def _clear_virtual_light_gizmos(self) -> None:
        for it in getattr(self, "_virtual_light_gizmo_items", []):
            try:
                it.prepareGeometryChange()
                it.setVisible(False)
                if it.scene() is self.scene:
                    self.scene.removeItem(it)
            except Exception:
                pass
        self._virtual_light_gizmo_items = []
        self._active_gizmo_drag = None
        self._dragging_virtual_light = False
        if hasattr(self, "scene") and self.scene is not None:
            self.scene.update()
        if hasattr(self, "graphics_view") and self.graphics_view is not None and self.graphics_view.viewport() is not None:
            self.graphics_view.viewport().update()

    def _on_gizmo_press(self, idx: int, _part: str) -> None:
        self._dragging_virtual_light = True
        self._selected_virtual_light_idx = int(idx)
        self.begin_slider_adjustment()
        for it in getattr(self, "_virtual_light_gizmo_items", []):
            it.set_selected(it.light_index == self._selected_virtual_light_idx)
        self.virtual_lights_canvas_changed.emit(
            [dict(lt) for lt in self.current_recipe.virtual_lights],
            self._selected_virtual_light_idx,
        )

    def _on_gizmo_move(self, idx: int, part: str, nx: float, ny: float) -> None:
        lights = [dict(lt) for lt in self.current_recipe.virtual_lights]
        if 0 <= idx < len(lights):
            if part == "aim":
                lights[idx]["aim_x"] = float(nx)
                lights[idx]["aim_y"] = float(ny)
            else:
                lights[idx]["x"] = float(nx)
                lights[idx]["y"] = float(ny)
            self.current_recipe.virtual_lights = lights
            self._render_current_recipe()
            self.virtual_lights_canvas_changed.emit(
                [dict(lt) for lt in lights],
                self._selected_virtual_light_idx,
            )

    def _on_gizmo_release(self, _idx: int) -> None:
        self._dragging_virtual_light = False
        self.commit_slider_adjustment("Move Virtual Light")

    def _sync_virtual_light_gizmos(self) -> None:
        if getattr(self, "_dragging_virtual_light", False):
            return
        should_show = (
            getattr(self, "_depth_light_active", False)
            and getattr(self, "_virtual_light_gizmos_visible", True)
            and not getattr(self, "_is_comparing", False)
            and not self.current_is_video
            and self.master_np_rgb is not None
            and not getattr(self, "is_crop_mode", False)
            and not getattr(self, "is_retouch_mode", False)
            and not getattr(self, "is_red_eye_mode", False)
            and not getattr(self, "is_markup_mode", False)
        )
        if not should_show:
            self._clear_virtual_light_gizmos()
            return

        lights = list(getattr(self.current_recipe, "virtual_lights", []) or [])
        if not lights:
            self._clear_virtual_light_gizmos()
            return

        mh, mw = self.master_np_rgb.shape[:2]
        crop_rect = getattr(self.current_recipe, "crop_rect", None)
        sel_idx = max(0, min(len(lights) - 1, getattr(self, "_selected_virtual_light_idx", 0)))
        self._selected_virtual_light_idx = sel_idx

        existing = getattr(self, "_virtual_light_gizmo_items", [])
        target_slice = lights[:3]
        if (
            len(existing) == len(target_slice)
            and all(
                it._master_w == mw and it._master_h == mh and it._crop_rect == crop_rect and it.scene() is self.scene
                for it in existing
            )
        ):
            for idx, (it, lt) in enumerate(zip(existing, target_slice)):
                it.prepareGeometryChange()
                it.light_dict = dict(lt)
                it.set_selected(idx == sel_idx)
            return

        self._clear_virtual_light_gizmos()
        for idx, lt in enumerate(target_slice):
            item = _VirtualLightGizmoItem(
                light_index=idx,
                light_dict=lt,
                master_wh=(mw, mh),
                crop_rect=crop_rect,
                selected=(idx == sel_idx),
                on_press=self._on_gizmo_press,
                on_move=self._on_gizmo_move,
                on_release=self._on_gizmo_release,
            )
            self.scene.addItem(item)
            self._virtual_light_gizmo_items.append(item)
        if hasattr(self, "scene") and self.scene is not None:
            self.scene.update()
        if hasattr(self, "graphics_view") and self.graphics_view is not None and self.graphics_view.viewport() is not None:
            self.graphics_view.viewport().update()

    def clear_relight_only(self) -> None:
        """Resets 3D Relight controls and virtual lights while preserving Bokeh, Cutout, and Haze."""
        before = self.current_recipe.copy()
        new_rec = self.current_recipe.copy()
        new_rec.relight_near = 0.0
        new_rec.relight_far = 0.0
        new_rec.warmth_near = 0.0
        new_rec.warmth_far = 0.0
        new_rec.relight_ambient_dim = 0.0
        new_rec.virtual_lights = []
        if new_rec != before:
            cmd = RecipeUndoCommand(self, before, new_rec, "Clear 3D Relight")
            self.undo_stack.push(cmd)
        self.current_recipe = new_rec
        self._render_current_recipe()
        self._sync_virtual_light_gizmos()
        self.recipe_changed.emit(self.current_recipe)

    def reset_depth_light(self) -> None:
        before = self.current_recipe.copy()
        new_rec = self.current_recipe.copy()
        new_rec.depth_blur = 0.0
        new_rec.focal_plane = 0.0
        new_rec.bokeh_glow = 0.0
        new_rec.boundary_shift = 0.0
        new_rec.boundary_feather = 0.0
        new_rec.relight_near = 0.0
        new_rec.relight_far = 0.0
        new_rec.warmth_near = 0.0
        new_rec.warmth_far = 0.0
        new_rec.relight_ambient_dim = 0.0
        new_rec.virtual_lights = []
        new_rec.depth_haze = 0.0
        new_rec.depth_haze_warmth = 0.0
        pre_rgb = getattr(self, "_pre_cutout_rgb", None)
        pre_alpha = getattr(self, "_pre_cutout_alpha", None)
        if pre_rgb is not None and self.master_np_rgb is not None:
            cur_rgb = self.master_np_rgb.copy()
            cur_alpha = self.master_alpha.copy() if self.master_alpha is not None else None
            restored_rgb = pre_rgb.copy()
            restored_alpha = pre_alpha.copy() if pre_alpha is not None else None
            self.undo_stack.beginMacro("Reset Depth & Light")
            self.master_np_rgb = restored_rgb
            self.master_alpha = restored_alpha
            self._pre_cutout_rgb = None
            self._pre_cutout_alpha = None
            self.undo_stack.push(
                _AlphaCutoutUndoCommand(
                    self, cur_rgb, cur_alpha, restored_rgb, restored_alpha, "Reset Background Cutout"
                )
            )
            self.undo_stack.push(RecipeUndoCommand(self, before, new_rec, "Reset Depth & Light"))
            self.undo_stack.endMacro()
            self.current_recipe = new_rec
            self._update_display_proxy()
            self._render_current_recipe()
            self.update_revert_state()
        else:
            cmd = RecipeUndoCommand(self, before, new_rec, "Reset Depth & Light")
            self.undo_stack.push(cmd)
            self.current_recipe = new_rec
            self._render_current_recipe()
        self._sync_virtual_light_gizmos()
        self.recipe_changed.emit(self.current_recipe)
    def copy_subject_to_clipboard(self) -> bool:
        """
        Extracts the foreground subject with a transparent background (RGBA) using DepthAndMatteEngine
        (respecting current boundary_shift & boundary_feather) and copies it to the system clipboard.
        """
        if self.master_np_rgb is None or self.current_is_video:
            return False
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QMimeData
        from src.imaging.creative_effects import extract_subject_cutout_rgba
        rendered_rgb = render_adjusted_image(
            self.master_np_rgb, self.current_recipe, media_id=self.current_media_id
        )
        rgba, _ = extract_subject_cutout_rgba(
            rendered_rgb,
            boundary_shift=getattr(self.current_recipe, "boundary_shift", 0.0),
            boundary_feather=getattr(self.current_recipe, "boundary_feather", 0.0),
            media_id=self.current_media_id,
        )
        rgba_c = np.ascontiguousarray(rgba)
        h, w = rgba_c.shape[:2]
        qimg = QImage(rgba_c.data, w, h, 4 * w, QImage.Format_RGBA8888). convertToFormat(
            QImage.Format_ARGB32
        )
        self._last_copied_subject_qimage = qimg

        mime = QMimeData()
        mime.setImageData(qimg)
        ba = QByteArray()
        buf = QBuffer(ba)
        if buf.open(QIODevice.WriteOnly):
            qimg.save(buf, "PNG")
            buf.close()
            mime.setData("image/png", ba)
            mime.setData("PNG", ba)
        QApplication.clipboard().setMimeData(mime)
        self._show_status("Copied subject cutout (transparent RGBA) to clipboard", 4000)
        return True

    def remove_background_cutout(self) -> bool:
        """
        Removes the background from the current photo in-place using DepthAndMatteEngine,
        updating master_alpha (and edge-decontaminated master_np_rgb) with full Undo/Redo support.
        """
        if self.master_np_rgb is None or self.current_is_video:
            return False
        from src.imaging.creative_effects import extract_subject_cutout_rgba
        before_rgb = self.master_np_rgb.copy()
        before_alpha = self.master_alpha.copy() if self.master_alpha is not None else None
        if getattr(self, "_pre_cutout_rgb", None) is None:
            self._pre_cutout_rgb = before_rgb.copy()
            self._pre_cutout_alpha = before_alpha.copy() if before_alpha is not None else None

        rgba, subj_alpha = extract_subject_cutout_rgba(
            self.master_np_rgb,
            boundary_shift=getattr(self.current_recipe, "boundary_shift", 0.0),
            boundary_feather=getattr(self.current_recipe, "boundary_feather", 0.0),
            media_id=self.current_media_id,
        )
        clean_rgb = np.ascontiguousarray(rgba[:, :, :3])
        if before_alpha is not None and before_alpha.shape == subj_alpha.shape:
            combined_alpha = np.minimum(before_alpha, subj_alpha)
        else:
            combined_alpha = subj_alpha

        self.master_np_rgb = clean_rgb
        self.master_alpha = combined_alpha
        self._has_destructive_pixel_edits = True
        cmd = _AlphaCutoutUndoCommand(
            self, before_rgb, before_alpha, clean_rgb, combined_alpha, "Remove Background"
        )
        self.undo_stack.push(cmd)
        self._update_display_proxy()
        self._render_current_recipe()
        self.update_revert_state()
        self._show_status(
            "Background removed • Save as Copy (PNG, WebP, AVIF, or JXL) to keep transparency",
            5000,
        )
        return True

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
        self.current_recipe.straighten_ai_fill = bool(
            hasattr(self, "chk_straighten_ai_fill") and self.chk_straighten_ai_fill.isChecked()
        )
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
        self.current_recipe.straighten_ai_fill = bool(
            hasattr(self, "chk_straighten_ai_fill") and self.chk_straighten_ai_fill.isChecked()
        )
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
        """Handles Escape in Single Image View: cancels active sub-modes/tools first, then returns to gallery."""
        import time
        now = time.monotonic()
        if (now - getattr(self, "_last_esc_consumed_time", 0.0)) < 0.35:
            return True

        if getattr(self, "is_face_tag_mode", False):
            self.stop_face_tagging_mode()
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "_inline_text_input", None) is not None:
            self._cancel_inline_text()
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "_magnify_source_pt", None) is not None:
            self._magnify_source_pt = None
            self._last_esc_consumed_time = now
            self._cleanup_magnify_preview()
            self._show_status("Magnify callout cancelled", 2000)
            return True
        if getattr(self, "_active_movable_element", None) is not None:
            self._undo_markup()
            self._last_esc_consumed_time = now
            self._show_status("Markup cancelled", 2000)
            return True
        if getattr(self, "_markup_active", False):
            self._cleanup_markup_temp_items()
            self._markup_step_counter = 1
            self._markup_active = False
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "_retouch_active", False):
            self._clear_retouch_overlay()
            self._retouch_active = False
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "_red_eye_active", False):
            self._clear_retouch_overlay()
            self._red_eye_active = False
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "is_wb_eyedropper_mode", False):
            self.set_wb_eyedropper_mode(False)
            self.wb_eyedropper_finished.emit()
            self._last_esc_consumed_time = now
            return True
        if self.is_crop_mode:
            self.set_crop_mode(False)
            self._last_esc_consumed_time = now
            return True
        if self.is_retouch_mode or self.is_red_eye_mode:
            self._close_spot_fix_toolbar()
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "is_markup_mode", False):
            self.set_markup_mode(False)
            self._last_esc_consumed_time = now
            return True
        if getattr(self, "is_face_adjust_mode", False):
            self.stop_face_adjust_mode()
            self._last_esc_consumed_time = now
            return True
        self._last_esc_consumed_time = now
        self.request_close()
        return True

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
        """Reveals all face boxes and badges temporarily (e.g. after rescan or tag someone mode)."""
        if self.is_in_edit_mode():
            return
        for item in getattr(self, "_face_overlay_items", []):
            if not isinstance(item, _FaceHoverRegionItem):
                item.setVisible(True)
        if not hasattr(self, "_temp_faces_timer"):
            self._temp_faces_timer = QTimer(self)
            self._temp_faces_timer.setSingleShot(True)
            self._temp_faces_timer.timeout.connect(self._hide_temp_face_overlays)
        self._temp_faces_timer.start(duration_ms)

    def _hide_temp_face_overlays(self) -> None:
        if self.is_in_edit_mode():
            return
        if getattr(self, "is_face_tag_mode", False) or getattr(self, "is_face_adjust_mode", False):
            return
        popup = getattr(self, "_inline_name_popup", None)
        if popup is not None and popup.isVisible():
            return
        for item in getattr(self, "_face_overlay_items", []):
            if not isinstance(item, _FaceHoverRegionItem):
                fid = item.data(1)
                pid = item.data(0)
                is_highlighted = (
                    (pid is not None and getattr(self, "_highlighted_person_id", None) == pid)
                    or (fid is not None and getattr(self, "_highlighted_region_id", None) == fid)
                )
                if not is_highlighted:
                    item.setVisible(False)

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
        """
        Converts the current face target box (or drawn crop rectangle) on a static image
        into normalized [0..1] MP:RegionInfo coordinates and emits face_region_tagged.
        """
        if self.current_is_video or self.current_pil_image is None or self.current_media_id is None:
            return False

        rect: QRectF | None = None
        if self._face_target_item is not None:
            rect = self._face_target_item.rect()
        else:
            rect = self.scene.get_crop_rect()

        if rect is None or rect.width() < 4 or rect.height() < 4:
            return False

        w, h = self.current_pil_image.size
        if w <= 0 or h <= 0:
            return False

        if person_name is None:
            name, ok = QInputDialog.getText(self, "Tag a Person", "Enter person's name:")
            if not ok or not name.strip():
                return False
            person_name = name.strip()

        rx = max(0.0, min(1.0, rect.left() / w))
        ry = max(0.0, min(1.0, rect.top() / h))
        rw = max(0.0, min(1.0 - rx, rect.width() / w))
        rh = max(0.0, min(1.0 - ry, rect.height() / h))

        replace_pid = self._face_tag_replace_person_id
        self.stop_face_tagging_mode()
        self.scene.clear_crop_rect()

        if replace_pid is not None:
            mw = getattr(self, "main_window", None) or self.window()
            repo = getattr(mw, "repo", None)
            if repo is not None and hasattr(repo, "remove_person_from_media"):
                try:
                    repo.remove_person_from_media(int(self.current_media_id), int(replace_pid))
                except Exception:
                    pass

        self.face_region_tagged.emit(int(self.current_media_id), person_name, rx, ry, rw, rh)
        return True

    def show_face_region_context_menu(
        self, screen_pos: QPoint, region_data: dict, person_id: int | None
    ) -> QMenu:
        return _face_ctrl.show_face_region_context_menu(self, screen_pos, region_data, person_id)

    def _on_face_region_dismiss(self, face_id: int) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if hasattr(mw, "_on_dismiss_face_requested"):
            mw._on_dismiss_face_requested(face_id)
        elif hasattr(mw, "catalog_repo") and self.current_media_id is not None:
            mw.catalog_repo.dismiss_face_region(face_id)
            detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
            self.render_face_regions(detail.get("face_regions") or detail.get("people", []))
        if hasattr(mw, "invalidate_face_crop_ui") and self.current_media_id is not None:
            mw.invalidate_face_crop_ui(media_id=int(self.current_media_id))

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
        mw = getattr(self, "main_window", None) or self.window()
        if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
            return
        fid = int(face_id or region_data.get("face_id") or region_data.get("region_id") or 0)
        if not fid and person_id is not None:
            row = mw.catalog_repo.engine.catalog_conn().execute(
                "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
                (int(self.current_media_id), int(person_id), int(person_id)),
            ).fetchone()
            if row:
                fid = int(row["id"])

        people_rows = mw.catalog_repo.get_people_list()
        tagged_rows = mw.catalog_repo.engine.catalog_conn().execute(
            "SELECT DISTINCT person_id FROM media_people WHERE media_id = ? AND state = 1 AND person_id IS NOT NULL;",
            (int(self.current_media_id),),
        ).fetchall()
        already_tagged = {int(r["person_id"]) for r in tagged_rows if int(r["person_id"]) != int(person_id or 0)}
        new_name, new_pid = TagSomeoneDialog.prompt(
            people_rows, self, pos=screen_pos, title="Tag someone", already_tagged_ids=already_tagged
        )
        if not new_name or not new_name.strip():
            return
        new_name_clean = new_name.strip()
        if new_pid is None or new_pid < 0:
            new_pid = mw.catalog_repo.upsert_person(new_name_clean)
        rx = float(region_data.get("rect_x") or 0.0)
        ry = float(region_data.get("rect_y") or 0.0)
        rw = float(region_data.get("rect_w") or 0.0)
        rh = float(region_data.get("rect_h") or 0.0)
        rect = (rx, ry, rw, rh) if rw > 0 and rh > 0 else None
        if fid > 0:
            mw.catalog_repo.assign_person_to_face(fid, new_pid)
        else:
            if person_id:
                mw.catalog_repo.remove_person_tag(int(self.current_media_id), int(person_id))
            mw.catalog_repo.assign_person(int(self.current_media_id), new_name_clean, rect)
        if hasattr(mw, "invalidate_face_crop_ui"):
            affected_pids = [int(p) for p in (person_id, new_pid) if p is not None and int(p) > 0]
            mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=affected_pids)
        mw.refresh_navigation_and_autocomplete()
        detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
        self.render_face_regions(detail.get("people", []))
        summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
        mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
        mw.lbl_sync_status.setText(f"✓ Retagged face to '{new_name_clean}'")
        for it in getattr(self, "_face_overlay_items", []):
            if it.data(1) == fid:
                it.setVisible(True)

    def _on_face_region_not_this_person(self, region_data: dict, person_id: int, face_id: int) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
            return
        fid = int(face_id or region_data.get("face_id") or region_data.get("region_id") or 0)
        if not fid and person_id is not None:
            row = mw.catalog_repo.engine.catalog_conn().execute(
                "SELECT id FROM media_people WHERE media_id = ? AND (person_id = ? OR suggested_person_id = ?) LIMIT 1;",
                (int(self.current_media_id), int(person_id), int(person_id)),
            ).fetchone()
            if row:
                fid = int(row["id"])
        if fid > 0:
            mw.catalog_repo.unassign_face_person(fid, person_id)
        else:
            mw.catalog_repo.remove_person_tag(int(self.current_media_id), person_id)
        if hasattr(mw, "invalidate_face_crop_ui"):
            pids = [int(person_id)] if person_id else []
            mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=pids)
        mw.refresh_navigation_and_autocomplete()
        detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
        self.render_face_regions(detail.get("people", []))
        summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
        mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
        mw.lbl_sync_status.setText("✓ Removed person from face (box kept as 'Who is this?')")
        # Ensure the unassigned face box and 'Who is this?' badge stay visible:
        for it in getattr(self, "_face_overlay_items", []):
            if it.data(1) == fid:
                it.setVisible(True)

    def _on_face_region_not_a_face(self, region_data: dict, person_id: int | None, face_id: int) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
            return
        if face_id > 0:
            mw.catalog_repo.mark_not_a_face(face_id)
            if person_id:
                with mw.catalog_repo.engine.write_lock:
                    conn = mw.catalog_repo.engine.catalog_conn()
                    conn.execute(
                        """
                        UPDATE people
                        SET confirmed_count = (
                            SELECT COUNT(*) FROM media_people WHERE person_id = people.id AND state = 1
                        )
                        WHERE id = ?;
                        """,
                        (person_id,),
                    )
                    conn.commit()
        if hasattr(mw, "invalidate_face_crop_ui"):
            pids = [int(person_id)] if person_id else []
            mw.invalidate_face_crop_ui(media_id=int(self.current_media_id), person_ids=pids)
        mw.refresh_navigation_and_autocomplete()
        detail = mw.catalog_repo.get_media_detail(int(self.current_media_id))
        self.render_face_regions(detail.get("people", []))
        summary = mw.catalog_repo.get_selection_summary([int(self.current_media_id)])
        mw.right_tag_dock.bind_selection([int(self.current_media_id)], summary)
        mw.lbl_sync_status.setText("✓ Marked region as 'Not a face'")

    def _on_face_region_set_display_pic(self, person_id: int, face_id: int) -> None:
        mw = getattr(self, "main_window", None) or self.window()
        if not hasattr(mw, "catalog_repo") or self.current_media_id is None:
            return
        mw._on_face_crop_set_display_pic(int(self.current_media_id), int(person_id), face_id=face_id)

    # -------------------------------------------------------------------------
    # Video Playback Controls & Keyboard Shortcuts
    # -------------------------------------------------------------------------
    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlayingState:
            self.btn_play_pause.setIcon(make_wlpg_icon("pause", 16))
            self.btn_play_pause.setToolTip("Pause (Space)")
        else:
            self.btn_play_pause.setIcon(make_wlpg_icon("play", 16))
            self.btn_play_pause.setToolTip("Play (Space)")
            if state == QMediaPlayer.StoppedState and getattr(self, "_is_playing_live_motion", False):
                self._is_playing_live_motion = False
                self.media_stack.setCurrentIndex(0)
                self._update_filmstrip_toggle()

    def toggle_video_playback(self) -> None:
        toggle_viewer_video_playback(self)

    def stop_video_playback(self) -> None:
        self.release_video_source()

    def seek_video_relative(self, delta_ms: int) -> bool:
        """Skips video playback position backward or forward by delta_ms milliseconds."""
        if not getattr(self, "current_is_video", False):
            return False
        mp = self.media_player
        if mp is None:
            mp = self._ensure_media_player()
        if mp is None:
            return False
        cur = int(mp.position())
        dur = int(mp.duration())
        target = max(0, cur + int(delta_ms))
        if dur > 0:
            target = min(dur, target)
        mp.setPosition(target)
        self._on_video_position_changed(target)
        return True

    def _on_volume_changed(self, val: int) -> None:
        vol = max(0.0, min(1.0, val / 100.0))
        if self.audio_output is not None:
            self.audio_output.setVolume(vol)
        is_muted = bool(self.audio_output.isMuted()) if self.audio_output is not None else False
        if val == 0 or is_muted:
            self.btn_volume.setIcon(make_wlpg_icon("volume_mute", 14))
        elif val < 50:
            self.btn_volume.setIcon(make_wlpg_icon("volume_low", 14))
        else:
            self.btn_volume.setIcon(make_wlpg_icon("volume", 14))

    def _toggle_mute(self) -> None:
        self._ensure_media_player()
        is_muted = not self.audio_output.isMuted()
        self.audio_output.setMuted(is_muted)
        if is_muted:
            self.btn_volume.setIcon(make_wlpg_icon("volume_mute", 14))
        else:
            val = self.slider_volume.value()
            if val < 50:
                self.btn_volume.setIcon(make_wlpg_icon("volume_low", 14))
            else:
                self.btn_volume.setIcon(make_wlpg_icon("volume", 14))

    def save_current_video_frame(self) -> Path | None:
        """Capture the current video playback frame as a JPEG photo in the same folder and index it."""
        if not self.current_file_path or not Path(self.current_file_path).is_file():
            return None
        from PIL import Image
        from src.imaging.video_frame_capture import capture_video_still_frame

        pos_ms = int(self.media_player.position()) if self.media_player is not None else 0

        # Optional fallback QImage from active Qt videoSink in case OpenCV cannot decode a codec
        fallback_pil = None
        try:
            sink = self.video_widget.videoSink() if hasattr(self, "video_widget") else None
            if sink is not None:
                vf = sink.videoFrame()
                if vf.isValid():
                    qimg = vf.toImage().convertToFormat(QImage.Format_RGB888)
                    if not qimg.isNull():
                        bpl = qimg.bytesPerLine()
                        raw = bytes(qimg.bits())
                        fallback_pil = Image.frombytes("RGB", (qimg.width(), qimg.height()), raw, "raw", "RGB", bpl, 1)
        except Exception:
            fallback_pil = None

        mw = getattr(self, "main_window", None) or self.window()
        repo = getattr(mw, "catalog_repo", None)
        det = None
        if repo is not None and self.current_media_id is not None:
            try:
                det = repo.get_media_detail(int(self.current_media_id))
            except Exception:
                det = None

        base_dt = det.get("date_taken") if det else None
        lat = det.get("lat") if det else None
        lon = det.get("lon") if det else None

        res = capture_video_still_frame(
            Path(self.current_file_path),
            pos_ms,
            fallback_rgb_image=fallback_pil,
            base_date_taken=base_dt,
            lat=lat,
            lon=lon,
        )
        if res is None:
            if hasattr(mw, "show_status_message"):
                mw.show_status_message("Could not capture still frame from this video", 3500)
            return None

        saved_path, w, h, eff_dt = res
        if repo is not None:
            try:
                st = saved_path.stat()
                folder_id = int(det["folder_id"]) if det and det.get("folder_id") is not None else repo.upsert_folder(
                    str(saved_path.parent), saved_path.parent.name, None, int(st.st_mtime)
                )
                new_ids = repo.bulk_upsert_media(
                    [
                        {
                            "folder_id": folder_id,
                            "filename": saved_path.name,
                            "ext": "jpg",
                            "size": int(st.st_size),
                            "mtime": int(st.st_mtime),
                            "date_taken": eff_dt,
                            "width": w,
                            "height": h,
                            "is_video": 0,
                            "lat": lat,
                            "lon": lon,
                            "location_name": det.get("location_name") if det else None,
                            "location_country": det.get("location_country") if det else None,
                            "location_state": det.get("location_state") if det else None,
                            "location_city": det.get("location_city") if det else None,
                        }
                    ]
                )
                if new_ids and hasattr(mw, "rebuild_and_run_query"):
                    mw.rebuild_and_run_query(preserve_selection=True)
                if hasattr(mw, "refresh_navigation_and_autocomplete"):
                    mw.refresh_navigation_and_autocomplete({"dates", "places"} if (lat is not None and lon is not None) else {"dates"})
            except Exception as exc:
                logger.warning("Failed to catalog saved still frame %s: %s", saved_path, exc)

        if hasattr(mw, "show_status_message"):
            mw.show_status_message(f"✓ Saved still frame: {saved_path.name}", 4000)
        return saved_path

    def _show_video_context_menu(self, pos: QPoint) -> QMenu:
        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        is_playing = (
            self.media_player is not None
            and self.media_player.playbackState() == QMediaPlayer.PlayingState
        )
        act_toggle = menu.addAction(
            make_wlpg_icon("pause" if is_playing else "play", 16),
            "Pause" if is_playing else "Play",
        )
        bold_font = QFont(act_toggle.font())
        bold_font.setBold(True)
        act_toggle.setFont(bold_font)
        act_toggle.triggered.connect(self.toggle_video_playback)

        act_stop = menu.addAction(make_wlpg_icon("stop", 16), "Stop")
        act_stop.triggered.connect(self.stop_video_playback)

        is_muted = bool(self.audio_output.isMuted()) if self.audio_output is not None else False
        act_mute = menu.addAction(
            make_wlpg_icon("volume" if is_muted else "volume_mute", 16),
            "Unmute" if is_muted else "Mute",
        )
        act_mute.triggered.connect(self._toggle_mute)

        menu.addSeparator()

        main_win = self.window()
        is_immersive = bool(getattr(main_win, "_is_immersive_mode", False))
        act_immersive = menu.addAction(
            make_wlpg_icon("actual_size", 16),
            "Exit immersive mode\tF4" if is_immersive else "Immersive mode\tF4",
        )
        if hasattr(main_win, "toggle_immersive_viewer_mode"):
            act_immersive.triggered.connect(main_win.toggle_immersive_viewer_mode)

        act_filmstrip = menu.addAction(
            make_wlpg_icon("filmstrip", 16),
            "Show filmstrip\tCtrl+Shift+F",
        )
        act_filmstrip.setCheckable(True)
        act_filmstrip.setChecked(bool(getattr(main_win, "_filmstrip_viewer_enabled", False)))
        act_filmstrip.triggered.connect(self._on_filmstrip_toggle_clicked)

        act_save_frame = menu.addAction(make_wlpg_icon("camera", 16), "Save still frame as photo")
        act_save_frame.triggered.connect(self.save_current_video_frame)

        menu.addSeparator()

        mid = self.current_media_id

        open_with_menu = menu.addMenu(make_wlpg_icon("open_with", 16), "Open with")
        open_with_menu.setFont(QFont("Segoe UI", 9))
        act_default = open_with_menu.addAction("System default player")
        act_choose = open_with_menu.addAction("Choose another app...")
        
        def _on_open_default() -> None:
            if hasattr(main_win, "open_with_app_for_media") and mid is not None:
                main_win.open_with_app_for_media(mid, "default")
            elif self.current_file_path:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current_file_path)))

        def _on_open_choose() -> None:
            if hasattr(main_win, "open_with_app_for_media") and mid is not None:
                main_win.open_with_app_for_media(mid, "choose")
            elif self.current_file_path:
                import sys
                if sys.platform == "win32":
                    import ctypes
                    ctypes.windll.shell32.OpenAs_RunDLLW(0, 0, str(Path(self.current_file_path).resolve()), 1)

        act_default.triggered.connect(_on_open_default)
        act_choose.triggered.connect(_on_open_choose)

        from src.ui.gallery_navigation_helper import add_go_to_folder_action, open_file_location_or_fallback

        act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
        act_loc.triggered.connect(lambda: open_file_location_or_fallback(main_win, mid, self.current_file_path))
        add_go_to_folder_action(menu, main_win, mid, make_wlpg_icon)

        scan_menu = menu.addMenu(make_wlpg_icon("text_search", 16), "Scan")
        menu._ai_scan_menu = scan_menu
        scan_menu.setFont(QFont("Segoe UI", 9))
        act_reload_meta = scan_menu.addAction(make_wlpg_icon("refresh", 16), "Reload metadata from file")
        if hasattr(main_win, "reload_metadata_for_selection") and mid is not None:
            act_reload_meta.triggered.connect(
                lambda checked=False, m=mid: main_win.reload_metadata_for_selection([m])
            )

        menu.addSeparator()

        act_copy = menu.addAction(make_wlpg_icon("copy", 16), "Copy")
        act_copy.setShortcut("Ctrl+C")
        if hasattr(main_win, "copy_selection_to_clipboard"):
            act_copy.triggered.connect(main_win.copy_selection_to_clipboard)

        act_del = menu.addAction(make_wlpg_icon("delete", 16), "Delete")
        act_del.setShortcut("Del")
        if hasattr(main_win, "delete_selection_to_recycle_bin"):
            act_del.triggered.connect(main_win.delete_selection_to_recycle_bin)

        menu.addSeparator()

        act_prop = menu.addAction(make_wlpg_icon("options", 16), "Properties")
        act_prop.setShortcut("Alt+Enter")
        def _on_prop() -> None:
            if hasattr(main_win, "open_file_properties") and self.current_media_id is not None:
                main_win.open_file_properties(self.current_media_id)
            elif hasattr(main_win, "toggle_right_pane"):
                main_win.toggle_right_pane("info")
        act_prop.triggered.connect(_on_prop)

        _mw_ref = self.window()
        if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
            _mw_ref.ribbon._apply_menu_polish(menu)
        if not getattr(self, "_suppress_menu_exec", False):
            menu.exec(self.video_widget.mapToGlobal(pos))
        return menu

    def _on_video_position_changed(self, pos_ms: int) -> None:
        self.slider_position.blockSignals(True)
        self.slider_position.setValue(pos_ms)
        self.slider_position.blockSignals(False)
        dur_ms = max(0, self.media_player.duration()) if self.media_player is not None else 0
        self.lbl_video_time.setText(
            f"{pos_ms // 60000:02d}:{(pos_ms // 1000) % 60:02d} / "
            f"{dur_ms // 60000:02d}:{(dur_ms // 1000) % 60:02d}"
        )

    def _on_video_duration_changed(self, dur_ms: int) -> None:
        self.slider_position.setRange(0, max(1, dur_ms))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # Application-level Hold-Alt temporary Select handler (only active in Markup mode)
        try:
            gv_vp = self.graphics_view.viewport() if self.graphics_view is not None else None
        except RuntimeError:
            return False
        own_watched = (
            self,
            self.graphics_view,
            gv_vp,
            getattr(self, "video_widget", None),
            getattr(self, "video_container", None),
            getattr(self, "slider_position", None),
            getattr(self, "slider_crop_straighten", None),
            getattr(self, "lbl_crop_straighten", None),
        )
        if watched not in own_watched:
            if getattr(self, "is_markup_mode", False) and QApplication.activeModalWidget() is None:
                et = event.type()
                if et == QEvent.KeyPress and isinstance(event, QKeyEvent) and event.key() == Qt.Key_Alt:
                    if not isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit)):
                        if not getattr(self, "_markup_alt_select_active", False):
                            self._markup_alt_select_active = True
                            self._update_markup_cursor()
                        event.accept()
                        return True
                elif et == QEvent.KeyRelease and isinstance(event, QKeyEvent) and event.key() == Qt.Key_Alt:
                    if getattr(self, "_markup_alt_select_active", False):
                        self._markup_alt_select_active = False
                        self._update_markup_cursor()
                    event.accept()
                    return True
                elif et == QEvent.WindowDeactivate and getattr(self, "_markup_alt_select_active", False):
                    self._markup_alt_select_active = False
                    self._update_markup_cursor()
            return False

        # Intercept graphics_view viewport mouse events for Retouch and Red Eye
        if watched in (self.graphics_view, self.graphics_view.viewport()):
            if watched is self.graphics_view.viewport() and event.type() == QEvent.Resize:
                self._update_cull_hud()
                self._update_zoom_minimap()
                self._update_live_badge()
                self._update_filmstrip_toggle()
                if hasattr(self, "_split_curtain_overlay"):
                    self._split_curtain_overlay.sync_geometry_and_update()
            if (
                watched is self.graphics_view.viewport()
                and hasattr(self, "_split_curtain_overlay")
                and self._split_curtain_overlay.is_active()
                and not getattr(self, "is_retouch_mode", False)
                and not getattr(self, "is_red_eye_mode", False)
                and not getattr(self, "is_markup_mode", False)
                and not getattr(self, "is_face_tag_mode", False)
                and self._split_curtain_overlay.handle_viewport_event(event)
            ):
                return True
            if event.type() == QEvent.Wheel:
                if getattr(self, "is_markup_mode", False):
                    tool = getattr(self.markup_toolbar, "active_tool", "pen")
                    if tool in ("magnify", "magnifier"):
                        delta = event.angleDelta().y()
                        cur_zoom = getattr(self.markup_toolbar, "magnifier_zoom", 2.5)
                        if delta > 0:
                            new_zoom = min(5.0, round(cur_zoom + 0.5, 1))
                        elif delta < 0:
                            new_zoom = max(1.2, round(cur_zoom - 0.5, 1))
                        else:
                            new_zoom = cur_zoom
                        if new_zoom != cur_zoom:
                            self.markup_toolbar.set_magnifier_zoom(new_zoom)
                        event.accept()
                        return True
                res = super().eventFilter(watched, event)
                if getattr(self, "is_markup_mode", False):
                    self._update_markup_cursor()
                elif getattr(self, "is_retouch_mode", False) or getattr(self, "is_red_eye_mode", False):
                    self._update_retouch_cursor()
                return res

            if self.is_face_tag_mode and self._face_target_item is not None:
                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    item_rect = self._face_target_item.rect().adjusted(-14, -14, 14, 14)
                    if not item_rect.contains(sp) and self.current_pil_image is not None:
                        w, h = self.current_pil_image.size
                        cur_r = self._face_target_item.rect()
                        nw, nh = cur_r.width(), cur_r.height()
                        nx = max(0.0, min(w - nw, sp.x() - nw * 0.5))
                        ny = max(0.0, min(h - nh, sp.y() - nh * 0.5))
                        self._face_target_item.setRect(QRectF(nx, ny, nw, nh))
                        self._tag_someone_popup.focus_input()
                        return True
            if (
                getattr(self, "_depth_light_active", False)
                and getattr(self, "_virtual_light_gizmo_items", None)
                and not getattr(self, "is_crop_mode", False)
                and not getattr(self, "is_retouch_mode", False)
                and not getattr(self, "is_red_eye_mode", False)
                and not getattr(self, "is_markup_mode", False)
            ):
                if (
                    getattr(self, "_active_gizmo_drag", None) is not None
                    and event.type() == QEvent.MouseMove
                ):
                    g_item, part = self._active_gizmo_drag
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    nx, ny = g_item.scene_to_norm(sp)
                    g_item.set_position_norm(part, nx, ny)
                    self._on_gizmo_move(g_item.light_index, part, nx, ny)
                    return True
                elif (
                    getattr(self, "_active_gizmo_drag", None) is not None
                    and event.type() == QEvent.MouseButtonRelease
                    and getattr(event, "button", lambda: None)() == Qt.LeftButton
                ):
                    g_item, _part = self._active_gizmo_drag
                    self._active_gizmo_drag = None
                    self._on_gizmo_release(g_item.light_index)
                    return True
                elif (
                    event.type() == QEvent.MouseButtonPress
                    and getattr(event, "button", lambda: None)() == Qt.LeftButton
                ):
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    ordered = sorted(
                        self._virtual_light_gizmo_items,
                        key=lambda it: 1 if it.light_index == self._selected_virtual_light_idx else 0,
                        reverse=True,
                    )
                    for g_item in ordered:
                        part = g_item.hit_test(sp)
                        if part is not None:
                            self._active_gizmo_drag = (g_item, part)
                            self._on_gizmo_press(g_item.light_index, part)
                            nx, ny = g_item.scene_to_norm(sp)
                            g_item.set_position_norm(part, nx, ny)
                            self._on_gizmo_move(g_item.light_index, part, nx, ny)
                            return True
            if self.is_retouch_mode:
                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    is_shift = bool(event.modifiers() & Qt.ShiftModifier)
                    self._start_retouch(sp, straight_line=is_shift)
                    return True
                elif event.type() == QEvent.MouseMove:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    if getattr(self, "_retouch_active", False):
                        self._drag_retouch(sp)
                        return True
                    self._update_retouch_cursor(sp)
                elif event.type() == QEvent.Enter:
                    self._update_retouch_cursor()
                elif event.type() == QEvent.MouseButtonRelease and getattr(event, "button", lambda: None)() == Qt.LeftButton and getattr(self, "_retouch_active", False):
                    self._finish_retouch()
                    return True

            if getattr(self, "is_wb_eyedropper_mode", False):
                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    self._apply_wb_eyedropper_at(sp)
                    return True

            if getattr(self, "_region_brush_mode", "") in ("paint", "erase") and getattr(self, "_region_brush_region", ""):
                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    if self._is_scene_pos_on_canvas(sp):
                        self._region_brush_before_recipe = self.current_recipe.copy()
                        self._is_painting_region_mask = True
                        self._is_sliding = True
                        self._apply_region_mask_brush_at(sp, cont=False)
                        return True
                elif event.type() == QEvent.MouseMove and getattr(self, "_is_painting_region_mask", False):
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    self._apply_region_mask_brush_at(sp, cont=True)
                    return True
                elif event.type() == QEvent.MouseButtonRelease and getattr(event, "button", lambda: None)() == Qt.LeftButton and getattr(self, "_is_painting_region_mask", False):
                    self._is_painting_region_mask = False
                    self._is_sliding = False
                    before = self._region_brush_before_recipe
                    self._region_brush_before_recipe = None
                    if before is not None:
                        after = self.current_recipe.copy()
                        cmd = RecipeUndoCommand(self, before, after, "Region Mask Brush")
                        self.undo_stack.push(cmd)
                        self.recipe_changed.emit(self.current_recipe)
                    self._render_current_recipe()
                    return True

            if self.is_red_eye_mode:
                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    self._apply_brush_red_eye(sp)
                    return True
                elif event.type() == QEvent.MouseMove:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    self._update_retouch_cursor(sp)
                elif event.type() == QEvent.Enter:
                    self._update_retouch_cursor()

            if getattr(self, "is_markup_mode", False):
                def _begin_pending_preview(el_obj: MarkupElement, *, for_rotation: bool = False) -> None:
                    self._begin_pending_markup_preview(el_obj, for_rotation=for_rotation)

                def _start_transform(
                    el_obj: MarkupElement,
                    t_mode: str,
                    sp_pt: QPointF,
                    *,
                    for_rotation: bool = False,
                ) -> None:
                    self._is_moving_pending_markup = True
                    self._markup_transform_mode = t_mode
                    self._markup_transform_changed = False
                    self._markup_transform_before_elements = self._snapshot_markup_elements()
                    self._markup_transform_before_master = (
                        self.master_np_rgb.copy() if self.master_np_rgb is not None else None
                    )
                    self._move_markup_last_pt = sp_pt
                    _begin_pending_preview(el_obj, for_rotation=for_rotation)

                if event.type() == QEvent.MouseButtonDblClick and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    if getattr(self, "_is_moving_pending_markup", False):
                        self._is_moving_pending_markup = False
                        self._markup_transform_mode = None
                        if getattr(self, "_pending_markup_item", None) is not None:
                            self._remove_scene_item(self._pending_markup_item)
                            self._pending_markup_item = None
                        if (
                            not getattr(self, "_markup_transform_changed", False)
                            and getattr(self, "_markup_transform_before_master", None) is not None
                            and self.master_np_rgb is not None
                        ):
                            self.master_np_rgb = self._markup_transform_before_master.copy()
                    hit_txt = self._hit_test_markup_text_at(sp)
                    if hit_txt is not None:
                        if (
                            getattr(self, "_inline_text_input", None) is not None
                            and not self._inline_text_input.toPlainText().strip()
                        ):
                            self._cancel_inline_text()
                        if getattr(self, "_inline_text_input", None) is None:
                            if getattr(self, "_active_movable_element", None) is not hit_txt:
                                self._select_markup_element_at(sp)
                            if self.edit_active_markup_text():
                                return True

                if event.type() == QEvent.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    vp_pt = event.position().toPoint()
                    sp = self.graphics_view.mapToScene(vp_pt)
                    if getattr(self, "_inline_text_input", None) is not None:
                        if self._hit_test_inline_rotate_knob(sp):
                            self._commit_inline_text()
                            el = getattr(self, "_active_movable_element", None)
                            if el is not None:
                                base_r = get_markup_element_unrotated_rect(el)
                                c = base_r.center()
                                self._markup_rotate_start_angle = math.degrees(math.atan2(sp.y() - c.y(), sp.x() - c.x()))
                                self._markup_rotate_orig_deg = float(getattr(el, "rotation_deg", 0.0) or 0.0)
                                _start_transform(el, "rotate", sp, for_rotation=True)
                                self.graphics_view.viewport().setCursor(make_round_rotation_cursor())
                                self._update_active_markup_selection_handles(show_angle_badge=True)
                                return True
                        elif self._hit_test_inline_text_border(vp_pt):
                            self._is_dragging_inline_text = True
                            self._inline_text_drag_start_vp = vp_pt
                            self._inline_text_drag_orig_pos = self._inline_text_input.pos()
                            self.graphics_view.viewport().setCursor(Qt.SizeAllCursor)
                            return True
                        else:
                            # First click outside an active text editor (and outside its border) commits it cleanly
                            self._commit_inline_text()
                            return True
                    if getattr(self, "_active_movable_element", None) is not None:
                        el = self._active_movable_element
                        hit = self._hit_test_markup_handles(sp)
                        if hit == "rotate" or (hit and hit.startswith("rotate_corner:")):
                            base_r = get_markup_element_unrotated_rect(el)
                            c = base_r.center()
                            self._markup_rotate_start_angle = math.degrees(math.atan2(sp.y() - c.y(), sp.x() - c.x()))
                            self._markup_rotate_orig_deg = float(getattr(el, "rotation_deg", 0.0) or 0.0)
                            _start_transform(el, "rotate", sp, for_rotation=True)
                            self.graphics_view.viewport().setCursor(make_round_rotation_cursor())
                            self._update_active_markup_selection_handles(show_angle_badge=True)
                            return True
                        elif hit and hit.startswith("resize:"):
                            self._markup_resize_corner = hit.split(":", 1)[1]
                            self._markup_resize_anchor_rect = get_markup_element_unrotated_rect(el)
                            _start_transform(el, "resize", sp)
                            return True
                        bounds = get_markup_element_bounds(el)
                        if bounds.contains(sp):
                            _start_transform(el, "move", sp)
                            return True
                        else:
                            self._finalize_movable_markup()
                            if getattr(self.markup_toolbar, "active_tool", "") == "text":
                                if self._hit_test_markup_text_at(sp) is not None and self._select_markup_element_at(sp):
                                    el_hit = getattr(self, "_active_movable_element", None)
                                    if el_hit is not None:
                                        _start_transform(el_hit, "move", sp)
                                return True
                    # Single-click on existing text when Text tool is active selects it (so double-click edits cleanly without creating a duplicate)
                    if (
                        getattr(self.markup_toolbar, "active_tool", "") == "text"
                        and self._hit_test_markup_text_at(sp) is not None
                        and self._select_markup_element_at(sp)
                    ):
                        el_txt = getattr(self, "_active_movable_element", None)
                        if el_txt is not None:
                            _start_transform(el_txt, "move", sp)
                            return True
                    # Hold Alt (or Ctrl+Click) temporarily selects & moves any existing item from any tool
                    if (event.modifiers() & (Qt.AltModifier | Qt.ControlModifier)) and self._select_markup_element_at(sp):
                        el_ctrl = getattr(self, "_active_movable_element", None)
                        if el_ctrl is not None:
                            _start_transform(el_ctrl, "move", sp)
                            return True
                    self._start_markup(sp)
                    return True
                elif event.type() == QEvent.MouseMove:
                    vp_pt = event.position().toPoint()
                    sp = self.graphics_view.mapToScene(vp_pt)
                    self._last_mouse_scene_pos = sp
                    if getattr(self, "_is_dragging_inline_text", False) and getattr(self, "_inline_text_input", None) is not None:
                        delta = vp_pt - self._inline_text_drag_start_vp
                        self._move_inline_text_box_to(self._inline_text_drag_orig_pos + delta)
                        self.graphics_view.viewport().setCursor(Qt.SizeAllCursor)
                        return True
                    if getattr(self, "_is_moving_pending_markup", False) and getattr(self, "_move_markup_last_pt", None) is not None:
                        el = getattr(self, "_active_movable_element", None)
                        t_mode = getattr(self, "_markup_transform_mode", "move") or "move"
                        if el is not None:
                            crop_tuple = self.current_recipe.crop_rect if self.current_recipe else None
                            if t_mode == "rotate":
                                base_r = get_markup_element_unrotated_rect(el)
                                c = base_r.center()
                                cur_ang = math.degrees(math.atan2(sp.y() - c.y(), sp.x() - c.x()))
                                start_ang = getattr(self, "_markup_rotate_start_angle", None)
                                orig_deg = float(getattr(self, "_markup_rotate_orig_deg", 0.0) or 0.0)
                                if start_ang is not None:
                                    delta = (cur_ang - start_ang + 180.0) % 360.0 - 180.0
                                    ang = orig_deg + delta
                                else:
                                    ang = cur_ang + 90.0
                                ang = (ang + 180.0) % 360.0 - 180.0
                                if event.modifiers() & Qt.ShiftModifier:
                                    ang = round(ang / 15.0) * 15.0
                                else:
                                    for snap_t in (0.0, 90.0, -90.0, 180.0, -180.0):
                                        if abs(ang - snap_t) <= 3.0:
                                            ang = snap_t
                                            break
                                el.rotation_deg = float(ang)
                                self._markup_transform_changed = True
                                if self._pending_markup_item is not None:
                                    if getattr(self, "_pending_markup_item_is_rot_cached", False):
                                        self._pending_markup_item.setRotation(float(ang))
                                    else:
                                        pm, top_left = render_markup_element_pixmap(el, self.master_np_rgb, crop_tuple)
                                        if not pm.isNull():
                                            self._pending_markup_item.setPixmap(pm)
                                            self._pending_markup_item.setPos(top_left)
                                self._update_active_markup_selection_handles(show_angle_badge=True)
                                self._show_status(f"Rotation: {el.rotation_deg:.0f}° (hold Shift to snap 15°)", 1500)
                            elif t_mode == "resize":
                                anchor_r = getattr(self, "_markup_resize_anchor_rect", None) or get_markup_element_unrotated_rect(el)
                                corner = getattr(self, "_markup_resize_corner", "br") or "br"
                                rot = float(getattr(el, "rotation_deg", 0.0) or 0.0)
                                local_sp = sp
                                if abs(rot) >= 0.05:
                                    c_a = anchor_r.center()
                                    inv_tr = QTransform()
                                    inv_tr.translate(c_a.x(), c_a.y())
                                    inv_tr.rotate(-rot)
                                    inv_tr.translate(-c_a.x(), -c_a.y())
                                    local_sp = inv_tr.map(sp)
                                x1, y1, x2, y2 = anchor_r.left(), anchor_r.top(), anchor_r.right(), anchor_r.bottom()
                                if "l" in corner:
                                    x1 = min(x2 - 12.0, local_sp.x())
                                if "r" in corner:
                                    x2 = max(x1 + 12.0, local_sp.x())
                                if "t" in corner:
                                    y1 = min(y2 - 12.0, local_sp.y())
                                if "b" in corner:
                                    y2 = max(y1 + 12.0, local_sp.y())
                                if (event.modifiers() & Qt.ShiftModifier) and anchor_r.height() > 1.0:
                                    aspect = max(0.05, float(anchor_r.width()) / float(anchor_r.height()))
                                    nw = max(12.0, x2 - x1)
                                    nh = max(12.0, y2 - y1)
                                    if nw / aspect > nh:
                                        nh = nw / aspect
                                    else:
                                        nw = nh * aspect
                                    if "l" in corner:
                                        x1 = x2 - nw
                                    else:
                                        x2 = x1 + nw
                                    if "t" in corner:
                                        y1 = y2 - nh
                                    else:
                                        y2 = y1 + nh
                                scale_markup_element(el, QRectF(x1, y1, x2 - x1, y2 - y1))
                                self._markup_transform_changed = True
                                pm, top_left = render_markup_element_pixmap(el, self.master_np_rgb, crop_tuple)
                                if self._pending_markup_item is not None and not pm.isNull():
                                    self._pending_markup_item.setPixmap(pm)
                                    self._pending_markup_item.setPos(top_left)
                                self._update_active_markup_selection_handles()
                            else:
                                dx = sp.x() - self._move_markup_last_pt.x()
                                dy = sp.y() - self._move_markup_last_pt.y()
                                self._move_markup_last_pt = sp
                                if abs(dx) > 1e-4 or abs(dy) > 1e-4:
                                    self._markup_transform_changed = True
                                    translate_markup_element(el, dx, dy)
                                    if el.kind in ("pixelate", "blur", "magnifier", "magnify"):
                                        pm, top_left = render_markup_element_pixmap(el, self.master_np_rgb, crop_tuple)
                                        if self._pending_markup_item is not None and not pm.isNull():
                                            self._pending_markup_item.setPixmap(pm)
                                            self._pending_markup_item.setPos(top_left)
                                    else:
                                        if self._pending_markup_item is not None:
                                            cur_pos = self._pending_markup_item.pos()
                                            self._pending_markup_item.setPos(cur_pos.x() + dx, cur_pos.y() + dy)
                                    self._update_active_markup_selection_handles()
                        return True
                    elif getattr(self, "_markup_active", False):
                        self._drag_markup(sp)
                        return True
                    else:
                        if getattr(self, "_inline_text_input", None) is not None:
                            if self._hit_test_inline_rotate_knob(sp):
                                self.graphics_view.viewport().setCursor(make_round_rotation_cursor())
                                return True
                            if self._hit_test_inline_text_border(event.position().toPoint()):
                                self.graphics_view.viewport().setCursor(Qt.SizeAllCursor)
                                return True
                        if getattr(self, "_active_movable_element", None) is not None:
                            hit = self._hit_test_markup_handles(sp)
                            if hit == "rotate" or (hit and hit.startswith("rotate_corner:")):
                                self.graphics_view.viewport().setCursor(make_round_rotation_cursor())
                                return True
                            elif hit in ("resize:tl", "resize:br"):
                                self.graphics_view.viewport().setCursor(Qt.SizeFDiagCursor)
                                return True
                            elif hit in ("resize:tr", "resize:bl"):
                                self.graphics_view.viewport().setCursor(Qt.SizeBDiagCursor)
                                return True
                            bounds = get_markup_element_bounds(self._active_movable_element)
                            if bounds.contains(sp):
                                self.graphics_view.viewport().setCursor(Qt.SizeAllCursor)
                                return True
                        tool = getattr(self.markup_toolbar, "active_tool", "pen")
                        alt_down = bool(QApplication.keyboardModifiers() & Qt.AltModifier)
                        if alt_down != getattr(self, "_markup_alt_select_active", False):
                            self._markup_alt_select_active = alt_down
                        if tool in ("magnify", "magnifier") and not alt_down:
                            self._update_magnify_hover(sp)
                        else:
                            self._update_markup_cursor()
                        return True
                elif event.type() == QEvent.MouseButtonRelease and getattr(event, "button", lambda: None)() == Qt.LeftButton:
                    sp = self.graphics_view.mapToScene(event.position().toPoint())
                    if getattr(self, "_is_dragging_inline_text", False):
                        self._is_dragging_inline_text = False
                        inp_box = getattr(self, "_inline_text_input", None)
                        if inp_box is not None:
                            inp_box.setFocus()
                        self._update_markup_cursor()
                        return True
                    if getattr(self, "_is_moving_pending_markup", False):
                        was_changed = bool(getattr(self, "_markup_transform_changed", False))
                        before_els = getattr(self, "_markup_transform_before_elements", None)
                        before_master = getattr(self, "_markup_transform_before_master", None)
                        self._is_moving_pending_markup = False
                        self._markup_transform_mode = None
                        self._markup_transform_changed = False
                        self._markup_transform_before_elements = None
                        self._markup_transform_before_master = None
                        self._markup_resize_corner = None
                        self._markup_resize_anchor_rect = None
                        self._markup_rotate_start_angle = None
                        self._markup_rotate_orig_deg = 0.0
                        if getattr(self, "_pending_rotate_badge", None) is not None:
                            self._pending_rotate_badge.setVisible(False)
                        if getattr(self, "_pending_markup_item", None) is not None:
                            self._remove_scene_item(self._pending_markup_item)
                            self._pending_markup_item = None
                        if getattr(self, "_active_movable_element", None) is not None:
                            el = self._active_movable_element
                            if not was_changed:
                                if before_master is not None and self.master_np_rgb is not None:
                                    self.master_np_rgb = before_master.copy()
                                    mh, mw = self.master_np_rgb.shape[:2]
                                    self._refresh_viewport_after_master_roi((0, mh, 0, mw))
                                self._update_active_markup_selection_handles()
                                return True
                            self._commit_active_movable_edit(
                                el,
                                before_els,
                                before_master,
                                f"Transform {el.kind.title()}",
                            )
                        return True
                    elif getattr(self, "_markup_active", False):
                        self._finish_markup(sp)
                        return True
                elif event.type() == QEvent.Leave:
                    if getattr(self, "_region_brush_mode", "") in ("paint", "erase") and not getattr(self, "_is_painting_region_mask", False):
                        self.graphics_view.viewport().unsetCursor()
                    if getattr(self, "_markup_active", False):
                        self._cleanup_markup_temp_items(clear_committed=False)
                        return True
                elif event.type() == QEvent.Enter:
                    if getattr(self, "_region_brush_mode", "") in ("paint", "erase") and getattr(self, "_region_brush_region", ""):
                        self.graphics_view.viewport().setCursor(
                            self._make_round_brush_cursor(
                                getattr(self, "_region_brush_size", 40) // 2,
                                self._region_brush_mode,
                            )
                        )
                elif event.type() == QEvent.FocusOut and getattr(self, "_markup_active", False):
                    self._cleanup_markup_temp_items(clear_committed=False)
                    return True

        if event.type() in (QEvent.WindowDeactivate, QEvent.FocusOut):
            if getattr(self, "_markup_alt_select_active", False):
                self._markup_alt_select_active = False
                if getattr(self, "is_markup_mode", False):
                    self._update_markup_cursor()
            if getattr(self, "_is_comparing", False):
                self.set_compare_mode(False)

        if event.type() == QEvent.KeyRelease and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key_Alt and getattr(self, "_markup_alt_select_active", False):
                self._markup_alt_select_active = False
                if getattr(self, "is_markup_mode", False):
                    self._update_markup_cursor()
                event.accept()
                return True
            if event.key() in (Qt.Key_B, Qt.Key_Backslash):
                if event.isAutoRepeat():
                    event.accept()
                    return True
                if getattr(self, "_is_comparing", False):
                    self.set_compare_mode(False)
                event.accept()
                return True

        if event.type() == QEvent.MouseButtonDblClick and watched in (
            getattr(self, "slider_crop_straighten", None),
            getattr(self, "lbl_crop_straighten", None),
        ):
            self._reset_crop_straighten()
            event.accept()
            return True

        if (
            event.type() == QEvent.MouseButtonDblClick
            and watched in (self.graphics_view, self.graphics_view.viewport())
            and getattr(event, "button", lambda: None)() == Qt.LeftButton
        ):
            from src.ui.viewer_prefetch_cache import handle_viewer_double_click_zoom
            if handle_viewer_double_click_zoom(self, event):
                event.accept()
                return True

        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            focus_w_pre = QApplication.focusWidget()
            is_text_entry_pre = isinstance(focus_w_pre, (QLineEdit, QTextEdit, QPlainTextEdit))
            if event.key() == Qt.Key_Escape and getattr(self, "_is_comparing", False):
                self.set_compare_mode(False)
                event.accept()
                return True
            if (
                event.key() in (Qt.Key_B, Qt.Key_Backslash)
                and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier))
                and not is_text_entry_pre
                and not self.current_is_video
            ):
                if not event.isAutoRepeat():
                    self.set_compare_mode(True)
                event.accept()
                return True

            if (
                event.key() == Qt.Key_Y
                and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier))
                and not is_text_entry_pre and not self.current_is_video and self.is_split_compare_allowed()
            ):
                if not event.isAutoRepeat():
                    self.toggle_split_compare_mode()
                event.accept()
                return True

            if event.key() == Qt.Key_Escape and self.is_face_tag_mode:
                self.stop_face_tagging_mode()
                event.accept()
                return True

            focus_w = QApplication.focusWidget()
            is_text_entry = isinstance(focus_w, (QLineEdit, QTextEdit, QPlainTextEdit))
            if is_text_entry:
                if getattr(self, "_inline_text_input", None) is not None and focus_w == self._inline_text_input:
                    if event.key() == Qt.Key_Escape:
                        self._cancel_inline_text()
                        event.accept()
                        return True
                    # Enter or Return commits inline text (Shift+Enter creates a new line)
                    elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
                        if not (event.modifiers() & (Qt.ShiftModifier | Qt.AltModifier)):
                            self._commit_inline_text()
                            event.accept()
                            return True
                elif event.key() == Qt.Key_Escape and getattr(self, "_inline_text_input", None) is not None:
                    self._cancel_inline_text()
                    event.accept()
                    return True
                return super().eventFilter(watched, event)

            if (
                getattr(self, "_region_brush_region", "")
                and getattr(self, "_region_brush_mode", "") in ("paint", "erase")
                and event.key() in (Qt.Key_BracketLeft, Qt.Key_BracketRight)
            ):
                cur_sz = int(getattr(self, "_region_brush_size", 40))
                new_sz = max(10, cur_sz - 6) if event.key() == Qt.Key_BracketLeft else min(120, cur_sz + 6)
                self._region_brush_size = new_sz
                self.graphics_view.viewport().setCursor(
                    self._make_round_brush_cursor(new_sz // 2, self._region_brush_mode)
                )
                self.region_brush_size_shortcut_changed.emit(new_sz)
                self._show_status(f"Mask Brush Size: {new_sz}px", 1500)
                event.accept()
                return True

            if getattr(self, "is_retouch_mode", False) or getattr(self, "is_red_eye_mode", False):
                if event.key() == Qt.Key_BracketLeft:
                    self._on_retouch_size_changed(max(6, getattr(self, "retouch_radius", 20) - 4))
                    event.accept()
                    return True
                elif event.key() == Qt.Key_BracketRight:
                    self._on_retouch_size_changed(min(80, getattr(self, "retouch_radius", 20) + 4))
                    event.accept()
                    return True

            if getattr(self, "is_markup_mode", False):
                if event.key() in (Qt.Key_BracketLeft, Qt.Key_BracketRight) and getattr(self, "_inline_text_input", None) is None:
                    cur = int(getattr(self.markup_toolbar, "stroke_width", 4))
                    tool = str(getattr(self.markup_toolbar, "active_tool", "pen"))
                    max_w = 150 if tool in ("pen", "highlighter", "blur", "pixelate") else (48 if tool == "text" else 64)
                    step = 2 if cur < 24 else (4 if cur < 64 else 8)
                    nxt = max(2, cur - step) if event.key() == Qt.Key_BracketLeft else min(max_w, cur + step)
                    self.markup_toolbar.set_stroke_width(nxt)
                    self._update_markup_cursor()
                    self._show_status(f"Brush / Stroke Size: {nxt}px", 1500)
                    event.accept()
                    return True
                elif event.key() == Qt.Key_X and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
                    if hasattr(self.markup_toolbar, "swap_colors"):
                        self.markup_toolbar.swap_colors()
                        self._show_status("Swapped Primary / Secondary Colours", 2000)
                    event.accept()
                    return True
                elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self._commit_markup()
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Z and (event.modifiers() & Qt.ControlModifier) and (event.modifiers() & Qt.ShiftModifier):
                    self._redo_markup()
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Z and (event.modifiers() & Qt.ControlModifier):
                    self._undo_markup()
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Y and (event.modifiers() & Qt.ControlModifier):
                    self._redo_markup()
                    event.accept()
                    return True

            if getattr(self, "is_markup_mode", False) and not isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit)):
                if event.key() == Qt.Key_Alt and not event.isAutoRepeat():
                    self._markup_alt_select_active = True
                    self._update_markup_cursor()
                    event.accept()
                    return True
                if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                    if getattr(self, "_active_movable_element", None) is not None:
                        self.delete_active_markup_element()
                    event.accept()
                    return True
                if event.key() == Qt.Key_C and (event.modifiers() & Qt.ControlModifier) and getattr(self, "_active_movable_element", None) is not None:
                    self.copy_active_markup_element()
                    event.accept()
                    return True
                if event.key() == Qt.Key_V and (event.modifiers() & Qt.ControlModifier) and getattr(self, "_markup_clipboard_element", None) is not None:
                    self.paste_markup_element()
                    event.accept()
                    return True
                if event.key() == Qt.Key_D and (event.modifiers() & Qt.ControlModifier) and getattr(self, "_active_movable_element", None) is not None:
                    self.duplicate_active_markup_element()
                    event.accept()
                    return True
                if event.key() == Qt.Key_V and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
                    if hasattr(self, "markup_toolbar"):
                        self.markup_toolbar.set_tool("select")
                    event.accept()
                    return True

            if (
                event.key() == Qt.Key_Delete
                and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier))
                and not self.is_in_edit_mode()
                and not getattr(self, "is_face_tag_mode", False)
                and not getattr(self, "is_face_adjust_mode", False)
            ):
                mw = self.window()
                if hasattr(mw, "delete_selection_to_recycle_bin"):
                    mw.delete_selection_to_recycle_bin()
                    event.accept()
                    return True

            if event.key() == Qt.Key_Escape:
                self.handle_escape_key()
                event.accept()
                return True

            if getattr(self, "is_face_adjust_mode", False):
                if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self.save_face_adjust()
                    event.accept()
                    return True

            if event.key() == Qt.Key_Space and self.current_is_video:
                self.toggle_video_playback()
                event.accept()
                return True

            if self.is_crop_mode:
                if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self.apply_crop()
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Escape:
                    self.set_crop_mode(False)
                    event.accept()
                    return True
                elif not isinstance(QApplication.focusWidget(), QLineEdit):
                    if event.key() == Qt.Key_X:
                        self._on_crop_swap_clicked()
                        event.accept()
                        return True
                    elif event.key() == Qt.Key_G:
                        self._on_crop_grid_clicked()
                        event.accept()
                        return True

            # Video playback skip: Ctrl+Left (-5s) / Ctrl+Right (+5s)
            if (
                getattr(self, "current_is_video", False)
                and (event.modifiers() & Qt.ControlModifier)
                and not (event.modifiers() & (Qt.AltModifier | Qt.ShiftModifier))
            ):
                if event.key() == Qt.Key_Left:
                    if self.seek_video_relative(-5000):
                        event.accept()
                        return True
                elif event.key() == Qt.Key_Right:
                    if self.seek_video_relative(5000):
                        event.accept()
                        return True

            # Previous / Next image navigation (Left / Right arrow)
            if not self.is_crop_mode and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
                if event.key() == Qt.Key_Left:
                    self.request_navigate(-1)
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Right:
                    self.request_navigate(1)
                    event.accept()
                    return True

            # Zoom in (+) / Zoom out (-)
            if not self.is_crop_mode and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
                if event.key() in (Qt.Key_Plus, Qt.Key_Equal) or event.text() in ("+", "="):
                    self.zoom_in()
                    event.accept()
                    return True
                elif event.key() in (Qt.Key_Minus, Qt.Key_Underscore) or event.text() in ("-", "_"):
                    self.zoom_out()
                    event.accept()
                    return True

            # Toggle Camera AF Focus Overlay: A / Live Motion Playback: L
            if not self.is_crop_mode and not self.is_in_edit_mode() and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
                if event.key() == Qt.Key_A:
                    self.toggle_af_overlay()
                    event.accept()
                    return True
                if event.key() == Qt.Key_L:
                    if self.toggle_live_photo_playback():
                        event.accept()
                        return True

            # Star ratings: 0..5 (or Shift+0..5 to auto-advance)
            if not self.is_crop_mode and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
                shift_held = bool(event.modifiers() & Qt.ShiftModifier)
                _SHIFT_DIGIT_KEYS = {
                    Qt.Key_ParenRight: 0,
                    Qt.Key_Exclam: 1,
                    Qt.Key_At: 2,
                    Qt.Key_QuoteDbl: 2,
                    Qt.Key_NumberSign: 3,
                    Qt.Key_sterling: 3,
                    Qt.Key_Dollar: 4,
                    Qt.Key_Percent: 5,
                }
                r_val: int | None = None
                if Qt.Key_0 <= event.key() <= Qt.Key_5:
                    r_val = event.key() - Qt.Key_0
                elif shift_held and event.key() in _SHIFT_DIGIT_KEYS:
                    r_val = _SHIFT_DIGIT_KEYS[event.key()]
                elif shift_held and 0x30 <= int(event.nativeVirtualKey() or 0) <= 0x35:
                    r_val = int(event.nativeVirtualKey()) - 0x30
                if r_val is not None:
                    mw = getattr(self, "main_window", None) or self.window()
                    if hasattr(mw, "apply_rating_to_selection"):
                        mw.apply_rating_to_selection(r_val, advance=shift_held)
                    event.accept()
                    return True

            # Fullscreen / Slideshow: F11 / F12
            if event.key() in (Qt.Key_F11, Qt.Key_F12):
                mw = getattr(self, "main_window", None) or self.window()
                if hasattr(mw, "dispatch_ribbon_action"):
                    mw.dispatch_ribbon_action("slide_show")
                event.accept()
                return True

            # Ctrl shortcuts: Rotate left (Ctrl+,), Rotate right (Ctrl+.), Thumbnail view (Ctrl+0), Actual size (Ctrl+1)
            if event.modifiers() == Qt.ControlModifier:
                if event.key() == Qt.Key_Comma:
                    self.rotate_media(clockwise=False)
                    event.accept()
                    return True
                elif event.key() == Qt.Key_Period:
                    self.rotate_media(clockwise=True)
                    event.accept()
                    return True
                elif event.key() == Qt.Key_0:
                    mw = getattr(self, "main_window", None) or self.window()
                    if hasattr(mw, "trigger_thumbnail_view"):
                        mw.trigger_thumbnail_view()
                    else:
                        self.closed.emit()
                    event.accept()
                    return True
                elif event.key() == Qt.Key_1:
                    self.set_zoom_mode("100")
                    event.accept()
                    return True

        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.eventFilter(self, event):
            return
        super().keyPressEvent(event)

    def _show_viewer_context_menu(self, pos: QPoint) -> QMenu | None:
        """Authentic context menu for SingleMediaViewer (Previous, Next, Rotate, Rescan for faces, etc.)."""
        if self.current_media_id is None:
            return

        # Check if right-click was on a face region (suppressed while an interactive edit tool is active)
        if not self.is_in_edit_mode():
            scene_pos = self.graphics_view.mapToScene(pos)
            items_under = self.scene.items(scene_pos)
            face_sensor = None
            for item in items_under:
                if isinstance(item, _FaceHoverRegionItem):
                    face_sensor = item
                    break
                elif isinstance(item, _FaceNameBadgeItem):
                    fid = item.face_id
                    for sit in self._face_overlay_items:
                        if isinstance(sit, _FaceHoverRegionItem) and (
                            sit.region_data.get("face_id") == fid or sit.region_data.get("region_id") == fid
                        ):
                            face_sensor = sit
                            break
                    if face_sensor:
                        break

            if face_sensor is not None:
                self.show_face_region_context_menu(
                    self.graphics_view.mapToGlobal(pos),
                    face_sensor.region_data,
                    face_sensor.person_id,
                )
                return

        menu = self._build_viewer_context_menu()
        if menu is not None and not getattr(self, "_suppress_menu_exec", False):
            menu.exec(self.graphics_view.mapToGlobal(pos))
        _mw_ref = self.window()
        if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
            _mw_ref.ribbon._apply_menu_polish(menu)
        return menu

    def _build_viewer_context_menu(self) -> QMenu | None:
        """Constructs the WLPG-faithful context menu for SingleMediaViewer."""
        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))
        mw = getattr(self, "main_window", None) or self.window()
        is_mw = hasattr(mw, "rescan_faces_for_selection")
        mid = self.current_media_id
        is_vid = getattr(self, "current_is_video", False)

        # 1. Open: Open with ▸, Open file location
        open_with_menu = menu.addMenu(make_wlpg_icon("open_with", 16), "Open with")
        menu._open_with_menu = open_with_menu
        open_with_menu.setFont(QFont("Segoe UI", 9))

        ext = "jpg"
        if self.current_file_path:
            p_ext = str(self.current_file_path).rsplit(".", 1)[-1].lower()
            if p_ext:
                ext = p_ext

        default_label = "System default player" if is_vid else "System default viewer"
        default_icon_name = "play" if is_vid else "view_file"
        act_default = open_with_menu.addAction(make_wlpg_icon(default_icon_name, 16), default_label)

        def _on_open_default() -> None:
            if hasattr(mw, "open_with_app_for_media") and mid is not None:
                mw.open_with_app_for_media(mid, "default")
            elif self.current_file_path:
                os.startfile(str(self.current_file_path))

        act_default.triggered.connect(_on_open_default)

        from src.ui.grid_view import get_windows_open_with_apps, get_windows_app_icon
        reg_apps = get_windows_open_with_apps(ext)
        if reg_apps:
            open_with_menu.addSeparator()
            has_paint = False
            for app_name, app_cmd in reg_apps:
                if "paint" in app_name.lower():
                    has_paint = True
                act_app = open_with_menu.addAction(get_windows_app_icon(app_name, app_cmd), app_name)
                act_app.triggered.connect(lambda _c=False, cmd=app_cmd: mw.open_with_app_for_media(mid, cmd) if hasattr(mw, "open_with_app_for_media") and mid is not None else None)
            if not is_vid and not has_paint:
                act_paint = open_with_menu.addAction(make_wlpg_icon("retouch", 16), "Paint")
                act_paint.triggered.connect(lambda: mw.open_with_app_for_media(mid, "paint") if hasattr(mw, "open_with_app_for_media") and mid is not None else None)

        open_with_menu.addSeparator()
        act_choose = open_with_menu.addAction(make_wlpg_icon("options", 16), "Choose another app...")

        def _on_open_choose() -> None:
            if hasattr(mw, "open_with_app_for_media") and mid is not None:
                mw.open_with_app_for_media(mid, "choose")
            elif self.current_file_path:
                import subprocess
                subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", str(self.current_file_path)])

        act_choose.triggered.connect(_on_open_choose)

        from src.ui.gallery_navigation_helper import add_go_to_folder_action

        act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
        if hasattr(mw, "open_file_location_for_media") and mid is not None:
            act_loc.triggered.connect(lambda: mw.open_file_location_for_media(mid))
        add_go_to_folder_action(menu, mw, mid, make_wlpg_icon)

        menu.addSeparator()

        # 2. Desktop Background
        if not is_vid:
            act_bg = menu.addAction(make_wlpg_icon("slideshow", 16), "Set as desktop background")
            if is_mw and hasattr(mw, "set_desktop_background_for_media") and mid is not None:
                act_bg.triggered.connect(lambda: mw.set_desktop_background_for_media(mid))

        menu.addSeparator()

        # 3. Organize & Flag (Unified: Flag ▸, Add to Album ▸)
        if is_mw and mid is not None:
            flag_menu = menu.addMenu(make_wlpg_icon("flag", 16), "Flag")
            menu._flag_menu = flag_menu
            flag_menu.setFont(QFont("Segoe UI", 9))

            repo_for_fav = getattr(mw, "catalog_repo", None)
            if hasattr(mw, "apply_favourite_to_selection"):
                cur_fav = False
                if repo_for_fav is not None:
                    try:
                        det_f = repo_for_fav.get_media_detail(int(mid))
                        cur_fav = bool(det_f and det_f.get("is_favourite"))
                    except Exception:
                        cur_fav = False
                fav_ico = mw.ribbon._make_cull_menu_icon("heart") if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "_make_cull_menu_icon") else make_wlpg_icon("star_filled", 16)
                act_fav = flag_menu.addAction(fav_ico, "Remove from Favourites" if cur_fav else "Mark as Favourite")
                act_fav.setShortcut("F")
                act_fav.triggered.connect(
                    lambda _c=False, st=(not cur_fav), target_id=int(mid): mw.apply_favourite_to_selection(st, target_ids=[target_id])
                )
                flag_menu.addSeparator()

            if hasattr(mw, "apply_flag_to_selection"):
                _mk_ico = (
                    mw.ribbon._make_cull_menu_icon
                    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "_make_cull_menu_icon")
                    else (lambda _k: make_wlpg_icon("flag", 16))
                )
                act_pick = flag_menu.addAction(_mk_ico("flag_picked"), "Pick")
                act_pick.setShortcut("P")
                act_pick.triggered.connect(lambda: mw.apply_flag_to_selection(1))

                act_rej = flag_menu.addAction(_mk_ico("flag_rejected"), "Reject")
                act_rej.setShortcut("X")
                act_rej.triggered.connect(lambda: mw.apply_flag_to_selection(-1))

                act_unf = flag_menu.addAction(_mk_ico("flag_unflagged"), "Unflag")
                act_unf.setShortcut("U")
                act_unf.triggered.connect(lambda: mw.apply_flag_to_selection(0))

        add_album_menu = menu.addMenu(make_wlpg_icon("pictures_library", 16), "Add to Album")
        menu._add_album_menu = add_album_menu
        add_album_menu.setFont(QFont("Segoe UI", 9))
        if is_mw and mid is not None and hasattr(mw, "toggle_selection_in_basket"):
            ctrl_b = getattr(mw, "_image_basket_ctrl", None)
            in_basket = ctrl_b is not None and ctrl_b.contains(int(mid))
            b_icon = "image_basket_remove" if in_basket else "image_basket_add"
            act_basket = menu.addAction(
                make_wlpg_icon(b_icon, 16),
                "Remove from Basket\tShift+B" if in_basket else "Add to Basket\tShift+B",
            )
            act_basket.triggered.connect(
                lambda _c=False, target_id=int(mid): mw.toggle_selection_in_basket([target_id])
            )
        repo = getattr(mw, "catalog_repo", None)
        if repo is not None and mid is not None:
            try:
                albums = repo.get_albums_with_counts()
            except Exception:
                albums = []
            for alb in albums:
                aid = int(alb["id"])
                aname = str(alb["name"])
                cnt = int(alb.get("item_count", 0))
                act_alb = add_album_menu.addAction(f"{aname} ({cnt})")
                act_alb.triggered.connect(
                    lambda _chk=False, album_id=aid, album_name=aname, target_id=int(mid): (
                        repo.add_media_to_album(album_id, [target_id]),
                        mw.refresh_navigation_and_autocomplete({"albums"}) if hasattr(mw, "refresh_navigation_and_autocomplete") else None,
                        mw.show_status_message(f"✓ Added to album '{album_name}'", 3000) if hasattr(mw, "show_status_message") else None,
                    )
                )
            if albums:
                add_album_menu.addSeparator()
            act_new_alb = add_album_menu.addAction("New Album...")
            if hasattr(mw, "create_new_album_with_media"):
                act_new_alb.triggered.connect(lambda _chk=False, target_id=int(mid): mw.create_new_album_with_media([target_id]))

        menu.addSeparator()

        # 4. Edit ▸ & Scan ▸ (Unified across Grid & Single Image View)
        edit_menu = menu.addMenu(make_wlpg_icon("edited", 16), "Edit")
        menu._edit_menu = edit_menu
        edit_menu.setFont(QFont("Segoe UI", 9))

        act_rot_ccw = edit_menu.addAction(make_wlpg_icon("rotate_ccw", 16), "Rotate left")
        act_rot_ccw.setShortcut("Ctrl+,")
        act_rot_ccw.triggered.connect(lambda: self.rotate_media(clockwise=False))

        act_rot_cw = edit_menu.addAction(make_wlpg_icon("rotate_cw", 16), "Rotate right")
        act_rot_cw.setShortcut("Ctrl+.")
        act_rot_cw.triggered.connect(lambda: self.rotate_media(clockwise=True))

        if not is_vid:
            edit_menu.addSeparator()
            act_copy_subj = edit_menu.addAction(make_wlpg_icon("copy_subject", 16), "Copy subject to clipboard")
            act_copy_subj.triggered.connect(self.copy_subject_to_clipboard)

            act_rm_bg = edit_menu.addAction(make_wlpg_icon("remove_background", 16), "Remove background")
            act_rm_bg.triggered.connect(self.remove_background_cutout)

        scan_menu = menu.addMenu(make_wlpg_icon("text_search", 16), "Scan")
        menu._ai_scan_menu = scan_menu
        scan_menu.setFont(QFont("Segoe UI", 9))

        act_rescan = scan_menu.addAction(make_wlpg_icon("face", 16), "Rescan for faces")
        if is_mw and mid is not None:
            act_rescan.triggered.connect(lambda: mw.rescan_faces_for_selection([mid]))

        if not is_vid:
            already_ocr = False
            if repo is not None and mid is not None:
                try:
                    det = repo.get_media_detail(int(mid))
                    already_ocr = bool(det and det.get("ocr_scanned"))
                except Exception:
                    already_ocr = False
            ocr_label = "Rescan for text (OCR)" if already_ocr else "Scan for text (OCR)"
            act_ocr = scan_menu.addAction(make_wlpg_icon("text_search", 16), ocr_label)
            if is_mw and hasattr(mw, "scan_ocr_for_selection") and mid is not None:
                act_ocr.triggered.connect(lambda: mw.scan_ocr_for_selection([mid]))

        act_reload_meta = scan_menu.addAction(make_wlpg_icon("refresh", 16), "Reload metadata from file")
        if is_mw and hasattr(mw, "reload_metadata_for_selection") and mid is not None:
            act_reload_meta.triggered.connect(
                lambda checked=False, m=mid: mw.reload_metadata_for_selection([m])
            )

        # Boxless tag quick-healing options in Scan submenu
        boxless_tags = [
            p for p in getattr(self, "_current_people_regions", [])
            if int(p.get("state", 1)) == 1
            and (float(p.get("rect_w") or 0.0) <= 0.005 or float(p.get("rect_h") or 0.0) <= 0.005)
            and (p.get("person_name") or p.get("name"))
        ]
        if boxless_tags:
            scan_menu.addSeparator()
            for bt in boxless_tags:
                b_name = str(bt.get("person_name") or bt.get("name"))
                b_pid = int(bt.get("person_id") or bt.get("id") or 0)
                act_b = scan_menu.addAction(f"Locate {b_name} on photo...")
                act_b.triggered.connect(
                    lambda checked=False, pid_val=b_pid, name_val=b_name: self.start_face_tag_mode_for_person(pid_val, name_val)
                )

        if not is_vid:
            from src.ui.ribbon_menus_helper import add_doc_override_to_context_menu
            add_doc_override_to_context_menu(menu, scan_menu, main_window=mw if is_mw else None, repo=repo, media_id=mid, target_ids=[mid] if mid is not None else [], on_set_override=lambda ov, m=mid: self.doc_override_requested.emit([int(m)], ov) if m is not None else None)
            act_sim = menu.addAction(make_wlpg_icon("compare", 16), "Find Similar Photos...")
            if is_mw and hasattr(mw, "open_find_similar_for_media") and mid is not None:
                act_sim.triggered.connect(lambda: mw.open_find_similar_for_media(mid))

        menu.addSeparator()

        # 4. File Actions (Classic WLPG Order)
        act_copy = menu.addAction(make_wlpg_icon("copy", 16), "Copy")
        act_copy.setShortcut("Ctrl+C")
        if is_mw and hasattr(mw, "copy_selection_to_clipboard"):
            act_copy.triggered.connect(mw.copy_selection_to_clipboard)

        act_del = menu.addAction(make_wlpg_icon("delete", 16), "Delete")
        act_del.setShortcut("Del")
        if is_mw and hasattr(mw, "delete_selection_to_recycle_bin"):
            act_del.triggered.connect(mw.delete_selection_to_recycle_bin)

        act_ren = menu.addAction(make_wlpg_icon("rename", 16), "Rename...")
        act_ren.setShortcut("F2")
        if hasattr(mw, "rename_selection"):
            act_ren.triggered.connect(mw.rename_selection)

        if not is_vid:
            from src.ui.export_dialog import populate_export_menu

            export_menu = menu.addMenu(make_wlpg_icon("make_copy", 16), "Export")
            open_cb = (
                (lambda: mw.dispatch_ribbon_action("save_as_resized_copy"))
                if hasattr(mw, "dispatch_ribbon_action")
                else (mw.open_resize_dialog if hasattr(mw, "open_resize_dialog") else None)
            )
            populate_export_menu(
                export_menu,
                on_open_dialog=open_cb,
                on_run_preset=(
                    (lambda p: mw.run_export_preset(p, [self.current_file_path] if self.current_file_path else None))
                    if hasattr(mw, "run_export_preset")
                    else None
                ),
            )

        menu.addSeparator()

        # 5. Properties (Always final item)
        act_prop = menu.addAction(make_wlpg_icon("view_details", 16), "Properties")
        act_prop.setShortcut("Alt+Enter")
        if hasattr(mw, "open_file_properties") and mid is not None:
            act_prop.triggered.connect(lambda: mw.open_file_properties(mid))
        elif hasattr(mw, "toggle_right_pane"):
            act_prop.triggered.connect(lambda: mw.toggle_right_pane("info"))

        _mw_ref = self.window()
        if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
            _mw_ref.ribbon._apply_menu_polish(menu)
        return menu
