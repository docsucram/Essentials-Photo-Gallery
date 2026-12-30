"""Theme stylesheet and EVF AF bracket helpers for SingleMediaViewer."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath

from src.ui.theme_tokens import ThemeTokens, scrollbar_qss

if TYPE_CHECKING:
    from typing import Any


def face_adjust_toolbar_qss(tok: ThemeTokens) -> str:
    """Return ThemeTokens-backed QSS for _FaceAdjustToolbar across all 4 themes."""
    bg = "rgba(255, 255, 255, 0.95)" if not tok.is_dark else tok.bg_elevated
    border = "#84ACDD" if tok.style_family == "aero" and not tok.is_dark else (tok.border_strong or tok.border_subtle)
    cancel_bg = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FDFDFD, stop:1 #EAEAEA)"
        if tok.style_family == "aero" and not tok.is_dark
        else tok.bg_card
    )
    return f"""
        QFrame#FaceAdjustToolbar {{
            background: {bg};
            border: 1px solid {border};
            border-radius: {tok.radius_sm + 1}px;
        }}
        QLabel {{
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            color: {tok.text_primary};
            font-weight: 600;
            background: transparent;
            border: none;
        }}
        QPushButton#AdjustSaveBtn {{
            background: {tok.accent};
            color: {tok.text_on_accent};
            border: 1px solid {tok.accent_hover};
            border-radius: {tok.radius_sm}px;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            font-weight: bold;
            padding: 2px 10px;
            min-height: 22px;
        }}
        QPushButton#AdjustSaveBtn:hover {{
            background: {tok.accent_hover};
        }}
        QPushButton#AdjustCancelBtn {{
            background: {cancel_bg};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm}px;
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            padding: 2px 8px;
            min-height: 22px;
        }}
        QPushButton#AdjustCancelBtn:hover {{
            background: {tok.bg_hover};
            border-color: {tok.accent};
        }}
    """


def person_popup_row_qss(tok: ThemeTokens) -> tuple[str, str, str]:
    """Return (button_qss, icon_qss, label_qss) for _PersonPopupRowButton."""
    hover_bg = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F2F8FE, stop:1 #DCEBFC)"
        if tok.style_family == "aero" and not tok.is_dark
        else tok.bg_hover
    )
    btn_qss = f"""
        QPushButton {{
            background: {tok.bg_elevated};
            border: 1px solid transparent;
            border-radius: {tok.radius_sm}px;
            text-align: left;
        }}
        QPushButton:hover {{
            background: {hover_bg};
            border: 1px solid {tok.accent};
        }}
    """
    icon_qss = f"border: 1px solid {tok.border_subtle}; background: {tok.bg_card};"
    lbl_qss = (
        f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 9pt; "
        "background: transparent; border: none;"
    )
    return btn_qss, icon_qss, lbl_qss


def tag_someone_popup_qss(tok: ThemeTokens) -> dict[str, str]:
    """Return ThemeTokens-backed QSS strings for _TagSomeonePopup parts."""
    title_col = "#1B64B0" if (tok.style_family == "aero" and not tok.is_dark) else tok.accent
    border_col = tok.border_strong or tok.border_subtle
    close_hover_bg = "#F8D7DA" if not tok.is_dark else tok.bg_hover
    scroll_border = "#D5E2F0" if (tok.style_family == "aero" and not tok.is_dark) else tok.border_subtle
    return {
        "frame": (
            f"QFrame#TagSomeonePopup {{"
            f" background-color: {tok.bg_elevated};"
            f" border: 1px solid {border_col};"
            f" border-radius: {tok.radius_sm}px; }}"
        ),
        "title": (
            f"color: {title_col}; font-family: 'Segoe UI'; font-size: 10pt; "
            "border: none; background: transparent;"
        ),
        "close": (
            f"QToolButton {{ border: none; background: transparent; color: {tok.text_secondary}; "
            "font-family: 'Segoe UI'; font-size: 9pt; font-weight: bold; }"
            f"QToolButton:hover {{ color: {tok.danger}; background: {close_hover_bg}; "
            f"border-radius: {tok.radius_sm}px; }}"
        ),
        "search_frame": (
            f"QFrame#TagSomeoneSearchFrame {{ background: {tok.bg_input}; "
            f"border: 1px solid {tok.accent}; border-radius: {tok.radius_sm}px; }}"
        ),
        "search_input": (
            f"QLineEdit {{ border: none; background: transparent; color: {tok.text_primary}; "
            f"selection-background-color: {tok.selection_bg}; selection-color: {tok.selection_text}; "
            "font-family: 'Segoe UI'; font-size: 9pt; }"
        ),
        "scroll": (
            f"QScrollArea {{ background: {tok.bg_elevated}; border: 1px solid {scroll_border}; }}"
            + scrollbar_qss(theme_name=tok.name, is_dark=tok.is_dark, width=8)
        ),
        "container": f"background: {tok.bg_elevated};",
    }


def video_volume_hud_qss(tok: ThemeTokens) -> str:
    """Return ThemeTokens-styled QSS for the translucent video volume HUD pill."""
    bg = "rgba(28, 32, 38, 215)" if tok.is_dark else "rgba(245, 249, 255, 232)"
    border = tok.border_strong or tok.border_subtle
    return (
        f"QLabel#VideoVolumeHud {{"
        f"  background-color: {bg};"
        f"  color: {tok.text_primary};"
        f"  border: 1px solid {border};"
        f"  border-radius: 12px;"
        f"  padding: 5px 14px;"
        f"  font-family: 'Segoe UI';"
        f"  font-size: 10pt;"
        f"  font-weight: 600;"
        f"}}"
    )


def video_transport_qss(tok: ThemeTokens) -> tuple[str, str]:
    """Return (transport_qss, time_label_qss) preserving QSlider styling across all 4 themes."""
    if tok.style_family == "aero" and not tok.is_dark:
        frame_bg = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F5F8FC, stop:1 #E4ECF5)"
        frame_border = "#B8CDE3"
        btn_bg = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FFFFFF, stop:1 #EBF1F8)"
        btn_border = "#B6C7DC"
        btn_hover_bg = "#EBF4FD"
        btn_hover_border = "#7AC1FF"
        groove_bg = "#CAD8E6"
        sub_page_bg = "#509BE6"
        handle_bg = "#0078D7"
        handle_border = "#005A9E"
    else:
        frame_bg = tok.bg_surface
        frame_border = tok.border_subtle
        btn_bg = tok.bg_card
        btn_border = tok.border_subtle
        btn_hover_bg = tok.bg_hover
        btn_hover_border = tok.accent
        groove_bg = tok.border_subtle
        sub_page_bg = tok.accent
        handle_bg = tok.accent
        handle_border = tok.accent_hover

    transport_ss = f"""
        QFrame#VideoTransportBar {{
            background: {frame_bg};
            border-top: 1px solid {frame_border};
            color: {tok.text_primary};
        }}
        QFrame#VideoTransportBar QPushButton {{
            background: transparent;
            border: 1px solid transparent;
            border-radius: 4px;
            padding: 0px;
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
        }}
        QFrame#VideoTransportBar QPushButton:hover {{
            background: {btn_hover_bg};
            border: 1px solid transparent;
        }}
        QFrame#VideoTransportBar QPushButton:pressed {{
            background: {tok.selection_bg};
            border: 1px solid transparent;
        }}
        QFrame#VideoTransportBar QPushButton#VideoFilmstripBtn:checked {{
            background: {tok.selection_bg};
            border: 1px solid {tok.accent};
        }}
        QFrame#VideoTransportBar QPushButton#VideoFilmstripBtn:checked:hover {{
            background: {btn_hover_bg};
            border: 1px solid {tok.accent_hover};
        }}
        QFrame#VideoTransportBar QFrame#VideoTransportDivider {{
            background-color: {tok.border_subtle};
            border: none;
        }}
        QFrame#VideoTransportBar QLabel {{
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            background: transparent;
            border: none;
        }}
        QFrame#VideoTransportBar QSlider::groove:horizontal {{
            height: 4px;
            background: {groove_bg};
            border-radius: 2px;
        }}
        QFrame#VideoTransportBar QSlider::sub-page:horizontal {{
            background: {sub_page_bg};
            border-radius: 2px;
        }}
        QFrame#VideoTransportBar QSlider::handle:horizontal {{
            background: {handle_bg};
            border: 1px solid {handle_border};
            width: 10px;
            margin: -5px 0;
            border-radius: 2px;
        }}
    """
    time_ss = f"font-size: 11px; color: {tok.text_primary}; margin: 0 4px; background: transparent;"
    return transport_ss, time_ss


def floating_toolbar_qss(tok: ThemeTokens) -> dict[str, str]:
    """Return ThemeTokens-backed QSS for Crop / Retouch floating toolbars across all 4 themes."""
    is_aero_light = tok.style_family == "aero" and not tok.is_dark
    tb_bg = (
        "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FBFDFF, stop:1 #E8F1FA)"
        if is_aero_light
        else tok.bg_elevated
    )
    tb_border = "#7DA2CE" if is_aero_light else (tok.border_strong or tok.border_subtle)
    del_hover_bg = "#451A1A" if tok.is_dark else "#FEE2E2"
    spot_border = "#70A6E8" if is_aero_light else tok.border_subtle

    toolbar = f"""
        _DraggableFloatingToolbar, #crop_toolbar {{
            background: {tb_bg};
            border: 1px solid {tb_border};
            border-radius: {tok.radius_md + 1}px;
        }}
        _DraggableGripHandle, #DraggableGripHandle {{
            background: transparent;
            border: none;
            padding: 0px;
            margin: 0px;
        }}
        QLabel {{
            color: {tok.text_primary};
            background: transparent;
            font-size: 11px;
            font-weight: 600;
        }}
        QCheckBox {{
            color: {tok.text_primary};
            background: transparent;
            font-size: 11px;
        }}
        QComboBox, QLineEdit {{
            background: {tok.bg_input};
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm + 1}px;
            padding: 2px 6px;
            color: {tok.text_primary};
            font-size: 11px;
        }}
        QLineEdit:focus {{
            border-color: {tok.accent};
            background: {tok.bg_input};
        }}
        QComboBox#crop_ratio_combo {{
            padding: 2px 20px 2px 6px;
            min-width: 78px;
        }}
        QComboBox#crop_ratio_combo:hover {{
            border-color: {tok.accent};
        }}
        QComboBox#crop_ratio_combo::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: top right;
            width: 18px;
            border: none;
            background: transparent;
        }}
        QComboBox#crop_ratio_combo::down-arrow {{
            image: none;
            width: 0px;
            height: 0px;
        }}
        QComboBox QAbstractItemView {{
            background: {tok.bg_elevated};
            color: {tok.text_primary};
            border: 1px solid {tok.border_subtle};
            selection-background-color: {tok.selection_bg};
            selection-color: {tok.selection_text};
        }}
        QPushButton {{
            background: {tok.bg_card};
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm + 1}px;
            color: {tok.text_primary};
            padding: 3px 8px;
            font-size: 11px;
            font-weight: 600;
        }}
        QPushButton:hover {{
            background: {tok.bg_hover};
            border: 1px solid {tok.accent};
        }}
        QPushButton:pressed {{
            background: {tok.bg_surface};
        }}
        QPushButton:checked {{
            background: {tok.selection_bg};
            border: 1px solid {tok.accent};
            color: {tok.selection_text};
            font-weight: bold;
        }}
    """
    spot_btn = f"""
        QPushButton {{
            background: {tok.bg_card};
            border: 1px solid {spot_border};
            border-radius: {tok.radius_sm}px;
            padding: 2px 8px;
            font-size: 8.5pt;
            font-weight: bold;
            color: {tok.text_primary};
        }}
        QPushButton:hover {{
            background: {tok.bg_hover};
            border-color: {tok.accent};
        }}
        QPushButton:checked {{
            background: {tok.selection_bg};
            border: 1px solid {tok.accent};
            color: {tok.selection_text};
        }}
    """
    delete_ratio = f"""
        QPushButton {{
            border: 1px solid {tok.border_subtle};
            border-radius: {tok.radius_sm + 1}px;
            background: {tok.bg_card};
            color: {tok.danger};
            font-size: 11px;
            padding: 0px;
        }}
        QPushButton:hover {{
            background: {del_hover_bg};
            border-color: {tok.danger_hover};
        }}
    """
    apply_btn = f"""
        QPushButton {{
            background: {tok.accent};
            color: {tok.text_on_accent};
            font-weight: bold;
            border: 1px solid {tok.accent_hover};
            border-radius: {tok.radius_sm + 1}px;
            padding: 3px 10px;
            font-size: 11px;
        }}
        QPushButton:hover {{
            background: {tok.accent_hover};
        }}
    """
    return {
        "toolbar": toolbar,
        "spot_btn": spot_btn,
        "apply_btn": apply_btn,
        "delete_ratio": delete_ratio,
        "sep": f"color: {tok.border_subtle}; margin: 2px 2px;",
        "combo_text_color": tok.text_primary,
    }


def build_af_bracket_path(img_rect: QRectF, area: Any) -> QPainterPath:
    """Build EVF L-shaped corner bracket path (~24% leg length, no fill) for one AF area."""
    bw = max(10.0, max(0.018, float(area.width)) * img_rect.width())
    bh = max(10.0, max(0.018, float(area.height)) * img_rect.height())
    ax = img_rect.left() + float(area.x) * img_rect.width()
    ay = img_rect.top() + float(area.y) * img_rect.height()
    x2 = ax + bw
    y2 = ay + bh
    leg_x = max(4.0, bw * 0.24)
    leg_y = max(4.0, bh * 0.24)

    path = QPainterPath()
    # Top-left ⌜
    path.moveTo(QPointF(ax, ay + leg_y))
    path.lineTo(QPointF(ax, ay))
    path.lineTo(QPointF(ax + leg_x, ay))
    # Top-right ⌝
    path.moveTo(QPointF(x2 - leg_x, ay))
    path.lineTo(QPointF(x2, ay))
    path.lineTo(QPointF(x2, ay + leg_y))
    # Bottom-left ⌞
    path.moveTo(QPointF(ax, y2 - leg_y))
    path.lineTo(QPointF(ax, y2))
    path.lineTo(QPointF(ax + leg_x, y2))
    # Bottom-right ⌟
    path.moveTo(QPointF(x2 - leg_x, y2))
    path.lineTo(QPointF(x2, y2))
    path.lineTo(QPointF(x2, y2 - leg_y))
    return path

# Consolidated offline pill, floating toolbar theme, checkerboard & HUD builders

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


def _style_offline_pill(self, tok: Any) -> None:
    bg = tok.banner_info_bg or tok.bg_card
    border = tok.banner_info_border or tok.warning
    fg = tok.banner_info_text or tok.text_primary
    self._offline_pill.setStyleSheet(
        f"QLabel#ViewerOfflinePreviewPill {{"
        f"  background-color: {bg}; color: {fg};"
        f"  border: 1px solid {border}; border-radius: 12px;"
        f"  padding: 5px 14px; font-size: 9pt; font-weight: 600;"
        f"}}"
    )


def style_hdr_badge(viewer: Any, tok: Any) -> None:
    """Apply ThemeTokens styling to the translucent viewer HDR pill badge."""
    badge = getattr(viewer, "lbl_hdr_badge", None)
    if badge is None:
        return
    bg = tok.bg_card
    border = tok.border_strong or tok.border_subtle
    fg = tok.text_primary
    badge.setStyleSheet(
        f"QLabel#ViewerHdrBadge {{"
        f"  background-color: {bg}; color: {fg};"
        f"  border: 1px solid {border}; border-radius: 9px;"
        f"  padding: 2px 8px; font-size: 8pt; font-weight: 700;"
        f"  letter-spacing: 0.6px;"
        f"}}"
    )


def ensure_hdr_badge(viewer: Any) -> QLabel:
    """Create the mouse-transparent HDR badge label on `viewer.graphics_view` if missing."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    from src.ui.theme_tokens import get_theme_tokens

    badge = getattr(viewer, "lbl_hdr_badge", None)
    if badge is None:
        badge = QLabel("HDR", viewer.graphics_view)
        badge.setObjectName("ViewerHdrBadge")
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        badge.setToolTip("Ultra HDR gain-map JPEG (displayed in SDR)")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.hide()
        viewer.lbl_hdr_badge = badge
        tok = get_theme_tokens(getattr(viewer, "_theme_name", None), is_dark=bool(getattr(viewer, "_is_dark", False)))
        style_hdr_badge(viewer, tok)
    return badge


def position_hdr_badge(viewer: Any) -> None:
    """Place `viewer.lbl_hdr_badge` in the top-right corner clear of toolbars and other pills."""
    badge = getattr(viewer, "lbl_hdr_badge", None)
    if badge is None:
        return
    if not getattr(viewer, "is_ultra_hdr", False) or getattr(viewer, "is_offline_preview", False) or getattr(viewer, "current_is_video", False):
        badge.hide()
        return
    badge.adjustSize()
    gw = max(badge.width() + 28, viewer.graphics_view.width())
    badge.move(max(12, gw - badge.width() - 14), 14)
    badge.show()
    badge.raise_()


def update_hdr_badge_for_media(viewer: Any) -> None:
    """Detect Ultra HDR status for the active JPEG (with one-time DB backfill) and update badge."""
    viewer.is_ultra_hdr = False
    badge = ensure_hdr_badge(viewer)
    fpath = getattr(viewer, "current_file_path", None)
    if (
        fpath is None
        or getattr(viewer, "current_is_video", False)
        or getattr(viewer, "is_offline_preview", False)
    ):
        badge.hide()
        return
    if fpath.suffix.lower() not in (".jpg", ".jpeg", ".jfif"):
        badge.hide()
        return

    is_hdr = False
    mid = getattr(viewer, "current_media_id", None)
    repo = getattr(viewer, "catalog_repo", None)
    if mid is not None and repo is not None:
        try:
            detail = repo.get_media_detail(int(mid))
            is_hdr = bool(detail.get("is_hdr", 0))
        except Exception:
            is_hdr = False

    if not is_hdr:
        try:
            from src.imaging.hdr_detector import is_ultra_hdr_jpeg

            if is_ultra_hdr_jpeg(fpath):
                is_hdr = True
                if mid is not None and repo is not None and hasattr(repo, "set_media_hdr_flag"):
                    try:
                        repo.set_media_hdr_flag(int(mid), True)
                    except Exception:
                        pass
        except Exception:
            is_hdr = False

    viewer.is_ultra_hdr = is_hdr
    position_hdr_badge(viewer)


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
    if hasattr(self, "btn_crop_toolbar_apply") and "apply_btn" in styles:
        self.btn_crop_toolbar_apply.setStyleSheet(styles["apply_btn"])
    for sep_w in getattr(self, "_crop_seps", ()):
        sep_w.setStyleSheet(sep_style)
    if hasattr(self, "retouch_toolbar"):
        self.retouch_toolbar.setStyleSheet(tb_style)
    for b_name in ("btn_spot_retouch", "btn_spot_erase", "btn_spot_red_eye"):
        btn = getattr(self, b_name, None)
        if btn is not None:
            btn.setStyleSheet(spot_btn_style)
