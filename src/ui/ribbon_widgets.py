"""Standalone ribbon sub-widgets, menus, and icon helpers extracted from ribbon_toolbar.py."""

from __future__ import annotations

import datetime
import math
import random
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QConicalGradient,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStyleOptionToolButton,
    QStylePainter,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from src.ui.icon_provider import make_person_avatar_pixmap, make_wlpg_icon
from src.ui.theme_tokens import get_theme_tokens
from src.ui.wlpg_icons import _ICON_CACHE, _render_aero_raw
from src.utils.paths import get_icons_dir


def _make_mk_text_style_icon(style_key: str, is_dark: bool = False) -> QIcon:
    """Draws a crisp 16x16 preview icon for Text/Stamp background styles (Pill, Outline, Shadow, Plain)."""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    f = QFont("Segoe UI", 9, QFont.Bold)
    p.setFont(f)
    if style_key == "pill":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3B82F6" if is_dark else "#1E395B"))
        p.drawRoundedRect(QRectF(1.0, 2.5, 14.0, 11.0), 3.0, 3.0)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(1.0, 1.5, 14.0, 13.0), Qt.AlignCenter, "A")
    elif style_key == "outline":
        out_col = QColor("#60A5FA" if is_dark else "#1D6FD8")
        p.setPen(out_col)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(QRectF(1.0 + dx, 1.5 + dy, 14.0, 13.0), Qt.AlignCenter, "A")
        p.setPen(QColor("#1E293B" if is_dark else "#FFFFFF"))
        p.drawText(QRectF(1.0, 1.5, 14.0, 13.0), Qt.AlignCenter, "A")
    elif style_key == "shadow":
        p.setPen(QColor(0, 0, 0, 150) if not is_dark else QColor(0, 0, 0, 210))
        p.drawText(QRectF(2.5, 2.8, 14.0, 13.0), Qt.AlignCenter, "A")
        p.setPen(QColor("#E2E8F0" if is_dark else "#1E395B"))
        p.drawText(QRectF(1.0, 1.5, 14.0, 13.0), Qt.AlignCenter, "A")
    else:
        p.setPen(QColor("#CBD5E1" if is_dark else "#475569"))
        p.drawText(QRectF(1.0, 1.5, 14.0, 13.0), Qt.AlignCenter, "A")
    p.end()
    return QIcon(pm)


def _make_mk_dash_style_icon(dash_key: str, is_dark: bool = False) -> QIcon:
    """Draws a crisp 16x16 preview icon for Line/Border dash styles (Solid, Outlined, Dashed, Dotted)."""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    col = QColor("#E2E8F0") if is_dark else QColor("#1E395B")
    if dash_key == "outlined":
        out_col = QColor("#60A5FA") if is_dark else QColor("#1D6FD8")
        p.setPen(QPen(out_col, 5.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(2.5, 8.0), QPointF(13.5, 8.0))
        p.setPen(QPen(QColor("#1E293B") if is_dark else QColor("#FFFFFF"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(2.5, 8.0), QPointF(13.5, 8.0))
    else:
        pen_style = Qt.DashLine if dash_key == "dashed" else (Qt.DotLine if dash_key == "dotted" else Qt.SolidLine)
        p.setPen(QPen(col, 2.0, pen_style, Qt.RoundCap))
        p.drawLine(QPointF(1.5, 8.0), QPointF(14.5, 8.0))
    p.end()
    return QIcon(pm)


def _make_mk_shape_style_icon(style_key: str, is_dark: bool = False) -> QIcon:
    """Draws a crisp 16x16 preview icon for Shape styles (Outline, Fill + Outline, Solid Fill)."""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    stroke_col = QColor("#60A5FA" if is_dark else "#1D6FD8")
    fill_col = QColor("#334155" if is_dark else "#BFDBFE")
    r = QRectF(2.5, 3.0, 11.0, 10.0)
    if style_key == "outline":
        p.setPen(QPen(stroke_col, 1.6))
        p.setBrush(Qt.NoBrush)
    elif style_key == "both":
        p.setPen(QPen(stroke_col, 1.6))
        p.setBrush(fill_col)
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(stroke_col)
    p.drawRoundedRect(r, 2.0, 2.0)
    p.end()
    return QIcon(pm)



@lru_cache(maxsize=8)
def make_default_variation_base_image(w: int = 54, h: int = 38) -> np.ndarray:
    """Generates the poppy/flower reference image for adjustment menus and effect icons."""
    import numpy as np
    from PIL import Image as _PILImg, ImageDraw as _PILDProp, ImageFilter as _PILFilt
    # Supersample at 4x for smooth anti-aliased photographic rendering
    sw, sh = w * 4, h * 4
    canvas = _PILImg.new("RGB", (sw, sh), (0, 0, 0))
    draw = _PILDProp.Draw(canvas)

    # 1. Sky & Nature Bokeh Background
    for y in range(sh):
        ratio = y / sh
        if ratio < 0.45:
            r = int(140 + ratio * 80)
            g = int(185 + ratio * 55)
            b = int(235 - ratio * 40)
        elif ratio < 0.65:
            t = (ratio - 0.45) / 0.20
            r = int(176 - t * 80)
            g = int(210 - t * 60)
            b = int(217 - t * 130)
        else:
            t = (ratio - 0.65) / 0.35
            r = int(96 - t * 50)
            g = int(150 - t * 60)
            b = int(87 - t * 50)
        draw.line([(0, y), (sw, y)], fill=(r, g, b))

    # Soft bokeh light circles
    bokeh = _PILImg.new("RGBA", (sw, sh), (0, 0, 0, 0))
    bdraw = _PILDProp.Draw(bokeh)
    bokeh_spots = [
        (sw * 0.15, sh * 0.25, sw * 0.12, (255, 255, 255, 45)),
        (sw * 0.82, sh * 0.20, sw * 0.16, (240, 250, 255, 35)),
        (sw * 0.28, sh * 0.55, sw * 0.14, (200, 240, 160, 40)),
        (sw * 0.75, sh * 0.60, sw * 0.18, (180, 230, 140, 45)),
        (sw * 0.88, sh * 0.78, sw * 0.15, (130, 200, 100, 50)),
        (sw * 0.08, sh * 0.72, sw * 0.13, (150, 210, 110, 40)),
    ]
    for bx, by, br, bcol in bokeh_spots:
        bdraw.ellipse([bx - br, by - br, bx + br, by + br], fill=bcol)
    bokeh = bokeh.filter(_PILFilt.GaussianBlur(sw * 0.04))
    canvas.paste(bokeh, (0, 0), bokeh)

    # 2. Curved Stem & Leaf
    stem_layer = _PILImg.new("RGBA", (sw, sh), (0, 0, 0, 0))
    sdraw = _PILDProp.Draw(stem_layer)
    cx, cy = sw * 0.49, sh * 0.48
    stem_points = [
        (cx + sw * 0.02, cy + sh * 0.12),
        (cx + sw * 0.015, cy + sh * 0.24),
        (cx - sw * 0.01, cy + sh * 0.38),
        (cx - sw * 0.03, sh + 10)
    ]
    sdraw.line(stem_points, fill=(45, 115, 32, 255), width=int(sw * 0.032), joint="curve")
    sdraw.line(stem_points, fill=(70, 155, 45, 255), width=int(sw * 0.020), joint="curve")
    sdraw.line(stem_points, fill=(110, 190, 75, 180), width=int(sw * 0.008), joint="curve")

    leaf_poly = [
        (cx - sw * 0.01, cy + sh * 0.32),
        (cx - sw * 0.12, cy + sh * 0.28),
        (cx - sw * 0.20, cy + sh * 0.35),
        (cx - sw * 0.08, cy + sh * 0.40),
        (cx - sw * 0.015, cy + sh * 0.36),
    ]
    sdraw.polygon(leaf_poly, fill=(55, 130, 38, 255))
    sdraw.line([leaf_poly[0], leaf_poly[2]], fill=(95, 175, 60, 220), width=int(sw * 0.006))
    stem_layer = stem_layer.filter(_PILFilt.GaussianBlur(1))
    canvas.paste(stem_layer, (0, 0), stem_layer)

    # 3. Layered Poppy Petals
    flower_layer = _PILImg.new("RGBA", (sw, sh), (0, 0, 0, 0))
    fdraw = _PILDProp.Draw(flower_layer)
    pr = sw * 0.26

    back_petals = [
        (cx - pr * 0.7, cy - pr * 0.6, pr * 0.85, pr * 0.80, (195, 28, 32)),
        (cx + pr * 0.6, cy - pr * 0.65, pr * 0.90, pr * 0.85, (205, 32, 35)),
        (cx - pr * 0.85, cy + pr * 0.1, pr * 0.80, pr * 0.75, (185, 25, 30)),
        (cx + pr * 0.85, cy + pr * 0.1, pr * 0.85, pr * 0.78, (190, 26, 30)),
        (cx, cy - pr * 0.85, pr * 0.95, pr * 0.82, (215, 35, 38)),
    ]
    for px, py, rx, ry, col in back_petals:
        fdraw.ellipse([px - rx, py - ry, px + rx, py + ry], fill=col + (255,))

    mid_petals = [
        (cx - pr * 0.45, cy - pr * 0.35, pr * 0.88, pr * 0.82, (230, 42, 40)),
        (cx + pr * 0.45, cy - pr * 0.40, pr * 0.90, pr * 0.84, (242, 50, 45)),
        (cx - pr * 0.55, cy + pr * 0.35, pr * 0.86, pr * 0.80, (225, 38, 36)),
        (cx + pr * 0.55, cy + pr * 0.32, pr * 0.88, pr * 0.80, (238, 48, 42)),
        (cx - pr * 0.1, cy + pr * 0.55, pr * 0.92, pr * 0.78, (248, 58, 48)),
    ]
    for px, py, rx, ry, col in mid_petals:
        fdraw.ellipse([px - rx, py - ry, px + rx, py + ry], fill=col + (255,))

    fore_petals = [
        (cx - pr * 0.25, cy + pr * 0.25, pr * 0.72, pr * 0.62, (255, 78, 62)),
        (cx + pr * 0.30, cy + pr * 0.22, pr * 0.74, pr * 0.64, (255, 88, 70)),
        (cx + pr * 0.05, cy + pr * 0.42, pr * 0.78, pr * 0.58, (255, 98, 78)),
    ]
    for px, py, rx, ry, col in fore_petals:
        fdraw.ellipse([px - rx, py - ry, px + rx, py + ry], fill=col + (255,))

    # Radial shadow for velvety depth
    shadow = _PILImg.new("RGBA", (sw, sh), (0, 0, 0, 0))
    shdraw = _PILDProp.Draw(shadow)
    shdraw.ellipse([cx - pr * 0.42, cy - pr * 0.42, cx + pr * 0.42, cy + pr * 0.42], fill=(130, 10, 15, 140))
    shdraw.ellipse([cx - pr * 0.25, cy - pr * 0.25, cx + pr * 0.25, cy + pr * 0.25], fill=(70, 5, 10, 200))
    shadow = shadow.filter(_PILFilt.GaussianBlur(sw * 0.02))
    flower_layer.paste(shadow, (0, 0), shadow)

    # 4. Center Core, Stamens and Golden Pollen
    core_r = pr * 0.22
    fdraw.ellipse([cx - core_r, cy - core_r, cx + core_r, cy + core_r], fill=(24, 12, 14, 255))
    rng = random.Random(42)
    for _ in range(60):
        ang = rng.uniform(0, 2 * math.pi)
        dist = rng.uniform(core_r * 0.7, core_r * 1.55)
        sx = cx + math.cos(ang) * dist
        sy = cy + math.sin(ang) * dist
        fdraw.line([(cx + math.cos(ang) * core_r * 0.4, cy + math.sin(ang) * core_r * 0.4), (sx, sy)], fill=(50, 30, 20, 220), width=max(1, int(sw * 0.003)))
        pollen_r = rng.uniform(sw * 0.006, sw * 0.012)
        pollen_col = (255, rng.randint(210, 244), rng.randint(20, 59), 255)
        fdraw.ellipse([sx - pollen_r, sy - pollen_r, sx + pollen_r, sy + pollen_r], fill=pollen_col)

    # Seed capsule star
    cap_r = core_r * 0.48
    fdraw.ellipse([cx - cap_r, cy - cap_r, cx + cap_r, cy + cap_r], fill=(85, 115, 38, 255))
    for i in range(8):
        ang = i * (2 * math.pi / 8)
        ex = cx + math.cos(ang) * cap_r
        ey = cy + math.sin(ang) * cap_r
        fdraw.line([(cx, cy), (ex, ey)], fill=(255, 230, 110, 240), width=max(1, int(sw * 0.004)))
    fdraw.ellipse([cx - sw * 0.008, cy - sw * 0.008, cx + sw * 0.008, cy + sw * 0.008], fill=(255, 240, 150, 255))

    # Dewdrop
    dx, dy, dr = cx - pr * 0.48, cy - pr * 0.15, sw * 0.018
    fdraw.ellipse([dx - dr, dy - dr * 0.75, dx + dr, dy + dr * 0.75], fill=(255, 255, 255, 180))
    fdraw.ellipse([dx - dr * 0.5, dy - dr * 0.4, dx, dy], fill=(255, 255, 255, 240))

    canvas.paste(flower_layer, (0, 0), flower_layer)
    res = canvas.resize((w, h), _PILImg.Resampling.LANCZOS)
    return np.array(res)


@lru_cache(maxsize=16)
def make_effect_preview_icon(effect_name: str) -> QIcon:
    """Generates a photographic thumbnail preview for the Effects gallery."""
    from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

    img = make_default_variation_base_image(53, 64)
    h, w = img.shape[:2]
    rec = PhotoAdjustmentRecipe(effect=effect_name)
    rendered = render_adjusted_image(img, rec)
    qimg = QImage(rendered.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QIcon(QPixmap.fromImage(qimg))


_RATING_MENU_QSS = """
QMenu::item {
    padding: 3px 14px 3px 94px;
}
QMenu::icon {
    width: 85px;
    height: 16px;
    left: 4px;
}
"""


@lru_cache(maxsize=32)
def make_rating_stars_icon(rating: int, max_stars: int = 5, item_h: int = 16) -> QIcon:
    """Generates a horizontal strip of golden stars for rating menus."""
    slot_w = 17
    total_w = slot_w * max_stars
    pm = QPixmap(total_w, item_h)
    pm.fill(Qt.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    outer_r = item_h * 0.44
    inner_r = item_h * 0.19

    for s_idx in range(max_stars):
        cx = (s_idx + 0.5) * slot_w
        cy = item_h * 0.5
        is_filled = (s_idx < rating)

        pts: list[QPointF] = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = outer_r if i % 2 == 0 else inner_r
            pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))

        poly = QPolygonF(pts)
        if is_filled:
            grad = QLinearGradient(0, cy - outer_r, 0, cy + outer_r)
            grad.setColorAt(0.0, QColor("#FFF4A3"))
            grad.setColorAt(0.4, QColor("#F8D038"))
            grad.setColorAt(1.0, QColor("#D99E10"))
            p.setPen(QPen(QColor("#B27B08"), 0.9))
            p.setBrush(grad)
            p.drawPolygon(poly)

            # Specular top highlight
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 120))
            p.drawPolygon(QPolygonF([pts[0], pts[1], QPointF(cx, cy)]))
            p.drawPolygon(QPolygonF([pts[8], pts[9], QPointF(cx, cy)]))
        else:
            p.setPen(QPen(QColor("#8C9BAE"), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(poly)

    p.end()
    return QIcon(pm)


class _HoverableToolButton(QToolButton):
    hovered = Signal()
    unhovered = Signal()

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self.hovered.emit()

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.unhovered.emit()


def draw_dropdown_triangle(painter: QPainter, cx: float, cy: float, color: QColor) -> None:
    """Paint a crisp 7x4 vector down-triangle centered at (cx, cy) without font fallback glyphs."""
    path = QPainterPath()
    path.addPolygon(
        QPolygonF([QPointF(cx - 3.0, cy - 1.5), QPointF(cx + 3.0, cy - 1.5), QPointF(cx, cy + 2.0)])
    )
    path.closeSubpath()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


class _RibbonDropdownBottomButton(QToolButton):
    """Split-button bottom label that strips literal '▾' from font metrics/drawText and paints a vector triangle."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dark: bool = False
        self._theme_mode: str = "wlpg_aero"

    def _triangle_color(self) -> QColor:
        theme = getattr(self, "_theme_mode", "wlpg_aero")
        p = self.parentWidget()
        while p is not None:
            if hasattr(p, "_current_theme_mode"):
                theme = getattr(p, "_current_theme_mode") or theme
                break
            p = p.parentWidget()
        tok = get_theme_tokens(theme)
        if not self.isEnabled():
            return QColor("#64748B" if tok.is_dark else "#8E99A4")
        return QColor(tok.text_primary if tok.is_dark else "#1E395B")

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        max_w = 0
        lines = (self.text() or "").split("\n")
        for line in lines:
            has_arrow = "▾" in line
            clean = line.replace("▾", "").strip()
            lw = fm.horizontalAdvance(clean) if clean else 0
            if has_arrow:
                lw += 9 if clean else 7
            max_w = max(max_w, lw)
        return QSize(max(24, max_w + 10), max(24, len(lines) * fm.lineSpacing() + 6))

    def paintEvent(self, event: Any) -> None:
        painter = QStylePainter(self)
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)
        opt.text = ""
        opt.features &= ~QStyleOptionToolButton.ToolButtonFeature.HasMenu
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, opt)

        r = self.rect()
        color = self._triangle_color()
        painter.setPen(color)
        painter.setFont(self.font())
        fm = painter.fontMetrics()
        lines = (self.text() or "").split("\n")
        line_h = fm.lineSpacing()
        total_h = max(line_h, len(lines) * line_h)
        y = max(1, (r.height() - total_h) // 2)

        for line in lines:
            has_arrow = "▾" in line
            clean = line.replace("▾", "").strip()
            if has_arrow and clean:
                lw = fm.horizontalAdvance(clean)
                gap = 3
                arrow_w = 6
                sx = max(1, (r.width() - (lw + gap + arrow_w)) // 2)
                painter.drawText(QRect(sx, y, lw + 2, line_h + 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, clean)
                draw_dropdown_triangle(painter, sx + lw + gap + 3.0, y + line_h * 0.5 + 0.5, color)
            elif has_arrow:
                draw_dropdown_triangle(painter, r.width() * 0.5, y + line_h * 0.5 + 0.5, color)
            else:
                painter.drawText(QRect(1, y, r.width() - 2, line_h + 1), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, clean)
            y += line_h


class _RibbonLargeToolButton(QToolButton):
    """
    Large Ribbon Tool Button.
    Paints a 32x32 icon tightly near top (y=4), followed immediately by 1-2 lines
    of text (y=38) with only 2px vertical spacing, avoiding Qt's default excessive gap.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LargeRibbonBtn")
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedHeight(70)
        self._is_dark: bool = False
        self._has_menu: bool = False
        self.setFont(QFont("Segoe UI", 8))

    def paintEvent(self, event: Any) -> None:
        painter = QStylePainter(self)
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)

        # Clear text, icon, and menu indicator so style/QSS paints ONLY the hover/pressed/checked background frame
        opt.text = ""
        opt.icon = QIcon()
        opt.features &= ~QStyleOptionToolButton.ToolButtonFeature.HasMenu
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, opt)

        r = self.rect()
        sz = self.iconSize()
        if sz.width() > 32 or sz.height() > 32:
            sz = QSize(32, 32)

        # In compact (icon-only) mode
        if self.toolButtonStyle() == Qt.ToolButtonIconOnly or not self.text():
            ix = (r.width() - sz.width()) // 2
            iy = (r.height() - sz.height()) // 2
            if not self.icon().isNull():
                mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
                if self.underMouse() and self.isEnabled():
                    mode = QIcon.Mode.Active
                state = QIcon.State.On if self.isChecked() else QIcon.State.Off
                self.icon().paint(painter, QRect(ix, iy, sz.width(), sz.height()), Qt.AlignmentFlag.AlignCenter, mode, state)
            return

        # 1. Paint Icon tightly at top (WLPG puts large 32x32 icons near top, y=4)
        ix = (r.width() - sz.width()) // 2
        iy = 4
        if not self.icon().isNull():
            mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
            if self.underMouse() and self.isEnabled():
                mode = QIcon.Mode.Active
            state = QIcon.State.On if self.isChecked() else QIcon.State.Off
            self.icon().paint(painter, QRect(ix, iy, sz.width(), sz.height()), Qt.AlignmentFlag.AlignCenter, mode, state)

        # 2. Text layout & color
        is_dark = getattr(self, "_is_dark", False)
        if is_dark:
            pen_color = QColor("#F1F5F9") if self.isEnabled() else QColor("#64748B")
        else:
            pen_color = QColor("#1E395B") if self.isEnabled() else QColor("#8E99A4")

        painter.setPen(pen_color)
        _f = QFont(self.font())
        _f.setFamily("Segoe UI")
        _f.setPointSize(8)
        painter.setFont(_f)

        has_menu = bool(
            self.menu() is not None
            or self.popupMode() in (QToolButton.ToolButtonPopupMode.MenuButtonPopup, QToolButton.ToolButtonPopupMode.InstantPopup)
            or getattr(self, "_has_menu", False)
        )

        fm = painter.fontMetrics()
        lines = [ln.replace("▾", "").strip() for ln in self.text().split("\n")]

        if has_menu and len(lines) == 1:
            # WLPG menu button: icon at y=4, text at y=36, dropdown arrow at y=59
            # giving comfortable breathing room below descenders (e.g. Tags / Flagged)
            ty = 36
            line_h = fm.height()
            text_rect = QRect(1, ty, r.width() - 2, line_h + 2)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, lines[0])
            arrow_y = max(56, ty + line_h + 3)
            arrow_y = min(arrow_y, r.height() - 9)
        elif len(lines) == 1:
            line_h = fm.height()
            ty = iy + sz.height() + 3
            text_rect = QRect(1, ty, r.width() - 2, line_h + 2)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, lines[0])
            arrow_y = ty + line_h + 1
        else:
            ty = iy + sz.height() + 1
            line_h = fm.lineSpacing()
            if has_menu:
                # Line 1 centered; Line 2 + inline dropdown arrow centered together (never 3 lines)
                painter.drawText(
                    QRect(1, ty, r.width() - 2, line_h + 2),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                    lines[0],
                )
                l2_text = lines[1]
                l2_w = fm.horizontalAdvance(l2_text)
                gap = 3
                arrow_w = 7
                total_w = l2_w + gap + arrow_w
                start_x = max(1, (r.width() - total_w) // 2)
                l2_y = ty + line_h
                painter.drawText(
                    QRect(start_x, l2_y, l2_w + 2, line_h + 2),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                    l2_text,
                )
                arrow_x = start_x + l2_w + gap
                arrow_y = l2_y + max(2, (fm.height() - 3) // 2) + 1
            else:
                total_th = line_h * len(lines)
                text_rect = QRect(1, ty, r.width() - 2, total_th + 4)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, "\n".join(lines))
                arrow_x = (r.width() - 7) // 2
                arrow_y = ty + total_th + 1

        # 3. Draw single crisp vector menu drop-down arrow
        if has_menu:
            if len(lines) == 1:
                arrow_x = (r.width() - 7) // 2
            draw_dropdown_triangle(painter, arrow_x + 3.0, arrow_y + 1.5, pen_color)


class _RibbonSplitToolButton(QToolButton):
    """
    Split ribbon tool button with distinct hover highlights:
    - Resting: transparent, NO divider line before the dropdown arrow.
    - Hovering either subcontrol:
      - Outer box / edge highlight wraps around both subcontrols.
      - Vertical divider line appears between main button and dropdown arrow.
      - Main highlight (active gradient) is ONLY over the subcontrol being hovered.
      - The other subcontrol maintains a soft subtle base fill.
    - Checked: checked style on main subcontrol.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CompactRibbonSplitBtn")
        self.setMouseTracking(True)
        self.setPopupMode(QToolButton.MenuButtonPopup)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._mouse_pos: QPoint = QPoint(-1, -1)
        self._is_dark: bool = False
        self._theme_mode: str = "aero"

    def enterEvent(self, event: Any) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._mouse_pos = QPoint(-1, -1)
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        self._mouse_pos = event.pos()
        self.update()
        super().mouseMoveEvent(event)

    def sizeHint(self) -> QSize:
        sh = super().sizeHint()
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text()) if self.text() else 0
        icon_w = 16 if not self.icon().isNull() else 0
        spacing = 4 if (icon_w and text_w) else 0
        left_pad = 4
        right_pad = 6
        menu_w = 14
        calc_w = left_pad + icon_w + spacing + text_w + right_pad + menu_w
        return QSize(max(sh.width(), calc_w, 82), 22)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        w = self.width()
        h = self.height()
        r_menu_w = 13
        x_div = max(0, w - r_menu_w)

        is_hovered = self.underMouse() or (self._mouse_pos != QPoint(-1, -1) and self.rect().contains(self._mouse_pos))
        is_down = self.isDown()
        is_checked = self.isChecked()
        is_dark = getattr(self, "_is_dark", False)
        theme_mode = getattr(self, "_theme_mode", "dark" if is_dark else "aero")

        mpos = self._mouse_pos
        if is_hovered and mpos == QPoint(-1, -1):
            mpos = self.mapFromGlobal(QCursor.pos())

        hover_menu = is_hovered and (mpos.x() >= x_div)
        hover_btn = is_hovered and (mpos.x() < x_div)

        from src.ui.theme_tokens import get_theme_tokens

        _tok = get_theme_tokens(theme_mode)
        _is_dark = _tok.is_dark
        _is_modern = _tok.style_family == "modern"

        outer_rect = QRectF(0.5, 0.5, max(0.0, w - 1.0), max(0.0, h - 1.0))
        outer_path = QPainterPath()
        outer_path.addRoundedRect(outer_rect, float(_tok.radius_sm), float(_tok.radius_sm))

        # 1. Backgrounds and highlights
        if is_hovered:
            if _is_dark:
                base_color = QColor("#262F3D")
                border_color = QColor("#4B5563")
            elif _is_modern:
                base_color = QColor("#F3F4F6")
                border_color = QColor("#CBD5E1")
            else:
                base_color = QColor("#FFFDF5")
                border_color = QColor("#D9B152")

            painter.fillPath(outer_path, base_color)

            if hover_btn:
                clip_btn = QPainterPath()
                clip_btn.addRect(QRectF(0, 0, x_div, h))
                painter.save()
                painter.setClipPath(outer_path.intersected(clip_btn))

                if _is_dark:
                    if is_down:
                        b_grad = QLinearGradient(0, 0, 0, h)
                        b_grad.setColorAt(0, QColor("#1F2937"))
                        b_grad.setColorAt(1, QColor("#111827"))
                    else:
                        b_grad = QLinearGradient(0, 0, 0, h)
                        b_grad.setColorAt(0, QColor("#374151"))
                        b_grad.setColorAt(1, QColor("#1F2937"))
                elif _is_modern:
                    if is_down:
                        b_grad = QLinearGradient(0, 0, 0, h)
                        b_grad.setColorAt(0, QColor("#D1D5DB"))
                        b_grad.setColorAt(1, QColor("#9CA3AF"))
                    else:
                        b_grad = QLinearGradient(0, 0, 0, h)
                        b_grad.setColorAt(0, QColor("#E5E7EB"))
                        b_grad.setColorAt(1, QColor("#D1D5DB"))
                else:  # aero
                    b_grad = QLinearGradient(0, 0, 0, h)
                    if is_down:
                        b_grad.setColorAt(0, QColor("#FCE293"))
                        b_grad.setColorAt(1, QColor("#F7CE65"))
                    elif is_checked:
                        b_grad.setColorAt(0, QColor("#FDF4D7"))
                        b_grad.setColorAt(0.5, QColor("#FEE69C"))
                        b_grad.setColorAt(1, QColor("#FED768"))
                    else:
                        b_grad = QLinearGradient(0, 0, 0, h)
                        b_grad.setColorAt(0, QColor("#FFFDF5"))
                        b_grad.setColorAt(1, QColor("#FCE7A2"))

                painter.fillRect(QRectF(0, 0, x_div, h), b_grad)
                painter.restore()

            elif hover_menu:
                clip_menu = QPainterPath()
                clip_menu.addRect(QRectF(x_div, 0, r_menu_w, h))
                painter.save()
                painter.setClipPath(outer_path.intersected(clip_menu))

                if _is_dark:
                    m_grad = QLinearGradient(0, 0, 0, h)
                    m_grad.setColorAt(0, QColor("#374151"))
                    m_grad.setColorAt(1, QColor("#1F2937"))
                elif _is_modern:
                    m_grad = QLinearGradient(0, 0, 0, h)
                    m_grad.setColorAt(0, QColor("#E5E7EB"))
                    m_grad.setColorAt(1, QColor("#D1D5DB"))
                else:  # aero
                    m_grad = QLinearGradient(0, 0, 0, h)
                    m_grad.setColorAt(0, QColor("#FFFDF5"))
                    m_grad.setColorAt(1, QColor("#FCE7A2"))

                painter.fillRect(QRectF(x_div, 0, r_menu_w, h), m_grad)
                painter.restore()

                if is_checked:
                    clip_left = QPainterPath()
                    clip_left.addRect(QRectF(0, 0, x_div, h))
                    painter.save()
                    painter.setClipPath(outer_path.intersected(clip_left))
                    if _is_dark:
                        painter.fillRect(QRectF(0, 0, x_div, h), QColor("#1E3A8A"))
                    elif _is_modern:
                        painter.fillRect(QRectF(0, 0, x_div, h), QColor("#DBEAFE"))
                    else:
                        c_grad = QLinearGradient(0, 0, 0, h)
                        c_grad.setColorAt(0, QColor("#EAF3FD"))
                        c_grad.setColorAt(0.5, QColor("#D2E7FA"))
                        c_grad.setColorAt(1, QColor("#BBDDF7"))
                        painter.fillRect(QRectF(0, 0, x_div, h), c_grad)
                    painter.restore()

            # Outer boundary box wraps around both subcontrols
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(QPen(border_color, 1))
            painter.drawPath(outer_path)

            # Divider line appears ONLY on mouse over
            painter.setRenderHint(QPainter.Antialiasing, False)
            painter.drawLine(x_div, 1, x_div, h - 2)
            painter.setRenderHint(QPainter.Antialiasing, True)

        elif is_checked:
            btn_rect = QRectF(0.5, 0.5, max(0.0, x_div - 0.5), max(0.0, h - 1.0))
            btn_path = QPainterPath()
            btn_path.addRoundedRect(btn_rect, float(_tok.radius_sm), float(_tok.radius_sm))
            if _is_dark:
                painter.fillPath(btn_path, QColor("#1E3A8A"))
                painter.setPen(QPen(QColor("#60A5FA"), 1))
            elif _is_modern:
                painter.fillPath(btn_path, QColor("#DBEAFE"))
                painter.setPen(QPen(QColor("#3B82F6"), 1))
            else:
                c_grad = QLinearGradient(0, 0, 0, h)
                c_grad.setColorAt(0, QColor("#EAF3FD"))
                c_grad.setColorAt(0.5, QColor("#D2E7FA"))
                c_grad.setColorAt(1, QColor("#BBDDF7"))
                painter.fillPath(btn_path, c_grad)
                painter.setPen(QPen(QColor("#7DA2CE"), 1))
            painter.drawPath(btn_path)

        # 2. Paint Icon
        if not self.icon().isNull():
            ix = 4
            iy = (h - 16) // 2
            mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
            if is_hovered and self.isEnabled():
                mode = QIcon.Mode.Active
            state = QIcon.State.On if is_checked else QIcon.State.Off
            self.icon().paint(painter, QRect(ix, iy, 16, 16), Qt.AlignmentFlag.AlignCenter, mode, state)

        # 3. Paint Text
        if _is_dark:
            text_color = QColor("#F1F5F9") if self.isEnabled() else QColor("#64748B")
        else:
            text_color = QColor("#1E395B") if self.isEnabled() else QColor("#8E99A4")

        if self.toolButtonStyle() != Qt.ToolButtonIconOnly and self.text():
            tx = 24 if not self.icon().isNull() else 6
            tw = max(0, x_div - tx - 2)
            painter.setPen(text_color)
            painter.setFont(self.font())
            painter.drawText(QRect(tx, 0, tw, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())

        # 4. Paint Dropdown Arrow (identically matching Orientation and Media type)
        svg_file = "arrow_dropdown_mini_dark.svg" if _is_dark else "arrow_dropdown_mini.svg"
        svg_path = get_icons_dir() / svg_file
        ax = w - 11
        ay = (h - 4) // 2 + 1
        if svg_path.exists():
            arrow_icon = QIcon(str(svg_path))
            arrow_icon.paint(painter, QRect(ax, ay, 7, 4))
        else:
            arrow_color = QColor("#F1F5F9") if _is_dark else (QColor("#374151") if _is_modern else QColor("#1E395B"))
            painter.setPen(Qt.NoPen)
            painter.setBrush(arrow_color)
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(ax, ay),
                        QPointF(ax + 7, ay),
                        QPointF(ax + 3.5, ay + 4),
                    ]
                )
            )

        painter.end()


class _VariationTile(QPushButton):
    hovered = Signal()
    unhovered = Signal()

    def __init__(self, is_center: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.is_center = is_center
        self._theme_mode = "wlpg_aero"
        self._is_hovered = False
        self.setFixedSize(58, 42)
        self.setCursor(Qt.PointingHandCursor)
        self._update_style(False)

    def apply_theme(self, theme_mode: str) -> None:
        self._theme_mode = theme_mode
        self._update_style(self._is_hovered)

    def _update_style(self, is_hover: bool) -> None:
        self._is_hovered = is_hover
        tok = get_theme_tokens(self._theme_mode)
        if is_hover:
            self.setStyleSheet(
                f"QPushButton {{ border: 2px solid {tok.accent}; background-color: {tok.selection_bg}; padding: 0px; border-radius: 2px; }}"
            )
        elif self.is_center:
            self.setStyleSheet(
                f"QPushButton {{ border: 2px solid {tok.accent}; background-color: {tok.bg_surface}; padding: 0px; border-radius: 2px; }}"
            )
        else:
            self.setStyleSheet(
                f"QPushButton {{ border: 1px solid {tok.border_subtle}; background-color: {tok.bg_elevated}; padding: 1px; border-radius: 2px; }}"
            )

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self._update_style(True)
        self.hovered.emit()

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self._update_style(False)
        self.unhovered.emit()


class _AutoAdjustTile(QToolButton):
    hovered = Signal()
    unhovered = Signal()

    def __init__(self, icon: QIcon, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(54, 54)
        self.setIcon(icon)
        self.setIconSize(QSize(38, 38))
        self.setCursor(Qt.PointingHandCursor)
        self.apply_theme("wlpg_aero")

    def apply_theme(self, theme_mode: str) -> None:
        tok = get_theme_tokens(theme_mode)
        self.setStyleSheet(
            f"QToolButton {{ border: 1px solid {tok.border_subtle}; border-radius: 2px; background-color: {tok.bg_surface}; }}"
            f"QToolButton:hover {{ border: 1px solid {tok.accent}; background-color: {tok.selection_bg}; }}"
        )

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self.hovered.emit()

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.unhovered.emit()


class _ExposureMenuWidget(QWidget):
    preview_requested = Signal(float, float)      # (brightness, contrast)
    auto_preview_requested = Signal()
    preview_cancelled = Signal()
    adjustment_selected = Signal(float, float)    # (brightness, contrast)
    auto_selected = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ExposureMenuWidget")
        self._built = False
        self._thumbnails_initialized = False
        self._pending_theme = "wlpg_aero"
        self._pending_base_img: np.ndarray | None = None
        self.tiles: list[tuple[float, float, _VariationTile]] = []
        if isinstance(parent, QMenu):
            parent.aboutToShow.connect(self.ensure_built)

    def ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        lbl_auto = QLabel("Auto adjust exposure", self)
        layout.addWidget(lbl_auto)

        self.btn_auto = _AutoAdjustTile(make_wlpg_icon("adjust_exposure", 36), self)
        self.btn_auto.setToolTip("Automatically balance brightness, contrast, shadows, and highlights.")
        self.btn_auto.hovered.connect(self.auto_preview_requested.emit)
        self.btn_auto.unhovered.connect(self.preview_cancelled.emit)
        self.btn_auto.clicked.connect(self.auto_selected.emit)
        layout.addWidget(self.btn_auto)

        self._sep = QFrame(self)
        self._sep.setFrameShape(QFrame.HLine)
        self._sep.setFrameShadow(QFrame.Plain)
        layout.addWidget(self._sep)

        lbl_grid = QLabel("Choose exposure adjustment", self)
        layout.addWidget(lbl_grid)

        grid = QGridLayout()
        grid.setSpacing(4)
        grid.setContentsMargins(0, 0, 0, 0)

        self.tiles = []
        # WLPG 2D grid: Top = Brighter -> Bottom = Darker; Left = Lower contrast -> Right = Higher contrast
        brightnesses = [25.0, 0.0, -25.0]
        contrasts = [-20.0, 0.0, 20.0]
        _exp_tips = {
            (25.0, -20.0): "Higher brightness, lower contrast.",
            (25.0, 0.0): "Higher brightness.",
            (25.0, 20.0): "Higher brightness, higher contrast.",
            (0.0, -20.0): "Lower contrast.",
            (0.0, 0.0): "Original exposure (no change).",
            (0.0, 20.0): "Higher contrast.",
            (-25.0, -20.0): "Lower brightness, lower contrast.",
            (-25.0, 0.0): "Lower brightness.",
            (-25.0, 20.0): "Lower brightness, higher contrast.",
        }

        for r_idx, b_val in enumerate(brightnesses):
            for c_idx, c_val in enumerate(contrasts):
                is_center = (r_idx == 1 and c_idx == 1)
                tile = _VariationTile(is_center=is_center, parent=self)
                tile.setIconSize(QSize(54, 38))
                tile.setToolTip(_exp_tips.get((b_val, c_val), ""))
                tile.hovered.connect(lambda b=b_val, c=c_val: self.preview_requested.emit(b, c))
                tile.unhovered.connect(self.preview_cancelled.emit)
                tile.clicked.connect(lambda _, b=b_val, c=c_val: self.adjustment_selected.emit(b, c))
                grid.addWidget(tile, r_idx, c_idx)
                self.tiles.append((b_val, c_val, tile))

        layout.addLayout(grid)
        self.apply_theme(self._pending_theme)
        if self._pending_base_img is not None:
            self.refresh_thumbnails(self._pending_base_img)

    def apply_theme(self, theme_mode: str) -> None:
        tok = get_theme_tokens(theme_mode)
        self._pending_theme = tok.name
        if not self._built:
            return
        self.setStyleSheet(
            f"QWidget#ExposureMenuWidget {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_strong or tok.border_subtle}; }}"
            f"QLabel {{ font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; color: {tok.text_primary}; background: transparent; }}"
        )
        self._sep.setStyleSheet(f"color: {tok.border_subtle}; background-color: {tok.border_subtle}; max-height: 1px;")
        self.btn_auto.apply_theme(tok.name)
        for _, _, tile in self.tiles:
            tile.apply_theme(tok.name)

    def set_dark_mode(self, is_dark: bool, theme_mode: str | None = None) -> None:
        self.apply_theme(theme_mode or ("dark" if is_dark else "wlpg_aero"))

    def showEvent(self, event: Any) -> None:
        self.ensure_built()
        super().showEvent(event)
        if not getattr(self, "_thumbnails_initialized", False):
            self.refresh_thumbnails(self._pending_base_img)

    def refresh_thumbnails(self, base_img: np.ndarray | None = None) -> None:
        self._pending_base_img = base_img
        if not self._built:
            return
        import cv2
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        self._thumbnails_initialized = True
        if base_img is None:
            base_img = make_default_variation_base_image(54, 38)
        else:
            base_img = cv2.resize(base_img, (54, 38), interpolation=cv2.INTER_AREA)

        for b_val, c_val, tile in self.tiles:
            rec = PhotoAdjustmentRecipe(brightness=b_val, contrast=c_val)
            rendered = render_adjusted_image(base_img, rec)
            h, w = rendered.shape[:2]
            qimg = QImage(rendered.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            tile.setIcon(QIcon(QPixmap.fromImage(qimg)))


class _ColorMenuWidget(QWidget):
    preview_requested = Signal(float, float)      # (temperature, tint)
    auto_preview_requested = Signal()
    preview_cancelled = Signal()
    adjustment_selected = Signal(float, float)    # (temperature, tint)
    auto_selected = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ColorMenuWidget")
        self._built = False
        self._thumbnails_initialized = False
        self._pending_theme = "wlpg_aero"
        self._pending_base_img: np.ndarray | None = None
        self.tiles: list[tuple[float, float, _VariationTile]] = []
        if isinstance(parent, QMenu):
            parent.aboutToShow.connect(self.ensure_built)

    def ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        lbl_auto = QLabel("Auto adjust color", self)
        layout.addWidget(lbl_auto)

        self.btn_auto = _AutoAdjustTile(make_wlpg_icon("color_spectrum", 36), self)
        self.btn_auto.setToolTip("Automatically correct white balance, tint, and color vibrancy.")
        self.btn_auto.hovered.connect(self.auto_preview_requested.emit)
        self.btn_auto.unhovered.connect(self.preview_cancelled.emit)
        self.btn_auto.clicked.connect(self.auto_selected.emit)
        layout.addWidget(self.btn_auto)

        self._sep = QFrame(self)
        self._sep.setFrameShape(QFrame.HLine)
        self._sep.setFrameShadow(QFrame.Plain)
        layout.addWidget(self._sep)

        lbl_grid = QLabel("Choose color adjustment", self)
        layout.addWidget(lbl_grid)

        grid = QGridLayout()
        grid.setSpacing(4)
        grid.setContentsMargins(0, 0, 0, 0)

        self.tiles = []
        # WLPG 2D grid: Top = High tint (magenta) -> Bottom = Low tint (green);
        # Left = Low temperature (cooler) -> Right = High temperature (warmer)
        tints = [25.0, 0.0, -25.0]
        temps = [-25.0, 0.0, 25.0]
        _color_tips = {
            (-25.0, 25.0): "Low temperature, high tint (cooler, magenta).",
            (0.0, 25.0): "Normal temperature, high tint (magenta).",
            (25.0, 25.0): "High temperature, high tint (warmer, magenta).",
            (-25.0, 0.0): "Low temperature (cooler).",
            (0.0, 0.0): "Original color (no change).",
            (25.0, 0.0): "High temperature (warmer).",
            (-25.0, -25.0): "Low temperature, low tint (cooler, green).",
            (0.0, -25.0): "Normal temperature, low tint (green).",
            (25.0, -25.0): "High temperature, low tint (warmer, green).",
        }

        for r_idx, tint_val in enumerate(tints):
            for c_idx, temp_val in enumerate(temps):
                is_center = (r_idx == 1 and c_idx == 1)
                tile = _VariationTile(is_center=is_center, parent=self)
                tile.setIconSize(QSize(54, 38))
                tile.setToolTip(_color_tips.get((temp_val, tint_val), ""))
                tile.hovered.connect(lambda t=temp_val, ti=tint_val: self.preview_requested.emit(t, ti))
                tile.unhovered.connect(self.preview_cancelled.emit)
                tile.clicked.connect(lambda _, t=temp_val, ti=tint_val: self.adjustment_selected.emit(t, ti))
                grid.addWidget(tile, r_idx, c_idx)
                self.tiles.append((temp_val, tint_val, tile))

        layout.addLayout(grid)
        self.apply_theme(self._pending_theme)
        if self._pending_base_img is not None:
            self.refresh_thumbnails(self._pending_base_img)

    def apply_theme(self, theme_mode: str) -> None:
        tok = get_theme_tokens(theme_mode)
        self._pending_theme = tok.name
        if not self._built:
            return
        self.setStyleSheet(
            f"QWidget#ColorMenuWidget {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_strong or tok.border_subtle}; }}"
            f"QLabel {{ font-family: 'Segoe UI'; font-size: 9pt; font-weight: 600; color: {tok.text_primary}; background: transparent; }}"
        )
        self._sep.setStyleSheet(f"color: {tok.border_subtle}; background-color: {tok.border_subtle}; max-height: 1px;")
        self.btn_auto.apply_theme(tok.name)
        for _, _, tile in self.tiles:
            tile.apply_theme(tok.name)

    def set_dark_mode(self, is_dark: bool, theme_mode: str | None = None) -> None:
        self.apply_theme(theme_mode or ("dark" if is_dark else "wlpg_aero"))

    def showEvent(self, event: Any) -> None:
        self.ensure_built()
        super().showEvent(event)
        if not getattr(self, "_thumbnails_initialized", False):
            self.refresh_thumbnails(self._pending_base_img)

    def refresh_thumbnails(self, base_img: np.ndarray | None = None) -> None:
        self._pending_base_img = base_img
        if not self._built:
            return
        import cv2
        from src.imaging.opencv_engine import PhotoAdjustmentRecipe, render_adjusted_image

        self._thumbnails_initialized = True
        if base_img is None:
            base_img = make_default_variation_base_image(54, 38)
        else:
            base_img = cv2.resize(base_img, (54, 38), interpolation=cv2.INTER_AREA)

        for temp_val, tint_val, tile in self.tiles:
            rec = PhotoAdjustmentRecipe(temperature=temp_val, tint=tint_val)
            rendered = render_adjusted_image(base_img, rec)
            h, w = rendered.shape[:2]
            qimg = QImage(rendered.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            tile.setIcon(QIcon(QPixmap.fromImage(qimg)))


class _RibbonEffectsGallery(QFrame):
    """
    Ribbon Effects Gallery with responsive clipping,
    scroll up/down arrows, and a dropdown menu showing a clean vertical list of all effects.
    """

    effect_selected = Signal(str)
    effect_hovered = Signal(str)
    effect_unhovered = Signal()
    effect_hover_cleared = Signal()
    effect_intensity_changed = Signal(float)

    CARD_WIDTH = 55
    CARD_HEIGHT = 66
    CARD_STRIDE = 56

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonEffectsGallery")
        self.setStyleSheet(
            """
            QFrame#RibbonEffectsGallery {
                background: #FFFFFF;
                border: 1px solid #C4D5E8;
                border-radius: 3px;
            }
            """
        )
        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(1, 1, 1, 1)
        hbox.setSpacing(1)

        # Viewport widget that clips the cards horizontally to exact card boundaries
        self.viewport_widget = QWidget(self)
        self.viewport_widget.setObjectName("EffectsViewport")
        self.viewport_widget.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.viewport_widget.setFixedHeight(68)
        self.viewport_widget.setStyleSheet("QWidget#EffectsViewport { background: transparent; }")

        self.cards_holder = QWidget(self.viewport_widget)
        self.cards_holder.setObjectName("EffectsCardsHolder")
        self.cards_holder.setStyleSheet("QWidget#EffectsCardsHolder { background: transparent; }")
        self.cards_layout = QHBoxLayout(self.cards_holder)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(1)

        self.btn_group = QButtonGroup(self)
        self.btn_group.setExclusive(True)

        from src.imaging.look_catalog import BUILTIN_LOOKS

        self._effects_data = [
            (spec.id, spec.short_label, f"{spec.name} — {spec.description}")
            for spec in BUILTIN_LOOKS
        ]

        self.buttons: dict[str, _HoverableToolButton] = {}
        self._user_presets: list[Any] = []
        self._icons_initialized = False
        self._effect_intensity: float = 100.0
        self._intensity_slider: Any = None
        self._intensity_label: QLabel | None = None
        self._intensity_row: QWidget | None = None
        self._last_effects_menu: QMenu | None = None

        card_btn_style = """
            QToolButton {
                border: 1px solid transparent;
                border-radius: 2px;
                background: transparent;
                color: #1E395B;
                padding: 0px;
                margin: 0px;
            }
            QToolButton:hover {
                background: #EBF3FD;
                border: 1px solid #70A6E8;
            }
            QToolButton:checked {
                background: #CCE4F7;
                border: 1.5px solid #3399FF;
            }
        """

        for eff_id, label, tip in self._effects_data:
            btn = _HoverableToolButton(self.cards_holder)
            btn.setProperty("class", "EffectCard")
            btn.setCheckable(True)
            if eff_id == "none":
                btn.setChecked(True)
            btn.setText(label)
            btn.setIconSize(QSize(53, 64))
            btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
            btn.setFixedSize(self.CARD_WIDTH, self.CARD_HEIGHT)
            btn.setToolTip(tip)
            btn.setStyleSheet(card_btn_style)
            btn.hovered.connect(lambda eff=eff_id: self.effect_hovered.emit(eff))
            btn.unhovered.connect(self._emit_hover_cleared)
            btn.clicked.connect(lambda _, eff=eff_id: self.effect_selected.emit(eff))
            self.btn_group.addButton(btn)
            self.cards_layout.addWidget(btn)
            self.buttons[eff_id] = btn

        # Legacy alias mappings so old effect keys resolve to canonical gallery buttons
        for alias_id, target_id in (
            ("cool", "cool_cinema"),
            ("bw", "fine_art_bw"),
            ("bw_contrast", "fine_art_bw"),
            ("warm", "warm_portrait"),
        ):
            if target_id in self.buttons:
                self.buttons[alias_id] = self.buttons[target_id]

        self.cards_layout.addStretch(1)

        # Effect preview icons load lazily in showEvent() when Edit tab opens

        # Legacy effect aliases for backwards compatibility with existing tests
        if "cool_cinema" in self.buttons:
            self.buttons["cool"] = self.buttons["cool_cinema"]
        if "fine_art_bw" in self.buttons:
            self.buttons["bw"] = self.buttons["fine_art_bw"]
            self.buttons["bw_contrast"] = self.buttons["fine_art_bw"]
        if "warm_portrait" in self.buttons:
            self.buttons["warm"] = self.buttons["warm_portrait"]

        total_w = len(self._effects_data) * self.CARD_STRIDE
        self.cards_holder.setGeometry(0, 0, total_w, 68)

        hbox.addWidget(self.viewport_widget, 1)

        v_ctrl = QVBoxLayout()
        v_ctrl.setContentsMargins(0, 0, 0, 0)
        v_ctrl.setSpacing(1)

        self.btn_up = QPushButton("▲", self)
        self.btn_up.setToolTip("Previous effects")
        self.btn_up.clicked.connect(self._scroll_prev)

        self.btn_dn = QPushButton("▼", self)
        self.btn_dn.setToolTip("Next effects")
        self.btn_dn.clicked.connect(self._scroll_next)

        self.btn_more = QPushButton(self)
        self.btn_more.setToolTip("Show all effects")
        self.btn_more.clicked.connect(self._show_all_effects_menu)

        btn_style = """
            QPushButton {
                border: 1px solid #D2DFEE;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F6F9FD, stop:1 #E2ECF7);
                color: #55687C;
                font-size: 7pt;
                padding: 0;
            }
            QPushButton:hover {
                background: #CCE4F7;
                border-color: #7BAEDB;
            }
            QPushButton:disabled {
                color: #B0C4DE;
                background: #F4F6F9;
                border-color: #DCE6F2;
            }
        """

        for b in (self.btn_up, self.btn_dn, self.btn_more):
            b.setFixedSize(14, 19)
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(btn_style)

        self._update_more_icon(is_dark=False)

        v_ctrl.addWidget(self.btn_up)
        v_ctrl.addWidget(self.btn_dn)
        v_ctrl.addWidget(self.btn_more)
        hbox.addLayout(v_ctrl)

        self._scroll_index: int = 0
        self._visible_tiles: int = len(self._effects_data)
        self.set_visible_tiles(len(self._effects_data))

    def _update_more_icon(self, is_dark: bool) -> None:
        more_pix = QPixmap(10, 10)
        more_pix.fill(Qt.transparent)
        mp = QPainter(more_pix)
        mp.setRenderHint(QPainter.Antialiasing)
        col = QColor("#94A3B8") if is_dark else QColor("#55687C")
        mp.setPen(QPen(col, 1.2))
        mp.drawLine(1, 2, 9, 2)
        mp.setBrush(col)
        tri = QPolygonF([QPointF(2, 4.5), QPointF(8, 4.5), QPointF(5, 7.5)])
        mp.drawPolygon(tri)
        mp.end()
        self.btn_more.setIcon(QIcon(more_pix))
        self.btn_more.setIconSize(QSize(10, 10))

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._ensure_icons_loaded()

    def set_dark_mode(self, is_dark: bool, *, extra_qss: str = "") -> None:
        self._is_dark = bool(is_dark)
        self._update_more_icon(is_dark)
        if is_dark:
            self.setStyleSheet(
                """
                QFrame#RibbonEffectsGallery {
                    background: #14171C;
                    border: 1px solid #333A45;
                    border-radius: 2px;
                }
                """
            )
            btn_style = """
                QPushButton {
                    border: 1px solid #333A45;
                    background: #20242B;
                    color: #94A3B8;
                    font-size: 7pt;
                    padding: 0;
                }
                QPushButton:hover {
                    background: #2E3642;
                    border-color: #60A5FA;
                    color: #FFFFFF;
                }
                QPushButton:disabled {
                    color: #475569;
                    background: #181B20;
                    border-color: #262B33;
                }
            """
            card_btn_style = """
                QToolButton {
                    border: 1px solid transparent;
                    border-radius: 2px;
                    background: transparent;
                    color: #E2E8F0;
                    padding: 0px;
                    margin: 0px;
                }
                QToolButton:hover {
                    background: #2A323D;
                    border: 1px solid #60A5FA;
                }
                QToolButton:checked {
                    background: #1E3A5F;
                    border: 1.5px solid #3B82F6;
                }
            """
        else:
            self.setStyleSheet(
                """
                QFrame#RibbonEffectsGallery {
                    background: #FFFFFF;
                    border: 1px solid #ABBFD3;
                    border-radius: 2px;
                }
                """
            )
            btn_style = """
                QPushButton {
                    border: 1px solid #D2DFEE;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F6F9FD, stop:1 #E2ECF7);
                    color: #55687C;
                    font-size: 7pt;
                    padding: 0;
                }
                QPushButton:hover {
                    background: #CCE4F7;
                    border-color: #7BAEDB;
                }
                QPushButton:disabled {
                    color: #B0C4DE;
                    background: #F4F6F9;
                    border-color: #DCE6F2;
                }
            """
            card_btn_style = """
                QToolButton {
                    border: 1px solid transparent;
                    border-radius: 2px;
                    background: transparent;
                    color: #1E395B;
                    padding: 0px;
                    margin: 0px;
                }
                QToolButton:hover {
                    background: #EBF3FD;
                    border: 1px solid #70A6E8;
                }
                QToolButton:checked {
                    background: #CCE4F7;
                    border: 1.5px solid #3399FF;
                }
            """
        for b in (self.btn_up, self.btn_dn, self.btn_more):
            b.setStyleSheet(btn_style)
        for eff_id, btn in self.buttons.items():
            if eff_id in ("cool", "bw", "bw_contrast", "warm"):
                continue
            btn.setStyleSheet(card_btn_style)

    def _ensure_icons_loaded(self) -> None:
        if getattr(self, "_icons_initialized", False) or getattr(self, "_live_thumbnails", None):
            return
        self._icons_initialized = True
        for eff_id, btn in self.buttons.items():
            if eff_id in ("cool", "bw", "bw_contrast", "warm"):
                continue
            btn.setIcon(make_effect_preview_icon(eff_id))
            btn.setIconSize(QSize(53, 64))

    def set_visible_tiles(self, count: int) -> None:
        self._visible_tiles = max(1, min(len(self._effects_data), count))
        vw = self._visible_tiles * self.CARD_STRIDE
        total_w = vw + 18
        self.viewport_widget.setFixedSize(vw, 68)
        self.setFixedSize(total_w, 70)
        total_holder_w = len(self._effects_data) * self.CARD_STRIDE
        self.cards_holder.setGeometry(0, 0, total_holder_w, 68)
        self._update_scroll_buttons()

    def sizeHint(self) -> QSize:
        count = getattr(self, "_visible_tiles", len(self._effects_data))
        total_w = count * self.CARD_STRIDE + 18
        return QSize(total_w, 70)

    def minimumSizeHint(self) -> QSize:
        return QSize(self.CARD_STRIDE + 18, 70)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_scroll_buttons()

    def _update_scroll_buttons(self) -> None:
        visible_count = getattr(self, "_visible_tiles", 6)
        max_idx = max(0, len(self._effects_data) - visible_count)
        self._scroll_index = max(0, min(self._scroll_index, max_idx))
        self.cards_holder.move(-self._scroll_index * self.CARD_STRIDE, 0)
        self.btn_up.setEnabled(self._scroll_index > 0)
        self.btn_dn.setEnabled(self._scroll_index < max_idx)

    def _scroll_prev(self) -> None:
        if self._scroll_index > 0:
            self._scroll_index -= 1
            self._update_scroll_buttons()

    def _scroll_next(self) -> None:
        visible_count = getattr(self, "_visible_tiles", 6)
        max_idx = max(0, len(self._effects_data) - visible_count)
        if self._scroll_index < max_idx:
            self._scroll_index += 1
            self._update_scroll_buttons()

    def set_user_presets(self, presets: Sequence[Any]) -> None:
        """Store user-saved edit presets for display in the Effects dropdown menu."""
        self._user_presets = list(presets)

    def _make_preset_preview_pixmap(self, preset: Any, base_rgb: Any | None = None) -> QPixmap:
        """Render a cropped 84x54 thumbnail preview for a saved user preset."""
        try:
            from src.core.edit_presets import deserialize_recipe_envelope
            from src.imaging.opencv_engine import render_adjusted_image
        except Exception:
            return QPixmap()
        if base_rgb is None:
            base_rgb = make_default_variation_base_image(84, 54)
        rec, _meta = deserialize_recipe_envelope(getattr(preset, "recipe_json", ""))
        if rec is None:
            rendered = base_rgb
        else:
            rendered = render_adjusted_image(base_rgb, rec)
        h, w = rendered.shape[:2]
        qimg = QImage(rendered.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        scaled = QPixmap.fromImage(qimg).scaled(
            84, 54, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        cx = max(0, (scaled.width() - 84) // 2)
        cy = max(0, (scaled.height() - 54) // 2)
        return scaled.copy(cx, cy, 84, 54)

    def _show_all_effects_menu(self) -> None:
        tok = get_theme_tokens(getattr(self, "_theme_mode", "dark" if getattr(self, "_is_dark", False) else "wlpg_aero"))
        menu = QMenu(self)
        menu.setMinimumWidth(320)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_strong or tok.border_subtle}; "
            f"border-radius: {tok.radius_sm}px; padding: 4px; }}"
        )
        active_eff = "none"
        for eff_id, btn in self.buttons.items():
            if btn.isChecked() and eff_id in [e[0] for e in self._effects_data]:
                active_eff = eff_id
                break

        from PySide6.QtWidgets import QWidgetAction

        def _add_section_header(title: str) -> None:
            hdr_act = QWidgetAction(menu)
            hdr = QLabel(title, menu)
            hdr.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            hdr.setStyleSheet(
                f"color: {tok.text_secondary}; padding: 4px 10px 2px 10px; background: transparent;"
            )
            hdr_act.setDefaultWidget(hdr)
            hdr_act.setEnabled(False)
            menu.addAction(hdr_act)

        def _make_row_handlers(target_eff: str, item_widget: QWidget) -> None:
            item_widget.setObjectName("EffectMenuRow")
            def enter(_ev: Any) -> None:
                item_widget.setStyleSheet(f"QWidget#EffectMenuRow {{ background-color: {tok.bg_hover}; border-radius: 3px; }}")
                self.effect_hovered.emit(target_eff)

            def leave(_ev: Any) -> None:
                item_widget.setStyleSheet("QWidget#EffectMenuRow { background-color: transparent; }")
                self._emit_hover_cleared()

            def click(_ev: Any) -> None:
                menu.close()
                self._select_from_menu(target_eff)

            item_widget.enterEvent = enter
            item_widget.leaveEvent = leave
            item_widget.mousePressEvent = click

        user_presets = getattr(self, "_user_presets", [])
        if user_presets:
            _add_section_header("MY PRESETS")
            lead_base_rgb = None
            live_none = getattr(self, "_live_thumbnails", {}).get("none")
            if live_none and not live_none.isNull():
                import numpy as np

                qimg = live_none.toImage().convertToFormat(QImage.Format.Format_RGB888)
                bpl = qimg.bytesPerLine()
                arr = np.frombuffer(qimg.constBits(), dtype=np.uint8, count=qimg.height() * bpl).reshape(
                    (qimg.height(), bpl)
                )
                lead_base_rgb = arr[:, : qimg.width() * 3].reshape((qimg.height(), qimg.width(), 3)).copy()

            for p in user_presets:
                eff_key = f"preset:{p.id}"
                action = QWidgetAction(menu)
                w = QWidget(menu)
                w.setCursor(Qt.PointingHandCursor)
                w.setFixedHeight(62)
                w_layout = QHBoxLayout(w)
                w_layout.setContentsMargins(8, 3, 10, 3)
                w_layout.setSpacing(12)

                lbl_icon = QLabel(w)
                lbl_icon.setFixedSize(84, 54)
                lbl_icon.setStyleSheet(f"border: 1px solid {tok.border_subtle}; border-radius: 2px;")
                lbl_icon.setPixmap(self._make_preset_preview_pixmap(p, lead_base_rgb))
                lbl_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                w_layout.addWidget(lbl_icon)

                v_text = QVBoxLayout()
                v_text.setContentsMargins(0, 0, 0, 0)
                v_text.setSpacing(2)
                lbl_name = QLabel(f"★ {p.name}", w)
                lbl_name.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
                lbl_name.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
                lbl_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                v_text.addWidget(lbl_name)

                lbl_desc = QLabel("Custom user preset", w)
                lbl_desc.setFont(QFont("Segoe UI", 8.5))
                lbl_desc.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
                lbl_desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                v_text.addWidget(lbl_desc)
                w_layout.addLayout(v_text, 1)

                _make_row_handlers(eff_key, w)
                action.setDefaultWidget(w)
                action.setData(eff_key)
                action.triggered.connect(lambda checked=False, e=eff_key: self._select_from_menu(e))
                menu.addAction(action)

            menu.addSeparator()
            _add_section_header("BUILT-IN LOOKS")

        for eff_id, label, tip in self._effects_data:
            btn = self.buttons[eff_id]
            action = QWidgetAction(menu)
            w = QWidget(menu)
            w.setCursor(Qt.PointingHandCursor)
            w.setFixedHeight(62)
            w_layout = QHBoxLayout(w)
            w_layout.setContentsMargins(8, 3, 10, 3)
            w_layout.setSpacing(12)

            # Left: preview image (2x size: 84x54) with center-crop to avoid squishing
            lbl_icon = QLabel(w)
            lbl_icon.setFixedSize(84, 54)
            lbl_icon.setStyleSheet(f"border: 1px solid {tok.border_subtle}; border-radius: 2px;")
            live_pix = getattr(self, "_live_thumbnails", {}).get(eff_id)
            if live_pix and not live_pix.isNull():
                scaled_pix = live_pix.scaled(
                    84, 54, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                )
                cx = max(0, (scaled_pix.width() - 84) // 2)
                cy = max(0, (scaled_pix.height() - 54) // 2)
                final_pix = scaled_pix.copy(cx, cy, 84, 54)
            else:
                raw_icon_pix = btn.icon().pixmap(128, 128)
                scaled_pix = raw_icon_pix.scaled(
                    84, 54, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                )
                cx = max(0, (scaled_pix.width() - 84) // 2)
                cy = max(0, (scaled_pix.height() - 54) // 2)
                final_pix = scaled_pix.copy(cx, cy, 84, 54)
            lbl_icon.setPixmap(final_pix)
            lbl_icon.setScaledContents(False)
            w_layout.addWidget(lbl_icon)

            # Right: Effect Name and Description
            v_text = QVBoxLayout()
            v_text.setContentsMargins(0, 0, 0, 0)
            v_text.setSpacing(2)

            lbl_name = QLabel(label, w)
            lbl_name.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
            lbl_name.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
            v_text.addWidget(lbl_name)

            lbl_desc = QLabel(tip, w)
            lbl_desc.setFont(QFont("Segoe UI", 8.5))
            lbl_desc.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
            v_text.addWidget(lbl_desc)

            w_layout.addLayout(v_text, 1)

            lbl_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lbl_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lbl_desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

            if eff_id == active_eff:
                lbl_check = QLabel("✓", w)
                lbl_check.setStyleSheet(f"color: {tok.accent}; font-weight: bold; font-size: 13pt; background: transparent;")
                lbl_check.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                w_layout.addWidget(lbl_check)

            # Hover & Click handling
            def make_handlers(target_eff: str, item_widget: QWidget):
                item_widget.setObjectName("EffectMenuRow")
                def enter(ev):
                    item_widget.setStyleSheet(f"QWidget#EffectMenuRow {{ background-color: {tok.bg_hover}; border-radius: 3px; }}")
                    self.effect_hovered.emit(target_eff)
                def leave(ev):
                    item_widget.setStyleSheet("QWidget#EffectMenuRow { background-color: transparent; }")
                    self._emit_hover_cleared()
                def click(ev):
                    menu.close()
                    self._select_from_menu(target_eff)
                item_widget.enterEvent = enter
                item_widget.leaveEvent = leave
                item_widget.mousePressEvent = click

            make_handlers(eff_id, w)
            action.setDefaultWidget(w)
            action.setData(eff_id)
            action.triggered.connect(lambda checked=False, e=eff_id: self._select_from_menu(e))
            menu.addAction(action)

        menu.addSeparator()
        from PySide6.QtWidgets import QSlider

        class _LookStrengthSlider(QSlider):
            def mouseDoubleClickEvent(self, ev: QMouseEvent) -> None:
                if self.isEnabled():
                    self.setValue(100)
                ev.accept()

        is_look_active = active_eff not in ("none", "as_shot", "")
        int_val = int(round(max(0.0, min(200.0, getattr(self, "_effect_intensity", 100.0)))))

        strength_act = QWidgetAction(menu)
        strength_row = QWidget(menu)
        strength_row.setObjectName("EffectsStrengthRow")
        strength_row.setFixedHeight(30)
        strength_row.setStyleSheet("QWidget#EffectsStrengthRow { background: transparent; }")
        s_layout = QHBoxLayout(strength_row)
        s_layout.setContentsMargins(10, 2, 10, 2)
        s_layout.setSpacing(8)

        lbl_strength = QLabel("Strength", strength_row)
        lbl_strength.setFont(QFont("Segoe UI", 8.5))
        lbl_strength.setStyleSheet(f"color: {tok.text_secondary}; background: transparent;")
        s_layout.addWidget(lbl_strength)

        slider = _LookStrengthSlider(Qt.Orientation.Horizontal, strength_row)
        slider.setRange(0, 200)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setValue(int_val)
        slider.setFixedHeight(18)
        slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 3px; background: {tok.border_subtle}; border-radius: 1px; }}"
            f"QSlider::sub-page:horizontal {{ height: 3px; background: {tok.accent}; border-radius: 1px; }}"
            f"QSlider::sub-page:horizontal:disabled {{ background: {tok.border_subtle}; }}"
            f"QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -5px 0; "
            f"border-radius: 6px; background: {tok.bg_elevated}; border: 1.5px solid {tok.accent}; }}"
            f"QSlider::handle:horizontal:disabled {{ background: {tok.bg_card}; border-color: {tok.border_subtle}; }}"
        )
        s_layout.addWidget(slider, 1)

        lbl_val = QLabel(f"{int_val}%", strength_row)
        lbl_val.setFixedWidth(38)
        lbl_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl_val.setFont(QFont("Segoe UI", 8.5))
        lbl_val.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
        s_layout.addWidget(lbl_val)

        tip_text = (
            "Adjust look strength (double-click to reset to 100%)"
            if is_look_active
            else "Select a look first to adjust its strength"
        )
        strength_row.setToolTip(tip_text)
        slider.setToolTip(tip_text)
        strength_row.setEnabled(is_look_active)
        slider.setEnabled(is_look_active)
        lbl_strength.setEnabled(is_look_active)
        lbl_val.setEnabled(is_look_active)

        def _on_strength_changed(v: int) -> None:
            self._effect_intensity = float(v)
            lbl_val.setText(f"{v}%")
            self.effect_intensity_changed.emit(float(v))

        slider.valueChanged.connect(_on_strength_changed)
        strength_act.setDefaultWidget(strength_row)
        menu.addAction(strength_act)

        self._intensity_row = strength_row
        self._intensity_slider = slider
        self._intensity_label = lbl_val
        self._last_effects_menu = menu

        menu.hovered.connect(lambda act: self.effect_hovered.emit(str(act.data())) if act and act.data() else None)
        menu.aboutToHide.connect(self._emit_hover_cleared)
        if not getattr(self, "_suppress_menu_exec", False):
            pos = self.mapToGlobal(QPoint(0, self.height()))
            screen = self.screen() or (QApplication.primaryScreen() if QApplication.instance() else None)
            if screen:
                avail_w = screen.availableGeometry().right()
                menu_w = menu.sizeHint().width()
                if pos.x() + menu_w > avail_w:
                    pos.setX(max(10, avail_w - menu_w - 10))
            menu.exec(pos)

    def _emit_hover_cleared(self) -> None:
        self.effect_unhovered.emit()
        self.effect_hover_cleared.emit()

    def _select_from_menu(self, eff_id: str) -> None:
        self.set_active_effect(eff_id)
        self.effect_selected.emit(eff_id)

    def set_effect_intensity(self, val: float) -> None:
        """Sync the Effects dropdown Strength slider with the active look intensity (0..200%)."""
        clamped = max(0.0, min(200.0, float(val)))
        self._effect_intensity = clamped
        slider = getattr(self, "_intensity_slider", None)
        lbl = getattr(self, "_intensity_label", None)
        if slider is not None:
            try:
                slider.blockSignals(True)
                slider.setValue(int(round(clamped)))
                slider.blockSignals(False)
            except RuntimeError:
                self._intensity_slider = None
        if lbl is not None:
            try:
                lbl.setText(f"{int(round(clamped))}%")
            except RuntimeError:
                self._intensity_label = None

    def set_active_effect(self, eff_id: str) -> None:
        from src.imaging.look_catalog import canonical_look_id

        canon = canonical_look_id(eff_id)
        target = canon if canon in self.buttons else (eff_id if eff_id in self.buttons else "none")
        btn = self.buttons.get(target)
        if btn:
            btn.setChecked(True)
        row = getattr(self, "_intensity_row", None)
        slider = getattr(self, "_intensity_slider", None)
        if row is not None and slider is not None:
            try:
                enabled = target not in ("none", "as_shot", "")
                row.setEnabled(enabled)
                slider.setEnabled(enabled)
                tip = (
                    "Adjust look strength (double-click to reset to 100%)"
                    if enabled
                    else "Select a look first to adjust its strength"
                )
                row.setToolTip(tip)
                slider.setToolTip(tip)
            except RuntimeError:
                self._intensity_row = None
                self._intensity_slider = None

    def update_live_thumbnails(self, pixmap_dict: dict[str, QPixmap]) -> None:
        """Updates the effect buttons with live thumbnail previews of the active image."""
        self._live_thumbnails = dict(pixmap_dict)
        self._icons_initialized = True
        for eff_id, _label, _tip in self._effects_data:
            btn = self.buttons.get(eff_id)
            if not btn:
                continue
            pix = pixmap_dict.get(eff_id)
            if pix is not None and not pix.isNull():
                btn.setIcon(QIcon(pix))
                btn.setIconSize(QSize(53, 64))
            else:
                btn.setIcon(QIcon())


class _RibbonGroupBox(QFrame):
    """Visual WLPG Ribbon group with content row on top and subtle grey group caption at bottom."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonGroupBox")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(1, 0, 1, 1)
        vbox.setSpacing(1)

        self.content_widget = QWidget(self)
        self.content_widget.setFixedHeight(73)
        self.content_widget.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.content_layout = QHBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(1)
        self.content_layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        vbox.addWidget(self.content_widget)

        self.lbl_title = QLabel(title, self)
        self.lbl_title.setFixedHeight(15)
        self.lbl_title.setAlignment(Qt.AlignCenter)
        self.lbl_title.setStyleSheet(
            "color: #55687C; font-size: 8pt; font-family: 'Segoe UI'; border: none; background: transparent; padding-bottom: 1px;"
        )
        vbox.addWidget(self.lbl_title)
        self._cached_size_hint: QSize | None = None

    def setTitle(self, title: str) -> None:
        self.lbl_title.setText(title)
        self._cached_size_hint = None

    def showEvent(self, event: Any) -> None:
        self._cached_size_hint = None
        super().showEvent(event)

    def adjust_to_content(self) -> None:
        self._cached_size_hint = None
        self.content_layout.invalidate()
        self.content_layout.activate()
        cw = self.content_layout.sizeHint().width()
        tw = self.lbl_title.sizeHint().width()
        w = max(cw, tw) + 4
        self.content_widget.setFixedWidth(cw)
        self.setFixedWidth(w)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        if self._cached_size_hint is not None:
            return self._cached_size_hint
        cw = self.content_layout.sizeHint().width()
        tw = self.lbl_title.sizeHint().width()
        self._cached_size_hint = QSize(max(cw, tw) + 2, 90)
        return self._cached_size_hint

    def minimumSizeHint(self) -> QSize:
        cw = self.content_layout.minimumSize().width()
        tw = self.lbl_title.minimumSizeHint().width()
        w = max(cw, tw) + 2
        return QSize(w, 90)


class _RibbonPage(QWidget):
    """Ribbon tab page with relaxed minimumSizeHint to allow responsive window resizing down to 400px."""

    def minimumSizeHint(self) -> QSize:
        return QSize(100, 88)


class _AdaptiveStackedWidget(QStackedWidget):
    """QStackedWidget whose sizeHint matches ONLY its currently visible page."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.currentChanged.connect(lambda _idx: self.updateGeometry())

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur is not None:
            return cur.sizeHint()
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur is not None:
            return cur.minimumSizeHint()
        return super().minimumSizeHint()


class _FaceCarouselWidget(QWidget):
    """Horizontal scrollable strip of face avatar cards for Home Quick find."""

    person_clicked = Signal(int)
    boolean_mode_selected = Signal(str)
    special_filter_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dark: bool = False
        self._buttons: dict[int, QToolButton] = {}
        self._button_list: list[QToolButton] = []
        self._all_people_list: list[dict[str, Any]] = []
        self._top_people: list[dict[str, Any]] = []
        self._visible_faces: int = 5
        self._scroll_index: int = 0

        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(1)

        # Bordered container frame (62px tall)
        self.container = QFrame(self)
        self.container.setObjectName("FaceCarouselContainer")
        self.container.setFixedHeight(62)
        c_layout = QHBoxLayout(self.container)
        c_layout.setContentsMargins(1, 1, 1, 1)
        c_layout.setSpacing(1)

        self.scroll = QScrollArea(self.container)
        self.scroll.setObjectName("FaceCarouselScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFixedHeight(58)
        self.scroll.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.scroll.viewport().setObjectName("FaceCarouselViewport")

        self.strip = QWidget()
        self.strip.setObjectName("FaceCarouselStrip")
        self.strip_layout = QHBoxLayout(self.strip)
        self.strip_layout.setContentsMargins(1, 0, 1, 0)
        self.strip_layout.setSpacing(2)
        self.strip_layout.addStretch(1)
        self.scroll.setWidget(self.strip)
        c_layout.addWidget(self.scroll)

        # Vertical 3-button stack on the right edge: ▲, ▼, and ▾ (More)
        btn_vbox = QVBoxLayout()
        btn_vbox.setContentsMargins(0, 0, 0, 0)
        btn_vbox.setSpacing(1)

        self.btn_scroll_left = QPushButton("▲", self.container)
        self.btn_scroll_left.setToolTip("Scroll left")
        self.btn_scroll_right = QPushButton("▼", self.container)
        self.btn_scroll_right.setToolTip("Scroll right")
        self.btn_expand = QPushButton(self.container)
        self.btn_expand.setToolTip("Show all people and search options")

        for b in (self.btn_scroll_left, self.btn_scroll_right, self.btn_expand):
            b.setFixedSize(14, 19)
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)

        self.btn_scroll_left.clicked.connect(self._scroll_left)
        self.btn_scroll_right.clicked.connect(self._scroll_right)
        self.btn_expand.clicked.connect(self._show_people_dropdown)
        btn_vbox.addWidget(self.btn_scroll_left)
        btn_vbox.addWidget(self.btn_scroll_right)
        btn_vbox.addWidget(self.btn_expand)
        c_layout.addLayout(btn_vbox)

        hbox.addWidget(self.container)
        self.setFixedHeight(62)
        self.set_visible_faces(5)
        self.set_dark_mode(False)

    @staticmethod
    def _face_card_style(is_dark: bool) -> str:
        if is_dark:
            return """
                QToolButton {
                    border: 1px solid #333A45;
                    border-radius: 2px;
                    background: transparent;
                    padding: 0px;
                }
                QToolButton:hover {
                    border: 1px solid #60A5FA;
                    background: #1E3A5F;
                }
            """
        return """
            QToolButton {
                border: 1px solid #C8D7E6;
                border-radius: 2px;
                background: transparent;
                padding: 0px;
            }
            QToolButton:hover {
                border: 1px solid #E2B034;
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFFDF5, stop:1 #FCE7A2);
            }
        """

    def set_dark_mode(self, is_dark: bool, *, extra_qss: str = "") -> None:
        self._is_dark = bool(is_dark)
        bg = "#14171C" if self._is_dark else "#FFFFFF"
        border = "#333A45" if self._is_dark else "#ABBFD3"
        self.container.setStyleSheet(
            f"""
            QFrame#FaceCarouselContainer,
            QFrame#RibbonArrangeBox {{
                background: {bg};
                border: 1px solid {border};
                border-radius: 2px;
            }}
            """
        )
        self.scroll.setStyleSheet(
            f"""
            QScrollArea#FaceCarouselScroll {{
                background: {bg};
                border: none;
            }}
            QWidget#FaceCarouselViewport,
            QWidget#FaceCarouselStrip {{
                background: {bg};
            }}
            """
        )
        self.scroll.viewport().setObjectName(self.scroll.viewport().objectName() or 'RibbonWidgets_viewport')
        self.scroll.viewport().setStyleSheet("QWidget#" + self.scroll.viewport().objectName() + " { " + (f"background: {bg};") + " }")
        self.strip.setObjectName(self.strip.objectName() or 'RibbonWidgets_strip')
        self.strip.setStyleSheet("QWidget#" + self.strip.objectName() + " { " + (f"background: {bg};") + " }")

        # Draw classic ribbon gallery "More" icon (top line + down arrow)
        icon_col = QColor("#94A3B8" if self._is_dark else "#55687C")
        more_pix = QPixmap(10, 10)
        more_pix.fill(Qt.transparent)
        mp = QPainter(more_pix)
        mp.setRenderHint(QPainter.Antialiasing)
        mp.setPen(QPen(icon_col, 1.2))
        mp.drawLine(1, 2, 9, 2)
        mp.setBrush(icon_col)
        tri = QPolygonF([QPointF(2, 4.5), QPointF(8, 4.5), QPointF(5, 7.5)])
        mp.drawPolygon(tri)
        mp.end()
        self.btn_expand.setIcon(QIcon(more_pix))
        self.btn_expand.setIconSize(QSize(10, 10))

        if self._is_dark:
            btn_style = """
                QPushButton {
                    border: 1px solid #333A45;
                    background: #20242B;
                    color: #94A3B8;
                    font-size: 7pt;
                    padding: 0;
                }
                QPushButton:hover {
                    background: #2E3642;
                    border-color: #60A5FA;
                    color: #FFFFFF;
                }
                QPushButton:disabled {
                    color: #475569;
                    background: #181B20;
                    border-color: #262B33;
                }
            """
        else:
            btn_style = """
                QPushButton {
                    border: 1px solid #D2DFEE;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F6F9FD, stop:1 #E2ECF7);
                    color: #55687C;
                    font-size: 7pt;
                    padding: 0;
                }
                QPushButton:hover {
                    background: #CCE4F7;
                    border-color: #7BAEDB;
                }
                QPushButton:disabled {
                    color: #B0C4DE;
                    background: #F4F6F9;
                    border-color: #DCE6F2;
                }
            """
        for b in (self.btn_scroll_left, self.btn_scroll_right, self.btn_expand):
            b.setStyleSheet(btn_style)

        card_style = self._face_card_style(self._is_dark)
        for card_btn in self._button_list:
            card_btn.setStyleSheet(card_style)

    def set_visible_faces(self, count: int) -> None:
        self._visible_faces = max(1, min(10, count))
        scroll_w = self._visible_faces * 56
        total_w = scroll_w + 19
        self.scroll.setFixedWidth(scroll_w)
        self.container.setFixedWidth(total_w)
        self.setFixedWidth(total_w)
        self.setMinimumWidth(total_w)
        self.setMaximumWidth(total_w)
        self.setFixedHeight(62)
        self.container.setFixedHeight(62)
        self.scroll.setFixedHeight(58)
        self._update_visible_faces()

    def sizeHint(self) -> QSize:
        w = getattr(self, "_visible_faces", 5) * 56 + 19
        return QSize(w, 62)

    def minimumSizeHint(self) -> QSize:
        w = getattr(self, "_visible_faces", 1) * 56 + 19
        return QSize(w, 62)

    def _update_visible_faces(self) -> None:
        n = len(self._button_list)
        max_idx = max(0, n - self._visible_faces)
        self._scroll_index = max(0, min(self._scroll_index, max_idx))
        for i, btn in enumerate(self._button_list):
            btn.setVisible(self._scroll_index <= i < self._scroll_index + self._visible_faces)
        self.btn_scroll_left.setEnabled(self._scroll_index > 0)
        self.btn_scroll_right.setEnabled(self._scroll_index < max_idx)

    def _scroll_left(self) -> None:
        if self._scroll_index > 0:
            self._scroll_index -= 1
            self._update_visible_faces()

    def _scroll_right(self) -> None:
        n = len(self._button_list)
        max_idx = max(0, n - self._visible_faces)
        if self._scroll_index < max_idx:
            self._scroll_index += 1
            self._update_visible_faces()

    def populate(self, people: Sequence[dict[str, Any]]) -> None:
        self._all_people_list = list(people)

        # Sort by Top people (highest media count & confirmed count descending)
        self._top_people = sorted(
            self._all_people_list,
            key=lambda p: (int(p.get("media_count", 0)), int(p.get("confirmed_count", 0))),
            reverse=True,
        )

        # Only build strip buttons for the top 30 people (the dropdown popup shows all people A-Z)
        # and skip rebuilding widgets/pixmaps if the top 30 signature is unchanged.
        top_slice = self._top_people[:30]
        is_dark = bool(getattr(self, "_is_dark", False))
        new_sig = (
            is_dark,
            tuple(
                (
                    int(p["id"]),
                    str(p["name"]),
                    int(p.get("media_count", 0)),
                    len(p.get("thumbnail_blob") or b""),
                )
                for p in top_slice
            ),
        )
        if getattr(self, "_last_carousel_sig", None) == new_sig and len(self._button_list) == len(top_slice):
            return
        self._last_carousel_sig = new_sig

        while self.strip_layout.count() > 1:
            item = self.strip_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._buttons.clear()
        self._button_list.clear()
        self._scroll_index = 0

        card_style = self._face_card_style(is_dark)
        for p in top_slice:
            pid = int(p["id"])
            name = str(p["name"])
            cnt = int(p.get("media_count", 0))
            blob = p.get("thumbnail_blob")

            btn = QToolButton(self.strip)
            btn.setFixedSize(54, 54)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{name} ({cnt} items)")

            pix = make_person_avatar_pixmap(name, blob, size=50)
            btn.setIcon(QIcon(pix))
            btn.setIconSize(QSize(50, 50))
            btn.setStyleSheet(card_style)
            btn.clicked.connect(lambda _checked=False, person_id=pid: self.person_clicked.emit(person_id))
            self.strip_layout.insertWidget(self.strip_layout.count() - 1, btn)
            self._buttons[pid] = btn
            self._button_list.append(btn)

        self._update_visible_faces()

    def click_person(self, person_id: int) -> None:
        if person_id in self._buttons:
            self._buttons[person_id].click()
        else:
            self.person_clicked.emit(person_id)

    def _show_people_dropdown(self) -> None:
        if hasattr(self, "_active_popup") and self._active_popup is not None:
            try:
                if self._active_popup.isVisible():
                    self._active_popup.close()
                    self._active_popup = None
                    return
            except RuntimeError:
                self._active_popup = None

        popup = _WLPGPeopleDropdownPopup(self, self._all_people_list)
        self._active_popup = popup
        popup.person_selected.connect(self.person_clicked.emit)
        popup.boolean_mode_selected.connect(self.boolean_mode_selected.emit)
        popup.special_filter_selected.connect(self.special_filter_selected.emit)

        last_sz = getattr(self, "_last_dropdown_size", None)
        target_w = max(580, last_sz.width() if last_sz else 580)
        target_h = max(260, last_sz.height() if last_sz else 380)

        # In WLPG, the dropdown integrates Top people by directly overlaying the carousel box
        pos = self.container.mapToGlobal(QPoint(0, 0))
        screen = self.screen() or (QApplication.primaryScreen() if QApplication.instance() else None)
        if screen:
            avail = screen.availableGeometry()
            if pos.x() + target_w > avail.right():
                pos.setX(max(avail.left() + 10, avail.right() - target_w - 10))
            if pos.y() + target_h > avail.bottom():
                pos.setY(max(avail.top() + 10, avail.bottom() - target_h - 10))

        popup.move(pos)
        popup.resize(target_w, target_h)
        popup.show()


class _CornerResizeGrip(QWidget):
    """Bottom-right diagonal resize gripper matching classic Windows/Aero."""

    def __init__(self, target_window: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.target_window = target_window
        self.setFixedSize(14, 14)
        self.setCursor(Qt.SizeFDiagCursor)
        self._dragging = False
        self._drag_start_pos = QPoint()
        self._drag_start_size: QSize | None = None

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        dot_color = QColor("#7DA2CE")
        highlight = QColor("#FFFFFF")
        dots = [
            (10, 2),
            (6, 6), (10, 6),
            (2, 10), (6, 10), (10, 10)
        ]
        for x, y in dots:
            p.fillRect(x + 1, y + 1, 2, 2, highlight)
            p.fillRect(x, y, 2, 2, dot_color)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._drag_start_pos = event.globalPosition().toPoint()
            self._drag_start_size = self.target_window.size()
            self.grabMouse()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and self._drag_start_size is not None:
            delta = event.globalPosition().toPoint() - self._drag_start_pos
            min_w = self.target_window.minimumWidth()
            min_h = self.target_window.minimumHeight()
            new_w = max(min_w, self._drag_start_size.width() + delta.x())
            new_h = max(min_h, self._drag_start_size.height() + delta.y())
            self.target_window.resize(new_w, new_h)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = False
            self.releaseMouse()
            event.accept()


class _WLPGPeopleDropdownPopup(QWidget):
    """
    People Quick Find popup:
    - Same avatar size (54x54 button with 50x50 avatar) as in-ribbon strip
    - Minimum 10 columns (580px) wide, maintaining full width even when main window shrinks
    - Resizable via bottom-right corner grip, reflowing the grid dynamically
    - Integrates Top people at the top and Other people A - Z in a single scrollable area
    - Bottom frame with boolean & special filter options and resize grip
    """

    person_selected = Signal(int)
    boolean_mode_selected = Signal(str)
    special_filter_selected = Signal(str)

    def __init__(
        self,
        parent_carousel: "_FaceCarouselWidget",
        people: Sequence[dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.parent_carousel = parent_carousel
        self.setObjectName("WLPGPeopleDropdownPopup")
        self.setMinimumSize(580, 260)

        is_dark = getattr(parent_carousel, "_is_dark", False)
        bg = "#1E222B" if is_dark else "#FFFFFF"
        border = "#4B5563" if is_dark else "#7DA2CE"
        self.setStyleSheet(
            f"""
            QWidget#WLPGPeopleDropdownPopup {{
                background: {bg};
                border: 1px solid {border};
            }}
            """
        )

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(1, 1, 1, 1)
        vbox.setSpacing(0)

        # Sort people into Top 10 and Other People A-Z
        all_people = list(people)
        top_people = sorted(
            all_people,
            key=lambda p: (int(p.get("media_count", 0)), int(p.get("confirmed_count", 0))),
            reverse=True,
        )
        self._top_10 = top_people[:10]
        top_ids = {int(p["id"]) for p in self._top_10}
        self._other_people = sorted(
            [p for p in all_people if int(p["id"]) not in top_ids],
            key=lambda p: str(p.get("name", "")).lower(),
        )

        # Scroll Area hosting Top people and Other people A-Z
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet(
            f"""
            QScrollArea {{
                background: {bg};
                border: none;
            }}
            QScrollBar:vertical {{
                border: none;
                background: transparent;
                width: 10px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background: #CBD5E1;
                min-height: 24px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: #94A3B8;
            }}
            QScrollBar::handle:vertical:pressed {{
                background: #64748B;
            }}
            QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {{
                border: none;
                background: transparent;
                height: 0px;
                width: 0px;
            }}
            QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical {{
                border: none;
                background: transparent;
            }}
            """
        )

        self.scroll_content = QWidget()
        self.scroll_content.setObjectName(self.scroll_content.objectName() or 'RibbonWidgets_scroll_content')
        self.scroll_content.setStyleSheet("QWidget#" + self.scroll_content.objectName() + " { " + (f"background: {bg};") + " }")
        self.content_layout = QVBoxLayout(self.scroll_content)
        self.content_layout.setContentsMargins(4, 4, 4, 4)
        self.content_layout.setSpacing(4)

        hdr_style = (
            "background: #2D333B; border-bottom: 1px solid #3E4651; color: #E2E8F0;"
            if is_dark
            else "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F9FBFE, stop:1 #EBF2F8);"
            "border-bottom: 1px solid #D5E0EA; color: #35506E;"
        ) + "font-weight: bold; font-size: 8.5pt; font-family: 'Segoe UI'; padding: 3px 6px;"

        # 1. Section Header: Top people
        self.lbl_top = QLabel("Top people", self.scroll_content)
        self.lbl_top.setStyleSheet(hdr_style)
        self.content_layout.addWidget(self.lbl_top)

        btn_style = (
            """
            QToolButton {
                border: 1px solid #3E4651;
                border-radius: 2px;
                background: #252A34;
                padding: 0px;
            }
            QToolButton:hover {
                border: 1px solid #60A5FA;
                background: #2E3646;
            }
            """
            if is_dark
            else """
            QToolButton {
                border: 1px solid #C8D7E6;
                border-radius: 2px;
                background: #FFFFFF;
                padding: 0px;
            }
            QToolButton:hover {
                border: 1px solid #E2B034;
                background: #FFF8E6;
            }
            """
        )

        self.top_grid_widget = QWidget(self.scroll_content)
        self.top_grid_widget.setObjectName("PeopleTopGrid")
        self.top_grid_widget.setStyleSheet("QWidget#PeopleTopGrid { background: transparent; }")
        self.top_grid = QGridLayout(self.top_grid_widget)
        self.top_grid.setContentsMargins(0, 2, 0, 4)
        self.top_grid.setSpacing(2)
        self.top_grid.setAlignment(Qt.AlignLeft)

        for col, p in enumerate(self._top_10):
            pid = int(p["id"])
            name = str(p.get("name", ""))
            cnt = int(p.get("media_count", 0))
            blob = p.get("thumbnail_blob")
            btn = QToolButton(self.top_grid_widget)
            btn.setFixedSize(54, 54)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{name} ({cnt} items)")
            pix = make_person_avatar_pixmap(name, blob, size=50)
            btn.setIcon(QIcon(pix))
            btn.setIconSize(QSize(50, 50))
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _c=False, person_id=pid: self._on_person_clicked(person_id))
            self.top_grid.addWidget(btn, 0, col)

        self.content_layout.addWidget(self.top_grid_widget)

        # 2. Section Header: Other people A - Z
        self._other_buttons: list[QToolButton] = []
        self._current_cols: int = 10
        if self._other_people:
            self.lbl_other = QLabel("Other people A - Z", self.scroll_content)
            self.lbl_other.setStyleSheet(hdr_style)
            self.content_layout.addWidget(self.lbl_other)

            self.other_grid_widget = QWidget(self.scroll_content)
            self.other_grid_widget.setObjectName("PeopleOtherGrid")
            self.other_grid_widget.setStyleSheet("QWidget#PeopleOtherGrid { background: transparent; }")
            self.other_grid = QGridLayout(self.other_grid_widget)
            self.other_grid.setContentsMargins(0, 2, 0, 4)
            self.other_grid.setSpacing(2)
            self.other_grid.setAlignment(Qt.AlignLeft)

            for p in self._other_people:
                pid = int(p["id"])
                name = str(p.get("name", ""))
                cnt = int(p.get("media_count", 0))
                blob = p.get("thumbnail_blob")
                btn = QToolButton(self.other_grid_widget)
                btn.setFixedSize(54, 54)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(f"{name} ({cnt} items)")
                pix = make_person_avatar_pixmap(name, blob, size=50)
                btn.setIcon(QIcon(pix))
                btn.setIconSize(QSize(50, 50))
                btn.setStyleSheet(btn_style)
                btn.clicked.connect(lambda _c=False, person_id=pid: self._on_person_clicked(person_id))
                self._other_buttons.append(btn)

            self.content_layout.addWidget(self.other_grid_widget)

        self.content_layout.addStretch(1)
        self.scroll.setWidget(self.scroll_content)
        vbox.addWidget(self.scroll, 1)

        # 3. Pinned Bottom Actions + Corner Resize Grip
        bottom_frame = QFrame(self)
        bottom_frame.setObjectName("WLPGPeopleDropdownBottomFrame")
        b_bg = "#181B20" if is_dark else "#F6F9FD"
        b_border = "#333A45" if is_dark else "#D5E0EA"
        bottom_frame.setStyleSheet(
            f"QFrame#WLPGPeopleDropdownBottomFrame {{ background: {b_bg}; border-top: 1px solid {b_border}; }}"
        )
        bottom_layout = QHBoxLayout(bottom_frame)
        bottom_layout.setContentsMargins(6, 4, 4, 4)
        bottom_layout.setSpacing(0)

        b_vbox = QVBoxLayout()
        b_vbox.setContentsMargins(0, 0, 0, 0)
        b_vbox.setSpacing(2)

        opt_style = (
            """
            QToolButton {
                border: 1px solid transparent;
                border-radius: 2px;
                background: transparent;
                color: #E2E8F0;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
                padding: 2px 6px;
            }
            QToolButton:hover {
                background: #2E3646;
                border: 1px solid #60A5FA;
            }
            """
            if is_dark
            else """
            QToolButton {
                border: 1px solid transparent;
                border-radius: 2px;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
                padding: 2px 6px;
            }
            QToolButton:hover {
                background: #E5F1FB;
                border: 1px solid #A0C5E8;
            }
            """
        )

        self.btn_and = QToolButton(bottom_frame)
        self.btn_and.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_and.setText("&and")
        self.btn_and.setIcon(make_wlpg_icon("boolean_and", 14))
        self.btn_and.setIconSize(QSize(14, 14))
        self.btn_and.setStyleSheet(opt_style)
        self.btn_and.setFixedHeight(22)
        self.btn_and.clicked.connect(lambda: self._on_boolean_mode("AND"))
        b_vbox.addWidget(self.btn_and)

        self.btn_or = QToolButton(bottom_frame)
        self.btn_or.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_or.setText("&or")
        self.btn_or.setIcon(make_wlpg_icon("boolean_or", 14))
        self.btn_or.setIconSize(QSize(14, 14))
        self.btn_or.setStyleSheet(opt_style)
        self.btn_or.setFixedHeight(22)
        self.btn_or.clicked.connect(lambda: self._on_boolean_mode("OR"))
        b_vbox.addWidget(self.btn_or)

        self.btn_all_tagged = QToolButton(bottom_frame)
        self.btn_all_tagged.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_all_tagged.setText("All &tagged or detected")
        self.btn_all_tagged.setIcon(make_wlpg_icon("person", 14))
        self.btn_all_tagged.setIconSize(QSize(14, 14))
        self.btn_all_tagged.setStyleSheet(opt_style)
        self.btn_all_tagged.setFixedHeight(22)
        self.btn_all_tagged.clicked.connect(lambda: self._on_special_filter("all_people"))
        b_vbox.addWidget(self.btn_all_tagged)

        self.btn_detected = QToolButton(bottom_frame)
        self.btn_detected.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_detected.setText("All &detected but not tagged")
        self.btn_detected.setIcon(make_wlpg_icon("person_question", 14))
        self.btn_detected.setIconSize(QSize(14, 14))
        self.btn_detected.setStyleSheet(opt_style)
        self.btn_detected.setFixedHeight(22)
        self.btn_detected.clicked.connect(lambda: self._on_special_filter("detected_untagged"))
        b_vbox.addWidget(self.btn_detected)

        self.btn_untagged = QToolButton(bottom_frame)
        self.btn_untagged.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_untagged.setText("&Not tagged or detected")
        self.btn_untagged.setIcon(make_wlpg_icon("person_none", 14))
        self.btn_untagged.setIconSize(QSize(14, 14))
        self.btn_untagged.setStyleSheet(opt_style)
        self.btn_untagged.setFixedHeight(22)
        self.btn_untagged.clicked.connect(lambda: self._on_special_filter("untagged"))
        b_vbox.addWidget(self.btn_untagged)

        bottom_layout.addLayout(b_vbox, 1)

        grip_vbox = QVBoxLayout()
        grip_vbox.setContentsMargins(0, 0, 0, 0)
        grip_vbox.addStretch(1)
        self.grip = _CornerResizeGrip(self, bottom_frame)
        grip_vbox.addWidget(self.grip, 0, Qt.AlignRight | Qt.AlignBottom)
        bottom_layout.addLayout(grip_vbox, 0)

        vbox.addWidget(bottom_frame, 0)

    def _reflow_other_grid(self) -> None:
        if not hasattr(self, "other_grid") or not self._other_buttons:
            return
        viewport_w = self.scroll.viewport().width()
        cols = max(10, (viewport_w - 4) // 56)
        if cols == self._current_cols and self.other_grid.count() > 0:
            return
        self._current_cols = cols

        while self.other_grid.count() > 0:
            self.other_grid.takeAt(0)

        for i, btn in enumerate(self._other_buttons):
            row = i // cols
            col = i % cols
            self.other_grid.addWidget(btn, row, col)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reflow_other_grid()
        if hasattr(self, "parent_carousel") and self.parent_carousel is not None:
            self.parent_carousel._last_dropdown_size = self.size()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._reflow_other_grid()

    def closeEvent(self, event: QCloseEvent) -> None:
        if hasattr(self, "parent_carousel") and self.parent_carousel is not None:
            if getattr(self.parent_carousel, "_active_popup", None) is self:
                self.parent_carousel._active_popup = None
        super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.close()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _on_person_clicked(self, pid: int) -> None:
        self.close()
        self.person_selected.emit(pid)

    def _on_boolean_mode(self, mode: str) -> None:
        self.close()
        self.boolean_mode_selected.emit(mode)

    def _on_special_filter(self, kind: str) -> None:
        self.close()
        self.special_filter_selected.emit(kind)


class _WLPGPeopleMenuWidget(QWidget):
    """
    People dropdown widget:
    - Top people (1 row of top 10 people by photo count)
    - Other people A - Z (10-column scrollable grid of all other people sorted alphabetically)
    - Search options: and, or, All tagged or detected, All detected but not tagged, Not tagged or detected
    """

    person_selected = Signal(int)
    boolean_mode_selected = Signal(str)
    special_filter_selected = Signal(str)

    def __init__(
        self,
        menu: QMenu,
        people: Sequence[dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent or menu)
        self.menu = menu
        self.setFixedWidth(580)
        self.setObjectName("WLPGPeopleMenuWidget")
        self.setStyleSheet(
            """
            QWidget#WLPGPeopleMenuWidget {
                background: #FFFFFF;
                border: 1px solid #7DA2CE;
            }
            """
        )

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # Sort people into Top 10 and Other People A-Z
        all_people = list(people)
        top_people = sorted(
            all_people,
            key=lambda p: (int(p.get("media_count", 0)), int(p.get("confirmed_count", 0))),
            reverse=True,
        )
        top_10 = top_people[:10]
        top_ids = {int(p["id"]) for p in top_10}
        other_people = sorted(
            [p for p in all_people if int(p["id"]) not in top_ids],
            key=lambda p: str(p.get("name", "")).lower(),
        )

        # Scroll Area hosting Top people and Other people A-Z
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setFrameShape(QFrame.NoFrame)
        other_rows = (len(other_people) + 9) // 10 if other_people else 0
        needed_h = 95 + (32 + other_rows * 56 if other_rows > 0 else 0) + 12
        scroll.setFixedHeight(min(380, max(160, needed_h)))
        scroll.setStyleSheet(
            """
            QScrollArea {
                background: #FFFFFF;
                border: none;
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 8px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #CBD5E1;
                min-height: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #94A3B8;
            }
            QScrollBar::handle:vertical:pressed {
                background: #64748B;
            }
            QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {
                border: none;
                background: transparent;
                height: 0px;
                width: 0px;
            }
            QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical {
                border: none;
                background: transparent;
            }
            QScrollBar:horizontal {
                border: none;
                background: transparent;
                height: 0px;
                width: 0px;
            }
            QAbstractScrollArea::corner {
                background: transparent;
                border: none;
            }
            """
        )

        scroll_content = QWidget()
        scroll_content.setObjectName(scroll_content.objectName() or 'RibbonWidgets_scroll_content')
        scroll_content.setStyleSheet("QWidget#" + scroll_content.objectName() + " { " + ("background: #FFFFFF;") + " }")
        content_layout = QVBoxLayout(scroll_content)
        content_layout.setContentsMargins(4, 4, 4, 4)
        content_layout.setSpacing(4)

        # 1. Section Header: Top people
        lbl_top = QLabel("Top people", scroll_content)
        lbl_top.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F9FBFE, stop:1 #EBF2F8);"
            "border-bottom: 1px solid #D5E0EA; color: #35506E; font-weight: bold; font-size: 8.5pt;"
            "font-family: 'Segoe UI'; padding: 3px 6px;"
        )
        content_layout.addWidget(lbl_top)

        top_grid_widget = QWidget(scroll_content)
        top_grid_widget.setObjectName("PeopleMenuTopGrid")
        top_grid_widget.setStyleSheet("QWidget#PeopleMenuTopGrid { background: transparent; }")
        top_grid = QGridLayout(top_grid_widget)
        top_grid.setContentsMargins(0, 2, 0, 4)
        top_grid.setSpacing(2)
        top_grid.setAlignment(Qt.AlignLeft)

        btn_style = """
            QToolButton {
                border: 1px solid #C8D7E6;
                border-radius: 2px;
                background: #FFFFFF;
                padding: 0px;
            }
            QToolButton:hover {
                border: 1px solid #E2B034;
                background: #FFF8E6;
            }
        """

        for col, p in enumerate(top_10):
            pid = int(p["id"])
            name = str(p.get("name", ""))
            cnt = int(p.get("media_count", 0))
            blob = p.get("thumbnail_blob")
            btn = QToolButton(top_grid_widget)
            btn.setFixedSize(54, 54)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{name} ({cnt} items)")
            pix = make_person_avatar_pixmap(name, blob, size=50)
            btn.setIcon(QIcon(pix))
            btn.setIconSize(QSize(50, 50))
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _c=False, person_id=pid: self._on_person_clicked(person_id))
            top_grid.addWidget(btn, 0, col)

        content_layout.addWidget(top_grid_widget)

        # 2. Section Header: Other people A - Z
        if other_people:
            lbl_other = QLabel("Other people A - Z", scroll_content)
            lbl_other.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F9FBFE, stop:1 #EBF2F8);"
                "border-top: 1px solid #D5E0EA; border-bottom: 1px solid #D5E0EA; color: #35506E; font-weight: bold; font-size: 8.5pt;"
                "font-family: 'Segoe UI'; padding: 3px 6px;"
            )
            content_layout.addWidget(lbl_other)

            other_grid_widget = QWidget(scroll_content)
            other_grid_widget.setObjectName("PeopleMenuOtherGrid")
            other_grid_widget.setStyleSheet("QWidget#PeopleMenuOtherGrid { background: transparent; }")
            other_grid = QGridLayout(other_grid_widget)
            other_grid.setContentsMargins(0, 2, 0, 4)
            other_grid.setSpacing(2)
            other_grid.setAlignment(Qt.AlignLeft)

            for i, p in enumerate(other_people):
                r = i // 10
                c = i % 10
                pid = int(p["id"])
                name = str(p.get("name", ""))
                cnt = int(p.get("media_count", 0))
                blob = p.get("thumbnail_blob")
                btn = QToolButton(other_grid_widget)
                btn.setFixedSize(54, 54)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(f"{name} ({cnt} items)")
                pix = make_person_avatar_pixmap(name, blob, size=50)
                btn.setIcon(QIcon(pix))
                btn.setIconSize(QSize(50, 50))
                btn.setStyleSheet(btn_style)
                btn.clicked.connect(lambda _c=False, person_id=pid: self._on_person_clicked(person_id))
                other_grid.addWidget(btn, r, c)

            content_layout.addWidget(other_grid_widget)

        content_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        vbox.addWidget(scroll)

        # 3. Pinned Bottom Actions
        bottom_frame = QFrame(self)
        bottom_frame.setObjectName("PeopleBottomFrame")
        bottom_frame.setStyleSheet(
            "QFrame#PeopleBottomFrame { background: #F6F9FD; border-top: 1px solid #D5E0EA; }"
        )
        b_vbox = QVBoxLayout(bottom_frame)
        b_vbox.setContentsMargins(6, 4, 6, 4)
        b_vbox.setSpacing(2)

        opt_style = """
            QToolButton {
                border: 1px solid transparent;
                border-radius: 2px;
                background: transparent;
                color: #1E395B;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                text-align: left;
                padding: 2px 6px;
            }
            QToolButton:hover {
                background: #E5F1FB;
                border: 1px solid #A0C5E8;
            }
        """

        self.btn_and = QToolButton(bottom_frame)
        self.btn_and.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_and.setText("&and")
        self.btn_and.setIcon(make_wlpg_icon("boolean_and", 14))
        self.btn_and.setIconSize(QSize(14, 14))
        self.btn_and.setStyleSheet(opt_style)
        self.btn_and.setFixedHeight(22)
        self.btn_and.clicked.connect(lambda: self._on_boolean_mode("AND"))
        b_vbox.addWidget(self.btn_and)

        self.btn_or = QToolButton(bottom_frame)
        self.btn_or.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_or.setText("&or")
        self.btn_or.setIcon(make_wlpg_icon("boolean_or", 14))
        self.btn_or.setIconSize(QSize(14, 14))
        self.btn_or.setStyleSheet(opt_style)
        self.btn_or.setFixedHeight(22)
        self.btn_or.clicked.connect(lambda: self._on_boolean_mode("OR"))
        b_vbox.addWidget(self.btn_or)

        self.btn_all_tagged = QToolButton(bottom_frame)
        self.btn_all_tagged.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_all_tagged.setText("All &tagged or detected")
        self.btn_all_tagged.setIcon(make_wlpg_icon("person", 14))
        self.btn_all_tagged.setIconSize(QSize(14, 14))
        self.btn_all_tagged.setStyleSheet(opt_style)
        self.btn_all_tagged.setFixedHeight(22)
        self.btn_all_tagged.clicked.connect(lambda: self._on_special_filter("all_people"))
        b_vbox.addWidget(self.btn_all_tagged)

        self.btn_detected = QToolButton(bottom_frame)
        self.btn_detected.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_detected.setText("All &detected but not tagged")
        self.btn_detected.setIcon(make_wlpg_icon("person_question", 14))
        self.btn_detected.setIconSize(QSize(14, 14))
        self.btn_detected.setStyleSheet(opt_style)
        self.btn_detected.setFixedHeight(22)
        self.btn_detected.clicked.connect(lambda: self._on_special_filter("detected_untagged"))
        b_vbox.addWidget(self.btn_detected)

        self.btn_untagged = QToolButton(bottom_frame)
        self.btn_untagged.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_untagged.setText("&Not tagged or detected")
        self.btn_untagged.setIcon(make_wlpg_icon("person_none", 14))
        self.btn_untagged.setIconSize(QSize(14, 14))
        self.btn_untagged.setStyleSheet(opt_style)
        self.btn_untagged.setFixedHeight(22)
        self.btn_untagged.clicked.connect(lambda: self._on_special_filter("untagged"))
        b_vbox.addWidget(self.btn_untagged)

        vbox.addWidget(bottom_frame)

    def _on_person_clicked(self, pid: int) -> None:
        self.menu.close()
        self.person_selected.emit(pid)

    def _on_boolean_mode(self, mode: str) -> None:
        self.menu.close()
        self.boolean_mode_selected.emit(mode)

    def _on_special_filter(self, kind: str) -> None:
        self.menu.close()
        self.special_filter_selected.emit(kind)


class WLPGTagsMenuWidget(QWidget):
    """
    Tags dropdown widget.
    Renders inside a QWidgetAction within the Tags QMenu.
    """

    tag_selected = Signal(int)
    boolean_mode_changed = Signal(str)
    untagged_selected = Signal()
    show_hierarchy_selected = Signal()

    def __init__(self, menu: QMenu, parent: QWidget | None = None) -> None:
        super().__init__(parent or menu)
        self.menu = menu
        self._theme_mode = "wlpg_aero"
        self._top_tag_buttons: list[QPushButton] = []
        self.setFixedWidth(380)
        self.setObjectName("WLPGTagsMenuWidget")

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # 1. Section Header: Most used tags
        self.lbl_hdr_most_used = QLabel("Most used tags", self)
        vbox.addWidget(self.lbl_hdr_most_used)

        # Container for top 10 most used tags
        self.top_tags_container = QWidget(self)
        self.top_tags_layout = QVBoxLayout(self.top_tags_container)
        self.top_tags_layout.setContentsMargins(0, 2, 0, 2)
        self.top_tags_layout.setSpacing(0)
        vbox.addWidget(self.top_tags_container)

        # 2. Section Header: All tags
        self.lbl_hdr_all_tags = QLabel("All tags", self)
        vbox.addWidget(self.lbl_hdr_all_tags)

        # Scrollable list for All tags
        self.list_all_tags = QListWidget(self)
        self.list_all_tags.setFixedHeight(220)
        self.list_all_tags.setFrameShape(QFrame.NoFrame)
        self.list_all_tags.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_all_tags.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list_all_tags.itemClicked.connect(self._on_all_tag_clicked)
        vbox.addWidget(self.list_all_tags)

        # 3. Pinned Bottom Bar
        self._bottom_frame = QFrame(self)
        b_vbox = QVBoxLayout(self._bottom_frame)
        b_vbox.setContentsMargins(4, 3, 4, 3)
        b_vbox.setSpacing(2)

        self.btn_mode_and = QPushButton("  and", self._bottom_frame)
        self.btn_mode_and.setIcon(make_wlpg_icon("boolean_and", 14))
        self.btn_mode_and.setIconSize(QSize(14, 14))
        self.btn_mode_and.setCheckable(True)
        self.btn_mode_and.setFixedHeight(22)

        self.btn_mode_or = QPushButton("  or", self._bottom_frame)
        self.btn_mode_or.setIcon(make_wlpg_icon("boolean_or", 14))
        self.btn_mode_or.setIconSize(QSize(14, 14))
        self.btn_mode_or.setCheckable(True)
        self.btn_mode_or.setFixedHeight(22)
        self.btn_mode_or.setChecked(True)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.btn_mode_and)
        self.mode_group.addButton(self.btn_mode_or)

        self.btn_mode_and.toggled.connect(
            lambda checked: self.boolean_mode_changed.emit("AND" if checked else "OR")
        )

        b_vbox.addWidget(self.btn_mode_and)
        b_vbox.addWidget(self.btn_mode_or)

        self._sep = QFrame(self._bottom_frame)
        self._sep.setFrameShape(QFrame.HLine)
        b_vbox.addWidget(self._sep)

        self.btn_not_tagged = QPushButton("  Not tagged", self._bottom_frame)
        self.btn_not_tagged.setIcon(make_wlpg_icon("not_tagged", 16))
        self.btn_not_tagged.clicked.connect(self._on_not_tagged_clicked)
        b_vbox.addWidget(self.btn_not_tagged)

        self.btn_show_hierarchy = QPushButton("Show tag hierarchy...", self._bottom_frame)
        self.btn_show_hierarchy.setIcon(make_wlpg_icon("tag_hierarchy", 16))
        self.btn_show_hierarchy.clicked.connect(self._on_show_hierarchy_clicked)
        b_vbox.addWidget(self.btn_show_hierarchy)

        vbox.addWidget(self._bottom_frame)
        self.apply_theme("wlpg_aero")

    @staticmethod
    def _top_tag_btn_qss(tok: Any) -> str:
        return (
            f"QPushButton {{ text-align: left; border: 1px solid transparent; background: transparent; "
            f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 8.5pt; padding: 2px 8px; "
            f"border-radius: 2px; height: 18px; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.accent}; }}"
        )

    def apply_theme(self, theme_mode: str) -> None:
        tok = get_theme_tokens(theme_mode)
        self._theme_mode = tok.name
        brd = tok.border_strong or tok.border_subtle
        self.setStyleSheet(f"QWidget#WLPGTagsMenuWidget {{ background: {tok.bg_elevated}; border: 1px solid {brd}; }}")
        hdr_qss = (
            f"background: {tok.bg_surface}; border-top: 1px solid {tok.border_subtle}; "
            f"border-bottom: 1px solid {tok.border_subtle}; color: {tok.text_secondary}; "
            "font-weight: bold; font-size: 8.5pt; font-family: 'Segoe UI'; padding: 3px 8px;"
        )
        self.lbl_hdr_most_used.setStyleSheet(hdr_qss)
        self.lbl_hdr_all_tags.setStyleSheet(hdr_qss)
        self.top_tags_container.setObjectName(self.top_tags_container.objectName() or 'RibbonWidgets_top_tags_container')
        self.top_tags_container.setStyleSheet("QWidget#" + self.top_tags_container.objectName() + " { " + (f"background: {tok.bg_elevated};") + " }")
        self.list_all_tags.setStyleSheet(
            f"QListWidget {{ background: {tok.bg_elevated}; border: none; font-family: 'Segoe UI'; font-size: 8.5pt; color: {tok.text_primary}; padding: 1px 0; }}"
            f"QListWidget::item {{ height: 20px; padding-left: 8px; color: {tok.text_primary}; }}"
            f"QListWidget::item:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.accent}; border-radius: 2px; }}"
            f"QListWidget::item:selected {{ background: {tok.selection_bg}; color: {tok.text_primary}; }}"
        )
        self._bottom_frame.setObjectName(self._bottom_frame.objectName() or 'RibbonWidgets_bottom_frame')
        self._bottom_frame.setStyleSheet("QWidget#" + self._bottom_frame.objectName() + " { " + (f"background: {tok.bg_surface}; border-top: 1px solid {tok.border_subtle};") + " }")
        mode_qss = (
            f"QPushButton {{ text-align: left; border: 1px solid transparent; border-radius: 2px; background: transparent; "
            f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 8.5pt; padding: 2px 6px; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.accent}; }}"
            f"QPushButton:checked {{ background: {tok.selection_bg}; border: 1px solid {tok.accent}; color: {tok.text_primary}; font-weight: 600; }}"
        )
        self.btn_mode_and.setStyleSheet(mode_qss)
        self.btn_mode_or.setStyleSheet(mode_qss)
        self._sep.setStyleSheet(f"color: {tok.border_subtle}; background-color: {tok.border_subtle}; margin: 1px 0;")
        action_qss = (
            f"QPushButton {{ text-align: left; border: 1px solid transparent; background: transparent; "
            f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 8.5pt; padding: 2px 6px; border-radius: 2px; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; border: 1px solid {tok.accent}; }}"
        )
        self.btn_not_tagged.setStyleSheet(action_qss)
        self.btn_show_hierarchy.setStyleSheet(action_qss)
        top_qss = self._top_tag_btn_qss(tok)
        for b in self._top_tag_buttons:
            b.setStyleSheet(top_qss)

    def set_dark_mode(self, is_dark: bool, theme_mode: str | None = None) -> None:
        self.apply_theme(theme_mode or ("dark" if is_dark else "wlpg_aero"))

    def populate(self, tag_tree: Sequence[dict[str, Any]]) -> None:
        self._top_tag_buttons.clear()
        while self.top_tags_layout.count():
            item = self.top_tags_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

        tok = get_theme_tokens(self._theme_mode)
        top_qss = self._top_tag_btn_qss(tok)
        sorted_by_usage = sorted(
            tag_tree,
            key=lambda t: int(t.get("media_count", t.get("direct_count", 0))),
            reverse=True,
        )
        top_10 = sorted_by_usage[:10]
        for t in top_10:
            tid = int(t["id"])
            full_path = str(t.get("full_path") or t.get("name") or "Tag")
            cnt = int(t.get("media_count", t.get("direct_count", 0)))
            text = f"{full_path} ({cnt})" if cnt > 0 else full_path

            btn = QPushButton(text, self.top_tags_container)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(top_qss)
            btn.clicked.connect(lambda _checked=False, tag_id=tid: self._select_tag(tag_id))
            self.top_tags_layout.addWidget(btn)
            self._top_tag_buttons.append(btn)

        self.list_all_tags.clear()
        alpha_tags = sorted(tag_tree, key=lambda t: str(t.get("full_path") or t.get("name") or "").lower())
        for t in alpha_tags:
            tid = int(t["id"])
            full_path = str(t.get("full_path") or t.get("name") or "Tag")
            item = QListWidgetItem(full_path, self.list_all_tags)
            item.setData(Qt.UserRole, tid)

    def _select_tag(self, tag_id: int) -> None:
        self.menu.close()
        self.tag_selected.emit(tag_id)

    def _on_all_tag_clicked(self, item: QListWidgetItem) -> None:
        tid = item.data(Qt.UserRole)
        if tid is not None:
            self._select_tag(int(tid))

    def _on_not_tagged_clicked(self) -> None:
        self.menu.close()
        self.untagged_selected.emit()

    def _on_show_hierarchy_clicked(self) -> None:
        self.menu.close()
        self.show_hierarchy_selected.emit()


class WLPGTagsMenu(QMenu):
    """QMenu container hosting the WLPGTagsMenuWidget."""

    def __init__(self, ribbon: Any) -> None:
        super().__init__(ribbon)
        self.ribbon = ribbon
        self.setObjectName("WLPGTagsMenu")
        self.setStyleSheet(
            """
            QMenu#WLPGTagsMenu {
                background: #FFFFFF;
                border: 1px solid #7DA2CE;
                padding: 0px;
            }
            """
        )
        self.tags_widget = WLPGTagsMenuWidget(self)
        self._wa = QWidgetAction(self)
        self._wa.setDefaultWidget(self.tags_widget)
        super().addAction(self._wa)
        self._extra_actions: list[QAction] = []
        self._pending_tag_tree: list[dict[str, Any]] = []
        self._tags_dirty: bool = False
        self.aboutToShow.connect(self._flush_pending_tags)
        self.apply_theme("wlpg_aero")

        self.tags_widget.tag_selected.connect(
            lambda tid: self.ribbon.tag_filter_selected.emit(tid, "include")
        )
        self.tags_widget.boolean_mode_changed.connect(
            lambda mode: self.ribbon.tag_filter_selected.emit(None, mode)
        )
        self.tags_widget.untagged_selected.connect(
            lambda: self.ribbon.untagged_filter_selected.emit(True)
        )
        self.tags_widget.show_hierarchy_selected.connect(
            lambda: self.ribbon.action_triggered.emit("show_tag_hierarchy")
        )

    def apply_theme(self, theme_mode: str) -> None:
        tok = get_theme_tokens(theme_mode)
        brd = tok.border_strong or tok.border_subtle
        self.setStyleSheet(
            f"QMenu#WLPGTagsMenu {{ background: {tok.bg_elevated}; border: 1px solid {brd}; padding: 0px; }}"
        )
        self.tags_widget.apply_theme(tok.name)

    def set_dark_mode(self, is_dark: bool, theme_mode: str | None = None) -> None:
        self.apply_theme(theme_mode or ("dark" if is_dark else "wlpg_aero"))

    def populate(self, tag_tree: Sequence[dict[str, Any]]) -> None:
        self._pending_tag_tree = list(tag_tree)
        self._tags_dirty = True

    def _flush_pending_tags(self) -> None:
        if not self._tags_dirty:
            return
        self._tags_dirty = False
        tag_tree = self._pending_tag_tree
        w = self.tags_widget
        lst = w.list_all_tags
        w.setUpdatesEnabled(False)
        w.blockSignals(True)
        lst.setUpdatesEnabled(False)
        lst.blockSignals(True)
        try:
            w.populate(tag_tree)
            self._extra_actions.clear()
            for t in tag_tree:
                tid = int(t["id"])
                name = str(t.get("name") or t.get("full_path") or "Tag")
                act = QAction(name, self)
                act.setData(tid)
                act.triggered.connect(lambda _c=False, tag_id=tid: self.ribbon.tag_filter_selected.emit(tag_id, "include"))
                self._extra_actions.append(act)

            act_not_tagged = QAction("Not tagged", self)
            act_not_tagged.triggered.connect(lambda: self.ribbon.untagged_filter_selected.emit(True))
            self._extra_actions.append(act_not_tagged)
        finally:
            lst.blockSignals(False)
            lst.setUpdatesEnabled(True)
            w.blockSignals(False)
            w.setUpdatesEnabled(True)

    def actions(self) -> list[QAction]:
        if self._tags_dirty:
            self._flush_pending_tags()
        return [self._wa] + self._extra_actions


class _WLPGStarRowWidget(QWidget):
    """
    Renders a golden star strip row inside rating popup menus.
    """
    clicked = Signal(int)

    def __init__(self, rating: int, is_dark: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rating = rating
        self.is_dark = is_dark
        self._hovered = False
        self.setFixedHeight(26)
        self.setFixedWidth(132)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.rating)
        super().mousePressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        if self._hovered:
            if self.is_dark:
                grad = QLinearGradient(0, 0, 0, h)
                grad.setColorAt(0.0, QColor("#334155"))
                grad.setColorAt(1.0, QColor("#1E293B"))
                p.setPen(QPen(QColor("#3B82F6"), 1.0))
                p.setBrush(grad)
            else:
                grad = QLinearGradient(0, 0, 0, h)
                grad.setColorAt(0.0, QColor("#F4F9FE"))
                grad.setColorAt(0.5, QColor("#DCEBFB"))
                grad.setColorAt(1.0, QColor("#CBE2FA"))
                p.setPen(QPen(QColor("#7FAAD9"), 1.0))
                p.setBrush(grad)
            p.drawRoundedRect(QRectF(1.5, 1.5, w - 3, h - 3), 2.0, 2.0)

        # 5 Stars: each ~20px diameter, nicely centered
        star_dia = 20.0
        gap = 4.0
        total_stars_w = 5 * star_dia + 4 * gap
        start_x = (w - total_stars_w) / 2.0
        cy = h / 2.0
        outer_r = 9.5
        inner_r = 4.1

        for i in range(5):
            cx = start_x + i * (star_dia + gap) + star_dia / 2.0
            is_filled = (i < self.rating)

            pts: list[QPointF] = []
            for j in range(10):
                ang = math.radians(-90 + j * 36)
                r = outer_r if j % 2 == 0 else inner_r
                pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
            poly = QPolygonF(pts)

            if is_filled:
                s_grad = QLinearGradient(cx, cy - outer_r, cx, cy + outer_r)
                s_grad.setColorAt(0.0, QColor("#FFF59E"))
                s_grad.setColorAt(0.4, QColor("#F8D038"))
                s_grad.setColorAt(1.0, QColor("#D99E10"))
                p.setPen(QPen(QColor("#B27B08"), 1.0))
                p.setBrush(s_grad)
                p.drawPolygon(poly)

                # Specular glint on upper point
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 130))
                p.drawPolygon(QPolygonF([pts[0], pts[1], QPointF(cx, cy)]))
            else:
                # Hollow silver/blue-grey star outline
                outline_col = QColor("#64748B") if self.is_dark else QColor("#8DA7C4")
                p.setPen(QPen(outline_col, 1.2))
                p.setBrush(QColor(0, 0, 0, 20) if self.is_dark else QColor("#F4F8FB"))
                p.drawPolygon(poly)


def create_wlpg_rating_menu(
    parent: QWidget,
    on_selected: Callable[[int], None],
    show_all_ratings: bool = False,
    is_dark: bool = False,
) -> QMenu:
    """
    Creates a golden star strip rating dropdown menu.
    """
    menu = QMenu(parent)
    bg = "#1E242C" if is_dark else "#FFFFFF"
    border = "#3B82F6" if is_dark else "#97B5D5"
    item_col = "#F1F5F9" if is_dark else "#1E395B"
    menu.setStyleSheet(f"""
        QMenu {{
            background-color: {bg};
            border: 1px solid {border};
            padding: 3px;
        }}
        QMenu::item {{
            color: {item_col};
            font-family: 'Segoe UI';
            font-size: 8.5pt;
            padding: 4px 16px;
        }}
        QMenu::item:selected {{
            background-color: {"#334155" if is_dark else "#DCEBFB"};
            border-radius: 2px;
        }}
        QMenu::separator {{
            height: 1px;
            background: {"#334155" if is_dark else "#E2E8F0"};
            margin: 3px 4px;
        }}
    """)
    for r in (5, 4, 3, 2, 1, 0):
        row = _WLPGStarRowWidget(r, is_dark=is_dark, parent=menu)
        def _make_handler(val: int):
            def _handler():
                menu.close()
                on_selected(val)
            return _handler
        row.clicked.connect(_make_handler(r))
        act = QWidgetAction(menu)
        act.setDefaultWidget(row)
        menu.addAction(act)

    if show_all_ratings:
        menu.addSeparator()
        act_all = menu.addAction("All ratings")
        act_all.triggered.connect(lambda: on_selected(-1))

    return menu


class _WindowControlButton(QPushButton):
    """
    Native-styled vector window control button for Minimize, Maximize, Restore, Close.
    Provides pixel-perfect vector lines and overlapping boxes matching Windows 11 / Office.
    """

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        text_map = {"min": "─", "max": "□", "restore": "❐", "close": "✕"}
        super().__init__(text_map.get(kind, ""), parent)
        self.kind = kind
        self.setMouseTracking(True)

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        text_map = {"min": "─", "max": "□", "restore": "❐", "close": "✕"}
        self.setText(text_map.get(kind, ""))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        painter.drawControl(QStyle.CE_PushButton, opt)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, self.kind == "close")

        if self.kind == "close" and (self.underMouse() or self.isDown()):
            color = QColor("#FFFFFF")
        else:
            col = opt.palette.buttonText().color()
            if col.isValid() and col.alpha() > 0:
                color = col
            else:
                color = QColor("#CBD5E1") if getattr(self.window(), "_is_dark", False) else QColor("#1E395B")

        pen = QPen(color, 1.0)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h / 2.0

        if self.kind == "min":
            # 10px horizontal line
            p.drawLine(QPointF(cx - 5.0, cy), QPointF(cx + 5.0, cy))
        elif self.kind == "max":
            # 10x10 square outline
            p.drawRect(QRectF(cx - 5.0, cy - 5.0, 10.0, 10.0))
        elif self.kind == "restore":
            # Native overlapping squares (back square offset top-right, front square bottom-left)
            fx = cx - 5.5
            fy = cy - 2.5
            bx = cx - 2.5
            by = cy - 5.5
            p.drawLine(QPointF(bx, by), QPointF(bx + 8.0, by))
            p.drawLine(QPointF(bx + 8.0, by), QPointF(bx + 8.0, by + 8.0))
            p.drawLine(QPointF(bx + 5.0, by + 8.0), QPointF(bx + 8.0, by + 8.0))
            p.drawLine(QPointF(bx, by), QPointF(bx, by + 3.0))
            p.drawRect(QRectF(fx, fy, 8.0, 8.0))
        elif self.kind == "close":
            pen.setWidthF(1.2)
            p.setPen(pen)
            s = 4.8
            p.drawLine(QPointF(cx - s, cy - s), QPointF(cx + s, cy + s))
            p.drawLine(QPointF(cx + s, cy - s), QPointF(cx - s, cy + s))
        p.end()


class _RibbonTitleBar(QWidget):
    """
    Custom integrated window title bar for Essentials Photo Gallery / Office Ribbon.
    Supports native OS dragging via windowHandle().startSystemMove() and double-click maximize/restore.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonTopHeader")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(32)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            win = self.window()
            handle = win.windowHandle() if win else None
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            win = self.window()
            if win:
                if win.isMaximized():
                    win.showNormal()
                else:
                    win.showMaximized()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)


class _RibbonTabBar(QTabBar):
    """
    Custom QTabBar supporting Fluent UI active tab indicator:
    - In Modern Fluent theme:
      * Selected heading: thin 2.0px Fluent blue indicator bar (#0F6CBD).
        - Normally (resting): line is centered under tab text.
        - On mouse over: smoothly and gradually grows wider (animated ease-out).
      * Non-selected heading: on mouse over, displays a faint grey line (#CBD5E1) indicating focus (matching Office Word / Microsoft 365 Fluent ribbon).
      * Sits along the bottom edge of the tab.
    - In Classic Aero / Dark themes:
      * Standard native tab painting without custom indicator.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._hover_tab_idx: int = -1
        self._hover_progress: float = 0.0
        self._target_progress: float = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    def _on_anim_tick(self) -> None:
        diff = self._target_progress - self._hover_progress
        if abs(diff) > 0.01:
            self._hover_progress += diff * 0.18
            self.update()
        else:
            self._hover_progress = self._target_progress
            self._anim_timer.stop()
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        idx = self.tabAt(event.pos())
        if idx != self._hover_tab_idx:
            self._hover_tab_idx = idx
            cur_idx = self.currentIndex()
            self._target_progress = 1.0 if idx == cur_idx else 0.0
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.update()

    def leaveEvent(self, event: QEvent) -> None:
        super().leaveEvent(event)
        if self._hover_tab_idx != -1:
            self._hover_tab_idx = -1
            self._target_progress = 0.0
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.update()

    def setCurrentIndex(self, index: int) -> None:
        super().setCurrentIndex(index)
        self._hover_progress = 0.0
        self._target_progress = 1.0 if self._hover_tab_idx == index else 0.0
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)

        parent_ribbon = self.window().findChild(QWidget, "RibbonToolbar") if self.window() else None
        if parent_ribbon is None:
            p_w = self.parent()
            while p_w and not hasattr(p_w, "_current_theme_mode"):
                p_w = p_w.parent()
            parent_ribbon = p_w

        from src.ui.theme_tokens import is_modern_theme

        theme_mode = getattr(parent_ribbon, "_current_theme_mode", "wlpg_aero")
        if is_modern_theme(theme_mode):
            cur_idx = self.currentIndex()
            is_dark = getattr(parent_ribbon, "_dark_mode", False)

            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)

            # 1. Non-selected hovered headings: faint grey line indicator
            if 0 <= self._hover_tab_idx < self.count() and self._hover_tab_idx != cur_idx:
                h_rect = self.tabRect(self._hover_tab_idx)
                if h_rect.isValid() and not h_rect.isEmpty():
                    hw = max(18.0, float(h_rect.width() - 28))
                    hx = h_rect.x() + (h_rect.width() - hw) / 2.0
                    hy = float(h_rect.bottom() - 3)
                    grey_color = QColor("#4B5563") if is_dark else QColor("#CBD5E1")
                    p.setBrush(grey_color)
                    p.drawRoundedRect(QRectF(hx, hy, hw, 2.0), 1.0, 1.0)

            # 2. Selected active heading: thinner 2.0px blue line with smooth, slower expansion on mouse over
            if 0 <= cur_idx < self.count():
                rect = self.tabRect(cur_idx)
                if rect.isValid() and not rect.isEmpty():
                    min_w = max(20.0, float(rect.width() - 32))
                    max_w = float(rect.width() - 8)
                    prog = max(0.0, min(1.0, self._hover_progress))
                    w = min_w + (max_w - min_w) * prog
                    x = rect.x() + (rect.width() - w) / 2.0
                    y = float(rect.bottom() - 3)
                    blue_color = QColor("#60A5FA") if is_dark else QColor("#0F6CBD")
                    p.setBrush(blue_color)
                    p.drawRoundedRect(QRectF(x, y, w, 2.0), 1.0, 1.0)

            p.end()


