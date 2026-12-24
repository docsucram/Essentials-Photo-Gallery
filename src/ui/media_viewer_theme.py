"""Theme stylesheet and EVF AF bracket helpers for SingleMediaViewer."""

from __future__ import annotations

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
            "font-family: 'Segoe UI'; font-size: 9pt; font-weight: bold; }}"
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
        QFrame {{
            background: {frame_bg};
            border-top: 1px solid {frame_border};
            color: {tok.text_primary};
        }}
        QPushButton {{
            background: {btn_bg};
            border: 1px solid {btn_border};
            border-radius: {tok.radius_sm}px;
            padding: 2px 10px;
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
        }}
        QPushButton:hover {{
            background: {btn_hover_bg};
            border: 1px solid {btn_hover_border};
        }}
        QPushButton#VideoFilmstripBtn {{
            padding: 0px;
        }}
        QPushButton#VideoFilmstripBtn:checked {{
            background: {tok.selection_bg};
            border: 1px solid {tok.accent};
        }}
        QPushButton#VideoFilmstripBtn:checked:hover {{
            background: {btn_hover_bg};
            border: 1px solid {tok.accent_hover};
        }}
        QLabel {{
            color: {tok.text_primary};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            background: transparent;
            border: none;
        }}
        QSlider::groove:horizontal {{
            height: 4px;
            background: {groove_bg};
            border-radius: 2px;
        }}
        QSlider::sub-page:horizontal {{
            background: {sub_page_bg};
            border-radius: 2px;
        }}
        QSlider::handle:horizontal {{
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
    return {
        "toolbar": toolbar,
        "spot_btn": spot_btn,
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
