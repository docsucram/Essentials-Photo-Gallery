"""
Central ThemeTokens palette & semantic QSS role helpers for Essentials Photo Gallery.
Provides a single source of truth for Classic Aero ('wlpg_aero'), Fluent ('modern'),
and Dark Studio ('dark') themes across both QSS-styled widgets and QPainter delegates.
"""
from __future__ import annotations

from dataclasses import dataclass
import functools
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from PySide6.QtCore import QRect, QRectF
    from PySide6.QtGui import QColor, QIcon, QPainter
    from PySide6.QtWidgets import QWidget


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    """Semantic color palette & chrome grammar for a UI theme."""

    name: str
    is_dark: bool
    bg_surface: str
    bg_elevated: str
    bg_card: str
    bg_input: str
    bg_hover: str
    text_primary: str
    text_secondary: str
    text_on_accent: str
    border_subtle: str
    accent: str
    accent_hover: str
    danger: str
    danger_hover: str
    success: str
    warning: str
    selection_bg: str
    selection_text: str
    # Chrome & structural grammar (decouples color palette from Aero vs Modern geometry)
    display_name: str = ""
    style_family: Literal["aero", "modern"] = "aero"
    icon_theme: Literal["wlpg_aero", "fluent"] = "wlpg_aero"
    radius_sm: int = 3
    radius_md: int = 5
    bg_header: str = ""
    border_strong: str = ""
    banner_info_bg: str = ""
    banner_info_border: str = ""
    banner_info_text: str = ""
    scrollbar_bg: str = ""
    scrollbar_handle: str = ""
    scrollbar_handle_hover: str = ""
    base_qss_name: str = ""
    nav_sel_bg: str = ""
    nav_sel_text: str = ""
    nav_sel_sub_bg: str = ""
    nav_sel_sub_text: str = ""
    nav_sel_unfocused_bg: str = ""
    nav_sel_unfocused_text: str = ""
    nav_sel_accent_bar: str = ""


AERO_TOKENS = ThemeTokens(
    name="wlpg_aero",
    is_dark=False,
    bg_surface="#F5F8FC",
    bg_elevated="#FFFFFF",
    bg_card="#F8FAFC",
    bg_input="#FFFFFF",
    bg_hover="#E5F1FB",
    text_primary="#0F172A",
    text_secondary="#475569",
    text_on_accent="#FFFFFF",
    border_subtle="#CBD5E1",
    accent="#0078D7",
    accent_hover="#106EBE",
    danger="#DC2626",
    danger_hover="#B91C1C",
    success="#15803D",
    warning="#B45309",
    selection_bg="#CCE4F7",
    selection_text="#0F172A",
    display_name="Light Aero",
    style_family="aero",
    icon_theme="wlpg_aero",
    radius_sm=2,
    radius_md=4,
    bg_header="#EBF3FC",
    border_strong="#7DA2CE",
    banner_info_bg="#FFFBEB",
    banner_info_border="#F59E0B",
    banner_info_text="#78350F",
    scrollbar_bg="#F1F5F9",
    scrollbar_handle="#94A3B8",
    scrollbar_handle_hover="#64748B",
    base_qss_name="wlpg_aero",
    nav_sel_bg="#BDDDFB",
    nav_sel_text="#0F172A",
    nav_sel_sub_bg="#E2EFFD",
    nav_sel_sub_text="#1E395B",
    nav_sel_unfocused_bg="#E4E9F0",
    nav_sel_unfocused_text="#1E293B",
    nav_sel_accent_bar="#7BAEE3",
)

MODERN_TOKENS = ThemeTokens(
    name="modern",
    is_dark=False,
    bg_surface="#F8FAFC",
    bg_elevated="#FFFFFF",
    bg_card="#F1F5F9",
    bg_input="#FFFFFF",
    bg_hover="#E2E8F0",
    text_primary="#0F172A",
    text_secondary="#475569",
    text_on_accent="#FFFFFF",
    border_subtle="#CBD5E1",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    danger="#DC2626",
    danger_hover="#B91C1C",
    success="#15803D",
    warning="#B45309",
    selection_bg="#DBEAFE",
    selection_text="#0F172A",
    display_name="Light Modern",
    style_family="modern",
    icon_theme="fluent",
    radius_sm=6,
    radius_md=8,
    bg_header="#F1F5F9",
    border_strong="#94A3B8",
    banner_info_bg="#EFF6FF",
    banner_info_border="#60A5FA",
    banner_info_text="#1E3A8A",
    scrollbar_bg="#F1F5F9",
    scrollbar_handle="#94A3B8",
    scrollbar_handle_hover="#64748B",
    base_qss_name="modern",
    nav_sel_bg="#D6E6F6",
    nav_sel_text="#0F172A",
    nav_sel_sub_bg="#EBF2FB",
    nav_sel_sub_text="#1E3A5F",
    nav_sel_unfocused_bg="#E3ECF6",
    nav_sel_unfocused_text="#1E293B",
    nav_sel_accent_bar="#0067C0",
)

DARK_TOKENS = ThemeTokens(
    name="dark",
    is_dark=True,
    bg_surface="#1B1E24",
    bg_elevated="#20242C",
    bg_card="#14171C",
    bg_input="#14171C",
    bg_hover="#2E3440",
    text_primary="#E2E8F0",
    text_secondary="#94A3B8",
    text_on_accent="#FFFFFF",
    border_subtle="#334155",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    danger="#DC2626",
    danger_hover="#B91C1C",
    success="#4ADE80",
    warning="#FBBF24",
    selection_bg="#2C415A",
    selection_text="#F8FAFC",
    display_name="Dark Studio",
    style_family="aero",
    icon_theme="wlpg_aero",
    radius_sm=3,
    radius_md=5,
    bg_header="#171A20",
    border_strong="#475569",
    banner_info_bg="#2A2416",
    banner_info_border="#B45309",
    banner_info_text="#FDE68A",
    scrollbar_bg="#181C22",
    scrollbar_handle="#64748B",
    scrollbar_handle_hover="#94A3B8",
    base_qss_name="dark",
    nav_sel_bg="#2F4A6D",
    nav_sel_text="#FFFFFF",
    nav_sel_sub_bg="#233144",
    nav_sel_sub_text="#E2E8F0",
    nav_sel_unfocused_bg="#2D323D",
    nav_sel_unfocused_text="#E2E8F0",
    nav_sel_accent_bar="#60A5FA",
)

DARK_MODERN_TOKENS = ThemeTokens(
    name="dark_modern",
    is_dark=True,
    bg_surface="#181B20",
    bg_elevated="#20242B",
    bg_card="#13161B",
    bg_input="#13161B",
    bg_hover="#2A303C",
    text_primary="#F1F5F9",
    text_secondary="#94A3B8",
    text_on_accent="#FFFFFF",
    border_subtle="#2D3542",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    danger="#DC2626",
    danger_hover="#B91C1C",
    success="#4ADE80",
    warning="#FBBF24",
    selection_bg="#1E3A5F",
    selection_text="#F8FAFC",
    display_name="Dark Modern",
    style_family="modern",
    icon_theme="fluent",
    radius_sm=6,
    radius_md=8,
    bg_header="#14171C",
    border_strong="#475569",
    banner_info_bg="#172554",
    banner_info_border="#3B82F6",
    banner_info_text="#BFDBFE",
    scrollbar_bg="#181C22",
    scrollbar_handle="#64748B",
    scrollbar_handle_hover="#94A3B8",
    base_qss_name="dark",
    nav_sel_bg="#273C56",
    nav_sel_text="#FFFFFF",
    nav_sel_sub_bg="#1F2A3A",
    nav_sel_sub_text="#E2E8F0",
    nav_sel_unfocused_bg="#232E3E",
    nav_sel_unfocused_text="#E2E8F0",
    nav_sel_accent_bar="#60A5FA",
)

_REGISTERED_THEMES: tuple[ThemeTokens, ...] = (
    AERO_TOKENS,
    MODERN_TOKENS,
    DARK_TOKENS,
    DARK_MODERN_TOKENS,
)

_THEME_MAP: dict[str, ThemeTokens] = {
    "wlpg_aero": AERO_TOKENS,
    "aero": AERO_TOKENS,
    "classic": AERO_TOKENS,
    "modern": MODERN_TOKENS,
    "light_modern": MODERN_TOKENS,
    "fluent": MODERN_TOKENS,
    "dark": DARK_TOKENS,
    "dark_studio": DARK_TOKENS,
    "dark_modern": DARK_MODERN_TOKENS,
    "dark_fluent": DARK_MODERN_TOKENS,
}


def list_registered_themes() -> list[ThemeTokens]:
    """Return the canonical ordered list of selectable UI themes."""
    return list(_REGISTERED_THEMES)


def get_theme_tokens(theme_name: str | None = None, *, is_dark: bool | None = None) -> ThemeTokens:
    """Return the ThemeTokens for a theme name (or boolean is_dark fallback)."""
    if theme_name:
        key = str(theme_name).strip().lower()
        if key in _THEME_MAP:
            return _THEME_MAP[key]
    if is_dark:
        return DARK_TOKENS
    return AERO_TOKENS


def is_dark_theme(theme_name: str | None = None) -> bool:
    """Return True if *theme_name* resolves to a dark palette."""
    return get_theme_tokens(theme_name).is_dark


def is_modern_theme(theme_name: str | None = None) -> bool:
    """Return True if *theme_name* uses the Modern / Fluent chrome grammar."""
    return get_theme_tokens(theme_name).style_family == "modern"


_PAIRED_THEME_MAP: dict[str, str] = {
    "wlpg_aero": "dark",
    "dark": "wlpg_aero",
    "modern": "dark_modern",
    "dark_modern": "modern",
}


def paired_light_dark_theme(theme_name: str) -> str:
    """Return the paired Light ↔ Dark theme within the same visual style family."""
    canonical = get_theme_tokens(theme_name).name
    return _PAIRED_THEME_MAP.get(canonical, "dark" if canonical == "wlpg_aero" else "wlpg_aero")


def set_ui_role(widget: QWidget, role: str) -> None:
    """Assign a semantic `uiRole` QSS property and re-polish only the target widget."""
    widget.setProperty("uiRole", role)
    st = widget.style()
    if st is not None:
        st.unpolish(widget)
        st.polish(widget)


def scrollbar_qss(
    *,
    is_dark: bool = False,
    theme_name: str | None = None,
    width: int = 10,
) -> str:
    """Shared slim QScrollBar stylesheet matching the Gallery .qss scrollbar across all 4 themes."""
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    bg = tok.scrollbar_bg or ("#181C22" if tok.is_dark else "#F1F5F9")
    handle = tok.scrollbar_handle or ("#64748B" if tok.is_dark else "#94A3B8")
    hover = tok.scrollbar_handle_hover or ("#94A3B8" if tok.is_dark else "#64748B")
    pressed = "#CBD5E1" if tok.is_dark else "#475569"
    rad = 4 if width <= 10 else max(4, width // 2)
    return (
        f"QScrollBar:vertical {{ border: none; background: {bg}; width: {width}px; margin: 0px 2px 0px 0px; }}"
        f"QScrollBar::handle:vertical {{ background: {handle}; min-height: 28px; border-radius: {rad}px; margin: 0px; }}"
        f"QScrollBar::handle:vertical:hover {{ background: {hover}; }}"
        f"QScrollBar::handle:vertical:pressed {{ background: {pressed}; }}"
        "QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical { border: none; background: transparent; height: 0px; width: 0px; }"
        "QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical { border: none; background: transparent; }"
        f"QScrollBar:horizontal {{ border: none; background: {bg}; height: {width}px; margin: 0px; }}"
        f"QScrollBar::handle:horizontal {{ background: {handle}; min-width: 28px; border-radius: {rad}px; margin: 1px; }}"
        f"QScrollBar::handle:horizontal:hover {{ background: {hover}; }}"
        f"QScrollBar::handle:horizontal:pressed {{ background: {pressed}; }}"
        "QScrollBar::sub-line:horizontal, QScrollBar::add-line:horizontal { border: none; background: transparent; width: 0px; height: 0px; }"
        "QScrollBar::sub-page:horizontal, QScrollBar::add-page:horizontal { border: none; background: transparent; }"
        "QAbstractScrollArea::corner { background: transparent; border: none; }"
    )


def button_qss(
    role: Literal["primary", "secondary", "danger", "ghost"] = "secondary",
    *,
    is_dark: bool = False,
    theme_name: str | None = None,
    compact: bool = False,
) -> str:
    """Shared QPushButton stylesheet for primary, secondary, danger, and ghost actions."""
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    pad = "3px 10px" if compact else "6px 14px"
    rad = tok.radius_sm
    if role == "primary":
        return (
            f"QPushButton {{ background: {tok.accent}; color: {tok.text_on_accent}; "
            f"border: 1px solid {tok.accent_hover}; border-radius: {rad}px; "
            f"padding: {pad}; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {tok.accent_hover}; }}"
            f"QPushButton:disabled {{ background: {tok.border_subtle}; color: {tok.text_secondary}; border-color: {tok.border_subtle}; }}"
        )
    if role == "danger":
        return (
            f"QPushButton {{ background: {tok.danger}; color: {tok.text_on_accent}; "
            f"border: 1px solid {tok.danger_hover}; border-radius: {rad}px; "
            f"padding: {pad}; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {tok.danger_hover}; }}"
            f"QPushButton:disabled {{ background: {tok.border_subtle}; color: {tok.text_secondary}; border-color: {tok.border_subtle}; }}"
        )
    if role == "ghost":
        return (
            f"QPushButton {{ background: transparent; color: {tok.text_primary}; "
            f"border: 1px solid transparent; border-radius: {rad}px; padding: {pad}; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; border-color: {tok.border_subtle}; }}"
            f"QPushButton:disabled {{ color: {tok.text_secondary}; }}"
        )
    return (
        f"QPushButton {{ background: {tok.bg_elevated}; color: {tok.text_primary}; "
        f"border: 1px solid {tok.border_subtle}; border-radius: {rad}px; padding: {pad}; }}"
        f"QPushButton:hover {{ background: {tok.bg_hover}; border-color: {tok.border_strong or tok.accent}; }}"
        f"QPushButton:disabled {{ color: {tok.text_secondary}; background: {tok.bg_card}; }}"
    )


def banner_qss(
    *,
    is_dark: bool = False,
    theme_name: str | None = None,
    kind: Literal["info", "warning", "card"] = "info",
) -> str:
    """Shared info/warning banner or subtle card QFrame stylesheet."""
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    rad = tok.radius_md
    if kind == "card":
        return (
            f"QFrame {{ background: {tok.bg_card}; border: 1px solid {tok.border_subtle}; "
            f"border-radius: {rad}px; }}"
        )
    bg = tok.banner_info_bg or tok.bg_card
    bdr = tok.banner_info_border or tok.warning
    txt = tok.banner_info_text or tok.text_primary
    if kind == "warning":
        bg = "#2A2416" if tok.is_dark else "#FFFBEB"
        bdr = "#B45309" if tok.is_dark else "#F59E0B"
        txt = "#FDE68A" if tok.is_dark else "#78350F"
    return (
        f"QFrame {{ background: {bg}; border: 1px solid {bdr}; border-radius: {rad}px; }}"
        f"QLabel {{ color: {txt}; background: transparent; border: none; }}"
    )


def build_shared_roles_qss(
    tokens: ThemeTokens | None = None,
    *,
    theme_name: str | None = None,
    is_dark: bool = False,
) -> str:
    """
    Build app-wide semantic `uiRole` QSS rules appended to the active theme stylesheet.
    Allows widgets anywhere in the app to call `set_ui_role(w, 'primary' | 'secondary' |
    'danger' | 'ghost' | 'card' | 'infoBanner' | 'headerBar' | 'title' | 'subtitle' | 'muted')`
    instead of duplicating inline `.setStyleSheet(...)` blocks.
    """
    tok = tokens or get_theme_tokens(theme_name, is_dark=is_dark)
    rad_s = tok.radius_sm
    rad_m = tok.radius_md
    bg_hdr = tok.bg_header or tok.bg_card
    bdr_s = tok.border_strong or tok.accent
    b_bg = tok.banner_info_bg or tok.bg_card
    b_bdr = tok.banner_info_border or tok.warning
    b_txt = tok.banner_info_text or tok.text_primary
    return f"""
/* --- Shared Semantic uiRole Rules ({tok.name}) --- */
QPushButton[uiRole="primary"] {{
    background-color: {tok.accent};
    color: {tok.text_on_accent};
    border: 1px solid {tok.accent_hover};
    border-radius: {rad_s}px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[uiRole="primary"]:hover {{
    background-color: {tok.accent_hover};
}}
QPushButton[uiRole="primary"]:disabled {{
    background-color: {tok.border_subtle};
    color: {tok.text_secondary};
    border-color: {tok.border_subtle};
}}
QPushButton[uiRole="secondary"] {{
    background-color: {tok.bg_elevated};
    color: {tok.text_primary};
    border: 1px solid {tok.border_subtle};
    border-radius: {rad_s}px;
    padding: 6px 14px;
}}
QPushButton[uiRole="secondary"]:hover {{
    background-color: {tok.bg_hover};
    border-color: {bdr_s};
}}
QPushButton[uiRole="secondary"]:disabled {{
    background-color: {tok.bg_card};
    color: {tok.text_secondary};
}}
QPushButton[uiRole="danger"] {{
    background-color: {tok.danger};
    color: {tok.text_on_accent};
    border: 1px solid {tok.danger_hover};
    border-radius: {rad_s}px;
    padding: 6px 14px;
    font-weight: 600;
}}
QPushButton[uiRole="danger"]:hover {{
    background-color: {tok.danger_hover};
}}
QPushButton[uiRole="ghost"] {{
    background-color: transparent;
    color: {tok.text_primary};
    border: 1px solid transparent;
    border-radius: {rad_s}px;
    padding: 4px 10px;
}}
QPushButton[uiRole="ghost"]:hover {{
    background-color: {tok.bg_hover};
    border-color: {tok.border_subtle};
}}
QFrame[uiRole="card"] {{
    background-color: {tok.bg_card};
    border: 1px solid {tok.border_subtle};
    border-radius: {rad_m}px;
}}
QFrame[uiRole="headerBar"] {{
    background-color: {bg_hdr};
    border-bottom: 1px solid {tok.border_subtle};
}}
QFrame[uiRole="infoBanner"] {{
    background-color: {b_bg};
    border: 1px solid {b_bdr};
    border-radius: {rad_m}px;
}}
QFrame[uiRole="infoBanner"] QLabel {{
    color: {b_txt};
    background-color: transparent;
    border: none;
}}
QLabel[uiRole="title"] {{
    color: {tok.text_primary};
    font-weight: 600;
    background-color: transparent;
}}
QLabel[uiRole="subtitle"], QLabel[uiRole="muted"] {{
    color: {tok.text_secondary};
    background-color: transparent;
}}
""" + build_combobox_qss(tok.is_dark)


def resolve_chevron_svg_url(is_dark: bool = False) -> str:
    """Returns POSIX file path to the light or dark dropdown chevron SVG."""
    from src.utils.paths import get_icons_dir

    icons_posix = get_icons_dir().as_posix()
    return f"{icons_posix}/chevron_down_dark.svg" if is_dark else f"{icons_posix}/chevron_down_light.svg"


def draw_chevron(
    painter: QPainter,
    rect: QRectF | QRect,
    *,
    expanded: bool = True,
    color: str | QColor,
    size: float = 8.0,
    stroke: float = 1.6,
    direction: str | None = None,
) -> None:
    """Draw a crisp, antialiased, symmetric 90° polyline chevron centered in *rect*."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPen, QPolygonF

    rf = QRectF(rect)
    cx, cy = rf.center().x(), rf.center().y()
    half = float(size) * 0.5
    q = float(size) * 0.25
    eff = (direction or ("down" if expanded else "right")).lower()
    if eff == "down":
        poly = QPolygonF([
            QPointF(cx - half, cy - q),
            QPointF(cx, cy + q),
            QPointF(cx + half, cy - q),
        ])
    elif eff == "up":
        poly = QPolygonF([
            QPointF(cx - half, cy + q),
            QPointF(cx, cy - q),
            QPointF(cx + half, cy + q),
        ])
    elif eff == "left":
        poly = QPolygonF([
            QPointF(cx + q, cy - half),
            QPointF(cx - q, cy),
            QPointF(cx + q, cy + half),
        ])
    else:
        poly = QPolygonF([
            QPointF(cx - q, cy - half),
            QPointF(cx + q, cy),
            QPointF(cx - q, cy + half),
        ])
    painter.save()
    painter.setRenderHint(painter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color) if isinstance(color, str) else color, float(stroke))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(poly)
    painter.restore()


@functools.lru_cache(maxsize=64)
def make_chevron_icon(
    *,
    expanded: bool = True,
    color: str,
    size: int = 12,
    direction: str | None = None,
) -> QIcon:
    """Render draw_chevron() onto a 2x DPR transparent QPixmap and return a cached QIcon."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QIcon, QPainter, QPixmap

    dpr = 2
    px = max(1, int(size) * dpr)
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(float(dpr))
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    try:
        draw_chevron(
            painter,
            QRectF(0.0, 0.0, float(size), float(size)),
            expanded=bool(expanded),
            color=str(color),
            size=max(5.0, float(size) * 0.62),
            stroke=1.6,
            direction=direction,
        )
    finally:
        painter.end()
    return QIcon(pm)


def build_combobox_qss(is_dark: bool = False, *, compact: bool = False) -> str:
    """Single source-of-truth QComboBox style across the entire app (Fine Tune frame + theme chevron)."""
    chevron_svg = resolve_chevron_svg_url(is_dark)
    pad = "1px 24px 1px 7px" if compact else "3px 26px 3px 8px"
    drop_w = 20 if compact else 22
    font_sz = "8.5pt" if compact else "9pt"
    if is_dark:
        return f"""
QComboBox {{
    background-color: #252B36;
    color: #F1F5F9;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: {pad};
    font-family: 'Segoe UI';
    font-size: {font_sz};
}}
QComboBox:hover {{
    border-color: #60A5FA;
    background-color: #2C3442;
}}
QComboBox:focus {{
    border-color: #3B82F6;
}}
QComboBox:disabled {{
    background-color: #1E222A;
    color: #64748B;
    border-color: #333A45;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: {drop_w}px;
    border-left: 1px solid #3A4454;
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
    background: #1E242E;
}}
QComboBox::down-arrow {{
    image: url({chevron_svg});
    width: 11px;
    height: 11px;
}}
QComboBox QAbstractItemView {{
    background-color: #1B1E24;
    color: #E2E8F0;
    border: 1px solid #3E4756;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    color: #E2E8F0;
    background-color: transparent;
    padding: 4px 8px;
    min-height: 20px;
}}
QComboBox QAbstractItemView::item:selected,
QComboBox QAbstractItemView::item:hover {{
    background-color: #2563EB;
    color: #FFFFFF;
}}
"""
    return f"""
QComboBox {{
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    padding: {pad};
    font-family: 'Segoe UI';
    font-size: {font_sz};
}}
QComboBox:hover {{
    border-color: #7BA7C9;
    background-color: #F8FBFF;
}}
QComboBox:focus {{
    border-color: #2563EB;
}}
QComboBox:disabled {{
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: {drop_w}px;
    border-left: 1px solid #E2E8F0;
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
    background: #F8FAFC;
}}
QComboBox::down-arrow {{
    image: url({chevron_svg});
    width: 11px;
    height: 11px;
}}
QComboBox QAbstractItemView {{
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    selection-background-color: #E4F0FC;
    selection-color: #0F172A;
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    color: #1E293B;
    background-color: transparent;
    padding: 4px 8px;
    min-height: 20px;
}}
QComboBox QAbstractItemView::item:selected,
QComboBox QAbstractItemView::item:hover {{
    background-color: #E4F0FC;
    color: #0F172A;
}}
"""


def status_bar_qss(*, is_dark: bool = False, theme_name: str | None = None) -> str:
    """Shared QStatusBar stylesheet derived from ThemeTokens."""
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    bg = tok.bg_header or tok.bg_surface
    groove = "#333A45" if tok.is_dark else "#B8CDE0"
    handle_bg = tok.text_primary if tok.is_dark else "#FFFFFF"
    hover_bdr = tok.accent if tok.is_dark else (tok.border_strong or tok.accent)
    return f"""
QStatusBar {{
    background: {bg};
    border-top: 1px solid {tok.border_subtle};
    color: {tok.text_primary};
    font-family: 'Segoe UI';
    font-size: 8.5pt;
}}
QStatusBar QLabel {{
    color: {tok.text_primary};
    background-color: transparent;
}}
QStatusBar QPushButton {{
    border: 1px solid transparent;
    background: transparent;
    color: {tok.text_primary};
    border-radius: {tok.radius_sm}px;
    min-width: 22px;
    max-width: 26px;
    height: 20px;
}}
QStatusBar QPushButton:hover {{
    border: 1px solid {hover_bdr};
    background: {tok.bg_hover};
}}
QStatusBar QSlider::groove:horizontal {{
    height: 3px;
    background: {groove};
    border-radius: 1px;
}}
QStatusBar QSlider::handle:horizontal {{
    background: {handle_bg};
    border: 1px solid {hover_bdr};
    width: 6px;
    height: 12px;
    margin: -5px 0;
    border-radius: 2px;
}}
"""


def dialog_base_qss(*, is_dark: bool = False, theme_name: str | None = None) -> str:
    """Shared standalone QDialog stylesheet including semantic uiRole rules & scrollbars."""
    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    return (
        f"QDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
        f"QLabel {{ color: {tok.text_primary}; }}"
        f"QLabel:disabled {{ color: {tok.text_secondary}; }}"
        f"QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ "
        f"background-color: {tok.bg_input}; color: {tok.text_primary}; "
        f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; padding: 4px 6px; }}"
        f"QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ "
        f"background-color: {tok.bg_card}; color: {tok.text_secondary}; "
        f"border-color: {tok.border_subtle}; }}"
        f"QPushButton:disabled {{ background-color: {tok.bg_card}; color: {tok.text_secondary}; "
        f"border-color: {tok.border_subtle}; }}"
        + scrollbar_qss(theme_name=tok.name)
        + build_shared_roles_qss(tok)
    )


def menu_stylesheet(*, is_dark: bool = False, theme_name: str | None = None) -> str:
    """Build a guaranteed-readable QMenu stylesheet from ThemeTokens."""
    from src.utils.paths import get_icons_dir

    tok = get_theme_tokens(theme_name, is_dark=is_dark)
    check_svg = (get_icons_dir() / "check_white.svg").as_posix()
    ind_bg = tok.bg_input or tok.bg_elevated
    ind_brd = tok.border_strong or tok.border_subtle
    return (
        f"QMenu {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
        f"border: 1px solid {tok.border_subtle}; padding: 4px; border-radius: {tok.radius_sm}px; }}"
        f"QMenu::item {{ padding: 5px 20px 5px 12px; border-radius: {tok.radius_sm}px; "
        f"color: {tok.text_primary}; background: transparent; }}"
        f"QMenu::item:selected {{ background-color: {tok.selection_bg}; color: {tok.selection_text}; }}"
        f"QMenu::item:disabled {{ color: {tok.text_secondary}; }}"
        f"QMenu::icon {{ padding-left: 4px; }}"
        f"QMenu::indicator {{ width: 14px; height: 14px; margin-left: 5px; margin-right: 2px; }}"
        f"QMenu::indicator:unchecked {{ background-color: {ind_bg}; border: 1px solid {ind_brd}; border-radius: 3px; }}"
        f"QMenu::indicator:unchecked:selected {{ border-color: {tok.accent}; }}"
        f"QMenu::indicator:checked {{ background-color: {tok.accent}; border: 1px solid {tok.accent}; "
        f"border-radius: 3px; image: url({check_svg}); }}"
        f"QMenu::separator {{ height: 1px; background: {tok.border_subtle}; margin: 4px 8px; }}"
    )


def _srgb_channel_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance in [0.0, 1.0] from #RRGGBB."""
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    r = _srgb_channel_to_linear(int(s[0:2], 16) / 255.0)
    g = _srgb_channel_to_linear(int(s[2:4], 16) / 255.0)
    b = _srgb_channel_to_linear(int(s[4:6], 16) / 255.0)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio (>= 1.0) between two #RRGGBB colors."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def left_nav_qss(tokens: ThemeTokens | None = None, *, theme_name: str | None = None, is_dark: bool = False) -> str:
    """
    Cohesive QTreeWidget/container stylesheet for LeftNavigationDock across all 4 themes.
    Keeps `::branch` transparent (no stepped gutter seam) and uses calm, borderless
    selection pills with an unfocused neutral fallback when focus leaves the pane.
    """
    tok = tokens or get_theme_tokens(theme_name, is_dark=is_dark)
    is_modern = tok.style_family == "modern"
    radius = 4 if is_modern else 2
    if tok.is_dark:
        cont_bg = tok.bg_surface
        cont_brd = tok.border_subtle
        tree_fg = tok.text_primary
        hover_bg = "#2B3647" if is_modern else "#313B4B"
        footer_bg = tok.bg_header or "#16191E"
        footer_brd = tok.border_subtle
        edit_brd = tok.accent
        edit_bg = tok.bg_input
        edit_fg = "#F8FAFC"
    elif is_modern:
        cont_bg = "#FAFAFA"
        cont_brd = "#E5E7EB"
        tree_fg = "#1F2937"
        hover_bg = "#DFEBFA"
        footer_bg = "#F3F4F6"
        footer_brd = "#E5E7EB"
        edit_brd = "#60A5FA"
        edit_bg = "#FFFFFF"
        edit_fg = "#1F2937"
    else:
        cont_bg = "#FFFFFF"
        cont_brd = "#C5D5E6"
        tree_fg = "#1E395B"
        hover_bg = "#DCECFB"
        footer_bg = "#F3F7FC"
        footer_brd = "#D5E1F0"
        edit_brd = "#5B9BD5"
        edit_bg = "#FFFFFF"
        edit_fg = "#1E395B"

    return f"""
        QFrame#LeftNavContainer {{
            background: {cont_bg};
            border-right: 1px solid {cont_brd};
        }}
        QTreeWidget#LeftNavTree {{
            background: {cont_bg};
            border: none;
            font-family: 'Segoe UI';
            font-size: 9pt;
            color: {tree_fg};
            outline: none;
            show-decoration-selected: 0;
        }}
        QTreeWidget#LeftNavTree::branch,
        QTreeWidget#LeftNavTree::branch:hover,
        QTreeWidget#LeftNavTree::branch:selected,
        QTreeWidget#LeftNavTree::branch:selected:active,
        QTreeWidget#LeftNavTree::branch:selected:!active {{
            background: transparent;
            border: none;
            image: none;
        }}
        QTreeWidget#LeftNavTree::item {{
            padding: 0px 4px;
            min-height: 20px;
            border: none;
            border-radius: {radius}px;
            color: {tree_fg};
        }}
        QTreeWidget#LeftNavTree QLineEdit {{
            padding: 0px 2px;
            margin: 0px;
            border: 1px solid {edit_brd};
            border-radius: 2px;
            background: {edit_bg};
            color: {edit_fg};
        }}
        QTreeWidget#LeftNavTree::item:hover:!selected {{
            background: {hover_bg};
            border: none;
        }}
        QTreeWidget#LeftNavTree::item:selected,
        QTreeWidget#LeftNavTree::item:selected:active,
        QTreeWidget#LeftNavTree::item:selected:!active {{
            background: transparent;
            border: none;
        }}
        QFrame#LeftNavFooter {{
            background: {footer_bg};
            border-top: 1px solid {footer_brd};
        }}
        QFrame#LeftNavFooter QCheckBox {{
            color: {tree_fg};
        }}
    """


def popup_chrome_qss(tokens: ThemeTokens | None = None, *, theme_name: str | None = None, is_dark: bool = False) -> str:
    """
    Theme-aware QToolTip and QMenu stylesheet applied at the QApplication level so
    top-level popups and dropdown menus never render black-on-black under Windows Dark Mode.
    Omits font-size on QToolTip so Qt measures QTipLabel sizeHint() without text clipping.
    """
    tok = tokens or get_theme_tokens(theme_name, is_dark=is_dark)
    bg = tok.bg_elevated
    fg = tok.text_primary
    brd = tok.border_subtle or tok.border_strong
    menu_brd = tok.border_strong or tok.border_subtle
    sel_bg = tok.accent if tok.is_dark else tok.selection_bg
    sel_fg = tok.text_on_accent if tok.is_dark else tok.selection_text
    rad = tok.radius_sm
    return (
        f"QToolTip,\n"
        f"QTipLabel,\n"
        f"QLabel#qtooltip_label {{\n"
        f"    background: {bg};\n"
        f"    background-color: {bg};\n"
        f"    color: {fg};\n"
        f"    border: 1px solid {brd};\n"
        f"    border-radius: 0px;\n"
        f"    padding: 4px 8px;\n"
        f"    font-family: 'Segoe UI', sans-serif;\n"
        f"    font-style: normal;\n"
        f"    font-weight: normal;\n"
        f"}}\n"
        f"QMenu {{\n"
        f"    background-color: {bg};\n"
        f"    color: {fg};\n"
        f"    border: 1px solid {menu_brd};\n"
        f"    border-radius: {rad}px;\n"
        f"    padding: 3px 0px;\n"
        f"    font-family: 'Segoe UI', sans-serif;\n"
        f"}}\n"
        f"QMenu::item {{\n"
        f"    background-color: transparent;\n"
        f"    color: {fg};\n"
        f"    padding: 5px 24px 5px 12px;\n"
        f"}}\n"
        f"QMenu::item:selected {{\n"
        f"    background-color: {sel_bg};\n"
        f"    color: {sel_fg};\n"
        f"}}\n"
        f"QMenu::item:disabled {{\n"
        f"    color: {tok.text_secondary};\n"
        f"    background-color: transparent;\n"
        f"}}\n"
        f"QMenu::separator {{\n"
        f"    height: 1px;\n"
        f"    background-color: {tok.border_subtle};\n"
        f"    margin: 3px 8px;\n"
        f"}}\n"
    )


def completer_popup_qss(
    tokens: ThemeTokens | None = None,
    *,
    theme_name: str | None = None,
    is_dark: bool = False,
) -> str:
    """
    Theme-aware stylesheet for top-level QCompleter popups (QAbstractItemView / QListView)
    so autocomplete dropdowns never render black-on-dark under Dark Studio / Dark Modern.
    """
    tok = tokens or get_theme_tokens(theme_name, is_dark=is_dark)
    bg = tok.bg_elevated
    fg = tok.text_primary
    brd = tok.border_strong or tok.border_subtle
    sel_bg = tok.accent if tok.is_dark else tok.selection_bg
    sel_fg = tok.text_on_accent if tok.is_dark else tok.selection_text
    rad = tok.radius_sm
    item_rad = max(2, tok.radius_sm - 1)
    return (
        f"QAbstractItemView {{\n"
        f"    background-color: {bg};\n"
        f"    color: {fg};\n"
        f"    border: 1px solid {brd};\n"
        f"    border-radius: {rad}px;\n"
        f"    padding: 2px;\n"
        f"    outline: none;\n"
        f"    font-family: 'Segoe UI', sans-serif;\n"
        f"    font-size: 9pt;\n"
        f"    selection-background-color: {sel_bg};\n"
        f"    selection-color: {sel_fg};\n"
        f"}}\n"
        f"QAbstractItemView::item {{\n"
        f"    color: {fg};\n"
        f"    background-color: transparent;\n"
        f"    padding: 4px 8px;\n"
        f"    border-radius: {item_rad}px;\n"
        f"}}\n"
        f"QAbstractItemView::item:hover {{\n"
        f"    background-color: {tok.bg_hover};\n"
        f"    color: {fg};\n"
        f"}}\n"
        f"QAbstractItemView::item:selected,\n"
        f"QAbstractItemView::item:selected:hover {{\n"
        f"    background-color: {sel_bg};\n"
        f"    color: {sel_fg};\n"
        f"}}\n"
    )


def _build_tooltip_qss(tok: ThemeTokens) -> str:
    brd = tok.border_subtle or tok.border_strong
    return (
        f"QTipLabel, QLabel#qtooltip_label {{ "
        f"background-color: {tok.bg_elevated}; "
        f"background: {tok.bg_elevated}; "
        f"color: {tok.text_primary}; "
        f"border: 1px solid {brd}; "
        f"border-radius: 0px; "
        f"padding: 4px 8px; "
        f'font-family: "Segoe UI"; '
        f"font-size: 9pt; "
        f"font-style: normal; "
        f"font-weight: normal; }}"
    )


def _apply_tooltip_instance_style(w: Any, tok: ThemeTokens, *, force: bool = False) -> None:
    """Apply palette, autoFillBackground, and direct scoped QSS to a QTipLabel safely."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QToolTip, QWidget

    if getattr(w, "_epg_tip_styling", False):
        return
    try:
        w._epg_tip_styling = True
        if isinstance(w, QWidget):
            w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            w.setAutoFillBackground(True)
        pal = _apply_tooltip_palette_roles(w.palette(), tok)
        w.setPalette(pal)
        QToolTip.setPalette(pal)
        cur_ss = (w.styleSheet() or "").strip()
        if force or w.property("_epg_tip_theme") != tok.name or cur_ss in ("", "/* */"):
            w.setProperty("_epg_tip_theme", tok.name)
            w.setStyleSheet(_build_tooltip_qss(tok))
    except Exception:
        pass
    finally:
        try:
            w._epg_tip_styling = False
        except Exception:
            pass


def _apply_tooltip_palette_roles(pal: Any, tok: ThemeTokens) -> Any:
    from PySide6.QtGui import QColor, QPalette

    bg = QColor(tok.bg_elevated)
    fg = QColor(tok.text_primary)
    for role in (
        QPalette.ColorRole.ToolTipBase,
        QPalette.ColorRole.Window,
        QPalette.ColorRole.Base,
    ):
        pal.setColor(role, bg)
    for role in (
        QPalette.ColorRole.ToolTipText,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
    ):
        pal.setColor(role, fg)
    return pal


def _is_tooltip_label_widget(obj: Any) -> bool:
    """Matches Qt's QTipLabel without hijacking QRollEffect animation wrapper widgets."""
    try:
        if getattr(obj, "objectName", lambda: "")() == "qtooltip_label":
            return True
        mo = obj.metaObject() if hasattr(obj, "metaObject") else None
        return bool(mo is not None and mo.className() == "QTipLabel")
    except Exception:
        return False


def sync_app_tooltip_chrome(app: Any, tokens: ThemeTokens | None = None, *, theme_name: str | None = None) -> None:
    """Syncs QApplication / QToolTip palette, stylesheet, and any existing QTipLabel instances."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QToolTip

    cur_app = app or QApplication.instance()
    if cur_app is None:
        return
    try:
        # Disable Qt's tooltip roll/fade animations which can snapshot a black frame on Windows 11.
        cur_app.setEffectEnabled(Qt.UIEffect.UI_AnimateTooltip, False)
        cur_app.setEffectEnabled(Qt.UIEffect.UI_FadeTooltip, False)
    except Exception:
        pass
    tok = tokens or get_theme_tokens(theme_name or getattr(cur_app, "_active_theme_name", None))
    cur_app._active_theme_name = tok.name
    pal = _apply_tooltip_palette_roles(cur_app.palette(), tok)
    QToolTip.setPalette(pal)
    new_qss = popup_chrome_qss(tok)
    if cur_app.styleSheet() != new_qss:
        cur_app.setStyleSheet(new_qss)
    for w in cur_app.topLevelWidgets():
        if _is_tooltip_label_widget(w):
            _apply_tooltip_instance_style(w, tok, force=True)


class UniversalToolTipFilter:
    """Placeholder marker for universal tooltip styling filter."""


def install_universal_tooltip_filter(app: object = None) -> object:
    """
    Installs a universal event filter intercepting QTipLabel / ToolTip, QMenu, and
    top-level QCompleter popup (QAbstractItemView) widgets across the app.
    Guarantees popups never render with system dark mode / black-on-dark text or clipped text.
    """
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QAbstractItemView, QApplication, QMenu, QToolTip, QWidget

    class _ToolTipFilter(QObject):
        def eventFilter(self, obj: QObject, event: QEvent) -> bool:
            ev_type = event.type()
            if ev_type not in (QEvent.Type.Show, QEvent.Type.Polish, QEvent.Type.PaletteChange):
                return False
            cur_app = QApplication.instance()
            if cur_app is None or cur_app.closingDown():
                return False
            if isinstance(obj, QMenu):
                if ev_type == QEvent.Type.PaletteChange:
                    return False
                if not obj.styleSheet() or getattr(obj, "_popup_chrome_managed", False):
                    cur_app = QApplication.instance()
                    t_name = getattr(cur_app, "_active_theme_name", None) if cur_app is not None else None
                    tok = get_theme_tokens(t_name)
                    if getattr(obj, "_popup_chrome_theme", None) != tok.name:
                        try:
                            obj.setStyleSheet(popup_chrome_qss(tok))
                            obj._popup_chrome_managed = True
                            obj._popup_chrome_theme = tok.name
                        except Exception:
                            pass
                return False
            if isinstance(obj, QAbstractItemView) and obj.windowType() == Qt.WindowType.Popup:
                if ev_type == QEvent.Type.PaletteChange:
                    return False
                if not obj.styleSheet() or getattr(obj, "_popup_chrome_managed", False):
                    cur_app = QApplication.instance()
                    t_name = getattr(cur_app, "_active_theme_name", None) if cur_app is not None else None
                    tok = get_theme_tokens(t_name)
                    if getattr(obj, "_popup_chrome_theme", None) != tok.name:
                        try:
                            sel_bg = tok.accent if tok.is_dark else tok.selection_bg
                            sel_fg = tok.text_on_accent if tok.is_dark else tok.selection_text
                            pal = obj.palette()
                            pal.setColor(QPalette.ColorRole.Base, QColor(tok.bg_elevated))
                            pal.setColor(QPalette.ColorRole.Window, QColor(tok.bg_elevated))
                            pal.setColor(QPalette.ColorRole.Text, QColor(tok.text_primary))
                            pal.setColor(QPalette.ColorRole.WindowText, QColor(tok.text_primary))
                            pal.setColor(QPalette.ColorRole.Highlight, QColor(sel_bg))
                            pal.setColor(QPalette.ColorRole.HighlightedText, QColor(sel_fg))
                            obj.setPalette(pal)
                            obj.setStyleSheet(completer_popup_qss(tok))
                            obj._popup_chrome_managed = True
                            obj._popup_chrome_theme = tok.name
                        except Exception:
                            pass
                return False
            if _is_tooltip_label_widget(obj):
                cur_app = QApplication.instance()
                t_name = getattr(cur_app, "_active_theme_name", None) if cur_app is not None else None
                tok = get_theme_tokens(t_name)
                _apply_tooltip_instance_style(obj, tok)
                if ev_type == QEvent.Type.Show and isinstance(obj, QWidget):
                    try:
                        obj.adjustSize()
                    except Exception:
                        pass
            return False

    if app is None:
        app = QApplication.instance()
    if app is None:
        return None
    if not hasattr(app, "_universal_tooltip_filter"):
        filt = _ToolTipFilter(app)
        app.installEventFilter(filt)
        app._universal_tooltip_filter = filt
    return getattr(app, "_universal_tooltip_filter", None)
