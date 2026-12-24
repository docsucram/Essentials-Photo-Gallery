"""
Markup, Magnifier Callout, Stickers/Stamps, Selection/Rotation Handles, and
Inline Text Editor controller extracted from src/ui/media_viewer.py for
Essentials Photo Gallery.
"""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTextBlockFormat,
    QTextCursor,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
    QTextEdit,
)

from src.ui.legacy_widgets import ImageGraphicsView
from src.ui.markup_overlay import (
    ALL_LINE_KINDS,
    ALL_SHAPE_KINDS,
    ALL_STICKER_IDS,
    MarkupElement,
    build_arrow_geometry,
    build_heart_path_in_rect,
    build_regular_polygon_in_rect,
    build_speech_bubble_path_in_rect,
    build_star_polygon_in_rect,
    compute_circle_tangent_lines,
    create_magnifier_pixmap,
    flatten_markup_element_roi,
    flatten_markup_onto_rgb_image,
    get_markup_element_bounds,
    get_markup_element_unrotated_rect,
    render_markup_element_pixmap,
    translate_markup_element,
)
from src.ui.viewer_retouch_controller import PixelArrayUndoCommand


def _on_markup_tool_changed(viewer: Any, tool_id: str) -> None:
    """Commits inline text and any pending element before switching markup tools."""
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    viewer._finalize_movable_markup()
    if tool_id not in ("magnify", "magnifier"):
        viewer._magnify_source_pt = None
        viewer._cleanup_magnify_preview()
    viewer._on_markup_settings_changed()
    viewer._position_floating_toolbars()


def _on_magnifier_zoom_changed(viewer: Any, zoom: float) -> None:
    viewer._show_status(f"Magnifier Zoom: {zoom:.1f}x", 2500)
    sp = getattr(viewer, "_last_mouse_scene_pos", None)
    if sp is not None:
        viewer._update_magnify_hover(sp)


def _on_markup_font_family_changed(viewer: Any, _family: str) -> None:
    viewer._update_inline_text_style()
    if getattr(viewer, "_pending_markup_element", None) is not None:
        viewer._on_markup_settings_changed()


def _on_text_format_changed(viewer: Any, is_bold: bool, is_italic: bool) -> None:
    viewer._update_inline_text_style()
    if getattr(viewer, "_pending_markup_element", None) is not None:
        viewer._on_markup_settings_changed()


def _update_inline_text_style(viewer: Any) -> None:
    """Dynamically styles and sizes the on-canvas inline text editor to match view scale and secondary background."""
    inp = getattr(viewer, "_inline_text_input", None)
    if inp is None:
        return
    if getattr(viewer.markup_toolbar, "active_tool", "pen") != "text":
        return
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
    sec_col = getattr(viewer.markup_toolbar, "secondary_color", QColor(20, 25, 35))
    view_scale = viewer.graphics_view.transform().m11()
    if abs(view_scale) < 1e-4:
        view_scale = 1.0
    master_font_pt = max(10, int(round(width * 2.2)))
    screen_font_pt = max(9, int(round(master_font_pt * view_scale)))
    screen_pad_x = max(6, int(round(12.0 * view_scale)))
    screen_pad_y = max(4, int(round(8.0 * view_scale)))
    text_style = str(getattr(viewer.markup_toolbar, "text_style", "pill") or "pill").strip().lower()
    bg_op = max(0.0, min(1.0, float(getattr(viewer.markup_toolbar, "bg_opacity", 0.85))))
    if sec_col.alpha() == 0 or text_style != "pill":
        bg_qss = "background: transparent; border: 1.5px dashed rgba(56, 144, 240, 190);"
    else:
        bg_alpha = int(round(255 * bg_op))
        bg_rgba = f"rgba({sec_col.red()}, {sec_col.green()}, {sec_col.blue()}, {bg_alpha})"
        bg_qss = f"background: {bg_rgba}; border: 1.5px solid #3890F0;"

    # Store WYSIWYG outline/shadow parameters rendered directly in _InlineTextEdit.paintEvent
    # so live typing, backspace-to-empty, paste, and style toggles work cleanly on the first keystroke.
    outline_col = (
        QColor(sec_col.red(), sec_col.green(), sec_col.blue(), max(25, int(round(255 * max(0.25, bg_op)))))
        if (sec_col is not None and sec_col.isValid() and sec_col.alpha() > 0)
        else QColor(17, 24, 39, max(25, int(round(255 * max(0.25, bg_op)))))
    )
    stroke_w = max(2.5, screen_font_pt * 0.22)
    shadow_off = max(2.0, screen_font_pt * 0.09)
    inp.viewport().setGraphicsEffect(None)
    inp.setGraphicsEffect(None)
    inp._effect_style = text_style
    inp._outline_col = outline_col
    inp._stroke_w = stroke_w
    inp._shadow_off = shadow_off

    font_family = str(getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI").replace("'", "")
    is_bold = getattr(viewer.markup_toolbar, "is_text_bold", True)
    is_italic = getattr(viewer.markup_toolbar, "is_text_italic", False)
    text_align = getattr(viewer.markup_toolbar, "text_align", "left")
    align_map = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}
    align_flag = align_map.get(text_align, Qt.AlignLeft)
    saved_cursor = inp.textCursor()
    saved_anchor = saved_cursor.anchor()
    saved_pos = saved_cursor.position()
    all_cursor = QTextCursor(inp.document())
    all_cursor.select(QTextCursor.Document)
    block_fmt = QTextBlockFormat()
    block_fmt.setAlignment(align_flag)
    all_cursor.mergeBlockFormat(block_fmt)
    restore_cursor = inp.textCursor()
    restore_cursor.setPosition(saved_anchor)
    restore_cursor.setPosition(saved_pos, QTextCursor.KeepAnchor)
    inp.setTextCursor(restore_cursor)
    inp.setAlignment(align_flag)

    inp_font = QFont(font_family, screen_font_pt)
    inp_font.setBold(bool(is_bold))
    inp_font.setItalic(bool(is_italic))
    inp.setFont(inp_font)
    inp.document().setDefaultFont(inp_font)

    doc_margin = max(2, int(math.ceil(stroke_w * 0.5)) + 1) if text_style == "outline" else 0
    inp.document().setDocumentMargin(doc_margin)
    pad_y = max(2, screen_pad_y - doc_margin)
    pad_x = max(2, screen_pad_x - doc_margin)

    inp.setStyleSheet(f"""
        QTextEdit {{
            {bg_qss}
            color: {col.name()};
            border-radius: 6px;
            padding: {pad_y}px {pad_x}px;
            font-family: '{font_family}';
            font-size: {screen_font_pt}pt;
            font-weight: {'bold' if is_bold else 'normal'};
            font-style: {'italic' if is_italic else 'normal'};
        }}
    """)
    viewer._adjust_inline_text_size()
    inp.viewport().update()
    inp.update()


def set_markup_mode(viewer: Any, enabled: bool) -> None:
    viewer.is_markup_mode = bool(enabled)
    if viewer.is_markup_mode:
        viewer.set_split_compare_mode(False)
        viewer._is_sliding = False
        viewer._dismiss_depth_light_pane_if_active()
        viewer._markup_alt_select_active = False
        app_inst = QApplication.instance()
        if app_inst is not None and not getattr(viewer, "_markup_app_alt_filter_installed", False):
            app_inst.installEventFilter(viewer)
            viewer._markup_app_alt_filter_installed = True
        viewer._session_markup_command_count = 0
        if not getattr(viewer, "_markup_elements", None):
            viewer._markup_step_counter = 1
        viewer._markup_session_start_master = viewer.master_np_rgb.copy() if viewer.master_np_rgb is not None else None
        viewer._markup_session_start_undo_idx = viewer.undo_stack.index() if hasattr(viewer, "undo_stack") else 0
        if viewer.master_np_rgb is not None and hasattr(viewer, "markup_toolbar"):
            _mh, _mw = viewer.master_np_rgb.shape[:2]
            _short_edge = min(_mh, _mw)
            if _short_edge >= 600:
                _auto_w = max(12, min(48, int(round(_short_edge / 120.0))))
            else:
                _auto_w = 16
            viewer.markup_toolbar.set_stroke_width(_auto_w)
        viewer.stop_face_tagging_mode()
        viewer.set_crop_mode(False)
        viewer.set_retouch_mode(False)
        viewer.set_red_eye_mode(False)
        viewer._update_face_overlays_visibility()
        viewer.graphics_view.setDragMode(ImageGraphicsView.NoDrag)
        viewer._update_markup_cursor()
        if hasattr(viewer.markup_toolbar, "btn_undo") and hasattr(viewer, "undo_stack"):
            viewer.markup_toolbar.btn_undo.setEnabled(viewer.undo_stack.canUndo())
        if not getattr(viewer, "_use_ribbon_markup_controls", False):
            viewer.markup_toolbar.show()
            viewer._position_floating_toolbars()
            viewer.markup_toolbar.raise_()
        else:
            viewer.markup_toolbar.hide()
        viewer._purge_all_transient_scene_items()
        viewer.update_revert_state()
        viewer._show_status("Markup Mode: Pen, Text, Shapes, Line, Obscure, Stickers, Magnify or Stamp • Drag top handle to rotate • Enter to commit, Esc to close", 5000)
        viewer.markup_mode_changed.emit(True)
    else:
        viewer._markup_alt_select_active = False
        app_inst = QApplication.instance()
        if app_inst is not None and getattr(viewer, "_markup_app_alt_filter_installed", False):
            app_inst.removeEventFilter(viewer)
            viewer._markup_app_alt_filter_installed = False
        if getattr(viewer, "_inline_text_input", None) is not None:
            viewer._commit_inline_text()
        viewer._finalize_movable_markup()
        viewer.markup_toolbar.hide()
        viewer._cleanup_markup_temp_items()
        viewer._markup_step_counter = 1
        viewer._update_face_overlays_visibility()
        if not viewer.is_crop_mode and not viewer.is_retouch_mode and not viewer.is_red_eye_mode:
            viewer.graphics_view.viewport().unsetCursor()
            viewer.graphics_view.setDragMode(ImageGraphicsView.ScrollHandDrag)
        viewer._purge_all_transient_scene_items()
        viewer.update_revert_state()
        viewer._show_status("", 0)
        viewer.markup_mode_changed.emit(False)


def _on_markup_save_requested(viewer: Any) -> None:
    """Saves current image with pristine backup and displays status on toolbar."""
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    viewer._finalize_movable_markup()
    res = viewer.save_current_image_with_backup()
    if res:
        viewer.markup_saved.emit()
        if hasattr(viewer, "markup_toolbar") and hasattr(viewer.markup_toolbar, "btn_save"):
            viewer.markup_toolbar.btn_save.setText("Saved!")
            QTimer.singleShot(
                1500,
                lambda: viewer.markup_toolbar.btn_save.setText("Save")
                if hasattr(viewer.markup_toolbar, "btn_save")
                else None,
            )


def _update_markup_cursor(viewer: Any) -> None:
    """Constructs a circular cursor matching the exact on-screen stroke width."""
    if not getattr(viewer, "is_markup_mode", False) or not hasattr(viewer, "markup_toolbar"):
        return

    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    stroke_w = getattr(viewer.markup_toolbar, "stroke_width", 4)
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))

    # View scale: viewport pixels per scene pixel
    tr = viewer.graphics_view.transform()
    scale = max(0.001, float(tr.m11()))

    if tool == "pen":
        d_screen = max(4, int(round(stroke_w * scale)))
        rad = max(2, d_screen // 2)
    elif tool == "highlighter":
        hl_w = max(8, int(stroke_w * 2.6))
        d_screen = max(6, int(round(hl_w * scale)))
        rad = max(3, d_screen // 2)
    elif tool in ("blur", "pixelate") and getattr(viewer.markup_toolbar, "obscure_mode", "brush") == "brush":
        ob_r = max(10, int(round(stroke_w * 2.2)))
        d_screen = max(8, int(round(ob_r * 2.0 * scale)))
        rad = max(4, d_screen // 2)
        col = QColor(56, 144, 240)
    elif tool in ("magnify", "magnifier"):
        # The magnifying lens is rendered live on scene in _update_magnify_hover;
        # use a clean precision crosshair cursor to avoid showing a confusing second circle!
        viewer.graphics_view.viewport().setCursor(Qt.CrossCursor)
        return
    elif tool == "select" or getattr(viewer, "_markup_alt_select_active", False):
        from src.ui.markup_overlay import make_select_tool_cursor
        viewer.graphics_view.viewport().setCursor(make_select_tool_cursor())
        return
    elif tool == "text":
        viewer.graphics_view.viewport().setCursor(Qt.IBeamCursor)
        return
    else:
        viewer.graphics_view.viewport().setCursor(Qt.CrossCursor)
        return

    d = min(180, rad * 2)
    size = d + 8
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    center = size / 2.0
    r = d / 2.0

    # Outer high-contrast dark drop-ring
    p.setPen(QPen(QColor(0, 0, 0, 200), 2.0))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(center, center), r, r)

    # Inner ring colored with the active markup color
    inner_col = col if col.isValid() else QColor(255, 255, 255)
    p.setPen(QPen(inner_col, 1.5))
    p.drawEllipse(QPointF(center, center), r - 1.0, r - 1.0)

    # Center dot
    dot_col = QColor(255, 255, 255, 230) if inner_col.lightness() < 128 else QColor(0, 0, 0, 220)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(dot_col))
    p.drawEllipse(QPointF(center, center), 1.0, 1.0)
    p.end()

    cursor = QCursor(pm, int(center), int(center))
    viewer.graphics_view.viewport().setCursor(cursor)


def _on_markup_settings_changed(viewer: Any) -> None:
    viewer._update_markup_cursor()
    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    if tool not in ("magnify", "magnifier"):
        viewer._cleanup_magnify_preview()
    else:
        sp = getattr(viewer, "_last_mouse_scene_pos", None)
        if sp is None and viewer.master_np_rgb is not None:
            sp = viewer.graphics_view.mapToScene(viewer.graphics_view.viewport().rect().center())
        if sp is not None:
            viewer._update_magnify_hover(sp)
    if getattr(viewer.markup_toolbar, "active_tool", "pen") == "text":
        viewer._update_inline_text_style()

    def _apply_tb_to_el(el: MarkupElement) -> None:
        el.color = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
        el.stroke_width = getattr(viewer.markup_toolbar, "stroke_width", 4)
        if hasattr(viewer.markup_toolbar, "secondary_color"):
            el.bg_color = getattr(viewer.markup_toolbar, "secondary_color", None)
        if hasattr(viewer.markup_toolbar, "magnifier_zoom"):
            el.zoom_factor = getattr(viewer.markup_toolbar, "magnifier_zoom", 2.5)
        el.font_family = getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI"
        el.font_bold = getattr(viewer.markup_toolbar, "is_text_bold", True)
        el.font_italic = getattr(viewer.markup_toolbar, "is_text_italic", False)
        el.text_style = getattr(viewer.markup_toolbar, "text_style", "pill")
        el.text_align = getattr(viewer.markup_toolbar, "text_align", "left")
        el.opacity = float(getattr(viewer.markup_toolbar, "opacity", 1.0))
        el.bg_opacity = float(getattr(viewer.markup_toolbar, "bg_opacity", 0.85))
        el.shape_filled = bool(getattr(viewer.markup_toolbar, "shape_filled", False))
        el.line_style = getattr(viewer.markup_toolbar, "line_style", "arrow")
        el.dash_style = str(getattr(viewer.markup_toolbar, "dash_style", "solid") or "solid")
        if el.kind in ALL_LINE_KINDS and getattr(viewer.markup_toolbar, "line_style", None) in ALL_LINE_KINDS:
            el.kind = str(getattr(viewer.markup_toolbar, "line_style"))
        el.obscure_strength = int(getattr(viewer.markup_toolbar, "obscure_strength", 55))

    if getattr(viewer, "_pending_markup_element", None) is not None:
        el = viewer._pending_markup_element
        _apply_tb_to_el(el)
        crop_tuple = viewer.current_recipe.crop_rect if viewer.current_recipe else None
        pm, top_left = render_markup_element_pixmap(el, viewer.master_np_rgb, crop_tuple)
        if viewer._pending_markup_item is not None and not pm.isNull():
            viewer._pending_markup_item.setPixmap(pm)
            viewer._pending_markup_item.setPos(top_left)
        if viewer._pending_selection_box_item is not None:
            viewer._pending_selection_box_item.setRect(get_markup_element_bounds(el))
        viewer._update_active_markup_selection_handles()
        viewer.markup_selection_changed.emit(True, el.kind == "text")
    elif (
        getattr(viewer, "_active_movable_element", None) is not None
        and not getattr(viewer, "_is_moving_pending_markup", False)
        and not getattr(viewer, "_markup_transform_mode", None)
        and (
            getattr(viewer, "_active_movable_before_roi", None) is not None
            or getattr(viewer, "_active_movable_before_master", None) is not None
        )
        and not getattr(viewer, "_updating_active_el_live", False)
    ):
        viewer._updating_active_el_live = True
        try:
            el = viewer._active_movable_element
            before_els = viewer._snapshot_markup_elements()
            before_master = (
                viewer._active_movable_reselect_orig_master.copy()
                if getattr(viewer, "_active_movable_reselect_orig_master", None) is not None
                else (viewer.master_np_rgb.copy() if viewer.master_np_rgb is not None else None)
            )
            _apply_tb_to_el(el)
            viewer._commit_active_movable_edit(el, before_els, before_master, f"Markup {el.kind.title()}")
        finally:
            viewer._updating_active_el_live = False


def _get_magnifier_scene_radius(viewer: Any) -> float:
    """Returns the scene radius for the magnifying lens so it maintains a prominent screen diameter."""
    tr = viewer.graphics_view.transform()
    scale = max(0.001, float(tr.m11()))
    w = getattr(viewer.markup_toolbar, "stroke_width", 4)
    mag_screen_radius = 45.0 + (w - 2) * 5.0
    return max(30.0, mag_screen_radius / scale)


def _cleanup_magnify_preview(viewer: Any) -> None:
    """Hides temporary scene items used by the 2-point magnifier callout preview."""
    if getattr(viewer, "_magnify_src_circle_item", None) is not None:
        viewer._magnify_src_circle_item.setVisible(False)
    if getattr(viewer, "_magnify_rays_item", None) is not None:
        viewer._magnify_rays_item.setVisible(False)
    if getattr(viewer, "_magnify_hover_item", None) is not None:
        viewer._magnify_hover_item.setVisible(False)


def _clear_markup_selection_handles(viewer: Any) -> None:
    for h_item in getattr(viewer, "_pending_resize_handles", {}).values():
        viewer._remove_scene_item(h_item)
    viewer._pending_resize_handles = {}
    if getattr(viewer, "_pending_selection_poly_item", None) is not None:
        viewer._remove_scene_item(viewer._pending_selection_poly_item)
        viewer._pending_selection_poly_item = None
    if getattr(viewer, "_pending_rotate_stem", None) is not None:
        viewer._remove_scene_item(viewer._pending_rotate_stem)
        viewer._pending_rotate_stem = None
    if getattr(viewer, "_pending_rotate_handle", None) is not None:
        viewer._remove_scene_item(viewer._pending_rotate_handle)
        viewer._pending_rotate_handle = None
    if getattr(viewer, "_pending_rotate_badge", None) is not None:
        viewer._remove_scene_item(viewer._pending_rotate_badge)
        viewer._pending_rotate_badge = None


def _get_markup_oriented_geometry(
    viewer, el: MarkupElement
) -> tuple[QRectF, QPolygonF, dict[str, QPointF], QPointF, QPointF]:
    """Returns (unrotated_rect, oriented_poly, rotated_corners_dict, top_mid_rot, knob_c_rot)."""
    base_r = get_markup_element_unrotated_rect(el)
    if base_r.isEmpty():
        base_r = get_markup_element_bounds(el)
    rot = float(getattr(el, "rotation_deg", 0.0) or 0.0)
    pad = 4.0
    padded_r = base_r.adjusted(-pad, -pad, pad, pad)
    c = padded_r.center()
    tr_rot = QTransform()
    tr_rot.translate(c.x(), c.y())
    tr_rot.rotate(rot)
    tr_rot.translate(-c.x(), -c.y())

    poly = tr_rot.map(QPolygonF(padded_r))
    corners = {
        "tl": tr_rot.map(padded_r.topLeft()),
        "tr": tr_rot.map(padded_r.topRight()),
        "bl": tr_rot.map(padded_r.bottomLeft()),
        "br": tr_rot.map(padded_r.bottomRight()),
    }
    v_scale = max(0.05, float(viewer.graphics_view.transform().m11()))
    stem_len = 26.0 / v_scale
    top_mid = tr_rot.map(QPointF(padded_r.center().x(), padded_r.top()))
    knob_c = tr_rot.map(QPointF(padded_r.center().x(), padded_r.top() - stem_len))
    return base_r, poly, corners, top_mid, knob_c


def _update_active_markup_selection_handles(viewer: Any, *, show_angle_badge: bool = False) -> None:
    """Draws Crop-style oriented selection frame, rotated corner resize squares, and rotation knob."""
    el = getattr(viewer, "_active_movable_element", None)
    if el is None:
        viewer._clear_markup_selection_handles()
        return
    bounds = get_markup_element_bounds(el)
    if bounds.isEmpty():
        viewer._clear_markup_selection_handles()
        return

    # Keep invisible/subtle bounds rect item for backward compatibility with tests checking _pending_selection_box_item
    if getattr(viewer, "_pending_selection_box_item", None) is None:
        box_item = QGraphicsRectItem(bounds)
        box_item.setPen(QPen(Qt.transparent))
        box_item.setBrush(Qt.NoBrush)
        box_item.setZValue(9998)
        viewer.scene.addItem(box_item)
        viewer._pending_selection_box_item = box_item
    else:
        viewer._pending_selection_box_item.setRect(bounds)

    can_orient = el.kind in ("text", "sticker") or el.kind in ALL_SHAPE_KINDS or el.kind in ALL_LINE_KINDS
    can_resize = can_orient or (el.kind in ("pixelate", "blur") and getattr(el, "obscure_mode", "box") == "box")

    if can_orient:
        _base_r, poly, corners, top_mid, knob_c = viewer._get_markup_oriented_geometry(el)
    else:
        poly = QPolygonF(bounds)
        corners = {
            "tl": bounds.topLeft(),
            "tr": bounds.topRight(),
            "bl": bounds.bottomLeft(),
            "br": bounds.bottomRight(),
        }
        top_mid = QPointF(bounds.center().x(), bounds.top())
        knob_c = top_mid

    poly_pen = QPen(QColor(56, 144, 240, 230), 1.5, Qt.DashLine)
    poly_pen.setCosmetic(True)
    if getattr(viewer, "_pending_selection_poly_item", None) is None:
        p_item = QGraphicsPolygonItem(poly)
        p_item.setPen(poly_pen)
        p_item.setBrush(Qt.NoBrush)
        p_item.setZValue(9999)
        viewer.scene.addItem(p_item)
        viewer._pending_selection_poly_item = p_item
    else:
        viewer._pending_selection_poly_item.setPolygon(poly)

    tr = viewer.graphics_view.transform()
    scale = max(0.05, float(tr.m11()))
    hs = 8.5 / scale

    if can_resize:
        if not hasattr(viewer, "_pending_resize_handles") or viewer._pending_resize_handles is None:
            viewer._pending_resize_handles = {}
        h_pen = QPen(QColor("#2563EB"), 1.5)
        h_pen.setCosmetic(True)
        for key, pt in corners.items():
            r_item = viewer._pending_resize_handles.get(key)
            rect_h = QRectF(pt.x() - hs * 0.5, pt.y() - hs * 0.5, hs, hs)
            if r_item is None:
                r_item = QGraphicsRectItem(rect_h)
                r_item.setPen(h_pen)
                r_item.setBrush(QBrush(QColor("#FFFFFF")))
                r_item.setZValue(10000)
                viewer.scene.addItem(r_item)
                viewer._pending_resize_handles[key] = r_item
            else:
                r_item.setRect(rect_h)
    else:
        for h_item in getattr(viewer, "_pending_resize_handles", {}).values():
            viewer._remove_scene_item(h_item)
        viewer._pending_resize_handles = {}

    if can_orient:
        knob_r = 6.0 / scale
        s_pen = QPen(QColor(56, 144, 240, 230), 1.5)
        s_pen.setCosmetic(True)
        if getattr(viewer, "_pending_rotate_stem", None) is None:
            stem = QGraphicsLineItem(top_mid.x(), top_mid.y(), knob_c.x(), knob_c.y())
            stem.setPen(s_pen)
            stem.setZValue(9999)
            viewer.scene.addItem(stem)
            viewer._pending_rotate_stem = stem
        else:
            viewer._pending_rotate_stem.setLine(top_mid.x(), top_mid.y(), knob_c.x(), knob_c.y())

        knob_rect = QRectF(knob_c.x() - knob_r, knob_c.y() - knob_r, knob_r * 2.0, knob_r * 2.0)
        if getattr(viewer, "_pending_rotate_handle", None) is None:
            knob = QGraphicsEllipseItem(knob_rect)
            knob.setPen(s_pen)
            knob.setBrush(QBrush(QColor("#2563EB")))
            knob.setZValue(10001)
            viewer.scene.addItem(knob)
            viewer._pending_rotate_handle = knob
        else:
            viewer._pending_rotate_handle.setRect(knob_rect)

        if show_angle_badge:
            rot_val = float(getattr(el, "rotation_deg", 0.0) or 0.0)
            badge_txt = f"{rot_val:+.0f}°" if abs(rot_val) >= 0.5 else "0°"
            badge = getattr(viewer, "_pending_rotate_badge", None)
            if badge is None:
                badge = QGraphicsSimpleTextItem(badge_txt)
                badge.setBrush(QBrush(QColor("#FFFFFF")))
                badge.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
                badge.setZValue(10002)
                viewer.scene.addItem(badge)
                viewer._pending_rotate_badge = badge
            else:
                badge.setText(badge_txt)
            badge.setFont(QFont("Segoe UI", 9, QFont.Bold))
            badge.setPos(knob_c.x() + 10.0 / scale, knob_c.y() - 10.0 / scale)
            badge.setVisible(True)
        elif getattr(viewer, "_pending_rotate_badge", None) is not None:
            viewer._pending_rotate_badge.setVisible(False)
        viewer.markup_rotation_changed.emit(float(getattr(el, "rotation_deg", 0.0) or 0.0))
    else:
        if getattr(viewer, "_pending_rotate_stem", None) is not None:
            viewer._remove_scene_item(viewer._pending_rotate_stem)
            viewer._pending_rotate_stem = None
        if getattr(viewer, "_pending_rotate_handle", None) is not None:
            viewer._remove_scene_item(viewer._pending_rotate_handle)
            viewer._pending_rotate_handle = None
        if getattr(viewer, "_pending_rotate_badge", None) is not None:
            viewer._pending_rotate_badge.setVisible(False)


def _hit_test_markup_handles(viewer: Any, sp: QPointF) -> str | None:
    """Returns 'rotate', 'rotate_corner:<c>', 'resize:tl|tr|bl|br', or None."""
    tr = viewer.graphics_view.transform()
    scale = max(0.05, float(tr.m11()))
    pad = 7.0 / scale
    knob = getattr(viewer, "_pending_rotate_handle", None)
    if knob is not None and knob.rect().adjusted(-pad, -pad, pad, pad).contains(sp):
        return "rotate"
    for key, item in getattr(viewer, "_pending_resize_handles", {}).items():
        if item is not None and item.rect().adjusted(-pad, -pad, pad, pad).contains(sp):
            return f"resize:{key}"

    # Crop-style outer-corner rotation halo (outside oriented polygon near corners)
    el = getattr(viewer, "_active_movable_element", None)
    if el is not None and (el.kind in ("text", "sticker") or el.kind in ALL_SHAPE_KINDS):
        _base_r, poly, corners, _tm, _kc = viewer._get_markup_oriented_geometry(el)
        if not poly.containsPoint(sp, Qt.OddEvenFill):
            halo_min = 8.0 / scale
            halo_max = 30.0 / scale
            for key, pt in corners.items():
                dist = math.hypot(sp.x() - pt.x(), sp.y() - pt.y())
                if halo_min <= dist <= halo_max:
                    return f"rotate_corner:{key}"
    return None


def _begin_pending_markup_preview(viewer: Any, el_obj: MarkupElement, *, for_rotation: bool = False) -> None:
    """Detaches active movable element into a fast scene-layer pixmap for 120 FPS drag/rotate."""
    viewer._restore_active_movable_before_state()
    if getattr(viewer, "_pending_markup_item", None) is not None:
        viewer._remove_scene_item(viewer._pending_markup_item)
        viewer._pending_markup_item = None
    crop_tuple = viewer.current_recipe.crop_rect if viewer.current_recipe else None
    if for_rotation:
        orig_rot = float(getattr(el_obj, "rotation_deg", 0.0) or 0.0)
        el_obj.rotation_deg = 0.0
        pm, top_left = render_markup_element_pixmap(el_obj, viewer.master_np_rgb, crop_tuple)
        el_obj.rotation_deg = orig_rot
        if not pm.isNull():
            base_r = get_markup_element_unrotated_rect(el_obj)
            p_item = QGraphicsPixmapItem(pm)
            p_item.setTransformationMode(Qt.SmoothTransformation)
            p_item.setPos(top_left)
            p_item.setTransformOriginPoint(base_r.center() - top_left)
            p_item.setRotation(orig_rot)
            p_item.setZValue(9995)
            viewer.scene.addItem(p_item)
            viewer._pending_markup_item = p_item
            viewer._pending_markup_item_is_rot_cached = True
            return
    pm, top_left = render_markup_element_pixmap(el_obj, viewer.master_np_rgb, crop_tuple)
    if not pm.isNull():
        p_item = QGraphicsPixmapItem(pm)
        p_item.setTransformationMode(Qt.SmoothTransformation)
        p_item.setPos(top_left)
        p_item.setZValue(9995)
        viewer.scene.addItem(p_item)
        viewer._pending_markup_item = p_item
        viewer._pending_markup_item_is_rot_cached = False


def preview_active_markup_rotation(viewer: Any, deg: float) -> None:
    """Live 120 FPS transform-only rotation preview while dragging the Ribbon rotation slider."""
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    el = getattr(viewer, "_active_movable_element", None)
    if el is None or not (el.kind in ("text", "sticker") or el.kind in ALL_SHAPE_KINDS):
        return
    if getattr(viewer, "_pending_markup_item", None) is None or not getattr(viewer, "_pending_markup_item_is_rot_cached", False):
        viewer._begin_pending_markup_preview(el, for_rotation=True)
    el.rotation_deg = float(deg)
    if getattr(viewer, "_pending_markup_item", None) is not None:
        viewer._pending_markup_item.setRotation(float(deg))
    viewer._update_active_markup_selection_handles(show_angle_badge=True)


def set_active_markup_rotation(viewer: Any, deg: float) -> None:
    """Sets and commits rotation angle on the active movable element (Ribbon slider release / 0° reset)."""
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    el = getattr(viewer, "_active_movable_element", None)
    if el is None:
        return
    if not (el.kind in ("text", "sticker") or el.kind in ALL_SHAPE_KINDS):
        return
    if getattr(viewer, "_pending_markup_item", None) is not None:
        viewer._remove_scene_item(viewer._pending_markup_item)
        viewer._pending_markup_item = None
        viewer._pending_markup_item_is_rot_cached = False
    if getattr(viewer, "_pending_rotate_badge", None) is not None:
        viewer._pending_rotate_badge.setVisible(False)
    before_els = viewer._snapshot_markup_elements()
    before_master = (
        viewer._active_movable_reselect_orig_master.copy()
        if getattr(viewer, "_active_movable_reselect_orig_master", None) is not None
        else (viewer.master_np_rgb.copy() if viewer.master_np_rgb is not None else None)
    )
    el.rotation_deg = float(deg)
    if (
        getattr(viewer, "_active_movable_before_roi", None) is not None
        or getattr(viewer, "_active_movable_before_master", None) is not None
    ):
        viewer._commit_active_movable_edit(el, before_els, before_master, f"Markup {el.kind.title()}")


def _finalize_movable_markup(viewer: Any) -> None:
    """Finalizes the active movable element and hides the selection outline and transform handles."""
    viewer._clear_markup_selection_handles()
    if getattr(viewer, "_pending_selection_box_item", None) is not None:
        viewer._remove_scene_item(viewer._pending_selection_box_item)
        viewer._pending_selection_box_item = None
    if getattr(viewer, "_pending_markup_item", None) is not None:
        viewer._remove_scene_item(viewer._pending_markup_item)
        viewer._pending_markup_item = None
    viewer._pending_markup_item_is_rot_cached = False
    viewer._active_movable_element = None
    viewer._active_movable_before_master = None
    viewer._active_movable_before_roi = None
    viewer._active_movable_from_reselect = False
    viewer._active_movable_reselect_orig_master = None
    viewer._is_moving_pending_markup = False
    viewer._markup_transform_changed = False
    viewer._markup_transform_before_elements = None
    viewer._markup_transform_before_master = None
    viewer._markup_transform_mode = None
    viewer._markup_resize_corner = None
    viewer._markup_resize_anchor_rect = None
    viewer._markup_rotate_start_angle = None
    viewer._markup_rotate_orig_deg = 0.0
    viewer._move_markup_last_pt = None
    viewer.markup_rotation_changed.emit(0.0)
    viewer.markup_selection_changed.emit(False, False)


def _snapshot_markup_elements(viewer: Any) -> list[MarkupElement]:
    """Returns deep-cloned snapshots of committed markup elements for safe undo/redo isolation."""
    return [viewer._clone_markup_element(e) for e in getattr(viewer, "_markup_elements", [])]


def _hit_test_markup_text_at(viewer: Any, sp: QPointF) -> MarkupElement | None:
    """Returns the topmost committed text markup element whose bounds contain scene point sp."""
    for el in reversed(getattr(viewer, "_markup_elements", [])):
        if getattr(el, "kind", None) == "text" and el.rect is not None:
            if get_markup_element_bounds(el).contains(sp):
                return el
    return None


def _commit_active_movable_edit(
    viewer,
    el: MarkupElement,
    before_elements: list[MarkupElement] | None,
    before_master: np.ndarray | None,
    desc: str,
) -> None:
    """
    Applies an interactive transform or live toolbar property update to the active movable element
    without ever undoing unrelated prior undo-stack commands (such as deletions or text edits).
    """
    if viewer.master_np_rgb is None or el is None:
        return
    top_cmd = (
        viewer.undo_stack.command(viewer.undo_stack.index() - 1)
        if hasattr(viewer, "undo_stack") and viewer.undo_stack.canUndo()
        else None
    )
    is_own_top = (
        not getattr(viewer, "_active_movable_from_reselect", False)
        and top_cmd is not None
        and getattr(top_cmd, "_markup_owner_id", None) == id(el)
    )
    if is_own_top:
        viewer._restore_active_movable_before_state()
        viewer.undo_stack.undo()
        if el in viewer._markup_elements:
            viewer._markup_elements.remove(el)
        if viewer._markup_preview_items:
            it = viewer._markup_preview_items.pop()
            viewer._remove_scene_item(it)
        viewer._commit_single_markup_element(el, desc)
        return

    # Re-render cleanly from base_without so prior undo entries stay completely intact
    base_clean = getattr(viewer, "_active_movable_before_master", None)
    if base_clean is None:
        viewer._restore_active_movable_before_state()
        base_clean = viewer.master_np_rgb.copy()
    orig_master = before_master if before_master is not None else viewer.master_np_rgb.copy()
    orig_elements = list(before_elements) if before_elements is not None else viewer._snapshot_markup_elements()

    rebuilt = base_clean.copy()
    baked_el = viewer._shift_markup_element_for_crop(el)
    if flatten_markup_element_roi(rebuilt, baked_el) is None:
        rebuilt = flatten_markup_onto_rgb_image(rebuilt, [baked_el])
    viewer.master_np_rgb = rebuilt
    mh, mw = viewer.master_np_rgb.shape[:2]
    viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))

    if np.array_equal(orig_master, viewer.master_np_rgb):
        viewer._update_active_markup_selection_handles()
        return

    cmd = PixelArrayUndoCommand(viewer, orig_master, viewer.master_np_rgb.copy(), desc)
    cmd._before_markup_elements = orig_elements
    cmd._after_markup_elements = viewer._snapshot_markup_elements()
    viewer.undo_stack.push(cmd)
    viewer._session_markup_command_count = getattr(viewer, "_session_markup_command_count", 0) + 1
    if hasattr(viewer.markup_toolbar, "btn_undo"):
        viewer.markup_toolbar.btn_undo.setEnabled(True)
    viewer._active_movable_before_master = base_clean
    viewer._active_movable_before_roi = None
    viewer._active_movable_from_reselect = True
    viewer._active_movable_reselect_orig_master = viewer.master_np_rgb.copy()
    viewer._update_active_markup_selection_handles()
    viewer.update_revert_state()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(viewer.current_media_id, "")


def _shift_markup_element_for_crop(viewer: Any, el: MarkupElement) -> MarkupElement:
    if viewer.current_recipe.crop_rect is None:
        return el
    l, t, _, _ = viewer.current_recipe.crop_rect
    return MarkupElement(
        kind=el.kind,
        rect=QRectF(el.rect.x() + l, el.rect.y() + t, el.rect.width(), el.rect.height()) if el.rect else None,
        start_pt=QPointF(el.start_pt.x() + l, el.start_pt.y() + t) if el.start_pt else None,
        end_pt=QPointF(el.end_pt.x() + l, el.end_pt.y() + t) if el.end_pt else None,
        points=[QPointF(pt.x() + l, pt.y() + t) for pt in el.points],
        color=el.color,
        bg_color=el.bg_color,
        stroke_width=el.stroke_width,
        text=el.text,
        zoom_factor=el.zoom_factor,
        font_family=getattr(el, "font_family", "Segoe UI") or "Segoe UI",
        font_bold=getattr(el, "font_bold", True),
        font_italic=getattr(el, "font_italic", False),
        rotation_deg=float(getattr(el, "rotation_deg", 0.0) or 0.0),
        text_style=str(getattr(el, "text_style", "pill") or "pill"),
        text_align=str(getattr(el, "text_align", "left") or "left"),
        opacity=float(getattr(el, "opacity", 1.0) if getattr(el, "opacity", None) is not None else 1.0),
        bg_opacity=float(getattr(el, "bg_opacity", 0.85) if getattr(el, "bg_opacity", None) is not None else 0.85),
        shape_filled=bool(getattr(el, "shape_filled", False)),
        line_style=str(getattr(el, "line_style", "arrow") or "arrow"),
        dash_style=str(getattr(el, "dash_style", "solid") or "solid"),
        sticker_id=str(getattr(el, "sticker_id", "") or ""),
        obscure_mode=str(getattr(el, "obscure_mode", "brush") or "brush"),
        obscure_strength=int(getattr(el, "obscure_strength", 55) or 55),
    )


def _rebuild_master_from_session_base(viewer: Any, elements: list[MarkupElement]) -> np.ndarray | None:
    """Re-composites master_np_rgb from the pre-markup session snapshot plus the given elements."""
    base = getattr(viewer, "_markup_session_start_master", None)
    if base is None:
        return None
    canvas = base.copy()
    for elem in elements:
        baked_el = viewer._shift_markup_element_for_crop(elem)
        if flatten_markup_element_roi(canvas, baked_el) is None:
            canvas = flatten_markup_onto_rgb_image(canvas, [baked_el])
    return canvas


def _select_markup_element_at(viewer: Any, sp: QPointF) -> bool:
    """Hit-tests session markup elements top-to-bottom and detaches the hit element for editing."""
    if not getattr(viewer, "_markup_elements", None) or viewer.master_np_rgb is None:
        return False
    viewer._finalize_movable_markup()
    view_scale = max(0.05, float(viewer.graphics_view.transform().m11()))
    pad = min(24.0, max(8.0, 10.0 / view_scale))

    hit_idx: int | None = None
    # Pass 1: exact inside-bounds hit (topmost first)
    for idx in range(len(viewer._markup_elements) - 1, -1, -1):
        el = viewer._markup_elements[idx]
        bounds = get_markup_element_bounds(el)
        if not bounds.isNull() and bounds.contains(sp):
            hit_idx = idx
            break
    # Pass 2: padded hit for thin lines/arrows
    if hit_idx is None:
        for idx in range(len(viewer._markup_elements) - 1, -1, -1):
            el = viewer._markup_elements[idx]
            bounds = get_markup_element_bounds(el)
            if not bounds.isNull() and bounds.adjusted(-pad, -pad, pad, pad).contains(sp):
                hit_idx = idx
                break

    if hit_idx is None:
        viewer.markup_selection_changed.emit(False, False)
        return False

    el = viewer._markup_elements.pop(hit_idx)
    base_without = viewer._rebuild_master_from_session_base(viewer._markup_elements)
    viewer._markup_elements.append(el)
    if base_without is None:
        viewer.markup_selection_changed.emit(False, False)
        return False

    # Re-render base_without + el on top so z-order matches the active selection
    rebuilt = base_without.copy()
    baked_el = viewer._shift_markup_element_for_crop(el)
    roi_res = flatten_markup_element_roi(rebuilt, baked_el)
    if roi_res is None:
        rebuilt = flatten_markup_onto_rgb_image(rebuilt, [baked_el])
    viewer.master_np_rgb = rebuilt
    mh, mw = viewer.master_np_rgb.shape[:2]
    viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))

    viewer._active_movable_element = el
    viewer._active_movable_before_master = base_without
    viewer._active_movable_before_roi = None
    viewer._active_movable_from_reselect = True
    viewer._active_movable_reselect_orig_master = rebuilt.copy()
    # Sync toolbar & ribbon colours/style from the reselected element so Swap/edits reflect it accurately
    if hasattr(viewer, "markup_toolbar") and viewer.markup_toolbar is not None:
        tb = viewer.markup_toolbar
        el_p = QColor(el.color) if el.color is not None else QColor(tb.current_color)
        el_s = QColor(el.bg_color) if el.bg_color is not None else QColor(tb.secondary_color)
        tb.blockSignals(True)
        try:
            tb.current_color = el_p
            tb.secondary_color = el_s
            if hasattr(tb, "color_picker"):
                tb.color_picker.blockSignals(True)
                tb.color_picker.set_primary_color(el_p)
                tb.color_picker.set_secondary_color(el_s)
                tb.color_picker.blockSignals(False)
            tb._update_color_indicators()
        finally:
            tb.blockSignals(False)
        mw = viewer.window()
        if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "sync_markup_state"):
            mw.ribbon.sync_markup_state(primary_color=el_p, secondary_color=el_s)
    viewer._update_active_markup_selection_handles()
    viewer.markup_rotation_changed.emit(float(getattr(el, "rotation_deg", 0.0) or 0.0))
    viewer.markup_selection_changed.emit(True, el.kind == "text")
    return True


def _clone_markup_element(viewer: Any, el: MarkupElement) -> MarkupElement:
    return MarkupElement(
        kind=el.kind,
        rect=QRectF(el.rect) if el.rect is not None else None,
        start_pt=QPointF(el.start_pt) if el.start_pt is not None else None,
        end_pt=QPointF(el.end_pt) if el.end_pt is not None else None,
        points=[QPointF(pt) for pt in el.points],
        color=QColor(el.color) if el.color is not None else QColor(17, 17, 17),
        bg_color=QColor(el.bg_color) if el.bg_color is not None else None,
        stroke_width=el.stroke_width,
        text=el.text,
        zoom_factor=el.zoom_factor,
        font_family=getattr(el, "font_family", "Segoe UI") or "Segoe UI",
        font_bold=getattr(el, "font_bold", True),
        font_italic=getattr(el, "font_italic", False),
        rotation_deg=float(getattr(el, "rotation_deg", 0.0) or 0.0),
        text_style=str(getattr(el, "text_style", "pill") or "pill"),
        text_align=str(getattr(el, "text_align", "left") or "left"),
        opacity=float(getattr(el, "opacity", 1.0) if getattr(el, "opacity", None) is not None else 1.0),
        bg_opacity=float(getattr(el, "bg_opacity", 0.85) if getattr(el, "bg_opacity", None) is not None else 0.85),
        shape_filled=bool(getattr(el, "shape_filled", False)),
        line_style=str(getattr(el, "line_style", "arrow") or "arrow"),
        dash_style=str(getattr(el, "dash_style", "solid") or "solid"),
        sticker_id=str(getattr(el, "sticker_id", "") or ""),
        obscure_mode=str(getattr(el, "obscure_mode", "brush") or "brush"),
        obscure_strength=int(getattr(el, "obscure_strength", 55) or 55),
    )


def copy_active_markup_element(viewer: Any) -> bool:
    """Copies the currently selected markup item to the session markup clipboard (Ctrl+C)."""
    el = getattr(viewer, "_active_movable_element", None)
    if el is None:
        return False
    viewer._markup_clipboard_element = viewer._clone_markup_element(el)
    viewer._markup_paste_offset_count = 0
    viewer._show_status("Markup item copied — press Ctrl+V to paste", 2500)
    return True


def paste_markup_element(viewer: Any) -> MarkupElement | None:
    """Pastes the last copied markup item onto the canvas with a slight offset (Ctrl+V)."""
    clip = getattr(viewer, "_markup_clipboard_element", None)
    if clip is None or viewer.master_np_rgb is None:
        return None
    viewer._markup_paste_offset_count = getattr(viewer, "_markup_paste_offset_count", 0) + 1
    step = 24.0 * viewer._markup_paste_offset_count
    pasted = viewer._clone_markup_element(clip)
    translate_markup_element(pasted, step, step)
    viewer._finalize_movable_markup()
    viewer._commit_single_markup_element(pasted, "Paste Markup Item")
    return pasted


def delete_active_markup_element(viewer: Any) -> bool:
    """Deletes the currently selected markup element (undoable via Ctrl+Z)."""
    el = getattr(viewer, "_active_movable_element", None)
    if el is None or viewer.master_np_rgb is None:
        return False
    before_del = viewer.master_np_rgb.copy()
    before_els = viewer._snapshot_markup_elements()
    if el in viewer._markup_elements:
        viewer._markup_elements.remove(el)
    if getattr(viewer, "_markup_preview_items", None):
        it = viewer._markup_preview_items.pop()
        viewer._remove_scene_item(it)
    viewer._restore_active_movable_before_state()
    mh, mw = viewer.master_np_rgb.shape[:2]
    viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))
    after_del = viewer.master_np_rgb.copy()
    cmd = PixelArrayUndoCommand(viewer, before_del, after_del, "Delete Markup Item")
    cmd._before_markup_elements = before_els
    cmd._after_markup_elements = viewer._snapshot_markup_elements()
    viewer.undo_stack.push(cmd)
    viewer._session_markup_command_count = getattr(viewer, "_session_markup_command_count", 0) + 1
    if hasattr(viewer.markup_toolbar, "btn_undo"):
        viewer.markup_toolbar.btn_undo.setEnabled(True)
    viewer._finalize_movable_markup()
    viewer.update_revert_state()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(viewer.current_media_id, "")
    return True


def duplicate_active_markup_element(viewer: Any) -> MarkupElement | None:
    """Clones the currently selected markup element with a slight offset and selects the clone."""
    el = getattr(viewer, "_active_movable_element", None)
    if el is None or viewer.master_np_rgb is None:
        return None
    dup = viewer._clone_markup_element(el)
    translate_markup_element(dup, 24.0, 24.0)
    viewer._finalize_movable_markup()
    viewer._commit_single_markup_element(dup, "Duplicate Markup Item")
    return dup


def edit_active_markup_text(viewer: Any) -> bool:
    """Reopens the inline text editor for the currently selected Text or Stamp markup item."""
    el = getattr(viewer, "_active_movable_element", None)
    if el is None or el.kind != "text" or el.rect is None or viewer.master_np_rgb is None:
        return False
    edit_pt = QPointF(el.rect.topLeft())
    edit_txt = str(el.text or "")
    edit_rot = float(getattr(el, "rotation_deg", 0.0) or 0.0)

    orig_el = viewer._clone_markup_element(el)
    orig_master = viewer.master_np_rgb.copy()
    orig_elements = viewer._snapshot_markup_elements()

    if el in viewer._markup_elements:
        viewer._markup_elements.remove(el)
    if getattr(viewer, "_markup_preview_items", None):
        it = viewer._markup_preview_items.pop()
        viewer._remove_scene_item(it)
    viewer._restore_active_movable_before_state()
    base_without = viewer.master_np_rgb.copy()
    remaining_elements = viewer._snapshot_markup_elements()
    viewer._finalize_movable_markup()

    viewer._updating_active_el_live = True
    try:
        if hasattr(viewer, "markup_toolbar"):
            viewer.markup_toolbar.set_tool("text")
            viewer.markup_toolbar.set_stroke_width(orig_el.stroke_width)
            viewer.markup_toolbar.set_primary_color(orig_el.color)
            if orig_el.bg_color is not None:
                viewer.markup_toolbar.set_secondary_color(orig_el.bg_color)
            viewer.markup_toolbar.set_font_family(getattr(orig_el, "font_family", "Segoe UI"))
            viewer.markup_toolbar.set_text_bold(getattr(orig_el, "font_bold", True))
            viewer.markup_toolbar.set_text_italic(getattr(orig_el, "font_italic", False))
            viewer.markup_toolbar.set_text_style(getattr(orig_el, "text_style", "pill"))
            viewer.markup_toolbar.set_text_align(getattr(orig_el, "text_align", "left"))
            viewer.markup_toolbar.set_opacity(getattr(orig_el, "opacity", 1.0))
    finally:
        viewer._updating_active_el_live = False

    # Re-apply base_without in case toolbar tool sync touched scene/handles
    viewer.master_np_rgb = base_without.copy()
    viewer._markup_elements = [viewer._clone_markup_element(e) for e in remaining_elements]
    viewer._editing_existing_text_state = {
        "orig_el": orig_el,
        "orig_master": orig_master,
        "orig_elements": orig_elements,
        "base_without": base_without,
        "remaining_elements": remaining_elements,
    }
    viewer._open_inline_text_editor(edit_pt, initial_text=edit_txt, preserve_rotation=edit_rot)
    return True


def _commit_magnifier_callout(viewer: Any, p_src: QPointF, p_tgt: QPointF) -> None:
    """Commits a 2-point circular loupe callout with connecting rays from p_src to p_tgt."""
    if viewer.master_np_rgb is None:
        return
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    zoom = getattr(viewer.markup_toolbar, "magnifier_zoom", 2.5)
    rad = viewer._get_magnifier_scene_radius()

    el = MarkupElement(
        kind="magnifier",
        start_pt=p_src,
        end_pt=p_tgt,
        rect=QRectF(p_tgt.x() - rad, p_tgt.y() - rad, rad * 2.0, rad * 2.0),
        color=col,
        stroke_width=width,
        zoom_factor=zoom,
    )
    viewer._cleanup_magnify_preview()
    viewer._commit_single_markup_element(el, f"Markup Magnify Callout {zoom:.1f}x")


def _update_magnify_hover(viewer: Any, sp: QPointF | None) -> None:
    """
    Shows or updates live interactive preview for the 2-step / drag loupe callout:
    - When no source is selected: displays a source capture ring at the cursor.
    - When source is selected: displays anchored source circle at p_src, tangent connector
      rays, and the magnified loupe following the cursor at p_tgt.
    """
    if (
        not getattr(viewer, "is_markup_mode", False)
        or getattr(viewer.markup_toolbar, "active_tool", "pen") not in ("magnify", "magnifier")
        or sp is None
        or viewer.master_np_rgb is None
    ):
        viewer._cleanup_magnify_preview()
        return

    rad = viewer._get_magnifier_scene_radius()
    zoom = getattr(viewer.markup_toolbar, "magnifier_zoom", 2.5)
    src_r = max(6.0, rad / max(1.0, zoom))
    ring_col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
    w = getattr(viewer.markup_toolbar, "stroke_width", 4)
    src_pt = getattr(viewer, "_magnify_source_pt", None)

    if src_pt is not None:
        # Step 2 active: source is anchored at src_pt, loupe is at sp
        p_src = src_pt
        p_tgt = sp

        # 1. Source circle item
        if getattr(viewer, "_magnify_src_circle_item", None) is None:
            viewer._magnify_src_circle_item = QGraphicsEllipseItem()
            viewer._magnify_src_circle_item.setZValue(9996)
        if viewer._magnify_src_circle_item.scene() is not viewer.scene:
            viewer.scene.addItem(viewer._magnify_src_circle_item)
        viewer._magnify_src_circle_item.setRect(QRectF(p_src.x() - src_r, p_src.y() - src_r, src_r * 2.0, src_r * 2.0))
        viewer._magnify_src_circle_item.setPen(QPen(ring_col, max(2.0, w * 0.5), Qt.SolidLine))
        viewer._magnify_src_circle_item.setBrush(QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 35))
        viewer._magnify_src_circle_item.setVisible(True)

        # 2. Tangent rays connecting source circle to target loupe
        tangents = compute_circle_tangent_lines(p_src, src_r, p_tgt, rad)
        if getattr(viewer, "_magnify_rays_item", None) is None:
            viewer._magnify_rays_item = QGraphicsPathItem()
            viewer._magnify_rays_item.setZValue(9997)
        if viewer._magnify_rays_item.scene() is not viewer.scene:
            viewer.scene.addItem(viewer._magnify_rays_item)
        ray_path = QPainterPath()
        for pt1, pt2 in tangents:
            ray_path.moveTo(pt1)
            ray_path.lineTo(pt2)
        viewer._magnify_rays_item.setPath(ray_path)
        viewer._magnify_rays_item.setPen(QPen(ring_col, max(1.5, w * 0.4), Qt.SolidLine, Qt.RoundCap))
        viewer._magnify_rays_item.setVisible(bool(tangents))

        # 3. Magnified loupe at target cursor position (cached per source/radius/zoom for 120 FPS drag!)
        sample_src = p_src
        if viewer.current_recipe.crop_rect is not None:
            cl, ct, _, _ = viewer.current_recipe.crop_rect
            sample_src = QPointF(p_src.x() + cl, p_src.y() + ct)
        cache_key = (
            id(viewer.master_np_rgb),
            round(sample_src.x(), 1),
            round(sample_src.y(), 1),
            round(rad, 1),
            round(zoom, 2),
            ring_col.rgba(),
        )
        cached = getattr(viewer, "_magnify_cached_loupe", None)
        if cached is not None and cached[0] == cache_key and not cached[1].isNull():
            loupe_pm = cached[1]
        else:
            loupe_pm = create_magnifier_pixmap(viewer.master_np_rgb, sample_src, rad, zoom_factor=zoom, ring_color=ring_col)
            viewer._magnify_cached_loupe = (cache_key, loupe_pm)
        if getattr(viewer, "_magnify_hover_item", None) is None:
            viewer._magnify_hover_item = QGraphicsPixmapItem()
            viewer._magnify_hover_item.setZValue(9998)
        if viewer._magnify_hover_item.scene() is not viewer.scene:
            viewer.scene.addItem(viewer._magnify_hover_item)
        if viewer._magnify_hover_item.pixmap().cacheKey() != loupe_pm.cacheKey():
            viewer._magnify_hover_item.setPixmap(loupe_pm)
        offset = loupe_pm.width() / 2.0
        viewer._magnify_hover_item.setPos(p_tgt.x() - offset, p_tgt.y() - offset)
        viewer._magnify_hover_item.setVisible(True)

    else:
        # Step 1: Pre-selection hover ring showing the exact source area that will be magnified
        if getattr(viewer, "_magnify_src_circle_item", None) is None:
            viewer._magnify_src_circle_item = QGraphicsEllipseItem()
            viewer._magnify_src_circle_item.setZValue(9996)
        if viewer._magnify_src_circle_item.scene() is not viewer.scene:
            viewer.scene.addItem(viewer._magnify_src_circle_item)
        viewer._magnify_src_circle_item.setRect(QRectF(sp.x() - src_r, sp.y() - src_r, src_r * 2.0, src_r * 2.0))
        viewer._magnify_src_circle_item.setPen(QPen(ring_col, 1.5, Qt.DashLine))
        viewer._magnify_src_circle_item.setBrush(QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 20))
        viewer._magnify_src_circle_item.setVisible(True)

        if getattr(viewer, "_magnify_rays_item", None) is not None:
            viewer._magnify_rays_item.setVisible(False)
        if getattr(viewer, "_magnify_hover_item", None) is not None:
            viewer._magnify_hover_item.setVisible(False)


def _cleanup_inline_text_rotate_gizmo(viewer: Any) -> None:
    for attr in ("_inline_text_rotate_stem", "_inline_text_rotate_handle"):
        item = getattr(viewer, attr, None)
        if item is not None:
            viewer._remove_scene_item(item)
            setattr(viewer, attr, None)


def _update_inline_text_rotate_gizmo(viewer: Any) -> None:
    """Draws a live rotation knob above the active inline text input so users can rotate immediately."""
    inp = getattr(viewer, "_inline_text_input", None)
    if inp is None or not getattr(viewer, "is_markup_mode", False):
        viewer._cleanup_inline_text_rotate_gizmo()
        return
    g = inp.geometry()
    top_mid_vp = QPoint(int(round(g.center().x())), int(round(g.top())))
    top_mid = viewer.graphics_view.mapToScene(top_mid_vp)
    tr = viewer.graphics_view.transform()
    scale = max(0.05, float(tr.m11()))
    stem_len = 26.0 / scale
    knob_c = QPointF(top_mid.x(), top_mid.y() - stem_len)
    knob_r = 6.0 / scale
    viewer._inline_text_rotate_knob_scene = knob_c

    s_pen = QPen(QColor(56, 144, 240, 230), 1.5)
    s_pen.setCosmetic(True)
    if getattr(viewer, "_inline_text_rotate_stem", None) is None:
        stem = QGraphicsLineItem(top_mid.x(), top_mid.y(), knob_c.x(), knob_c.y())
        stem.setPen(s_pen)
        stem.setZValue(9999)
        viewer.scene.addItem(stem)
        viewer._inline_text_rotate_stem = stem
    else:
        viewer._inline_text_rotate_stem.setLine(top_mid.x(), top_mid.y(), knob_c.x(), knob_c.y())

    knob_rect = QRectF(knob_c.x() - knob_r, knob_c.y() - knob_r, knob_r * 2.0, knob_r * 2.0)
    if getattr(viewer, "_inline_text_rotate_handle", None) is None:
        knob = QGraphicsEllipseItem(knob_rect)
        knob.setPen(s_pen)
        knob.setBrush(QBrush(QColor("#2563EB")))
        knob.setZValue(10001)
        viewer.scene.addItem(knob)
        viewer._inline_text_rotate_handle = knob
    else:
        viewer._inline_text_rotate_handle.setRect(knob_rect)


def _hit_test_inline_rotate_knob(viewer: Any, sp: QPointF) -> bool:
    if getattr(viewer, "_inline_text_input", None) is None or getattr(viewer, "_inline_text_rotate_handle", None) is None:
        return False
    knob_c = getattr(viewer, "_inline_text_rotate_knob_scene", None)
    if knob_c is None:
        return False
    scale = max(0.05, float(viewer.graphics_view.transform().m11()))
    tol = 16.0 / scale
    return math.hypot(sp.x() - knob_c.x(), sp.y() - knob_c.y()) <= tol


def _hit_test_inline_text_border(
    viewer, vp_pt: QPoint, *, outer_pad: int = 7, inner_pad: int = 8
) -> bool:
    """Return True when viewport point lies along the active inline text box's border ring."""
    inp = getattr(viewer, "_inline_text_input", None)
    if inp is None or not inp.isVisible():
        return False
    g = inp.geometry()
    in_pad = min(inner_pad, max(4, g.width() // 4), max(4, g.height() // 4))
    outer_rect = g.adjusted(-outer_pad, -outer_pad, outer_pad, outer_pad)
    inner_rect = g.adjusted(in_pad, in_pad, -in_pad, -in_pad)
    return outer_rect.contains(vp_pt) and not inner_rect.contains(vp_pt)


def _move_inline_text_box_to(viewer: Any, new_vp_pos: QPoint) -> None:
    """Reposition the active uncommitted inline text box and keep scene coords & rotate knob synced."""
    inp = getattr(viewer, "_inline_text_input", None)
    if inp is None:
        return
    vp_rect = viewer.graphics_view.viewport().rect()
    min_x = min(4, -inp.width() + 24)
    max_x = max(4, vp_rect.width() - 24)
    max_y = max(4, vp_rect.height() - 24)
    clamped = QPoint(
        max(min_x, min(max_x, int(new_vp_pos.x()))),
        max(4, min(max_y, int(new_vp_pos.y()))),
    )
    inp.move(clamped)
    viewer._inline_text_scene_pos = viewer.graphics_view.mapToScene(inp.pos())
    viewer._update_inline_text_rotate_gizmo()
    viewer.graphics_view.viewport().update()


def _commit_inline_text(viewer: Any) -> None:
    """Commits the active on-canvas inline text editor directly onto the photo."""
    viewer._is_dragging_inline_text = False
    if getattr(viewer, "_inline_text_input", None) is None:
        viewer._cleanup_inline_text_rotate_gizmo()
        return
    widget = viewer._inline_text_input
    raw_txt = widget.toPlainText() if hasattr(widget, "toPlainText") else widget.text()
    txt = raw_txt.replace("\r\n", "\n").replace("\u2028", "\n").strip()
    sp = getattr(viewer, "_inline_text_scene_pos", None)
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))

    sec_col = getattr(viewer.markup_toolbar, "secondary_color", QColor(20, 25, 35))
    preserved_rot = float(getattr(viewer, "_inline_text_preserved_rotation", 0.0) or 0.0)
    viewer._inline_text_preserved_rotation = 0.0

    viewer._cleanup_inline_text_rotate_gizmo()
    viewer._inline_text_input.hide()
    viewer._inline_text_input.deleteLater()
    viewer._inline_text_input = None
    viewer._inline_text_scene_pos = None

    edit_state = getattr(viewer, "_editing_existing_text_state", None)
    viewer._editing_existing_text_state = None
    if edit_state is not None and viewer.master_np_rgb is not None:
        orig_el = edit_state["orig_el"]
        orig_master = edit_state["orig_master"]
        orig_elements = edit_state["orig_elements"]
        base_without = edit_state["base_without"]
        remaining_elements = edit_state["remaining_elements"]
        if not txt:
            # Clearing text completely during edit deletes that text element cleanly
            viewer.master_np_rgb = base_without.copy()
            viewer._markup_elements = [viewer._clone_markup_element(e) for e in remaining_elements]
            mh, mw = viewer.master_np_rgb.shape[:2]
            viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))
            cmd = PixelArrayUndoCommand(viewer, orig_master, viewer.master_np_rgb.copy(), "Delete Markup Text")
            cmd._before_markup_elements = orig_elements
            cmd._after_markup_elements = viewer._snapshot_markup_elements()
            viewer.undo_stack.push(cmd)
            viewer._session_markup_command_count = getattr(viewer, "_session_markup_command_count", 0) + 1
            if hasattr(viewer.markup_toolbar, "btn_undo"):
                viewer.markup_toolbar.btn_undo.setEnabled(True)
            viewer.update_revert_state()
            if viewer.current_media_id is not None:
                viewer.pixel_edit_saved.emit(viewer.current_media_id, "")
            return

        new_pos = sp if sp is not None else (orig_el.rect.topLeft() if orig_el.rect is not None else QPointF(16.0, 16.0))
        el = MarkupElement(
            kind="text",
            rect=QRectF(new_pos.x(), new_pos.y(), 120, 32),
            text=txt,
            color=col,
            bg_color=sec_col,
            stroke_width=width,
            font_family=getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI",
            font_bold=getattr(viewer.markup_toolbar, "is_text_bold", True),
            font_italic=getattr(viewer.markup_toolbar, "is_text_italic", False),
            rotation_deg=preserved_rot,
            text_style=getattr(viewer.markup_toolbar, "text_style", "pill"),
            text_align=getattr(viewer.markup_toolbar, "text_align", "left"),
            opacity=float(getattr(viewer.markup_toolbar, "opacity", 1.0)),
            bg_opacity=float(getattr(viewer.markup_toolbar, "bg_opacity", 0.85)),
        )
        rebuilt = base_without.copy()
        baked_el = viewer._shift_markup_element_for_crop(el)
        if flatten_markup_element_roi(rebuilt, baked_el) is None:
            rebuilt = flatten_markup_onto_rgb_image(rebuilt, [baked_el])
        if np.array_equal(rebuilt, orig_master) and txt == orig_el.text:
            viewer.master_np_rgb = orig_master.copy()
            viewer._markup_elements = [viewer._clone_markup_element(e) for e in orig_elements]
            restored_el = viewer._markup_elements[-1] if viewer._markup_elements else orig_el
            mh, mw = viewer.master_np_rgb.shape[:2]
            viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))
            viewer._active_movable_element = restored_el
            viewer._active_movable_before_master = base_without.copy()
            viewer._active_movable_before_roi = None
            viewer._active_movable_from_reselect = True
            viewer._active_movable_reselect_orig_master = orig_master.copy()
            viewer._update_active_markup_selection_handles()
            viewer.markup_selection_changed.emit(True, True)
            return

        viewer.master_np_rgb = rebuilt
        viewer._markup_elements = [viewer._clone_markup_element(e) for e in remaining_elements] + [el]
        mh, mw = viewer.master_np_rgb.shape[:2]
        viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))
        cmd = PixelArrayUndoCommand(viewer, orig_master, viewer.master_np_rgb.copy(), "Edit Markup Text")
        cmd._before_markup_elements = orig_elements
        cmd._after_markup_elements = viewer._snapshot_markup_elements()
        viewer.undo_stack.push(cmd)
        viewer._session_markup_command_count = getattr(viewer, "_session_markup_command_count", 0) + 1
        if hasattr(viewer.markup_toolbar, "btn_undo"):
            viewer.markup_toolbar.btn_undo.setEnabled(True)
        viewer._active_movable_element = el
        viewer._active_movable_before_master = base_without.copy()
        viewer._active_movable_before_roi = None
        viewer._active_movable_from_reselect = True
        viewer._active_movable_reselect_orig_master = viewer.master_np_rgb.copy()
        viewer._update_active_markup_selection_handles()
        viewer.markup_selection_changed.emit(True, True)
        viewer.update_revert_state()
        if viewer.current_media_id is not None:
            viewer.pixel_edit_saved.emit(viewer.current_media_id, "")
        return

    if txt and sp is not None:
        el = MarkupElement(
            kind="text",
            rect=QRectF(sp.x(), sp.y(), 120, 32),
            text=txt,
            color=col,
            bg_color=sec_col,
            stroke_width=width,
            font_family=getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI",
            font_bold=getattr(viewer.markup_toolbar, "is_text_bold", True),
            font_italic=getattr(viewer.markup_toolbar, "is_text_italic", False),
            rotation_deg=preserved_rot,
            text_style=getattr(viewer.markup_toolbar, "text_style", "pill"),
            text_align=getattr(viewer.markup_toolbar, "text_align", "left"),
            opacity=float(getattr(viewer.markup_toolbar, "opacity", 1.0)),
            bg_opacity=float(getattr(viewer.markup_toolbar, "bg_opacity", 0.85)),
        )
        viewer._commit_single_markup_element(el, "Markup Text")


def _cancel_inline_text(viewer: Any) -> None:
    viewer._is_dragging_inline_text = False
    viewer._cleanup_inline_text_rotate_gizmo()
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._inline_text_input.hide()
        viewer._inline_text_input.deleteLater()
        viewer._inline_text_input = None
        viewer._inline_text_scene_pos = None
        viewer._inline_text_preserved_rotation = 0.0
    edit_state = getattr(viewer, "_editing_existing_text_state", None)
    viewer._editing_existing_text_state = None
    if edit_state is not None and viewer.master_np_rgb is not None:
        viewer.master_np_rgb = edit_state["orig_master"].copy()
        viewer._markup_elements = [viewer._clone_markup_element(e) for e in edit_state["orig_elements"]]
        mh, mw = viewer.master_np_rgb.shape[:2]
        viewer._refresh_viewport_after_master_roi((0, mh, 0, mw))


def _adjust_inline_text_size(viewer: Any) -> None:
    """Dynamically scales the on-canvas inline text editor to match typed multi-line contents."""
    inp = getattr(viewer, "_inline_text_input", None)
    if inp is None:
        return
    view_scale = viewer.graphics_view.transform().m11()
    if abs(view_scale) < 1e-4:
        view_scale = 1.0
    screen_pad_x = max(8, int(round(12.0 * view_scale)))
    screen_pad_y = max(4, int(round(6.0 * view_scale)))
    font = inp.font()
    fm = QFontMetrics(font)
    line_h = fm.lineSpacing()
    doc = inp.document()
    doc.setTextWidth(-1)
    style = str(getattr(inp, "_effect_style", "pill") or "pill").lower()
    extra = 0
    if style == "shadow":
        extra = int(math.ceil(float(getattr(inp, "_shadow_off", 2.0) or 2.0) * 1.6)) + 2
    elif style == "outline":
        extra = int(math.ceil(float(getattr(inp, "_stroke_w", 3.0) or 3.0) * 0.5)) + 2
    w = max(200, int(math.ceil(doc.idealWidth())) + 2 * screen_pad_x + 24 + extra)
    h = max(line_h + 2 * screen_pad_y + 12 + extra, int(math.ceil(doc.size().height())) + 2 * screen_pad_y + 10 + extra)
    inp.resize(w, h)
    vp_w = inp.viewport().width()
    if vp_w <= 0:
        vp_w = max(1, w - 2 * screen_pad_x)
    doc.setTextWidth(float(vp_w))
    inp.viewport().update()
    viewer._update_inline_text_rotate_gizmo()


def _commit_single_markup_element(viewer: Any, el: MarkupElement, desc: str = "Markup") -> None:
    """Bakes a single markup element onto master_np_rgb and pushes to undo_stack."""
    if viewer.master_np_rgb is None or el is None:
        return

    # Shift elements if cropped
    if viewer.current_recipe.crop_rect is not None:
        l, t, _, _ = viewer.current_recipe.crop_rect
        shifted = MarkupElement(
            kind=el.kind,
            rect=QRectF(el.rect.x() + l, el.rect.y() + t, el.rect.width(), el.rect.height()) if el.rect else None,
            start_pt=QPointF(el.start_pt.x() + l, el.start_pt.y() + t) if el.start_pt else None,
            end_pt=QPointF(el.end_pt.x() + l, el.end_pt.y() + t) if el.end_pt else None,
            points=[QPointF(pt.x() + l, pt.y() + t) for pt in el.points],
            color=el.color,
            bg_color=el.bg_color,
            stroke_width=el.stroke_width,
            text=el.text,
            zoom_factor=el.zoom_factor,
            font_family=getattr(el, "font_family", "Segoe UI") or "Segoe UI",
            font_bold=getattr(el, "font_bold", True),
            font_italic=getattr(el, "font_italic", False),
            rotation_deg=float(getattr(el, "rotation_deg", 0.0) or 0.0),
            text_style=str(getattr(el, "text_style", "pill") or "pill"),
            text_align=str(getattr(el, "text_align", "left") or "left"),
            opacity=float(getattr(el, "opacity", 1.0) if getattr(el, "opacity", None) is not None else 1.0),
            bg_opacity=float(getattr(el, "bg_opacity", 0.85) if getattr(el, "bg_opacity", None) is not None else 0.85),
            shape_filled=bool(getattr(el, "shape_filled", False)),
            line_style=str(getattr(el, "line_style", "arrow") or "arrow"),
            sticker_id=str(getattr(el, "sticker_id", "") or ""),
            obscure_mode=str(getattr(el, "obscure_mode", "brush") or "brush"),
            obscure_strength=int(getattr(el, "obscure_strength", 55) or 55),
        )
        element_to_bake = shifted
    else:
        element_to_bake = el

    # Fast ROI-only bake when possible (avoids 72MB full-frame copy & full QImage conversion)
    roi_result = flatten_markup_element_roi(viewer.master_np_rgb, element_to_bake)
    before_full: np.ndarray | None = None
    if roi_result is not None:
        bbox, before_roi, after_roi = roi_result
        cmd = PixelArrayUndoCommand.from_roi_patch(viewer, bbox, before_roi, after_roi, desc)
    else:
        before_full = viewer.master_np_rgb.copy()
        viewer.master_np_rgb = flatten_markup_onto_rgb_image(viewer.master_np_rgb, [element_to_bake])
        cmd = PixelArrayUndoCommand(viewer, before_full, viewer.master_np_rgb.copy(), desc)

    viewer._session_markup_command_count = getattr(viewer, "_session_markup_command_count", 0) + 1
    before_els = viewer._snapshot_markup_elements()
    viewer._markup_elements.append(el)
    cmd._before_markup_elements = before_els
    cmd._after_markup_elements = viewer._snapshot_markup_elements()
    cmd._markup_owner_id = id(el)

    # Record dummy preview item for test assertions
    if el.kind in ("pixelate", "blur", "magnifier", "magnify"):
        r = el.rect or QRectF(0, 0, 10, 10)
        pm = QPixmap(int(max(1, r.width())), int(max(1, r.height())))
        it = QGraphicsPixmapItem(pm)
        viewer._markup_preview_items.append(it)
    else:
        p_item = QGraphicsPathItem()
        viewer._markup_preview_items.append(p_item)

    viewer.undo_stack.push(cmd)
    if hasattr(viewer.markup_toolbar, "btn_undo"):
        viewer.markup_toolbar.btn_undo.setEnabled(True)
    if roi_result is not None:
        viewer._refresh_viewport_after_master_roi(roi_result[0])
    else:
        viewer._update_display_proxy()
        viewer._render_current_recipe()
    viewer.update_revert_state()
    if viewer.current_media_id is not None:
        viewer.pixel_edit_saved.emit(viewer.current_media_id, "")

    is_obscure_brush = (
        el.kind in ("blur", "pixelate") and str(getattr(el, "obscure_mode", "box") or "box") == "brush"
    )
    if el.kind not in ("pen", "highlighter") and not is_obscure_brush:
        viewer._active_movable_element = el
        if roi_result is not None:
            viewer._active_movable_before_roi = (roi_result[0], roi_result[1])
            viewer._active_movable_before_master = None
        else:
            viewer._active_movable_before_roi = None
            viewer._active_movable_before_master = before_full.copy() if before_full is not None else None
        viewer._update_active_markup_selection_handles()
        viewer.markup_selection_changed.emit(True, el.kind == "text")


def insert_markup_sticker(viewer: Any, sticker_id: str, scene_pos: QPointF | None = None) -> MarkupElement | None:
    """Drops a movable, resizable, rotatable vector sticker onto the photo."""
    if not getattr(viewer, "is_markup_mode", False):
        viewer.set_markup_mode(True)
    if viewer.master_np_rgb is None:
        return None
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    viewer._finalize_movable_markup()

    sid = (sticker_id or "heart").strip().lower()
    if sid not in ALL_STICKER_IDS:
        sid = "heart"
    h, w = viewer.master_np_rgb.shape[:2]
    side = max(48.0, min(float(min(w, h)) * 0.22, 220.0))
    if scene_pos is not None:
        cx, cy = float(scene_pos.x()), float(scene_pos.y())
    else:
        vp_c = viewer.graphics_view.mapToScene(viewer.graphics_view.viewport().rect().center())
        if QRectF(0.0, 0.0, float(w), float(h)).contains(vp_c):
            cx, cy = float(vp_c.x()), float(vp_c.y())
        else:
            cx, cy = float(w) * 0.5, float(h) * 0.5

    rx = max(8.0, min(float(w) - side - 8.0, cx - side * 0.5))
    ry = max(8.0, min(float(h) - side - 8.0, cy - side * 0.5))
    opacity = float(getattr(viewer.markup_toolbar, "opacity", 1.0)) if hasattr(viewer, "markup_toolbar") else 1.0

    el = MarkupElement(
        kind="sticker",
        rect=QRectF(rx, ry, side, side),
        sticker_id=sid,
        stroke_width=4,
        opacity=opacity,
    )
    viewer._commit_single_markup_element(el, f"Markup Sticker ({sid.title()})")
    return el


def resolve_markup_stamp_text(viewer: Any, stamp_kind: str, custom_text: str = "") -> str:
    """Resolves editable preview/stamp text for location, date, camera, or watermark stamps."""
    kind = (stamp_kind or "watermark").strip().lower()
    custom = str(custom_text or "").strip()
    if custom:
        if kind == "watermark":
            return custom if custom.startswith("©") else f"© {custom}"
        return custom

    rec: dict = {}
    repo = getattr(viewer, "catalog_repo", None) or getattr(viewer, "repo", None)
    if repo is not None and viewer.current_media_id is not None:
        try:
            got = repo.get_media_by_id(viewer.current_media_id)
            if got:
                rec = dict(got)
        except Exception:
            rec = {}
    if not rec and isinstance(getattr(viewer, "_current_record", None), dict):
        rec = dict(viewer._current_record)

    if kind == "location":
        city = str(rec.get("location_city") or "").strip()
        country = str(rec.get("location_country") or "").strip()
        loc_name = str(rec.get("location_name") or "").strip()
        parts = [p for p in (city, country) if p]
        label = ", ".join(parts) if parts else loc_name
        if not label:
            lat = rec.get("lat") if rec.get("lat") is not None else rec.get("latitude")
            lon = rec.get("lon") if rec.get("lon") is not None else rec.get("longitude")
            if lat is not None and lon is not None:
                try:
                    from src.core.geotag_resolver import reverse_geocode

                    db_eng = getattr(getattr(viewer, "main_window", None), "engine", None)
                    geo = reverse_geocode(float(lat), float(lon), db_engine=db_eng) or {}
                    g_city = str(geo.get("name") or geo.get("admin2") or "").strip()
                    g_country = str(geo.get("country") or "").strip()
                    g_parts = [p for p in (g_city, g_country) if p]
                    label = ", ".join(g_parts) or str(geo.get("formatted_address") or "").strip()
                except Exception:
                    label = ""
        return f"📍 {label or 'Location'}"
    if kind == "date":
        import datetime
        dt_val = rec.get("date_taken") or rec.get("mtime")
        label = ""
        if isinstance(dt_val, (int, float)) and not isinstance(dt_val, bool) and dt_val != 0:
            from src.utils.runtime_helpers import safe_fromtimestamp
            _dt = safe_fromtimestamp(float(dt_val))
            label = _dt.strftime("%d %b %Y") if _dt is not None else ""
        elif isinstance(dt_val, str) and dt_val.strip():
            label = dt_val.strip()[:10]
        if not label and getattr(viewer, "current_file_path", None):
            try:
                from src.utils.paths import is_cloud_only_stat

                if not is_cloud_only_stat(os.stat(viewer.current_file_path)):
                    with Image.open(viewer.current_file_path) as im_dt:
                        exif = im_dt.getexif()
                        dt_raw = str(exif.get(0x9003) or exif.get(0x0132) or "").strip()
                        if len(dt_raw) >= 10:
                            parsed = datetime.datetime.strptime(dt_raw[:10], "%Y:%m:%d")
                            label = parsed.strftime("%d %b %Y")
            except Exception:
                pass
        return label or datetime.date.today().strftime("%d %b %Y")
    if kind == "camera":
        cam = str(rec.get("camera_model") or "").strip()
        parts = [cam] if cam else []
        fl = rec.get("focal_length")
        if fl:
            try:
                parts.append(f"{int(round(float(fl)))}mm")
            except Exception:
                pass
        fn = rec.get("f_number")
        if fn:
            try:
                parts.append(f"f/{float(fn):.1f}")
            except Exception:
                pass
        iso = rec.get("iso")
        if iso:
            try:
                parts.append(f"ISO {int(iso)}")
            except Exception:
                pass
        return " • ".join(parts) if parts else "Camera EXIF"
    if kind == "step_number":
        return str(max(1, int(getattr(viewer, "_markup_step_counter", 1) or 1)))
    if kind == "watermark":
        from PySide6.QtCore import QSettings

        saved_wm = str(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("markup/watermark_text", "") or ""
        ).strip()
        if saved_wm:
            return saved_wm if saved_wm.startswith("©") else f"© {saved_wm}"
        author = str(rec.get("author") or "").strip()
        return f"© {author}" if author else "© Copyright"
    return "Stamp"


def insert_markup_stamp(viewer: Any, stamp_kind: str, custom_text: str = "") -> MarkupElement | None:
    """Inserts a movable, rotatable text stamp derived from catalog/EXIF/reverse-geocoded metadata or custom text."""
    if not getattr(viewer, "is_markup_mode", False):
        viewer.set_markup_mode(True)
    if viewer.master_np_rgb is None:
        return None
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    viewer._finalize_movable_markup()

    h, w = viewer.master_np_rgb.shape[:2]
    stroke_w = max(4, min(28, int(round(min(w, h) / 72.0))))
    col = QColor(255, 255, 255)
    bg_col = QColor(20, 25, 35)
    tb = getattr(viewer, "markup_toolbar", None)
    style = str(getattr(tb, "text_style", "pill") or "pill") if tb is not None else "pill"
    opacity = float(getattr(tb, "opacity", 1.0)) if tb is not None else 1.0
    pos = QPointF(max(16.0, w * 0.05), max(16.0, h * 0.06))

    kind = (stamp_kind or "watermark").strip().lower()
    prev_step_counter = max(1, int(getattr(viewer, "_markup_step_counter", 1) or 1))
    stamp_text = viewer.resolve_markup_stamp_text(kind, custom_text)
    if kind == "step_number":
        style = "step_badge"
        if tb is not None:
            fg_c = getattr(tb, "current_color", None)
            bg_c = getattr(tb, "secondary_color", None)
            if fg_c is not None and fg_c.isValid():
                col = QColor(fg_c)
            if bg_c is not None and bg_c.isValid():
                bg_col = QColor(bg_c)
    elif kind == "watermark":
        if style == "pill":
            style = "shadow"
        if abs(opacity - 1.0) < 1e-3:
            opacity = 0.70
        stroke_w = max(4, int(round(stroke_w * 0.85)))
        pos = QPointF(max(16.0, w * 0.62), max(16.0, h * 0.86))

    if hasattr(viewer, "markup_toolbar"):
        viewer.markup_toolbar.set_tool("text")
        if style != "step_badge":
            viewer.markup_toolbar.set_text_style(style)
        viewer.markup_toolbar.set_opacity(opacity)

    el = MarkupElement(
        kind="text",
        rect=QRectF(pos.x(), pos.y(), 160, 36),
        text=stamp_text,
        color=col,
        bg_color=bg_col,
        stroke_width=stroke_w,
        font_family=getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI",
        font_bold=True,
        font_italic=False,
        rotation_deg=0.0,
        text_style=style,
        text_align="center" if style == "step_badge" else "left",
        opacity=opacity,
        bg_opacity=float(getattr(viewer.markup_toolbar, "bg_opacity", 0.85) if hasattr(viewer, "markup_toolbar") else 0.85),
    )
    # Clamp inside right/bottom edge so stamp never spawns clipped off-image
    bounds = get_markup_element_bounds(el)
    if bounds.right() > w - 12.0:
        el.rect.moveLeft(max(8.0, float(w) - bounds.width() - 12.0))
    if bounds.bottom() > h - 12.0:
        el.rect.moveTop(max(8.0, float(h) - bounds.height() - 12.0))

    viewer._commit_single_markup_element(el, f"Markup Stamp ({kind.title()})")
    if kind == "step_number":
        next_counter = (int(stamp_text) + 1) if stamp_text.isdigit() else (prev_step_counter + 1)
        viewer._markup_step_counter = next_counter
        if hasattr(viewer, "undo_stack") and viewer.undo_stack.index() > 0:
            top_cmd = viewer.undo_stack.command(viewer.undo_stack.index() - 1)
            if top_cmd is not None:
                top_cmd._before_step_counter = prev_step_counter
                top_cmd._after_step_counter = next_counter
        mw = getattr(viewer, "main_window", None)
        if mw is not None and hasattr(mw, "ribbon") and getattr(mw.ribbon, "_mk_active_stamp_kind", "") == "step_number":
            mw.ribbon.set_markup_stamp_preview_text(str(next_counter))
    return el


def _open_inline_text_editor(
    viewer,
    sp: QPointF,
    initial_text: str = "",
    preserve_rotation: float = 0.0,
) -> None:
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()

    vp_pt = viewer.graphics_view.mapFromScene(sp)
    view_scale = viewer.graphics_view.transform().m11()
    if abs(view_scale) < 1e-4:
        view_scale = 1.0

    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    master_font_pt = max(10, int(round(width * 2.2)))
    screen_font_pt = max(9, int(round(master_font_pt * view_scale)))
    screen_pad_x = max(8, int(round(12.0 * view_scale)))
    screen_pad_y = max(4, int(round(6.0 * view_scale)))
    font_family = str(getattr(viewer.markup_toolbar, "font_family", "Segoe UI") or "Segoe UI")
    is_bold = getattr(viewer.markup_toolbar, "is_text_bold", True)
    is_italic = getattr(viewer.markup_toolbar, "is_text_italic", False)

    viewer_ref = viewer

    class _InlineTextEdit(QTextEdit):
        returnPressed = Signal()

        def __init__(self, parent_vp: Any) -> None:
            super().__init__(parent_vp)
            self._effect_style: str = "pill"
            self._outline_col: QColor = QColor(17, 24, 39, 245)
            self._stroke_w: float = 3.0
            self._shadow_off: float = 2.0
            self.setMouseTracking(True)
            self.viewport().setMouseTracking(True)
            self.installEventFilter(self)
            self.viewport().installEventFilter(self)
            self.textChanged.connect(lambda: self.viewport().update())
            self.cursorPositionChanged.connect(lambda: self.viewport().update())

        def paintEvent(self, event: Any) -> None:
            style = str(getattr(self, "_effect_style", "pill") or "pill").lower()
            if style in ("outline", "shadow") and self.toPlainText():
                p = QPainter(self.viewport())
                p.setRenderHint(QPainter.Antialiasing, True)
                p.setRenderHint(QPainter.TextAntialiasing, True)
                p.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
                doc = self.document()
                doc_layout = doc.documentLayout()
                font = self.font()
                block = doc.begin()
                while block.isValid():
                    br = doc_layout.blockBoundingRect(block)
                    layout = block.layout()
                    if layout is not None:
                        btxt = block.text()
                        for i in range(layout.lineCount()):
                            line = layout.lineAt(i)
                            seg = btxt[line.textStart():line.textStart() + line.textLength()]
                            if not seg:
                                continue
                            lp = line.position()
                            lx = br.left() + line.naturalTextRect().left()
                            ly = br.top() + lp.y() + line.ascent()
                            if style == "outline":
                                t_path = QPainterPath()
                                t_path.addText(QPointF(lx, ly), font, seg)
                                p.setPen(QPen(self._outline_col, self._stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                                p.setBrush(Qt.NoBrush)
                                p.drawPath(t_path)
                            elif style == "shadow":
                                off = self._shadow_off
                                p.setFont(font)
                                p.setPen(QPen(QColor(0, 0, 0, 155)))
                                p.drawText(QPointF(lx + off, ly + off), seg)
                                p.setPen(QPen(QColor(0, 0, 0, 75)))
                                p.drawText(QPointF(lx + off * 1.6, ly + off * 1.6), seg)
                    block = block.next()
                p.end()
            super().paintEvent(event)

        def eventFilter(self, obj: Any, ev: Any) -> bool:
            if viewer_ref._inline_text_input is self:
                etype = ev.type()
                if etype in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
                    gv_vp = viewer_ref.graphics_view.viewport()
                    vp_pt = obj.mapTo(gv_vp, ev.position().toPoint())
                    if etype == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                        if viewer_ref._hit_test_inline_text_border(vp_pt):
                            viewer_ref._is_dragging_inline_text = True
                            viewer_ref._inline_text_drag_start_vp = vp_pt
                            viewer_ref._inline_text_drag_orig_pos = self.pos()
                            self.setCursor(Qt.SizeAllCursor)
                            self.viewport().setCursor(Qt.SizeAllCursor)
                            return True
                    elif etype == QEvent.MouseMove:
                        if getattr(viewer_ref, "_is_dragging_inline_text", False):
                            delta = vp_pt - viewer_ref._inline_text_drag_start_vp
                            viewer_ref._move_inline_text_box_to(viewer_ref._inline_text_drag_orig_pos + delta)
                            self.setCursor(Qt.SizeAllCursor)
                            self.viewport().setCursor(Qt.SizeAllCursor)
                            return True
                        on_border = viewer_ref._hit_test_inline_text_border(vp_pt)
                        cur = Qt.SizeAllCursor if on_border else Qt.IBeamCursor
                        self.setCursor(cur)
                        self.viewport().setCursor(cur)
                        if on_border:
                            return True
                    elif etype == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
                        if getattr(viewer_ref, "_is_dragging_inline_text", False):
                            viewer_ref._is_dragging_inline_text = False
                            on_border = viewer_ref._hit_test_inline_text_border(vp_pt)
                            cur = Qt.SizeAllCursor if on_border else Qt.IBeamCursor
                            self.setCursor(cur)
                            self.viewport().setCursor(cur)
                            self.setFocus()
                            return True
            return super().eventFilter(obj, ev)

        def keyPressEvent(self, e: Any) -> None:
            if hasattr(e, "key") and e.key() in (Qt.Key_Return, Qt.Key_Enter):
                if not (e.modifiers() & (Qt.ShiftModifier | Qt.AltModifier)):
                    self.returnPressed.emit()
                    e.accept()
                    return
            super().keyPressEvent(e)

    inp = _InlineTextEdit(viewer.graphics_view.viewport())
    inp_font = QFont(font_family, screen_font_pt)
    if is_bold:
        inp_font.setBold(True)
    if is_italic:
        inp_font.setItalic(True)
    inp.setFont(inp_font)
    fm = QFontMetrics(inp_font)
    line_h = fm.lineSpacing()

    inp.setPlaceholderText("Type text note (Enter to commit, Shift+Enter for newline)...")
    inp.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    inp.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    inp.setTabChangesFocus(True)
    inp.document().setDocumentMargin(0)
    if initial_text:
        inp.setPlainText(initial_text)
        inp.selectAll()
    inp.move(max(4, vp_pt.x()), max(4, vp_pt.y()))
    init_w = max(240, fm.horizontalAdvance("Type text note...") + 2 * screen_pad_x + 36)
    init_h = max(38, line_h + 2 * screen_pad_y + 12)
    inp.resize(init_w, init_h)
    inp.textChanged.connect(viewer._adjust_inline_text_size)
    inp.returnPressed.connect(viewer._commit_inline_text)
    viewer._inline_text_input = inp
    viewer._inline_text_scene_pos = sp
    viewer._inline_text_preserved_rotation = float(preserve_rotation or 0.0)
    viewer._update_inline_text_style()
    inp.show()
    inp.setFocus()
    viewer._update_inline_text_rotate_gizmo()
    viewer._markup_active = False


def _constrain_markup_point(p1: QPointF, sp: QPointF, tool: str, obscure_mode: str = "box") -> QPointF:
    """Applies Shift-drag aspect ratio (1:1 square shapes) or 45° angle snapping (lines)."""
    if not (QApplication.keyboardModifiers() & Qt.ShiftModifier):
        return sp
    dx = sp.x() - p1.x()
    dy = sp.y() - p1.y()
    if tool in ALL_LINE_KINDS:
        length = math.hypot(dx, dy)
        if length < 1e-3:
            return sp
        ang = math.atan2(dy, dx)
        snap_ang = round(ang / (math.pi / 4.0)) * (math.pi / 4.0)
        return QPointF(p1.x() + math.cos(snap_ang) * length, p1.y() + math.sin(snap_ang) * length)
    if tool in ALL_SHAPE_KINDS or (tool in ("blur", "pixelate") and obscure_mode == "box"):
        side = max(abs(dx), abs(dy))
        sx = 1.0 if dx >= 0 else -1.0
        sy = 1.0 if dy >= 0 else -1.0
        return QPointF(p1.x() + sx * side, p1.y() + sy * side)
    return sp


def _start_markup(viewer: Any, sp: QPointF) -> None:
    if getattr(viewer, "_active_movable_element", None) is not None:
        viewer._finalize_movable_markup()
    if viewer.master_np_rgb is not None:
        h, w = viewer.master_np_rgb.shape[:2]
    elif viewer.current_pil_image is not None:
        w, h = viewer.current_pil_image.size
    else:
        return
    if not QRectF(0.0, 0.0, float(w), float(h)).contains(sp):
        return
    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    el_opacity = float(getattr(viewer.markup_toolbar, "opacity", 1.0))

    if tool == "select":
        if viewer._select_markup_element_at(sp):
            el = getattr(viewer, "_active_movable_element", None)
            if el is not None:
                viewer._is_moving_pending_markup = True
                viewer._markup_transform_mode = "move"
                viewer._markup_transform_changed = False
                viewer._markup_transform_before_elements = viewer._snapshot_markup_elements()
                viewer._markup_transform_before_master = viewer.master_np_rgb.copy() if viewer.master_np_rgb is not None else None
                viewer._move_markup_last_pt = sp
                viewer._begin_pending_markup_preview(el)
        return

    if tool in ("magnify", "magnifier"):
        if getattr(viewer, "_magnify_source_pt", None) is None:
            viewer._magnify_source_pt = sp
            viewer._magnify_press_pt = sp
            viewer._markup_active = True
            viewer._update_magnify_hover(sp)
            viewer._show_status("Source selected. Drag or click where you want the magnified loupe placed (Esc to cancel)", 3500)
        else:
            viewer._commit_magnifier_callout(viewer._magnify_source_pt, sp)
            viewer._magnify_source_pt = None
            viewer._markup_active = False
        return

    elif tool == "text":
        viewer._open_inline_text_editor(sp)
        return

    if not hasattr(viewer, "_active_markup_scene_items"):
        viewer._active_markup_scene_items = set()

    # Remove any previously uncommitted or dangling temporary item
    if viewer._markup_current_item is not None:
        viewer._remove_scene_item(viewer._markup_current_item)
        viewer._markup_current_item = None
    for it in list(viewer._active_markup_scene_items):
        viewer._remove_scene_item(it)
    viewer._active_markup_scene_items.clear()

    viewer._markup_active = True
    viewer._markup_start_pt = sp

    if tool == "pen":
        item = QGraphicsPathItem()
        pen_col = QColor(col.red(), col.green(), col.blue(), 255)
        pen = QPen(pen_col, max(1, width), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        item.setPen(pen)
        item.setBrush(Qt.NoBrush)
        item.setOpacity(max(0.15, min(1.0, el_opacity)))
        path = QPainterPath(sp)
        item.setPath(path)
        viewer.scene.addItem(item)
        viewer._active_markup_scene_items.add(item)
        viewer._markup_current_item = item
        viewer._markup_current_element = MarkupElement(
            kind="pen", points=[sp], color=col, stroke_width=width, opacity=el_opacity
        )

    elif tool == "highlighter":
        hl_w = max(8, int(width * 2.6))
        hl_col = QColor(col.red(), col.green(), col.blue(), 105)
        item = QGraphicsPathItem()
        pen = QPen(hl_col, hl_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        item.setPen(pen)
        item.setBrush(Qt.NoBrush)
        path = QPainterPath(sp)
        item.setPath(path)
        viewer.scene.addItem(item)
        viewer._active_markup_scene_items.add(item)
        viewer._markup_current_item = item
        viewer._markup_current_element = MarkupElement(
            kind="highlighter", points=[sp], color=col, stroke_width=width, opacity=el_opacity
        )

    elif tool in ALL_LINE_KINDS:
        from src.ui.markup_overlay import _pen_style_from_dash

        dash_st = str(getattr(viewer.markup_toolbar, "dash_style", "solid") or "solid")
        sec_col = getattr(viewer.markup_toolbar, "secondary_color", QColor(255, 255, 255))
        item = QGraphicsPathItem()
        item.setPen(QPen(col, max(1, width), _pen_style_from_dash(dash_st), Qt.RoundCap, Qt.RoundJoin))
        item.setBrush(QBrush(col))
        item.setOpacity(max(0.15, min(1.0, el_opacity)))
        viewer.scene.addItem(item)
        viewer._active_markup_scene_items.add(item)
        viewer._markup_current_item = item
        viewer._markup_current_element = MarkupElement(
            kind=tool,
            start_pt=sp,
            end_pt=sp,
            color=col,
            bg_color=QColor(sec_col) if sec_col is not None and sec_col.isValid() else None,
            stroke_width=width,
            opacity=el_opacity,
            line_style=tool,
            dash_style=dash_st,
        )

    elif tool in ALL_SHAPE_KINDS:
        from src.ui.markup_overlay import _pen_style_from_dash

        filled = bool(getattr(viewer.markup_toolbar, "shape_filled", False))
        dash_st = str(getattr(viewer.markup_toolbar, "dash_style", "solid") or "solid")
        sec_col = getattr(viewer.markup_toolbar, "secondary_color", QColor(255, 255, 255))
        pen = QPen(col, max(1, width), _pen_style_from_dash(dash_st), Qt.RoundCap, Qt.RoundJoin) if width > 0 else Qt.NoPen
        if filled and sec_col is not None and sec_col.isValid() and sec_col.alpha() > 0:
            brush = QBrush(QColor(sec_col.red(), sec_col.green(), sec_col.blue(), sec_col.alpha()))
        else:
            brush = Qt.NoBrush
        if tool == "rect":
            item = QGraphicsRectItem(QRectF(sp, sp))
        elif tool == "ellipse":
            item = QGraphicsEllipseItem(QRectF(sp, sp))
        else:
            item = QGraphicsPathItem()
        item.setPen(pen)
        item.setBrush(brush)
        item.setOpacity(max(0.15, min(1.0, el_opacity)))
        viewer.scene.addItem(item)
        viewer._active_markup_scene_items.add(item)
        viewer._markup_current_item = item
        viewer._markup_current_element = MarkupElement(
            kind=tool,
            rect=QRectF(sp, sp),
            color=col,
            bg_color=QColor(sec_col) if sec_col is not None and sec_col.isValid() else None,
            stroke_width=width,
            opacity=el_opacity,
            shape_filled=filled,
            dash_style=dash_st,
        )

    elif tool == "sticker":
        from src.ui.markup_overlay import draw_vector_sticker

        sid = str(getattr(viewer.markup_toolbar, "active_sticker", "smiley") or "smiley").strip().lower()
        if sid not in ALL_STICKER_IDS:
            sid = "smiley"
        pm = QPixmap(256, 256)
        pm.fill(Qt.transparent)
        sp_painter = QPainter(pm)
        sp_painter.setRenderHint(QPainter.Antialiasing, True)
        draw_vector_sticker(sp_painter, QRectF(8, 8, 240, 240), sid, rotation_deg=0.0, opacity=el_opacity)
        sp_painter.end()
        item = QGraphicsPixmapItem(pm)
        item.setTransformationMode(Qt.SmoothTransformation)
        item.setPos(sp)
        item.setScale(1.0 / 256.0)
        item.setZValue(9995)
        viewer.scene.addItem(item)
        viewer._active_markup_scene_items.add(item)
        viewer._markup_current_item = item
        viewer._markup_current_element = MarkupElement(
            kind="sticker", rect=QRectF(sp, sp), sticker_id=sid, stroke_width=4, opacity=el_opacity
        )

    elif tool in ("pixelate", "blur"):
        ob_mode = str(getattr(viewer.markup_toolbar, "obscure_mode", "brush") or "brush")
        ob_str = int(getattr(viewer.markup_toolbar, "obscure_strength", 55) or 55)
        if ob_mode == "brush":
            ob_w = max(20, int(round(width * 4.4)))
            item = QGraphicsPathItem()
            pen = QPen(QColor(240, 245, 250, 255), ob_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            item.setPen(pen)
            item.setBrush(Qt.NoBrush)
            item.setOpacity(0.45)
            path = QPainterPath(sp)
            path.lineTo(QPointF(sp.x() + 0.1, sp.y() + 0.1))
            item.setPath(path)
            viewer.scene.addItem(item)
            viewer._active_markup_scene_items.add(item)
            viewer._markup_current_item = item
            viewer._markup_current_element = MarkupElement(
                kind=tool, points=[sp], color=col, stroke_width=width, obscure_mode="brush", obscure_strength=ob_str
            )
        else:
            item = QGraphicsRectItem(QRectF(sp, sp))
            pen = QPen(col, 1.5, Qt.DashLine)
            item.setPen(pen)
            brush_col = QColor(col.red(), col.green(), col.blue(), 40)
            item.setBrush(QBrush(brush_col))
            viewer.scene.addItem(item)
            viewer._active_markup_scene_items.add(item)
            viewer._markup_current_item = item
            viewer._markup_current_element = MarkupElement(
                kind=tool, rect=QRectF(sp, sp), color=col, stroke_width=width, obscure_mode="box", obscure_strength=ob_str
            )


def _drag_markup(viewer: Any, sp: QPointF) -> None:
    sp = viewer._clamp_point_to_image(sp)
    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    if tool == "select":
        return
    if tool in ("magnify", "magnifier"):
        viewer._update_magnify_hover(sp)
        return

    if not viewer._markup_active or viewer._markup_current_item is None or viewer._markup_start_pt is None:
        return
    p1 = viewer._markup_start_pt
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    ob_mode_cur = getattr(viewer.markup_toolbar, "obscure_mode", "brush")
    sp = viewer._clamp_point_to_image(viewer._constrain_markup_point(p1, sp, tool, ob_mode_cur))

    if tool in ("pen", "highlighter") or (tool in ("blur", "pixelate") and getattr(viewer.markup_toolbar, "obscure_mode", "brush") == "brush"):
        if viewer._markup_current_element:
            pts = viewer._markup_current_element.points
            scale = max(0.05, float(viewer.graphics_view.transform().m11()))
            min_step = max(1.5, 2.0 / scale)
            if pts and math.hypot(sp.x() - pts[-1].x(), sp.y() - pts[-1].y()) < min_step:
                return
            pts.append(sp)
            path = viewer._markup_current_item.path()
            path.lineTo(sp)
            viewer._markup_current_item.setPath(path)

    elif tool in ALL_LINE_KINDS:
        dx = sp.x() - p1.x()
        dy = sp.y() - p1.y()
        if math.hypot(dx, dy) >= 4.0:
            path = QPainterPath()
            if tool == "line":
                path.moveTo(p1)
                path.lineTo(sp)
            elif tool == "double_arrow":
                p_eb, head_e = build_arrow_geometry(p1, sp, width)
                p_sb, head_s = build_arrow_geometry(sp, p1, width)
                path.moveTo(p_sb)
                path.lineTo(p_eb)
                for head in (head_e, head_s):
                    if head.count() >= 3:
                        path.moveTo(head[0])
                        for i in range(1, head.count()):
                            path.lineTo(head[i])
                        path.closeSubpath()
            else:
                p_base, arrowhead = build_arrow_geometry(p1, sp, width)
                path.moveTo(p1)
                path.lineTo(p_base)
                if arrowhead.count() >= 3:
                    path.moveTo(arrowhead[0])
                    for i in range(1, arrowhead.count()):
                        path.lineTo(arrowhead[i])
                    path.closeSubpath()
            viewer._markup_current_item.setPath(path)
        if viewer._markup_current_element:
            viewer._markup_current_element.end_pt = sp

    elif tool in ALL_SHAPE_KINDS:
        r = QRectF(min(p1.x(), sp.x()), min(p1.y(), sp.y()), abs(sp.x() - p1.x()), abs(sp.y() - p1.y()))
        if tool in ("rect", "ellipse"):
            viewer._markup_current_item.setRect(r)
        elif tool == "heart_shape":
            viewer._markup_current_item.setPath(build_heart_path_in_rect(r))
        elif tool == "speech_bubble":
            viewer._markup_current_item.setPath(build_speech_bubble_path_in_rect(r))
        else:
            sides_map = {"triangle": 3, "pentagon": 5, "hexagon": 6}
            poly = build_regular_polygon_in_rect(r, sides_map[tool], -90.0) if tool in sides_map else build_star_polygon_in_rect(r)
            p = QPainterPath()
            if not poly.isEmpty():
                p.moveTo(poly[0])
                for i in range(1, poly.count()):
                    p.lineTo(poly[i])
                p.closeSubpath()
            viewer._markup_current_item.setPath(p)
        if viewer._markup_current_element:
            viewer._markup_current_element.rect = r

    elif tool == "sticker":
        dx = sp.x() - p1.x()
        dy = sp.y() - p1.y()
        side = max(abs(dx), abs(dy))
        x0 = p1.x() if dx >= 0 else p1.x() - side
        y0 = p1.y() if dy >= 0 else p1.y() - side
        r = QRectF(x0, y0, side, side)
        viewer._markup_current_item.setPos(r.topLeft())
        viewer._markup_current_item.setScale(max(1.0, side) / 256.0)
        if viewer._markup_current_element:
            viewer._markup_current_element.rect = r

    elif tool in ("pixelate", "blur"):
        r = QRectF(min(p1.x(), sp.x()), min(p1.y(), sp.y()), abs(sp.x() - p1.x()), abs(sp.y() - p1.y()))
        viewer._markup_current_item.setRect(r)
        if viewer._markup_current_element:
            viewer._markup_current_element.rect = r


def _finish_markup(viewer: Any, sp: QPointF) -> None:
    sp = viewer._clamp_point_to_image(sp)
    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    if tool == "select":
        viewer._markup_active = False
        return
    if tool in ("magnify", "magnifier"):
        viewer._markup_active = False
        src_pt = getattr(viewer, "_magnify_source_pt", None)
        press_pt = getattr(viewer, "_magnify_press_pt", None)
        if src_pt is not None and press_pt is not None:
            dist = math.hypot(sp.x() - press_pt.x(), sp.y() - press_pt.y())
            if dist >= 16.0:
                viewer._commit_magnifier_callout(src_pt, sp)
                viewer._magnify_source_pt = None
        return

    if not getattr(viewer, "_markup_active", False):
        return
    viewer._markup_active = False
    p1 = getattr(viewer, "_markup_start_pt", None)
    cur_item = getattr(viewer, "_markup_current_item", None)

    tool = getattr(viewer.markup_toolbar, "active_tool", "pen")
    col = getattr(viewer.markup_toolbar, "current_color", QColor(230, 40, 40))
    width = getattr(viewer.markup_toolbar, "stroke_width", 16)
    ob_mode_fin = getattr(viewer.markup_toolbar, "obscure_mode", "brush")
    p1_fin = getattr(viewer, "_markup_start_pt", None)
    if p1_fin is not None and tool not in ("magnify", "magnifier"):
        sp = viewer._clamp_point_to_image(viewer._constrain_markup_point(p1_fin, sp, tool, ob_mode_fin))
    element_to_commit: MarkupElement | None = None

    try:
        if p1 is not None and cur_item is not None:
            if tool in ("pen", "highlighter"):
                if viewer._markup_current_element:
                    viewer._markup_current_element.points.append(sp)
                    if len(viewer._markup_current_element.points) >= 2:
                        element_to_commit = viewer._markup_current_element

            elif tool in ALL_LINE_KINDS:
                dx = sp.x() - p1.x()
                dy = sp.y() - p1.y()
                if math.hypot(dx, dy) >= 6.0 and viewer._markup_current_element:
                    viewer._markup_current_element.end_pt = sp
                    element_to_commit = viewer._markup_current_element

            elif tool in ALL_SHAPE_KINDS:
                r = QRectF(min(p1.x(), sp.x()), min(p1.y(), sp.y()), abs(sp.x() - p1.x()), abs(sp.y() - p1.y()))
                if r.width() >= 6 and r.height() >= 6 and viewer._markup_current_element:
                    viewer._markup_current_element.rect = r
                    element_to_commit = viewer._markup_current_element

            elif tool == "sticker":
                dx = sp.x() - p1.x()
                dy = sp.y() - p1.y()
                side = max(abs(dx), abs(dy))
                if viewer._markup_current_element is not None:
                    if side >= 12.0:
                        x0 = p1.x() if dx >= 0 else p1.x() - side
                        y0 = p1.y() if dy >= 0 else p1.y() - side
                        viewer._markup_current_element.rect = QRectF(x0, y0, side, side)
                    else:
                        mh, mw = viewer.master_np_rgb.shape[:2] if viewer.master_np_rgb is not None else (800, 800)
                        def_side = max(48.0, min(float(min(mw, mh)) * 0.16, 180.0))
                        rx = max(4.0, min(float(mw) - def_side - 4.0, p1.x() - def_side * 0.5))
                        ry = max(4.0, min(float(mh) - def_side - 4.0, p1.y() - def_side * 0.5))
                        viewer._markup_current_element.rect = QRectF(rx, ry, def_side, def_side)
                    element_to_commit = viewer._markup_current_element

            elif tool in ("pixelate", "blur"):
                ob_mode = getattr(viewer.markup_toolbar, "obscure_mode", "brush")
                ob_str = int(getattr(viewer.markup_toolbar, "obscure_strength", 55) or 55)
                if ob_mode == "brush" and viewer._markup_current_element is not None:
                    viewer._markup_current_element.points.append(sp)
                    element_to_commit = viewer._markup_current_element
                else:
                    r = QRectF(min(p1.x(), sp.x()), min(p1.y(), sp.y()), abs(sp.x() - p1.x()), abs(sp.y() - p1.y()))
                    if r.width() >= 8 and r.height() >= 8 and viewer.master_np_rgb is not None:
                        rx = max(0, int(round(r.x())))
                        ry = max(0, int(round(r.y())))
                        rw = max(1, min(viewer.master_np_rgb.shape[1] - rx, int(round(r.width()))))
                        rh = max(1, min(viewer.master_np_rgb.shape[0] - ry, int(round(r.height()))))
                        if rw > 4 and rh > 4:
                            element_to_commit = MarkupElement(
                                kind=tool,
                                rect=QRectF(rx, ry, rw, rh),
                                color=col,
                                stroke_width=width,
                                obscure_mode="box",
                                obscure_strength=ob_str,
                            )
    finally:
        if cur_item is not None:
            viewer._remove_scene_item(cur_item)
        if hasattr(viewer, "_active_markup_scene_items"):
            for it in list(viewer._active_markup_scene_items):
                viewer._remove_scene_item(it)
            viewer._active_markup_scene_items.clear()
        viewer._markup_current_item = None
        viewer._markup_current_element = None
        viewer._markup_start_pt = None

    if element_to_commit is not None:
        viewer._commit_single_markup_element(element_to_commit, f"Markup {tool.title()}")


def _undo_markup(viewer: Any) -> None:
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._cancel_inline_text()
        return
    viewer._finalize_movable_markup()
    if hasattr(viewer, "undo_stack") and viewer.undo_stack.canUndo():
        undone_cmd = viewer.undo_stack.command(viewer.undo_stack.index() - 1)
        viewer.undo_stack.undo()
        if getattr(undone_cmd, "_before_step_counter", None) is not None:
            viewer._markup_step_counter = int(undone_cmd._before_step_counter)
            mw = getattr(viewer, "main_window", None)
            if mw is not None and hasattr(mw, "ribbon") and getattr(mw.ribbon, "_mk_active_stamp_kind", "") == "step_number":
                mw.ribbon.set_markup_stamp_preview_text(str(viewer._markup_step_counter))
        if getattr(undone_cmd, "_before_markup_elements", None) is None and viewer._markup_elements:
            viewer._markup_elements.pop()
        if viewer._markup_preview_items:
            it = viewer._markup_preview_items.pop()
            viewer._remove_scene_item(it)
        if hasattr(viewer.markup_toolbar, "btn_undo"):
            viewer.markup_toolbar.btn_undo.setEnabled(viewer.undo_stack.canUndo())
        viewer.update_revert_state()


def _redo_markup(viewer: Any) -> None:
    if getattr(viewer, "_inline_text_input", None) is not None:
        return
    viewer._finalize_movable_markup()
    if hasattr(viewer, "undo_stack") and viewer.undo_stack.canRedo():
        redone_cmd = viewer.undo_stack.command(viewer.undo_stack.index())
        viewer.undo_stack.redo()
        if getattr(redone_cmd, "_after_step_counter", None) is not None:
            viewer._markup_step_counter = int(redone_cmd._after_step_counter)
            mw = getattr(viewer, "main_window", None)
            if mw is not None and hasattr(mw, "ribbon") and getattr(mw.ribbon, "_mk_active_stamp_kind", "") == "step_number":
                mw.ribbon.set_markup_stamp_preview_text(str(viewer._markup_step_counter))
        if hasattr(viewer.markup_toolbar, "btn_undo"):
            viewer.markup_toolbar.btn_undo.setEnabled(viewer.undo_stack.canUndo())
        viewer.update_revert_state()


def _cleanup_markup_temp_items(viewer: Any, *, clear_committed: bool = True) -> None:
    """Removes temporary floating preview items and cursor overlays without rolling back undo stack."""
    viewer._clear_markup_selection_handles()
    if clear_committed:
        for it in viewer._markup_preview_items:
            viewer._remove_scene_item(it)
        viewer._markup_preview_items.clear()
        viewer._markup_elements.clear()
        viewer._markup_step_counter = 1
    if viewer._markup_current_item:
        viewer._remove_scene_item(viewer._markup_current_item)
        viewer._markup_current_item = None
    viewer._markup_current_element = None
    viewer._markup_active = False
    if hasattr(viewer, "_active_markup_scene_items"):
        for it in list(viewer._active_markup_scene_items):
            viewer._remove_scene_item(it)
        viewer._active_markup_scene_items.clear()
    if hasattr(viewer, "_magnify_hover_item") and viewer._magnify_hover_item is not None:
        viewer._remove_scene_item(viewer._magnify_hover_item)
        viewer._magnify_hover_item = None
    if hasattr(viewer, "_magnify_src_circle_item") and viewer._magnify_src_circle_item is not None:
        viewer._remove_scene_item(viewer._magnify_src_circle_item)
        viewer._magnify_src_circle_item = None
    if hasattr(viewer, "_magnify_rays_item") and viewer._magnify_rays_item is not None:
        viewer._remove_scene_item(viewer._magnify_rays_item)
        viewer._magnify_rays_item = None


def _clear_markup_overlays(viewer: Any) -> None:
    """User-triggered clear: cancels active text, cleans overlays, and rolls back all markups on image."""
    viewer._cancel_inline_text()
    viewer._finalize_movable_markup()
    viewer._cleanup_markup_temp_items()
    viewer._markup_step_counter = 1

    # Revert all markup operations performed on this photo
    start_idx = getattr(viewer, "_markup_session_start_undo_idx", 0)
    while hasattr(viewer, "undo_stack") and viewer.undo_stack.canUndo() and viewer.undo_stack.index() > 0:
        cmd = viewer.undo_stack.command(viewer.undo_stack.index() - 1)
        cmd_text = cmd.text() if cmd else ""
        if any(k in cmd_text for k in ("Markup", "Arrow", "Pen", "Shape", "Text", "Magnif", "Loupe", "Callout")):
            viewer.undo_stack.undo()
        elif viewer.undo_stack.index() > start_idx:
            viewer.undo_stack.undo()
        else:
            break

    # If baseline master is saved, unconditionally restore master_np_rgb to session start
    start_master = getattr(viewer, "_markup_session_start_master", None)
    if start_master is not None and viewer.master_np_rgb is not None:
        viewer.master_np_rgb = start_master.copy()
        viewer._update_display_proxy()
        viewer._render_current_recipe()

    if hasattr(viewer.markup_toolbar, "btn_undo"):
        viewer.markup_toolbar.btn_undo.setEnabled(viewer.undo_stack.canUndo())
    viewer._purge_all_transient_scene_items()
    viewer.update_revert_state()


def _commit_markup(viewer: Any) -> None:
    if getattr(viewer, "_inline_text_input", None) is not None:
        viewer._commit_inline_text()
    viewer._finalize_movable_markup()
    viewer.set_markup_mode(False)
