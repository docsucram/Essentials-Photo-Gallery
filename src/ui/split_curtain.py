"""
Shared Split-Curtain Compare helper & chrome renderer (v0.26.0).

Reused by both Compare View (`_CompareWipeCanvas`) and SingleMediaViewer
(Fine Tune / Depth & Light / Crop before-vs-after split curtain) so divider
geometry, hit-testing, high-contrast line/handle chrome, and corner badges
live in a single place with zero duplicated code.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsItem, QWidget


@dataclass
class SplitCurtainState:
    """Interactive divider state shared across wipe/split-curtain views."""

    ratio: float = 0.5
    dragging: bool = False
    hovering: bool = False
    hit_margin: float = 14.0
    handle_radius: float = 14.0

    def split_x(self, width: float) -> float:
        w = float(width)
        if w <= 0.0:
            return 0.0
        return max(0.0, min(w, float(self.ratio) * w))

    def split_x_in_rect(self, rect: QRect | QRectF) -> float:
        rf = QRectF(rect)
        return rf.left() + self.split_x(rf.width())

    def hit_test(self, x: float, width: float) -> bool:
        return abs(float(x) - self.split_x(width)) <= self.hit_margin

    def hit_test_in_rect(self, pos: QPointF, rect: QRect | QRectF) -> bool:
        rf = QRectF(rect)
        if pos.y() < (rf.top() - 4.0) or pos.y() > (rf.bottom() + 4.0):
            return False
        return abs(float(pos.x()) - self.split_x_in_rect(rf)) <= self.hit_margin

    def set_ratio_from_x(self, x: float, width: float) -> float:
        self.ratio = max(0.0, min(1.0, float(x) / max(1.0, float(width))))
        return self.ratio

    def set_ratio_from_x_in_rect(self, x: float, rect: QRect | QRectF) -> float:
        rf = QRectF(rect)
        return self.set_ratio_from_x(float(x) - rf.left(), rf.width())

    def reset(self) -> None:
        self.ratio = 0.5
        self.dragging = False


def _compute_split_badge_layout(
    rect: QRect | QRectF,
    state: SplitCurtainState,
    left_label: str = "Original",
    right_label: str = "Edited",
) -> tuple[float, QFont, list[tuple[QRectF, str, bool]]]:
    """Compute divider X and visible corner badge rects, hiding pills on narrow/collapsed sides."""
    rf = QRectF(rect)
    w = max(1.0, rf.width())
    split_x = rf.left() + state.split_x(w)
    font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
    fm = QFontMetrics(font)
    max_pill_w = min(210, max(72, int(w * 0.35)))
    pill_h = 22.0
    left_space = split_x - rf.left()
    right_space = rf.right() - split_x

    badges: list[tuple[QRectF, str, bool]] = []
    for text, align_right in ((left_label, False), (right_label, True)):
        if not text:
            continue
        elided = fm.elidedText(str(text), Qt.TextElideMode.ElideRight, max_pill_w - 14)
        pill_w = float(min(max_pill_w, fm.horizontalAdvance(elided) + 14))
        available = right_space if align_right else left_space
        if (align_right and state.ratio >= 1.0) or (not align_right and state.ratio <= 0.0):
            continue
        if available < (pill_w + 16.0):
            continue
        px = (rf.right() - 10.0 - pill_w) if align_right else (rf.left() + 10.0)
        py = rf.top() + 10.0
        badges.append((QRectF(px, py, pill_w, pill_h), elided, align_right))
    return split_x, font, badges


def should_show_split_badges(
    rect: QRect | QRectF,
    state: SplitCurtainState,
    left_label: str = "Original",
    right_label: str = "Edited",
) -> tuple[bool, bool]:
    """Return (show_left_badge, show_right_badge) for the given curtain rect & state."""
    _split_x, _font, badges = _compute_split_badge_layout(rect, state, left_label, right_label)
    show_left = any(not align_right for _r, _t, align_right in badges)
    show_right = any(align_right for _r, _t, align_right in badges)
    return show_left, show_right


def paint_split_curtain_chrome(
    painter: QPainter,
    rect: QRect | QRectF,
    state: SplitCurtainState,
    left_label: str = "Original",
    right_label: str = "Edited",
    is_dark: bool = False,
) -> float:
    """
    Draw high-contrast vertical divider, centered drag handle, and corner A/B badges.
    Returns the viewport X coordinate of the divider.
    """
    rf = QRectF(rect)
    h = max(1.0, rf.height())
    split_x, badge_font, badges = _compute_split_badge_layout(rf, state, left_label, right_label)
    cy = rf.top() + h * 0.5

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Outer subtle dark shadow so the accent line remains crisp on bright snow/sky
    painter.setPen(QPen(QColor(0, 0, 0, 115), 4.0))
    painter.drawLine(QPointF(split_x, rf.top()), QPointF(split_x, rf.bottom()))

    line_color = QColor("#7DD3FC") if (state.hovering or state.dragging) else QColor("#38BDF8")
    painter.setPen(QPen(line_color, 2.0))
    painter.drawLine(QPointF(split_x, rf.top()), QPointF(split_x, rf.bottom()))

    # Centered circular handle
    r = state.handle_radius
    painter.setBrush(QColor("#1E293B") if (state.hovering or state.dragging) else QColor("#0F172A"))
    painter.setPen(QPen(line_color, 2.0))
    painter.drawEllipse(QPointF(split_x, cy), r, r)
    painter.setPen(QColor("#F8FAFC"))
    painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
    painter.drawText(QRectF(split_x - r, cy - r, r * 2.0, r * 2.0), Qt.AlignmentFlag.AlignCenter, "◀▶")

    # Corner pills sized cleanly to label text
    painter.setFont(badge_font)
    pill_bg = QColor(15, 23, 42, 195 if is_dark else 185)
    for pill, elided, align_right in badges:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pill_bg)
        painter.drawRoundedRect(pill, 4.0, 4.0)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(
            pill.adjusted(7.0, 0.0, -7.0, 0.0),
            Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if align_right else Qt.AlignmentFlag.AlignLeft),
            elided,
        )

    painter.restore()
    return split_x


class _SplitOrigSceneItem(QGraphicsItem):
    """Scene-level original pixmap clipped to the left of the split curtain."""

    def __init__(self, controller: SplitCurtainGraphicsOverlay) -> None:
        super().__init__()
        self._controller = controller
        self.setZValue(0.5)
        self.setVisible(False)

    def boundingRect(self) -> QRectF:
        pix_item = getattr(self._controller.viewer, "pixmap_item", None)
        if pix_item is None:
            return QRectF()
        return pix_item.mapRectToScene(pix_item.boundingRect())

    def paint(self, painter: QPainter, _option: Any, _widget: Any = None) -> None:
        orig_pix: QPixmap | None = getattr(self._controller.viewer, "_original_pixmap", None)
        pix_item = getattr(self._controller.viewer, "pixmap_item", None)
        gv = self._controller.graphics_view
        if orig_pix is None or orig_pix.isNull() or pix_item is None or gv is None:
            return
        vp = gv.viewport()
        if vp is None or vp.width() <= 0 or vp.height() <= 0:
            return
        dst_rect = pix_item.mapRectToScene(pix_item.boundingRect())
        if dst_rect.isEmpty():
            return

        if self._controller.state.ratio <= 0.0:
            return
        img_rect = self._controller.visible_image_rect()
        split_x = self._controller.state.split_x_in_rect(img_rect)
        if split_x <= img_rect.left():
            return
        clip_poly = gv.mapToScene(QRect(0, 0, max(1, int(round(split_x))), max(1, vp.height())))
        clip_path = QPainterPath()
        clip_path.addPolygon(clip_poly)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setClipPath(clip_path)
        painter.drawPixmap(dst_rect, orig_pix, QRectF(orig_pix.rect()))
        painter.restore()


class SplitCurtainGraphicsOverlay(QWidget):
    """
    Transparent viewport chrome overlay + paired QGraphicsItem that turns
    SingleMediaViewer into a synchronized before/after split curtain while keeping
    zoom, pan, crop handles, face boxes, and floating toolbars interactive.
    """

    def __init__(self, graphics_view: Any, viewer: Any) -> None:
        vp = graphics_view.viewport()
        super().__init__(vp)
        self.graphics_view = graphics_view
        self.viewer = viewer
        self.state = SplitCurtainState()
        self._active = False
        self._is_dark = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._orig_item = _SplitOrigSceneItem(self)
        scene = getattr(viewer, "scene", None)
        if scene is not None:
            scene.addItem(self._orig_item)
        self.hide()

    def _ensure_in_scene(self) -> None:
        scene = getattr(self.viewer, "scene", None)
        if scene is None:
            return
        try:
            current_scene = self._orig_item.scene()
        except RuntimeError:
            self._orig_item = _SplitOrigSceneItem(self)
            current_scene = None
        if current_scene is not scene:
            scene.addItem(self._orig_item)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        if self._active:
            self.update()

    def is_active(self) -> bool:
        return bool(self._active)

    @staticmethod
    def is_viewer_split_allowed(viewer: Any) -> bool:
        """Return True only when Split View is valid for the current viewer & edit mode."""
        if getattr(viewer, "current_is_video", False):
            return False
        if (
            getattr(viewer, "is_markup_mode", False)
            or getattr(viewer, "is_retouch_mode", False)
            or getattr(viewer, "is_red_eye_mode", False)
        ):
            return False
        if getattr(viewer, "is_crop_mode", False):
            return True
        if getattr(viewer, "_suppress_face_overlays", False) or getattr(viewer, "_depth_light_active", False):
            return True
        if getattr(viewer, "_edit_pane_mode", "") in ("fine_tune", "depth_light"):
            return True
        mw = viewer.window() if hasattr(viewer, "window") else None
        if mw is not None and hasattr(mw, "right_tag_dock") and hasattr(mw.right_tag_dock, "current_mode"):
            return mw.right_tag_dock.current_mode() in ("fine_tune", "depth_light")
        return False

    def set_viewer_edit_pane_mode(self, viewer: Any, mode: str) -> None:
        """Track active right-dock edit mode on viewer and disable Split View when leaving edit modes."""
        viewer._edit_pane_mode = str(mode or "info")
        if viewer._edit_pane_mode not in ("fine_tune", "depth_light") and not getattr(viewer, "is_crop_mode", False):
            self.apply_viewer_mode(viewer, False)
            if hasattr(viewer, "split_compare_changed"):
                viewer.split_compare_changed.emit(False)

    def toggle_viewer_mode(self, viewer: Any) -> None:
        if self._active:
            viewer.set_split_compare_mode(False)
        elif self.is_viewer_split_allowed(viewer):
            viewer.set_split_compare_mode(True)

    def apply_viewer_mode(self, viewer: Any, active: bool) -> bool:
        """Toggle split-curtain mode for SingleMediaViewer and return the resolved active state."""
        want = bool(active) and (not getattr(viewer, "current_is_video", False))
        if want and getattr(viewer, "_original_pixmap", None) is None and getattr(viewer, "master_np_rgb", None) is not None:
            from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image, transform_alpha_for_recipe

            default_rec = PhotoAdjustmentRecipe(crop_rect=viewer.current_recipe.crop_rect)
            orig_np = render_adjusted_image(viewer.master_np_rgb, default_rec, media_id=viewer.current_media_id)
            oh, ow = orig_np.shape[:2]
            orig_alpha = (
                transform_alpha_for_recipe(viewer.master_alpha, default_rec, target_hw=(oh, ow))
                if viewer.master_alpha is not None
                else None
            )
            viewer._original_pixmap = viewer._build_pixmap_from_rgb_and_alpha(orig_np, orig_alpha)
        if want and getattr(viewer, "_is_comparing", False):
            viewer.set_compare_mode(False)
        self.set_active(want)
        btn = getattr(viewer, "btn_crop_split_compare", None)
        if btn is not None and btn.isChecked() != want:
            btn.blockSignals(True)
            btn.setChecked(want)
            btn.blockSignals(False)
        return want

    def set_active(self, active: bool) -> None:
        want = bool(active)
        if self._active == want:
            if want:
                self._ensure_in_scene()
                self.sync_geometry_and_update()
            return
        self._active = want
        if not want:
            self.state.dragging = False
            self.state.hovering = False
            vp = self.graphics_view.viewport()
            if vp is not None:
                vp.unsetCursor()
        self._ensure_in_scene()
        self._orig_item.setVisible(want)
        self.setVisible(want)
        self.sync_geometry_and_update()

    def sync_geometry_and_update(self) -> None:
        vp = self.graphics_view.viewport()
        if vp is not None and self.geometry() != vp.rect():
            self.setGeometry(vp.rect())
        if self._active:
            self._ensure_in_scene()
            self._orig_item.setVisible(True)
            self._orig_item.prepareGeometryChange()
            self._orig_item.update()
            self.raise_()
            self.update()
            if vp is not None:
                vp.update()

    def visible_image_rect(self) -> QRectF:
        """Return visible image bounds in viewport coords, constrained by viewport edges."""
        vp = self.graphics_view.viewport()
        if vp is None:
            return QRectF()
        vp_bounds = QRectF(vp.rect())
        pix_item = getattr(self.viewer, "pixmap_item", None)
        if pix_item is None or pix_item.boundingRect().isEmpty():
            return vp_bounds
        scene_rect = pix_item.mapRectToScene(pix_item.boundingRect())
        vp_img_rect = QRectF(self.graphics_view.mapFromScene(scene_rect).boundingRect())
        clipped = vp_img_rect.intersected(vp_bounds)
        if clipped.width() >= 16.0 and clipped.height() >= 16.0:
            return clipped
        return vp_bounds

    def paintEvent(self, _event: Any) -> None:
        if not self._active:
            return
        painter = QPainter(self)
        paint_split_curtain_chrome(
            painter,
            self.visible_image_rect(),
            self.state,
            left_label="Original",
            right_label="Edited",
            is_dark=self._is_dark,
        )
        painter.end()

    def handle_viewport_event(self, event: QEvent) -> bool:
        """
        Intercept only pointer interactions along the split divider (±14 px),
        passing clicks/drags everywhere else through to graphics_view / CropScene.
        """
        if not self._active:
            return False
        vp = self.graphics_view.viewport()
        if vp is None:
            return False
        img_rect = self.visible_image_rect()
        et = event.type()

        if et == QEvent.Type.MouseButtonDblClick and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self.state.hit_test_in_rect(pos, img_rect):
                self.state.reset()
                self.sync_geometry_and_update()
                return True
            return False

        if et == QEvent.Type.MouseButtonPress and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self.state.hit_test_in_rect(pos, img_rect):
                self.state.dragging = True
                self.state.set_ratio_from_x_in_rect(pos.x(), img_rect)
                vp.setCursor(Qt.CursorShape.SplitHCursor)
                self.sync_geometry_and_update()
                return True
            return False

        if et == QEvent.Type.MouseMove:
            pos = event.position()
            if self.state.dragging:
                self.state.set_ratio_from_x_in_rect(pos.x(), img_rect)
                vp.setCursor(Qt.CursorShape.SplitHCursor)
                self.sync_geometry_and_update()
                return True
            over = self.state.hit_test_in_rect(pos, img_rect)
            if over != self.state.hovering:
                self.state.hovering = over
                if over:
                    vp.setCursor(Qt.CursorShape.SplitHCursor)
                else:
                    vp.unsetCursor()
                self.update()
            elif over:
                vp.setCursor(Qt.CursorShape.SplitHCursor)
            return False

        if et == QEvent.Type.MouseButtonRelease and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton:
            if self.state.dragging:
                self.state.dragging = False
                self.state.hovering = self.state.hit_test_in_rect(event.position(), img_rect)
                if not self.state.hovering:
                    vp.unsetCursor()
                self.sync_geometry_and_update()
                return True

        return False
