"""Event filter, escape key handling, and context menu builder for SingleMediaViewer."""

from __future__ import annotations

import logging
from typing import Any
import math
import os
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QKeyEvent, QTransform
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QPlainTextEdit, QTextEdit, QWidget
from src.ui.icon_provider import make_wlpg_icon
from src.ui.markup_overlay import (MarkupElement, get_markup_element_bounds, get_markup_element_unrotated_rect, make_round_rotation_cursor, render_markup_element_pixmap, scale_markup_element, translate_markup_element)
from src.ui.viewer_face_tagging import _FaceHoverRegionItem, _FaceNameBadgeItem
from src.ui.viewer_save_helper import RecipeUndoCommand

logger = logging.getLogger(__name__)


def handle_escape_key(self) -> bool:
    """Handles Escape in Single Image View: cancels active sub-modes/tools first, then returns to gallery."""
    import time
    now = time.monotonic()
    if (now - getattr(self, "_last_esc_consumed_time", 0.0)) < 0.35:
        return True

    if getattr(self, "_is_comparing", False):
        self.set_compare_mode(False)
        self._last_esc_consumed_time = now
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
    from src.ui.video_trim_controller import is_video_trim_active, toggle_video_trim_mode
    if is_video_trim_active(self):
        toggle_video_trim_mode(self, False)
        self._last_esc_consumed_time = now
        return True
    self._last_esc_consumed_time = now
    self.request_close()
    return True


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
        getattr(self, "video_trim_bar", None),
        getattr(self, "slider_position", None),
        getattr(self, "slider_crop_straighten", None),
        getattr(self, "lbl_crop_straighten", None),
    )
    if event.type() == QEvent.Type.Wheel and self.media_stack.currentWidget() == self.video_container:
        from src.ui.video_playback_helper import is_video_wheel_target
        if is_video_wheel_target(self, watched):
            self._adjust_video_volume_by_wheel(int(event.angleDelta().y()), int(event.pixelDelta().y()))
            event.accept()
            return True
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
            res = QWidget.eventFilter(self, watched, event)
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
            return None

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

        if (
            getattr(self, "current_is_video", False)
            and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier)
            and event.key() in (Qt.Key_I, Qt.Key_O)
        ):
            from src.ui.video_trim_controller import (
                is_video_trim_active,
                set_trim_in_to_playhead,
                set_trim_out_to_playhead,
            )
            if is_video_trim_active(self):
                if event.key() == Qt.Key_I:
                    set_trim_in_to_playhead(self)
                else:
                    set_trim_out_to_playhead(self)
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

    return None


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
            on_export_zip=(
                (lambda m=mid: mw.open_resize_dialog(media_ids=[m], zip_output=True))
                if (mid is not None and hasattr(mw, "open_resize_dialog"))
                else None
            ),
            on_copy_resized=(
                (lambda m=mid: mw.copy_resized_to_clipboard(media_ids=[m], in_memory_image=self.current_pil_image if getattr(self, "is_dirty", False) else None))
                if (mid is not None and hasattr(mw, "copy_resized_to_clipboard"))
                else None
            ),
            copy_resized_enabled=(not is_vid and not getattr(self, "_is_offline_mode", False)),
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
