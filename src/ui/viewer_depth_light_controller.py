"""Depth bokeh, relighting, virtual light gizmos, subject cutout, and region brush controller for SingleMediaViewer."""

from __future__ import annotations

import logging
from typing import Any
import math
import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QGraphicsItem
from src.imaging.opencv_engine import render_adjusted_image
from src.ui.viewer_save_helper import RecipeUndoCommand, _AlphaCutoutUndoCommand

logger = logging.getLogger(__name__)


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


def apply_quick_depth_light_preset(self, preset_key: str) -> str | None:
    """Apply a 1-click Depth & Light preset (or reset depth/relight fields only) stackably.

    Preserves ``recipe.effect``, ``effect_intensity``, tone, colour, and crop untouched.
    """
    from src.imaging.relight_presets import (
        QUICK_DEPTH_LIGHT_PRESETS,
        RELIGHT_LOOK_PRESETS,
    )

    if getattr(self, "current_is_video", False):
        return None
    if hasattr(self, "hydrate_saved_recipe_if_needed"):
        self.hydrate_saved_recipe_if_needed()

    key = str(preset_key or "").strip()
    before = self.current_recipe.copy()
    new_rec = self.current_recipe.copy()
    status_label = ""

    if key == "reset":
        new_rec.depth_blur = 0.0
        new_rec.bokeh_glow = 0.0
        new_rec.depth_haze = 0.0
        new_rec.depth_haze_warmth = 0.0
        new_rec.relight_ambient_dim = 0.0
        new_rec.relight_near = 0.0
        new_rec.relight_far = 0.0
        new_rec.warmth_near = 0.0
        new_rec.warmth_far = 0.0
        new_rec.virtual_lights = []
        undo_label = "Reset Depth & Light"
        status_label = "Reset Depth & Light"
    elif key in QUICK_DEPTH_LIGHT_PRESETS:
        label, fields = QUICK_DEPTH_LIGHT_PRESETS[key]
        for field_name, val in fields.items():
            setattr(new_rec, field_name, float(val))
        undo_label = f"Depth & Light: {label}"
        status_label = f"Applied {label}"
    else:
        matched = next((p for p in RELIGHT_LOOK_PRESETS if p.get("id") == key), None)
        if matched is None:
            return None
        label = str(matched.get("name") or key)
        new_rec.relight_ambient_dim = float(matched.get("ambient_dim", 0.0))
        new_rec.virtual_lights = [dict(lt) for lt in (matched.get("lights") or [])[:3]]
        undo_label = f"Studio Relight: {label}"
        status_label = f"Applied {label}"

    if new_rec != before:
        cmd = RecipeUndoCommand(self, before, new_rec, undo_label)
        self.undo_stack.push(cmd)
    self.current_recipe = new_rec
    self._render_current_recipe()
    self._sync_virtual_light_gizmos()
    self.recipe_changed.emit(self.current_recipe)
    if hasattr(self, "_show_status"):
        self._show_status(status_label, 3500)
    return status_label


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
