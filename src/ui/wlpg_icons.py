"""
Procedural Windows Live Photo Gallery (WLPG) Classic Aero vector icon renderer
and shared QPainter geometry/avatar helpers.

Kept as a pure leaf UI module (zero imports from other src.ui.* modules) so
icon_provider, ribbon_toolbar, dialogs, and views can all render icons without
circular imports.
"""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

from src.utils.paths import get_icons_dir


def _build_star_polygon(
    center_x: float, center_y: float, outer_r: float, inner_r: float
) -> QPolygonF:
    points: list[QPointF] = []
    for i in range(10):
        angle_deg = -90.0 + (i * 36.0)
        rad = math.radians(angle_deg)
        r = outer_r if i % 2 == 0 else inner_r
        points.append(
            QPointF(center_x + r * math.cos(rad), center_y + r * math.sin(rad))
        )
    return QPolygonF(points)


def build_star_polygon_in_rect(rect: QRectF) -> QPolygonF:
    """Constructs a clean 5-pointed star polygon inscribed in the given bounding rectangle."""
    cx = rect.center().x()
    cy = rect.center().y()
    outer_r = max(2.0, min(rect.width(), rect.height()) / 2.0)
    inner_r = outer_r * 0.42
    points: list[QPointF] = []
    for i in range(10):
        angle_deg = -90.0 + (i * 36.0)
        rad = math.radians(angle_deg)
        r = outer_r if i % 2 == 0 else inner_r
        points.append(
            QPointF(cx + r * math.cos(rad), cy + r * math.sin(rad))
        )
    return QPolygonF(points)



def build_heart_path_in_rect(rect: QRectF) -> QPainterPath:
    """Constructs a balanced symmetric vector heart path inscribed in *rect*."""
    x, y, w, h = rect.x(), rect.y(), max(4.0, rect.width()), max(4.0, rect.height())
    path = QPainterPath()
    path.moveTo(x + w * 0.50, y + h * 0.90)
    path.cubicTo(x + w * 0.08, y + h * 0.62, x + w * 0.02, y + h * 0.28, x + w * 0.26, y + h * 0.14)
    path.cubicTo(x + w * 0.40, y + h * 0.06, x + w * 0.50, y + h * 0.22, x + w * 0.50, y + h * 0.28)
    path.cubicTo(x + w * 0.50, y + h * 0.22, x + w * 0.60, y + h * 0.06, x + w * 0.74, y + h * 0.14)
    path.cubicTo(x + w * 0.98, y + h * 0.28, x + w * 0.92, y + h * 0.62, x + w * 0.50, y + h * 0.90)
    path.closeSubpath()
    return path


def build_speech_bubble_path_in_rect(rect: QRectF) -> QPainterPath:
    """Constructs a clean rounded speech-bubble callout path with a bottom-left pointer tail."""
    x, y, w, h = rect.x(), rect.y(), max(4.0, rect.width()), max(4.0, rect.height())
    body_h = h * 0.76
    rad = min(14.0, w * 0.18, body_h * 0.28)
    tail_x1 = x + w * 0.22
    tail_x2 = x + w * 0.36
    tail_tip = QPointF(x + w * 0.14, y + h)

    path = QPainterPath()
    path.moveTo(x + rad, y)
    path.lineTo(x + w - rad, y)
    path.quadTo(x + w, y, x + w, y + rad)
    path.lineTo(x + w, y + body_h - rad)
    path.quadTo(x + w, y + body_h, x + w - rad, y + body_h)
    path.lineTo(tail_x2, y + body_h)
    path.lineTo(tail_tip)
    path.lineTo(tail_x1, y + body_h)
    path.lineTo(x + rad, y + body_h)
    path.quadTo(x, y + body_h, x, y + body_h - rad)
    path.lineTo(x, y + rad)
    path.quadTo(x, y, x + rad, y)
    path.closeSubpath()
    return path


def draw_vector_sticker(
    painter: QPainter,
    rect: QRectF,
    sticker_id: str,
    *,
    rotation_deg: float = 0.0,
    opacity: float = 1.0,
) -> None:
    """Renders crisp resolution-independent social vector stickers with glossy shading inside *rect*."""
    if rect.isEmpty():
        return
    from PySide6.QtGui import QLinearGradient, QRadialGradient

    sid = (sticker_id or "heart").strip().lower()
    if sid == "smile":
        sid = "smiley"
    painter.save()
    painter.setOpacity(max(0.15, min(1.0, float(opacity))))
    if abs(float(rotation_deg)) >= 0.05:
        c = rect.center()
        painter.translate(c.x(), c.y())
        painter.rotate(float(rotation_deg))
        painter.translate(-c.x(), -c.y())

    from src.ui.markup_assets import draw_extended_vector_sticker

    if draw_extended_vector_sticker(painter, rect, sid):
        painter.restore()
        return

    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    edge_w = max(1.4, min(w, h) * 0.032)
    shadow_off = max(1.0, min(w, h) * 0.04)

    if sid == "heart":
        hp_shadow = build_heart_path_in_rect(rect.translated(0.0, shadow_off))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 48))
        painter.drawPath(hp_shadow)

        hp = build_heart_path_in_rect(rect)
        hgrad = QRadialGradient(QPointF(x + w * 0.34, y + h * 0.28), max(w, h) * 0.78)
        hgrad.setColorAt(0.0, QColor("#FDA4AF"))
        hgrad.setColorAt(0.28, QColor("#F43F5E"))
        hgrad.setColorAt(0.78, QColor("#E11D48"))
        hgrad.setColorAt(1.0, QColor("#9F1239"))
        painter.setPen(QPen(QColor("#881337"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(hgrad)
        painter.drawPath(hp)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 135))
        painter.drawEllipse(QRectF(x + w * 0.19, y + h * 0.20, w * 0.17, h * 0.10))

    elif sid == "smiley":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 46))
        painter.drawEllipse(rect.translated(0.0, shadow_off))

        sgrad = QRadialGradient(QPointF(x + w * 0.35, y + h * 0.28), max(w, h) * 0.72)
        sgrad.setColorAt(0.0, QColor("#FEF08A"))
        sgrad.setColorAt(0.45, QColor("#FACC15"))
        sgrad.setColorAt(1.0, QColor("#D97706"))
        painter.setPen(QPen(QColor("#B45309"), edge_w))
        painter.setBrush(sgrad)
        painter.drawEllipse(rect)

        # Top gloss arc & rosy cheeks
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 95))
        painter.drawEllipse(QRectF(x + w * 0.24, y + h * 0.10, w * 0.44, h * 0.16))
        painter.setBrush(QColor(244, 63, 94, 72))
        painter.drawEllipse(QRectF(x + w * 0.14, y + h * 0.48, w * 0.18, h * 0.13))
        painter.drawEllipse(QRectF(x + w * 0.68, y + h * 0.48, w * 0.18, h * 0.13))

        # Expressive eyes with tiny catchlights
        painter.setBrush(QColor("#1E293B"))
        ew, eh = w * 0.115, h * 0.155
        painter.drawEllipse(QRectF(x + w * 0.28, y + h * 0.30, ew, eh))
        painter.drawEllipse(QRectF(x + w * 0.605, y + h * 0.30, ew, eh))
        painter.setBrush(QColor(255, 255, 255, 210))
        painter.drawEllipse(QRectF(x + w * 0.30, y + h * 0.32, ew * 0.38, eh * 0.34))
        painter.drawEllipse(QRectF(x + w * 0.625, y + h * 0.32, ew * 0.38, eh * 0.34))

        painter.setPen(QPen(QColor("#1E293B"), max(2.2, min(w, h) * 0.068), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        smile_rect = QRectF(x + w * 0.25, y + h * 0.34, w * 0.50, h * 0.40)
        painter.drawArc(smile_rect, 205 * 16, 130 * 16)

    elif sid == "star":
        sp_shadow = build_star_polygon_in_rect(rect.translated(0.0, shadow_off))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 46))
        painter.drawPolygon(sp_shadow)

        sp = build_star_polygon_in_rect(rect)
        stgrad = QLinearGradient(QPointF(x, y), QPointF(x + w * 0.3, y + h))
        stgrad.setColorAt(0.0, QColor("#FEF08A"))
        stgrad.setColorAt(0.45, QColor("#FBBF24"))
        stgrad.setColorAt(1.0, QColor("#D97706"))
        painter.setPen(QPen(QColor("#92400E"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(stgrad)
        painter.drawPolygon(sp)

        # Subtle inner facet highlight
        painter.setPen(QPen(QColor(255, 255, 255, 130), max(1.0, edge_w * 0.65), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawLine(QPointF(x + w * 0.50, y + h * 0.14), QPointF(x + w * 0.42, y + h * 0.42))

    elif sid == "fire":
        flame_s = QPainterPath()
        flame_s.moveTo(x + w * 0.50, y + h * 0.05 + shadow_off)
        flame_s.cubicTo(x + w * 0.85, y + h * 0.32 + shadow_off, x + w * 0.94, y + h * 0.64 + shadow_off, x + w * 0.78, y + h * 0.86 + shadow_off)
        flame_s.cubicTo(x + w * 0.66, y + h * 0.98 + shadow_off, x + w * 0.34, y + h * 0.98 + shadow_off, x + w * 0.22, y + h * 0.86 + shadow_off)
        flame_s.cubicTo(x + w * 0.06, y + h * 0.64 + shadow_off, x + w * 0.16, y + h * 0.36 + shadow_off, x + w * 0.36, y + h * 0.22 + shadow_off)
        flame_s.cubicTo(x + w * 0.36, y + h * 0.38 + shadow_off, x + w * 0.48, y + h * 0.36 + shadow_off, x + w * 0.50, y + h * 0.05 + shadow_off)
        flame_s.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 44))
        painter.drawPath(flame_s)

        flame = QPainterPath()
        flame.moveTo(x + w * 0.50, y + h * 0.05)
        flame.cubicTo(x + w * 0.85, y + h * 0.32, x + w * 0.94, y + h * 0.64, x + w * 0.78, y + h * 0.86)
        flame.cubicTo(x + w * 0.66, y + h * 0.98, x + w * 0.34, y + h * 0.98, x + w * 0.22, y + h * 0.86)
        flame.cubicTo(x + w * 0.06, y + h * 0.64, x + w * 0.16, y + h * 0.36, x + w * 0.36, y + h * 0.22)
        flame.cubicTo(x + w * 0.36, y + h * 0.38, x + w * 0.48, y + h * 0.36, x + w * 0.50, y + h * 0.05)
        flame.closeSubpath()
        fgrad = QLinearGradient(QPointF(x + w * 0.5, y), QPointF(x + w * 0.5, y + h))
        fgrad.setColorAt(0.0, QColor("#FB7185"))
        fgrad.setColorAt(0.35, QColor("#F97316"))
        fgrad.setColorAt(1.0, QColor("#DC2626"))
        painter.setPen(QPen(QColor("#9A3412"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(fgrad)
        painter.drawPath(flame)

        inner = QPainterPath()
        inner.moveTo(x + w * 0.52, y + h * 0.36)
        inner.cubicTo(x + w * 0.74, y + h * 0.54, x + w * 0.72, y + h * 0.86, x + w * 0.50, y + h * 0.90)
        inner.cubicTo(x + w * 0.28, y + h * 0.86, x + w * 0.28, y + h * 0.54, x + w * 0.52, y + h * 0.36)
        igrad = QLinearGradient(QPointF(x + w * 0.5, y + h * 0.36), QPointF(x + w * 0.5, y + h * 0.9))
        igrad.setColorAt(0.0, QColor("#FEF9C3"))
        igrad.setColorAt(1.0, QColor("#FACC15"))
        painter.setPen(Qt.NoPen)
        painter.setBrush(igrad)
        painter.drawPath(inner)

    else:  # check
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 44))
        painter.drawEllipse(rect.translated(0.0, shadow_off))

        cgrad = QRadialGradient(QPointF(x + w * 0.35, y + h * 0.28), max(w, h) * 0.78)
        cgrad.setColorAt(0.0, QColor("#86EFAC"))
        cgrad.setColorAt(0.35, QColor("#22C55E"))
        cgrad.setColorAt(1.0, QColor("#15803D"))
        painter.setPen(QPen(QColor("#14532D"), edge_w))
        painter.setBrush(cgrad)
        painter.drawEllipse(rect)

        painter.setPen(QPen(QColor("#FFFFFF"), max(2.6, min(w, h) * 0.125), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        chk = QPainterPath()
        chk.moveTo(x + w * 0.27, y + h * 0.52)
        chk.lineTo(x + w * 0.44, y + h * 0.69)
        chk.lineTo(x + w * 0.74, y + h * 0.33)
        painter.drawPath(chk)

    painter.restore()


ARROW_DROPDOWN_PATH = (get_icons_dir() / "arrow_dropdown_mini.svg").as_posix()

_ICON_CACHE: dict[tuple[str, int], QIcon] = {}


def _render_aero_raw(kind: str, size: int = 20) -> QIcon:
    """Renders crisp Windows Live Photo Gallery Aero-style vector icons onto a cached QIcon."""
    key = (kind, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    s = float(size)

    if kind in ("flower", "app_logo", "about", "photo_gallery", "about_photo_gallery"):
        for res_name in ("essentials_photo_gallery.png", "photogallery_live.png", "essentials_photo_gallery.ico"):
            p_ico = Path(__file__).resolve().parent.parent.parent / "resources" / "icons" / res_name
            if p_ico.exists():
                pix_ico = QPixmap(str(p_ico))
                if not pix_ico.isNull():
                    scaled = pix_ico.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    x_off = max(0, (size - scaled.width()) // 2)
                    y_off = max(0, (size - scaled.height()) // 2)
                    p.drawPixmap(x_off, y_off, scaled)
                    break
        p.end()
        icon = QIcon(pix)
        _ICON_CACHE[key] = icon
        return icon

    if kind == "open_with":
        # Small Aero app window + subtle outgoing launch arrow
        win_rect = QRectF(s * 0.08, s * 0.16, s * 0.72, s * 0.68)
        p.setPen(QPen(QColor("#3B6EA5"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(win_rect, 2.0, 2.0)
        # Blue Aero title bar
        title_grad = QLinearGradient(0, s * 0.16, 0, s * 0.34)
        title_grad.setColorAt(0.0, QColor("#6EB4F7"))
        title_grad.setColorAt(1.0, QColor("#2B74C7"))
        p.setPen(Qt.NoPen)
        p.setBrush(title_grad)
        p.drawRoundedRect(QRectF(s * 0.09, s * 0.17, s * 0.70, s * 0.18), 1.5, 1.5)
        # Subtle window content lines
        p.setPen(QPen(QColor("#CBD5E1"), 1.0))
        p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.54, s * 0.50))
        p.drawLine(QPointF(s * 0.18, s * 0.66), QPointF(s * 0.46, s * 0.66))
        # Outgoing launch arrow badge (top-right / right)
        p.setPen(QPen(QColor("#FFFFFF"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.88, s * 0.18))
        p.setPen(QPen(QColor("#0F6CBD"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.88, s * 0.18))
        p.drawLine(QPointF(s * 0.66, s * 0.18), QPointF(s * 0.88, s * 0.18))
        p.drawLine(QPointF(s * 0.88, s * 0.18), QPointF(s * 0.88, s * 0.40))

    elif kind in ("folder", "folder_add", "folder_open", "open_file_location", "go_to_folder", "folder_manager"):
        grad = QLinearGradient(0, s * 0.2, 0, s * 0.88)
        grad.setColorAt(0.0, QColor("#FFE88C"))
        grad.setColorAt(1.0, QColor("#E2B034"))
        p.setPen(QPen(QColor("#B6851A"), 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.20, s * 0.36, s * 0.22), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.08, s * 0.30, s * 0.84, s * 0.56), 2.2, 2.2)

        if kind in ("folder_open", "open_file_location"):
            # Document sheet peeking out
            p.setPen(QPen(QColor("#CBD5E1"), 0.8))
            p.setBrush(QColor("#FFFFFF"))
            p.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.44, s * 0.35))
            # Open front flap
            flap = QPolygonF([
                QPointF(s * 0.04, s * 0.86),
                QPointF(s * 0.20, s * 0.48),
                QPointF(s * 0.94, s * 0.48),
                QPointF(s * 0.80, s * 0.86),
            ])
            flap_grad = QLinearGradient(0, s * 0.48, 0, s * 0.86)
            flap_grad.setColorAt(0.0, QColor("#FFF0A6"))
            flap_grad.setColorAt(1.0, QColor("#EDB93B"))
            p.setPen(QPen(QColor("#B6851A"), 1.0))
            p.setBrush(flap_grad)
            p.drawPolygon(flap)
            if kind == "open_file_location":
                # Small blue external-arrow cue at bottom-right
                badge = QRectF(s * 0.54, s * 0.50, s * 0.42, s * 0.42)
                p.setPen(QPen(QColor("#1D4ED8"), 0.9))
                p.setBrush(QColor("#EFF6FF"))
                p.drawRoundedRect(badge, 2.5, 2.5)
                p.setPen(QPen(QColor("#1D4ED8"), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawLine(QPointF(s * 0.64, s * 0.82), QPointF(s * 0.86, s * 0.60))
                p.drawLine(QPointF(s * 0.72, s * 0.60), QPointF(s * 0.86, s * 0.60))
                p.drawLine(QPointF(s * 0.86, s * 0.60), QPointF(s * 0.86, s * 0.74))

        elif kind == "go_to_folder":
            # Small gallery-grid / photo-frame badge at bottom-right
            badge = QRectF(s * 0.50, s * 0.46, s * 0.46, s * 0.46)
            p.setPen(QPen(QColor("#1E40AF"), 1.0))
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(badge, 2.2, 2.2)
            # 2x2 gallery thumbnail grid inside the badge
            cell_w = s * 0.14
            cell_h = s * 0.14
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3B82F6"))
            p.drawRect(QRectF(s * 0.57, s * 0.53, cell_w, cell_h))
            p.setBrush(QColor("#10B981"))
            p.drawRect(QRectF(s * 0.75, s * 0.53, cell_w, cell_h))
            p.setBrush(QColor("#60A5FA"))
            p.drawRect(QRectF(s * 0.57, s * 0.71, cell_w, cell_h))
            p.setBrush(QColor("#2563EB"))
            p.drawRect(QRectF(s * 0.75, s * 0.71, cell_w, cell_h))

        elif kind == "folder_add":
            cx, cy, r = s * 0.74, s * 0.72, s * 0.22
            p.setPen(QPen(QColor("#1F7A1F"), 1.0))
            p.setBrush(QColor("#4CC94C"))
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setPen(QPen(QColor("#FFFFFF"), 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx - r * 0.5, cy), QPointF(cx + r * 0.5, cy))
            p.drawLine(QPointF(cx, cy - r * 0.5), QPointF(cx, cy + r * 0.5))

        elif kind == "folder_manager":
            # Slate-blue cog badge at bottom-right of folder
            cx, cy = s * 0.73, s * 0.72
            r_outer = s * 0.22
            r_inner = s * 0.145
            p.setPen(QPen(QColor("#334155"), 0.9))
            p.setBrush(QColor("#E2E8F0"))
            import math as _m

            teeth = 8
            pts: list[QPointF] = []
            for ti in range(teeth * 2):
                ang = (ti * _m.pi) / teeth
                rad = r_outer if (ti % 2 == 0) else r_inner
                pts.append(QPointF(cx + rad * _m.cos(ang), cy + rad * _m.sin(ang)))
            p.drawPolygon(QPolygonF(pts))
            p.setBrush(QColor("#475569"))
            p.drawEllipse(QPointF(cx, cy), s * 0.065, s * 0.065)

    elif kind in ("import", "import_media", "camera_import"):
        # Digital Camera Body + Optical Glass Lens + Blue Incoming Download Badge
        # 1. Shutter button top-left
        shutter_grad = QLinearGradient(s * 0.18, s * 0.16, s * 0.18, s * 0.26)
        shutter_grad.setColorAt(0.0, QColor("#E2E8F0"))
        shutter_grad.setColorAt(1.0, QColor("#64748B"))
        p.setPen(QPen(QColor("#334155"), 0.8))
        p.setBrush(shutter_grad)
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.16, s * 0.10), 1.5, 1.5)

        # 2. Viewfinder bump top-right
        p.setPen(QPen(QColor("#475569"), 0.8))
        p.setBrush(QColor("#94A3B8"))
        p.drawRoundedRect(QRectF(s * 0.44, s * 0.20, s * 0.26, s * 0.08), 1.5, 1.5)

        # 3. Main Camera Body
        body_rect = QRectF(s * 0.08, s * 0.25, s * 0.84, s * 0.58)
        body_grad = QLinearGradient(0, s * 0.25, 0, s * 0.83)
        body_grad.setColorAt(0.0, QColor("#FFFFFF"))
        body_grad.setColorAt(0.2, QColor("#EDF2F7"))
        body_grad.setColorAt(0.8, QColor("#CBD5E1"))
        body_grad.setColorAt(1.0, QColor("#94A3B8"))
        p.setPen(QPen(QColor("#475569"), 1.0))
        p.setBrush(body_grad)
        p.drawRoundedRect(body_rect, 3.5, 3.5)

        # Subtle grip accent line
        p.setPen(QPen(QColor("#E2E8F0"), 1.0))
        p.drawLine(QPointF(s * 0.12, s * 0.40), QPointF(s * 0.88, s * 0.40))
        p.setPen(QPen(QColor("#94A3B8"), 1.0))
        p.drawLine(QPointF(s * 0.12, s * 0.42), QPointF(s * 0.88, s * 0.42))

        # 4. Flash window top-right
        flash_rect = QRectF(s * 0.68, s * 0.31, s * 0.18, s * 0.11)
        p.setPen(QPen(QColor("#64748B"), 0.8))
        flash_grad = QLinearGradient(0, s * 0.31, 0, s * 0.42)
        flash_grad.setColorAt(0.0, QColor("#F8FAFC"))
        flash_grad.setColorAt(1.0, QColor("#CBD5E1"))
        p.setBrush(flash_grad)
        p.drawRoundedRect(flash_rect, 1.5, 1.5)

        # 5. Prominent circular optical lens
        lens_cx, lens_cy, lens_r = s * 0.42, s * 0.56, s * 0.23
        p.setPen(QPen(QColor("#334155"), 1.0))
        bezel_grad = QLinearGradient(0, lens_cy - lens_r, 0, lens_cy + lens_r)
        bezel_grad.setColorAt(0.0, QColor("#F1F5F9"))
        bezel_grad.setColorAt(0.5, QColor("#64748B"))
        bezel_grad.setColorAt(1.0, QColor("#1E293B"))
        p.setBrush(bezel_grad)
        p.drawEllipse(QPointF(lens_cx, lens_cy), lens_r, lens_r)

        # Inner deep optical glass
        glass_r = lens_r * 0.78
        glass_grad = QRadialGradient(lens_cx - glass_r * 0.3, lens_cy - glass_r * 0.3, glass_r * 1.2)
        glass_grad.setColorAt(0.0, QColor("#38BDF8"))
        glass_grad.setColorAt(0.4, QColor("#0284C7"))
        glass_grad.setColorAt(0.8, QColor("#0F172A"))
        glass_grad.setColorAt(1.0, QColor("#020617"))
        p.setPen(Qt.NoPen)
        p.setBrush(glass_grad)
        p.drawEllipse(QPointF(lens_cx, lens_cy), glass_r, glass_r)

        # Specular reflection arc on lens
        p.setPen(QPen(QColor(255, 255, 255, 200), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(lens_cx - glass_r * 0.7, lens_cy - glass_r * 0.7, glass_r * 1.4, glass_r * 1.4), 45 * 16, 90 * 16)

        # 6. Incoming Blue Download Arrow badge (bottom right)
        acx, acy = s * 0.76, s * 0.74
        badge_r = s * 0.20
        badge_grad = QLinearGradient(0, acy - badge_r, 0, acy + badge_r)
        badge_grad.setColorAt(0.0, QColor("#60A5FA"))
        badge_grad.setColorAt(1.0, QColor("#1D4ED8"))
        p.setPen(QPen(QColor("#FFFFFF"), 1.2))
        p.setBrush(badge_grad)
        p.drawEllipse(QPointF(acx, acy), badge_r, badge_r)

        arrow_path = QPainterPath()
        aw = badge_r * 0.55
        ah = badge_r * 0.65
        arrow_path.moveTo(acx, acy + ah * 0.7)
        arrow_path.lineTo(acx - aw, acy)
        arrow_path.lineTo(acx - aw * 0.4, acy)
        arrow_path.lineTo(acx - aw * 0.4, acy - ah * 0.7)
        arrow_path.lineTo(acx + aw * 0.4, acy - ah * 0.7)
        arrow_path.lineTo(acx + aw * 0.4, acy)
        arrow_path.lineTo(acx + aw, acy)
        arrow_path.closeSubpath()
        p.setPen(QPen(QColor("#1E3A8A"), 0.5))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(arrow_path)

    elif kind in ("calendar", "dates", "dates_grid"):
        p.setPen(QPen(QColor("#6E87A2"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.72), 2.0, 2.0)
        p.setBrush(QColor("#3A78B8"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.22), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5C7A99"))
        for r_idx in range(3 if kind != "calendar" else 2):
            for c_idx in range(4 if kind != "calendar" else 3):
                p.drawRect(
                    QRectF(
                        s * (0.20 + c_idx * (0.16 if kind != "calendar" else 0.20)),
                        s * (0.44 + r_idx * (0.13 if kind != "calendar" else 0.17)),
                        s * (0.09 if kind != "calendar" else 0.11),
                        s * (0.08 if kind != "calendar" else 0.10),
                    )
                )

    elif kind in ("months", "months_grid"):
        p.setPen(QPen(QColor("#45729F"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.72), 2.0, 2.0)
        p.setBrush(QColor("#2468A8"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.22), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5C88B0"))
        for r_i in range(2):
            for c_i in range(2):
                p.drawRect(QRectF(s * (0.22 + c_i * 0.32), s * (0.46 + r_i * 0.18), s * 0.24, s * 0.12))

    elif kind in ("years", "years_stack"):
        p.setPen(QPen(QColor("#45729F"), 1.0))
        p.setBrush(QColor("#E8F1FA"))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.12, s * 0.62, s * 0.58), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.22, s * 0.62, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.32, s * 0.62, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#2468A8"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.32, s * 0.62, s * 0.18), 2.0, 2.0)

    elif kind in ("text_search", "binoculars"):
        # Glossy Windows Aero magnifying glass
        cx, cy = s * 0.41, s * 0.41
        r_outer = s * 0.27
        r_inner = s * 0.205

        # Subtle drop shadow
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(15, 35, 65, 42))
        p.drawEllipse(QPointF(cx + s * 0.025, cy + s * 0.03), r_outer, r_outer)
        shadow_pen = QPen(QColor(15, 35, 65, 42), max(2.2, s * 0.125), Qt.SolidLine, Qt.RoundCap)
        p.setPen(shadow_pen)
        p.drawLine(QPointF(s * 0.62, s * 0.63), QPointF(s * 0.87, s * 0.88))

        # Metallic handle collar (ferrule) joining bezel and grip
        p.setPen(QPen(QColor("#7D9BBF"), max(2.0, s * 0.115), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.57, s * 0.57), QPointF(s * 0.66, s * 0.66))

        # Handle grip with dark navy bevel + glossy top highlight
        p.setPen(QPen(QColor("#1A3557"), max(2.4, s * 0.135), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.65, s * 0.65), QPointF(s * 0.86, s * 0.86))
        grip_grad = QLinearGradient(s * 0.63, s * 0.63, s * 0.86, s * 0.86)
        grip_grad.setColorAt(0.0, QColor("#5F98D6"))
        grip_grad.setColorAt(0.45, QColor("#2D63A3"))
        grip_grad.setColorAt(1.0, QColor("#173B66"))
        p.setPen(QPen(grip_grad, max(1.6, s * 0.095), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.65, s * 0.65), QPointF(s * 0.86, s * 0.86))

        # Silver-blue Aero metallic rim
        rim_grad = QLinearGradient(cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer)
        rim_grad.setColorAt(0.0, QColor("#F3F8FF"))
        rim_grad.setColorAt(0.45, QColor("#9EC0E6"))
        rim_grad.setColorAt(1.0, QColor("#3D6A9E"))
        p.setPen(QPen(QColor("#204978"), max(1.0, s * 0.036)))
        p.setBrush(rim_grad)
        p.drawEllipse(QPointF(cx, cy), r_outer, r_outer)

        # Aqua convex Aero lens interior
        lens_grad = QRadialGradient(cx - r_inner * 0.28, cy - r_inner * 0.28, r_inner * 1.45)
        lens_grad.setColorAt(0.0, QColor("#FFFFFF"))
        lens_grad.setColorAt(0.35, QColor("#D5F2FF"))
        lens_grad.setColorAt(0.78, QColor("#74C4F4"))
        lens_grad.setColorAt(1.0, QColor("#2E82C7"))
        p.setPen(QPen(QColor("#285E94"), max(0.9, s * 0.03)))
        p.setBrush(lens_grad)
        p.drawEllipse(QPointF(cx, cy), r_inner, r_inner)

        # Glossy curved top-left specular crescent inside lens
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 195))
        sheen = QPainterPath()
        sheen.addEllipse(
            QRectF(cx - r_inner * 0.72, cy - r_inner * 0.76, r_inner * 1.15, r_inner * 0.68)
        )
        p.save()
        clip_lens = QPainterPath()
        clip_lens.addEllipse(QPointF(cx, cy), r_inner * 0.90, r_inner * 0.90)
        p.setClipPath(clip_lens)
        p.drawPath(sheen)
        p.restore()

    elif kind == "edited":
        p.setPen(QPen(QColor("#6B5218"), 1.0))
        p.setBrush(QColor("#F0B838"))
        pencil = QPolygonF(
            [
                QPointF(s * 0.76, s * 0.18),
                QPointF(s * 0.84, s * 0.26),
                QPointF(s * 0.34, s * 0.76),
                QPointF(s * 0.20, s * 0.82),
                QPointF(s * 0.26, s * 0.68),
            ]
        )
        p.drawPolygon(pencil)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#333333"))
        tip = QPolygonF(
            [
                QPointF(s * 0.20, s * 0.82),
                QPointF(s * 0.24, s * 0.73),
                QPointF(s * 0.29, s * 0.78),
            ]
        )
        p.drawPolygon(tip)

    elif kind in ("not_edited", "not-edited"):
        p.setPen(QPen(QColor("#6B5218"), 1.0))
        p.setBrush(QColor("#F0B838"))
        pencil = QPolygonF(
            [
                QPointF(s * 0.76, s * 0.18),
                QPointF(s * 0.84, s * 0.26),
                QPointF(s * 0.34, s * 0.76),
                QPointF(s * 0.20, s * 0.82),
                QPointF(s * 0.26, s * 0.68),
            ]
        )
        p.drawPolygon(pencil)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#333333"))
        tip = QPolygonF(
            [
                QPointF(s * 0.20, s * 0.82),
                QPointF(s * 0.24, s * 0.73),
                QPointF(s * 0.29, s * 0.78),
            ]
        )
        p.drawPolygon(tip)
        badge_r = s * 0.22
        badge_cx = s * 0.38
        badge_cy = s * 0.74
        p.setPen(QPen(QColor("#1B4E82"), 1.0))
        p.setBrush(QColor("#2468A8"))
        p.drawEllipse(QPointF(badge_cx, badge_cy), badge_r, badge_r)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.2, s * 0.09), Qt.SolidLine, Qt.SquareCap))
        p.drawLine(QPointF(badge_cx - badge_r * 0.55, badge_cy), QPointF(badge_cx + badge_r * 0.55, badge_cy))

    elif kind == "media_type":
        p.setPen(QPen(QColor("#2468A8"), 1.0))
        p.setBrush(QColor("#E8F1FA"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.24, s * 0.52, s * 0.54), 2.0, 2.0)
        p.setBrush(QColor("#5488BD"))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(s * 0.14, s * 0.70),
                    QPointF(s * 0.32, s * 0.46),
                    QPointF(s * 0.44, s * 0.60),
                    QPointF(s * 0.58, s * 0.70),
                ]
            )
        )
        p.setPen(QPen(QColor("#1A4E80"), 1.0))
        p.setBrush(QColor("#4A78A8"))
        p.drawRoundedRect(QRectF(s * 0.54, s * 0.38, s * 0.36, s * 0.42), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        tri = QPolygonF(
            [
                QPointF(s * 0.64, s * 0.46),
                QPointF(s * 0.80, s * 0.59),
                QPointF(s * 0.64, s * 0.72),
            ]
        )
        p.drawPolygon(tri)

    elif kind == "orientation":
        # Landscape frame (horizontal, behind)
        p.setPen(QPen(QColor("#2468A8"), 1.0))
        p.setBrush(QColor("#E8F1FA"))
        p.drawRoundedRect(QRectF(s * 0.08, s * 0.28, s * 0.58, s * 0.44), 1.5, 1.5)
        p.setBrush(QColor("#7DA2CE"))
        p.setPen(Qt.NoPen)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(s * 0.12, s * 0.66),
                    QPointF(s * 0.26, s * 0.44),
                    QPointF(s * 0.38, s * 0.58),
                    QPointF(s * 0.54, s * 0.38),
                    QPointF(s * 0.62, s * 0.66),
                ]
            )
        )
        # Portrait frame (vertical, in front)
        p.setPen(QPen(QColor("#1A4E80"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.46, s * 0.14, s * 0.44, s * 0.66), 1.5, 1.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5488BD"))
        p.drawRoundedRect(QRectF(s * 0.52, s * 0.22, s * 0.32, s * 0.48), 1.0, 1.0)

    elif kind in ("tag", "tag_add"):
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.46)
        path.lineTo(s * 0.46, s * 0.14)
        path.lineTo(s * 0.84, s * 0.14)
        path.lineTo(s * 0.84, s * 0.52)
        path.lineTo(s * 0.52, s * 0.84)
        path.closeSubpath()
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#74B2F0"))
        grad.setColorAt(1.0, QColor("#2D6FB7"))
        p.setPen(QPen(QColor("#1E5288"), 1.1))
        p.setBrush(grad)
        p.drawPath(path)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(s * 0.67, s * 0.31), s * 0.07, s * 0.07)

    elif kind == "not_tagged":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.46)
        path.lineTo(s * 0.46, s * 0.14)
        path.lineTo(s * 0.84, s * 0.14)
        path.lineTo(s * 0.84, s * 0.52)
        path.lineTo(s * 0.52, s * 0.84)
        path.closeSubpath()
        p.setPen(QPen(QColor("#7A8A9E"), 1.0))
        p.setBrush(QColor("#D9E2EC"))
        p.drawPath(path)
        p.setPen(QPen(QColor("#C5221F"), 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60))
        p.drawLine(QPointF(s * 0.32, s * 0.32), QPointF(s * 0.68, s * 0.68))

    elif kind == "tag_hierarchy":
        p.setPen(QPen(QColor("#356AA0"), 1.0))
        p.setBrush(QColor("#F5FAFF"))
        p.drawLine(QPointF(s * 0.22, s * 0.24), QPointF(s * 0.22, s * 0.76))
        p.drawLine(QPointF(s * 0.22, s * 0.36), QPointF(s * 0.42, s * 0.36))
        p.drawLine(QPointF(s * 0.22, s * 0.68), QPointF(s * 0.42, s * 0.68))
        p.setBrush(QColor("#4B88C4"))
        p.drawRoundedRect(QRectF(s * 0.42, s * 0.24, s * 0.46, s * 0.22), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.42, s * 0.56, s * 0.46, s * 0.22), 1.5, 1.5)

    elif kind in ("person", "people", "people_tag", "batch_people", "person_question", "person_none", "tag_as"):
        if kind == "batch_people":
            p.setPen(QPen(QColor("#2A5E8A"), 1.0))
            p.setBrush(QColor("#82B8E6"))
            p.drawEllipse(QPointF(s * 0.66, s * 0.30), s * 0.15, s * 0.15)
            p.drawRoundedRect(
                QRectF(s * 0.44, s * 0.50, s * 0.44, s * 0.32), s * 0.14, s * 0.14
            )
        if kind == "person_none":
            grad = QLinearGradient(0, s * 0.15, 0, s * 0.88)
            grad.setColorAt(0.0, QColor("#CFD8DC"))
            grad.setColorAt(1.0, QColor("#90A4AE"))
            p.setPen(QPen(QColor("#78909C"), 1.1))
            p.setBrush(grad)
        else:
            grad = QLinearGradient(0, s * 0.15, 0, s * 0.88)
            grad.setColorAt(0.0, QColor("#5CA4E2"))
            grad.setColorAt(1.0, QColor("#2468A8"))
            p.setPen(QPen(QColor("#1B4E80"), 1.1))
            p.setBrush(grad)
        cx = s * 0.42 if kind == "batch_people" else s * 0.50
        p.drawEllipse(QPointF(cx, s * 0.32), s * 0.18, s * 0.18)
        body = QPainterPath()
        body.moveTo(cx - s * 0.30, s * 0.86)
        body.quadTo(cx - s * 0.28, s * 0.54, cx, s * 0.54)
        body.quadTo(cx + s * 0.28, s * 0.54, cx + s * 0.30, s * 0.86)
        body.closeSubpath()
        p.drawPath(body)

        if kind == "person_question":
            p.setPen(QPen(QColor("#C68400"), 1.0))
            p.setBrush(QColor("#FFD54F"))
            p.drawEllipse(QPointF(s * 0.78, s * 0.72), s * 0.18, s * 0.18)
            p.setPen(QPen(QColor("#5D4037"), 1.2))
            p.setFont(QFont("Segoe UI", int(s * 0.24), QFont.Bold))
            p.drawText(QRectF(s * 0.60, s * 0.54, s * 0.36, s * 0.36), Qt.AlignCenter, "?")
        elif kind == "person_none":
            p.setPen(QPen(QColor("#C9302C"), 1.0))
            p.setBrush(QColor("#FFEBEE"))
            p.drawEllipse(QPointF(s * 0.78, s * 0.72), s * 0.18, s * 0.18)
            p.setPen(QPen(QColor("#C9302C"), 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.68, s * 0.72), QPointF(s * 0.88, s * 0.72))
        elif kind == "tag_as":
            p.setPen(QPen(QColor("#1E5288"), 1.0))
            p.setBrush(QColor("#38BDF8"))
            tag_p = QPolygonF([
                QPointF(s * 0.62, s * 0.60),
                QPointF(s * 0.86, s * 0.60),
                QPointF(s * 0.86, s * 0.80),
                QPointF(s * 0.74, s * 0.92),
                QPointF(s * 0.62, s * 0.80),
            ])
            p.drawPolygon(tag_p)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QPointF(s * 0.74, s * 0.68), 1.5, 1.5)

    elif kind == "caption":
        # Landscape photo card with note/callout
        p.setPen(QPen(QColor("#6A8AA8"), 1.1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.12, s * 0.80, s * 0.68), 2.0, 2.0)
        # Inner photo area (sky + hills)
        photo_rect = QRectF(s * 0.16, s * 0.18, s * 0.68, s * 0.38)
        p.setClipRect(photo_rect)
        sky = QLinearGradient(0, s * 0.18, 0, s * 0.45)
        sky.setColorAt(0.0, QColor("#5FA9EE"))
        sky.setColorAt(1.0, QColor("#BBE1FD"))
        p.setPen(Qt.NoPen)
        p.setBrush(sky)
        p.drawRect(photo_rect)
        # Green hills
        p.setBrush(QColor("#48A238"))
        p.drawChord(QRectF(s * 0.12, s * 0.32, s * 0.50, s * 0.36), 0, 180 * 16)
        p.setBrush(QColor("#66BB44"))
        p.drawChord(QRectF(s * 0.38, s * 0.35, s * 0.50, s * 0.32), 0, 180 * 16)
        p.setClipping(False)
        # Caption box at bottom
        p.setPen(QPen(QColor("#2B74B9"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.52, s * 0.60, s * 0.22), 1.5, 1.5)
        p.setPen(QPen(QColor("#2B74B9"), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.26, s * 0.59), QPointF(s * 0.70, s * 0.59))
        p.drawLine(QPointF(s * 0.26, s * 0.66), QPointF(s * 0.58, s * 0.66))

    elif kind == "clear_filters":
        # Aero funnel filter icon with a small red 'x' badge (distinct from Close map)
        funnel = QPolygonF([
            QPointF(s * 0.14, s * 0.20),
            QPointF(s * 0.80, s * 0.20),
            QPointF(s * 0.54, s * 0.52),
            QPointF(s * 0.54, s * 0.78),
            QPointF(s * 0.40, s * 0.84),
            QPointF(s * 0.40, s * 0.52),
        ])
        f_grad = QLinearGradient(s * 0.14, s * 0.20, s * 0.80, s * 0.84)
        f_grad.setColorAt(0.0, QColor("#E2F0FC"))
        f_grad.setColorAt(0.5, QColor("#78B3E6"))
        f_grad.setColorAt(1.0, QColor("#3571AD"))
        p.setPen(QPen(QColor("#1F4E82"), max(1.0, s * 0.036), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(f_grad)
        p.drawPolygon(funnel)

        bx, by, br = s * 0.73, s * 0.73, s * 0.175
        p.setPen(QPen(QColor("#991B1B"), max(0.9, s * 0.03)))
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(QPointF(bx, by), br, br)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.3, s * 0.055), Qt.SolidLine, Qt.RoundCap))
        d = br * 0.48
        p.drawLine(QPointF(bx - d, by - d), QPointF(bx + d, by + d))
        p.drawLine(QPointF(bx + d, by - d), QPointF(bx - d, by + d))

    elif kind in ("geotag", "globe", "world_map"):
        grad = QLinearGradient(0, s * 0.1, s, s * 0.9)
        grad.setColorAt(0.0, QColor("#63B8F2"))
        grad.setColorAt(1.0, QColor("#1D6AB5"))
        p.setPen(QPen(QColor("#18528C"), 1.1))
        p.setBrush(grad)
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.38, s * 0.38)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5CB85C"))
        p.drawEllipse(QPointF(s * 0.40, s * 0.40), s * 0.14, s * 0.10)
        p.drawEllipse(QPointF(s * 0.60, s * 0.56), s * 0.12, s * 0.15)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 130), 0.9))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.20, s * 0.37)
        p.drawLine(QPointF(s * 0.13, s * 0.5), QPointF(s * 0.87, s * 0.5))

    elif kind in ("rotate_ccw", "rotate_cw"):
        p.save()
        p.scale(s / 32.0, s / 32.0)
        if kind == "rotate_cw":
            p.translate(32.0, 0.0)
            p.scale(-1.0, 1.0)

        small = size <= 18
        # Classic WLPG rounded photo card positioned cleanly in lower-right
        card_rect = QRectF(12.0, 12.0, 17.5, 17.0)
        card_radius = 2.0

        # Subtle soft drop shadow on larger renders
        if not small:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(15, 23, 42, 30))
            p.drawRoundedRect(card_rect.translated(0.6, 0.9), card_radius, card_radius)

        # Soft white/silver frame with subtle slate outline
        frame_grad = QLinearGradient(card_rect.left(), card_rect.top(), card_rect.left(), card_rect.bottom())
        frame_grad.setColorAt(0.0, QColor("#FFFFFF"))
        frame_grad.setColorAt(1.0, QColor("#E2E8F0"))
        p.setPen(QPen(QColor("#64748B"), 1.35 if small else 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(frame_grad)
        p.drawRoundedRect(card_rect, card_radius, card_radius)

        # Inner photo viewport (1.5 px border padding) with sky-blue gradient
        inner_rect = card_rect.adjusted(1.5, 1.5, -1.5, -1.5)
        inner_path = QPainterPath()
        inner_path.addRoundedRect(inner_rect, 0.9, 0.9)
        sky_grad = QLinearGradient(inner_rect.left(), inner_rect.top(), inner_rect.left(), inner_rect.bottom())
        sky_grad.setColorAt(0.0, QColor("#7DD3FC"))
        sky_grad.setColorAt(1.0, QColor("#38BDF8"))
        p.save()
        p.setClipPath(inner_path)
        p.setPen(Qt.NoPen)
        p.setBrush(sky_grad)
        p.drawRect(inner_rect)

        # Minimal clean landscape hill silhouette at the bottom
        ix, iy, iw, ih = inner_rect.x(), inner_rect.y(), inner_rect.width(), inner_rect.height()
        hills = QPainterPath()
        hills.moveTo(ix - 0.5, iy + ih + 0.5)
        hills.lineTo(ix - 0.5, iy + ih * 0.72)
        hills.lineTo(ix + iw * 0.30, iy + ih * 0.44)
        hills.lineTo(ix + iw * 0.58, iy + ih * 0.70)
        hills.lineTo(ix + iw * 0.80, iy + ih * 0.52)
        hills.lineTo(ix + iw + 0.5, iy + ih * 0.74)
        hills.lineTo(ix + iw + 0.5, iy + ih + 0.5)
        hills.closeSubpath()
        hill_grad = QLinearGradient(ix, iy + ih * 0.42, ix, iy + ih)
        hill_grad.setColorAt(0.0, QColor("#0284C7"))
        hill_grad.setColorAt(1.0, QColor("#0C4A6E"))
        p.setBrush(hill_grad)
        p.drawPath(hills)
        p.restore()

        # Crisp inner frame rim
        p.setPen(QPen(QColor(3, 105, 161, 45), 0.6))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(inner_rect, 0.9, 0.9)

        # Smooth curved rotation arrow sweeping around upper-left corner
        cx, cy, r = 16.0, 16.0, 10.6
        start_deg = 62.0
        span_deg = 108.0  # ends at 170°
        end_rad = math.radians(start_deg + span_deg)
        end_x = cx + r * math.cos(end_rad)
        end_y = cy - r * math.sin(end_rad)

        # Unit tangent vector at arc end pointing CCW (increasing math angle)
        tx = -math.sin(end_rad)
        ty = -math.cos(end_rad)
        # Normal perpendicular to tangent
        nx = -ty
        ny = tx

        arc_path = QPainterPath()
        arc_rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)
        arc_path.arcMoveTo(arc_rect, start_deg)
        arc_path.arcTo(arc_rect, start_deg, span_deg)

        arrow_grad = QLinearGradient(cx + r * 0.5, cy - r, end_x, end_y + 4.0)
        arrow_grad.setColorAt(0.0, QColor("#38BDF8"))
        arrow_grad.setColorAt(1.0, QColor("#0284C7"))

        head_len = 4.6
        head_half_w = 3.4
        base_x = end_x - tx * 0.4
        base_y = end_y - ty * 0.4
        tip = QPointF(base_x + tx * head_len, base_y + ty * head_len)
        left_pt = QPointF(base_x + nx * head_half_w, base_y + ny * head_half_w)
        right_pt = QPointF(base_x - nx * head_half_w, base_y - ny * head_half_w)
        head = QPolygonF([tip, left_pt, right_pt])

        if small:
            p.setPen(QPen(QColor("#0EA5E9"), 2.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(arc_path)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#0EA5E9"))
            p.drawPolygon(head)
        else:
            # Crisp dark azure outer edge
            p.setPen(QPen(QColor("#0369A1"), 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(arc_path)
            # Glossy Aero azure gradient core
            p.setPen(QPen(arrow_grad, 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(arc_path)
            # Symmetric filled triangular arrowhead
            p.setPen(QPen(QColor("#0369A1"), 0.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(arrow_grad)
            p.drawPolygon(head)

        p.restore()

    elif kind in ("restore", "reset_angle"):
        # Clean circular counter-clockwise reset arrow (no photo silhouette)
        p.setPen(QPen(QColor("#2563EB"), max(1.6, s * 0.12), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        arc_r = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
        p.drawArc(arc_r, 45 * 16, 270 * 16)
        head = QPolygonF(
            [
                QPointF(s * 0.16, s * 0.38),
                QPointF(s * 0.36, s * 0.18),
                QPointF(s * 0.40, s * 0.42),
            ]
        )
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2563EB"))
        p.drawPolygon(head)

    elif kind in ("zoom_out", "zoom_in", "lock_zoom"):
        # Magnifying glass with metallic frame and glass reflection
        p.setPen(QPen(QColor("#7A96B2"), 1.4))
        glass_grad = QLinearGradient(s * 0.2, s * 0.2, s * 0.7, s * 0.7)
        glass_grad.setColorAt(0.0, QColor("#EAF4FD"))
        glass_grad.setColorAt(1.0, QColor("#CCE4F7"))
        p.setBrush(glass_grad)
        p.drawEllipse(QPointF(s * 0.44, s * 0.44), s * 0.32, s * 0.32)
        # Handle
        p.setPen(QPen(QColor("#5A6E82"), 3.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.68, s * 0.68), QPointF(s * 0.88, s * 0.88))
        if kind == "lock_zoom":
            # Small golden padlock badge at bottom-right
            p.setPen(QPen(QColor("#92400E"), 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(s * 0.57, s * 0.48, s * 0.22, s * 0.22), 0, 180 * 16)
            p.setPen(QPen(QColor("#92400E"), 1.0))
            p.setBrush(QColor("#F59E0B"))
            p.drawRoundedRect(QRectF(s * 0.52, s * 0.59, s * 0.32, s * 0.27), 2.0, 2.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FEF3C7"))
            p.drawEllipse(QPointF(s * 0.68, s * 0.72), s * 0.045, s * 0.045)
        else:
            # Plus or minus sign inside
            p.setPen(QPen(QColor("#1976D2"), 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.28, s * 0.44), QPointF(s * 0.60, s * 0.44))
            if kind == "zoom_in":
                p.drawLine(QPointF(s * 0.44, s * 0.28), QPointF(s * 0.44, s * 0.60))

    elif kind in ("fit_window", "fit_photos"):
        p.setPen(QPen(QColor("#2B78C5"), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(s * 0.18, s * 0.36), QPointF(s * 0.18, s * 0.20))
        p.drawLine(QPointF(s * 0.18, s * 0.20), QPointF(s * 0.34, s * 0.20))
        p.drawLine(QPointF(s * 0.66, s * 0.20), QPointF(s * 0.82, s * 0.20))
        p.drawLine(QPointF(s * 0.82, s * 0.20), QPointF(s * 0.82, s * 0.36))
        p.drawLine(QPointF(s * 0.18, s * 0.64), QPointF(s * 0.18, s * 0.80))
        p.drawLine(QPointF(s * 0.18, s * 0.80), QPointF(s * 0.34, s * 0.80))
        p.drawLine(QPointF(s * 0.66, s * 0.80), QPointF(s * 0.82, s * 0.80))
        p.drawLine(QPointF(s * 0.82, s * 0.80), QPointF(s * 0.82, s * 0.64))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2B78C5"))
        p.drawRect(QRectF(s * 0.42, s * 0.42, s * 0.16, s * 0.16))

    elif kind == "reverse_sort":
        p.setPen(QPen(QColor("#1A5C96"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#2468A8"))
        p.drawLine(QPointF(s * 0.35, s * 0.80), QPointF(s * 0.35, s * 0.24))
        tri_up = QPolygonF([QPointF(s * 0.20, s * 0.38), QPointF(s * 0.35, s * 0.18), QPointF(s * 0.50, s * 0.38)])
        p.drawPolygon(tri_up)
        p.drawLine(QPointF(s * 0.65, s * 0.20), QPointF(s * 0.65, s * 0.76))
        tri_dn = QPolygonF([QPointF(s * 0.50, s * 0.62), QPointF(s * 0.65, s * 0.82), QPointF(s * 0.80, s * 0.62)])
        p.drawPolygon(tri_dn)

    elif kind in ("actual_size", "actual_pixels"):
        p.setPen(QPen(QColor("#0078D7"), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        # 4 Corner brackets
        p.drawLine(QPointF(s * 0.16, s * 0.36), QPointF(s * 0.16, s * 0.20))
        p.drawLine(QPointF(s * 0.16, s * 0.20), QPointF(s * 0.32, s * 0.20))
        p.drawLine(QPointF(s * 0.68, s * 0.20), QPointF(s * 0.84, s * 0.20))
        p.drawLine(QPointF(s * 0.84, s * 0.20), QPointF(s * 0.84, s * 0.36))
        p.drawLine(QPointF(s * 0.16, s * 0.64), QPointF(s * 0.16, s * 0.80))
        p.drawLine(QPointF(s * 0.16, s * 0.80), QPointF(s * 0.32, s * 0.80))
        p.drawLine(QPointF(s * 0.68, s * 0.80), QPointF(s * 0.84, s * 0.80))
        p.drawLine(QPointF(s * 0.84, s * 0.80), QPointF(s * 0.84, s * 0.64))
        # Central filled blue rectangle
        p.setPen(QPen(QColor("#005A9E"), 1.0))
        p.setBrush(QColor("#0078D7"))
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.36, s * 0.28, s * 0.28), 1.0, 1.0)
        # 4 inward arrows
        p.setBrush(QColor("#005A9E"))
        p.drawPolygon(QPolygonF([QPointF(s * 0.22, s * 0.22), QPointF(s * 0.32, s * 0.26), QPointF(s * 0.26, s * 0.32)]))
        p.drawPolygon(QPolygonF([QPointF(s * 0.78, s * 0.22), QPointF(s * 0.68, s * 0.26), QPointF(s * 0.74, s * 0.32)]))
        p.drawPolygon(QPolygonF([QPointF(s * 0.22, s * 0.78), QPointF(s * 0.32, s * 0.74), QPointF(s * 0.26, s * 0.68)]))
        p.drawPolygon(QPolygonF([QPointF(s * 0.78, s * 0.78), QPointF(s * 0.68, s * 0.74), QPointF(s * 0.74, s * 0.68)]))

    elif kind in ("name", "sort_name"):
        p.setPen(QPen(QColor("#2468A8"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.14, s * 0.76, s * 0.72), 2.0, 2.0)
        p.setPen(QColor("#1A5C96"))
        p.setFont(QFont("Segoe UI", int(s * 0.34), QFont.Bold))
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "AZ")

    elif kind == "published":
        p.setPen(QPen(QColor("#2468A8"), 1.2))
        p.setBrush(QColor("#D6EAF8"))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.36, s * 0.36)
        p.drawLine(QPointF(s * 0.14, s * 0.5), QPointF(s * 0.86, s * 0.5))
        p.drawArc(QRectF(s * 0.30, s * 0.14, s * 0.40, s * 0.72), 0, 360 * 16)

    elif kind == "view_list":
        p.setPen(QPen(QColor("#2B78C5"), 1.8, Qt.SolidLine, Qt.RoundCap))
        for y_f in (0.30, 0.50, 0.70):
            p.drawPoint(QPointF(s * 0.24, s * y_f))
            p.drawLine(QPointF(s * 0.40, s * y_f), QPointF(s * 0.82, s * y_f))

    elif kind == "view_details":
        # Mini photo card on the left + horizontal detail lines on the right
        p.setPen(QPen(QColor("#2468A8"), 1.1))
        p.setBrush(QColor("#DCEBFA"))
        thumb_r = QRectF(s * 0.10, s * 0.22, s * 0.34, s * 0.56)
        p.drawRoundedRect(thumb_r, 1.2, 1.2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5290CF"))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(thumb_r.left() + 1.0, thumb_r.bottom() - 1.0),
                    QPointF(thumb_r.left() + thumb_r.width() * 0.48, thumb_r.top() + thumb_r.height() * 0.52),
                    QPointF(thumb_r.right() - 1.0, thumb_r.bottom() - 1.0),
                ]
            )
        )
        p.setPen(QPen(QColor("#2468A8"), max(1.4, s * 0.085), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.54, s * 0.31), QPointF(s * 0.89, s * 0.31))
        p.drawLine(QPointF(s * 0.54, s * 0.50), QPointF(s * 0.89, s * 0.50))
        p.drawLine(QPointF(s * 0.54, s * 0.69), QPointF(s * 0.78, s * 0.69))

    elif kind in ("prev_media", "next_media"):
        p.setPen(QPen(QColor("#2468A8"), 1.8, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(QColor("#2468A8"))
        if kind == "prev_media":
            p.drawLine(QPointF(s * 0.25, s * 0.25), QPointF(s * 0.25, s * 0.75))
            tri = QPolygonF(
                [
                    QPointF(s * 0.75, s * 0.25),
                    QPointF(s * 0.35, s * 0.50),
                    QPointF(s * 0.75, s * 0.75),
                ]
            )
        else:
            p.drawLine(QPointF(s * 0.75, s * 0.25), QPointF(s * 0.75, s * 0.75))
            tri = QPolygonF(
                [
                    QPointF(s * 0.25, s * 0.25),
                    QPointF(s * 0.65, s * 0.50),
                    QPointF(s * 0.25, s * 0.75),
                ]
            )
        p.drawPolygon(tri)

    elif kind in ("delete", "cross", "reject", "not_this_person", "close", "cancel"):
        p.setPen(QPen(QColor("#C9302C"), max(2.4, s * 0.12), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.24, s * 0.24), QPointF(s * 0.76, s * 0.76))
        p.drawLine(QPointF(s * 0.76, s * 0.24), QPointF(s * 0.24, s * 0.76))

    elif kind in ("recycle_bin", "trash"):
        # Crisp Recycle Bin / trash can icon distinct from Close red X
        p.setPen(QPen(QColor("#475569"), max(1.4, s * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        body_grad = QLinearGradient(s * 0.24, s * 0.28, s * 0.76, s * 0.86)
        body_grad.setColorAt(0.0, QColor("#E2E8F0"))
        body_grad.setColorAt(1.0, QColor("#94A3B8"))
        p.setBrush(body_grad)
        p.drawRoundedRect(QRectF(s * 0.25, s * 0.30, s * 0.50, s * 0.56), 2.0, 2.0)
        # Lid & handle
        p.setBrush(QColor("#CBD5E1"))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.22, s * 0.64, s * 0.09), 1.5, 1.5)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.38, s * 0.13, s * 0.24, s * 0.09), 1.5, 1.5)
        # Vertical ribs
        p.setPen(QPen(QColor("#64748B"), max(1.1, s * 0.045), Qt.SolidLine, Qt.RoundCap))
        for rx in (0.38, 0.50, 0.62):
            p.drawLine(QPointF(s * rx, s * 0.40), QPointF(s * rx, s * 0.76))

    elif kind in ("check", "confirm", "checkmark"):
        # Glossy Aero vibrant green checkmark
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.52)
        path.lineTo(s * 0.38, s * 0.76)
        path.lineTo(s * 0.84, s * 0.22)
        p.setPen(QPen(QColor("#104B1F"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        grad = QLinearGradient(0, s * 0.2, 0, s * 0.8)
        grad.setColorAt(0.0, QColor("#54D26E"))
        grad.setColorAt(0.5, QColor("#28A745"))
        grad.setColorAt(1.0, QColor("#19692C"))
        p.setPen(QPen(grad, max(2.4, s * 0.16), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)

    elif kind in ("warning", "alert", "outlier"):
        # Amber / golden warning triangle with '!'
        p.setPen(QPen(QColor("#B45309"), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        tri_grad = QLinearGradient(0, s * 0.14, 0, s * 0.88)
        tri_grad.setColorAt(0.0, QColor("#FDE047"))
        tri_grad.setColorAt(0.5, QColor("#F59E0B"))
        tri_grad.setColorAt(1.0, QColor("#D97706"))
        p.setBrush(tri_grad)
        tri = QPolygonF([
            QPointF(s * 0.50, s * 0.14),
            QPointF(s * 0.88, s * 0.86),
            QPointF(s * 0.12, s * 0.86),
        ])
        p.drawPolygon(tri)
        p.setPen(QPen(QColor("#78350F"), max(1.5, s * 0.10), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.50, s * 0.38), QPointF(s * 0.50, s * 0.62))
        p.drawPoint(QPointF(s * 0.50, s * 0.74))

    elif kind in ("pin", "pin_active"):
        if kind == "pin_active":
            p.setPen(QPen(QColor("#1D4ED8"), 1.1))
            p.setBrush(QColor("#2563EB"))
            p.drawRoundedRect(QRectF(s * 0.31, s * 0.14, s * 0.38, s * 0.22), 1.5, 1.5)
            p.drawRect(QRectF(s * 0.39, s * 0.36, s * 0.22, s * 0.26))
            p.setPen(QPen(QColor("#1D4ED8"), 1.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(s * 0.50, s * 0.62), QPointF(s * 0.50, s * 0.90))
        else:
            p.save()
            p.translate(s * 0.5, s * 0.5)
            p.rotate(-45)
            p.setPen(QPen(QColor("#475569"), 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(-s * 0.18, -s * 0.34, s * 0.36, s * 0.20), 1.5, 1.5)
            p.drawRect(QRectF(-s * 0.10, -s * 0.14, s * 0.20, s * 0.24))
            p.drawLine(QPointF(0, s * 0.10), QPointF(0, s * 0.38))
            p.restore()

    elif kind in ("flag", "flag_on", "flag_off"):
        p.setPen(QPen(QColor("#5A6978"), 1.5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.26, s * 0.16), QPointF(s * 0.26, s * 0.86))
        banner = QPolygonF(
            [
                QPointF(s * 0.26, s * 0.18),
                QPointF(s * 0.80, s * 0.30),
                QPointF(s * 0.26, s * 0.56),
            ]
        )
        if kind == "flag_off":
            p.setPen(QPen(QColor("#7A8B9C"), 1.2))
            p.setBrush(QColor(255, 255, 255, 180))
        else:
            p.setPen(QPen(QColor("#B52B27"), 1.1))
            p.setBrush(QColor("#E64833"))
        p.drawPolygon(banner)

    elif kind in ("star", "rating", "star_filled", "star_empty", "rate"):
        pts: list[QPointF] = []
        cx, cy = s * 0.5, s * 0.5
        outer_r, inner_r = s * 0.44, s * 0.19
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = outer_r if i % 2 == 0 else inner_r
            pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
        if kind == "star_empty":
            p.setPen(QPen(QColor("#8C9BAE"), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(QPolygonF(pts))
        else:
            grad = QLinearGradient(0, s * 0.1, 0, s * 0.9)
            grad.setColorAt(0.0, QColor("#FFF4A3"))
            grad.setColorAt(0.4, QColor("#F8D038"))
            grad.setColorAt(1.0, QColor("#D99E10"))
            p.setPen(QPen(QColor("#B27B08"), 1.0))
            p.setBrush(grad)
            p.drawPolygon(QPolygonF(pts))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 110))
            p.drawPolygon(QPolygonF([pts[0], pts[1], QPointF(cx, cy)]))
            p.drawPolygon(QPolygonF([pts[8], pts[9], QPointF(cx, cy)]))

    elif kind == "slideshow":
        # Projector screen on stand
        p.setPen(QPen(QColor("#455A64"), 1.2))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.52), 1.5, 1.5)
        p.setClipRect(QRectF(s * 0.15, s * 0.15, s * 0.70, s * 0.46))
        sky = QLinearGradient(0, s * 0.15, 0, s * 0.45)
        sky.setColorAt(0.0, QColor("#64B5F6"))
        sky.setColorAt(1.0, QColor("#BBDEFB"))
        p.setPen(Qt.NoPen)
        p.setBrush(sky)
        p.drawRect(QRectF(s * 0.15, s * 0.15, s * 0.70, s * 0.46))
        p.setBrush(QColor("#43A047"))
        p.drawChord(QRectF(s * 0.10, s * 0.32, s * 0.55, s * 0.36), 0, 180 * 16)
        p.setBrush(QColor("#66BB6A"))
        p.drawChord(QRectF(s * 0.40, s * 0.35, s * 0.50, s * 0.32), 0, 180 * 16)
        p.setClipping(False)
        p.setPen(QPen(QColor("#455A64"), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.50, s * 0.64), QPointF(s * 0.50, s * 0.86))
        p.drawLine(QPointF(s * 0.50, s * 0.74), QPointF(s * 0.30, s * 0.88))
        p.drawLine(QPointF(s * 0.50, s * 0.74), QPointF(s * 0.70, s * 0.88))

    elif kind == "copy_subject":
        # Silhouette of a foreground person with a clean duplicate copy card and blue clipboard/copy badge
        p.setPen(QPen(QColor("#7BA2CE"), 1.0))
        p.setBrush(QColor("#F0F4FA"))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.12, s * 0.58, s * 0.62), 2.0, 2.0)
        # Front card containing subject silhouette
        p.setPen(QPen(QColor("#0066CC"), 1.2))
        p.setBrush(QColor("#FFFFFF"))
        card_r = QRectF(s * 0.12, s * 0.24, s * 0.58, s * 0.64)
        p.drawRoundedRect(card_r, 2.0, 2.0)
        # Stylized person silhouette in blue
        head_cx, head_cy, head_r = card_r.center().x(), card_r.top() + card_r.height() * 0.28, card_r.width() * 0.18
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0066CC"))
        p.drawEllipse(QPointF(head_cx, head_cy), head_r, head_r)
        # Shoulders
        body_path = QPainterPath()
        body_path.moveTo(head_cx - head_r * 1.5, card_r.bottom() - 2.0)
        body_path.quadTo(head_cx, head_cy + head_r * 0.8, head_cx + head_r * 1.5, card_r.bottom() - 2.0)
        body_path.closeSubpath()
        p.drawPath(body_path)

    elif kind == "remove_background":
        # Checkerboard transparency grid on right side + solid cutout silhouette on left
        grid_r = QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76)
        p.setPen(QPen(QColor("#9EADC0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(grid_r, 2.5, 2.5)
        p.setClipRect(grid_r)
        # Draw checkerboard pattern
        cell = s * 0.19
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#DDE5EE"))
        for row in range(4):
            for col in range(4):
                if (row + col) % 2 == 1:
                    p.drawRect(QRectF(grid_r.left() + col * cell, grid_r.top() + row * cell, cell, cell))
        # Draw subject cutout silhouette overlay
        scx, scy = grid_r.center().x() - s * 0.04, grid_r.top() + grid_r.height() * 0.30
        sr = s * 0.16
        p.setBrush(QColor("#1E395B"))
        p.drawEllipse(QPointF(scx, scy), sr, sr)
        sb = QPainterPath()
        sb.moveTo(scx - sr * 1.6, grid_r.bottom())
        sb.quadTo(scx, scy + sr * 0.85, scx + sr * 1.6, grid_r.bottom())
        sb.closeSubpath()
        p.drawPath(sb)
        # Magic wand / erase spark on top-right
        p.setClipping(False)
        p.setPen(QPen(QColor("#D9534F"), 1.5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.76, s * 0.20), QPointF(s * 0.86, s * 0.10))
        p.drawLine(QPointF(s * 0.86, s * 0.20), QPointF(s * 0.76, s * 0.10))

    elif kind in ("detail_all", "all_details"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.16, s * 0.12, s * 0.68, s * 0.76))
        p.setPen(QPen(QColor("#2B74B9"), 1.2, Qt.SolidLine, Qt.RoundCap))
        for y_f in (0.30, 0.46, 0.62, 0.76):
            p.drawPoint(QPointF(s * 0.30, s * y_f))
            p.drawLine(QPointF(s * 0.42, s * y_f), QPointF(s * 0.72, s * y_f))

    elif kind in ("detail_filename", "filename"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.16, s * 0.12, s * 0.68, s * 0.76))
        p.setPen(QColor("#2468A8"))
        p.setFont(QFont("Segoe UI", int(s * 0.40), QFont.Bold))
        p.drawText(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), Qt.AlignCenter, "ab")

    elif kind in ("detail_filesize", "filesize"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.16, s * 0.12, s * 0.68, s * 0.76))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#D3E3F5"))
        p.drawRect(QRectF(s * 0.26, s * 0.45, s * 0.48, s * 0.24))
        p.setBrush(QColor("#2B74B9"))
        p.drawRect(QRectF(s * 0.26, s * 0.45, s * 0.28, s * 0.24))

    elif kind in ("detail_date_taken", "date_taken"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.70), 1.5, 1.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#D32F2F"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.22), 1.5, 1.5)
        p.drawRect(QRectF(s * 0.14, s * 0.28, s * 0.72, s * 0.10))
        p.setPen(QPen(QColor("#78909C"), 1.0))
        p.drawLine(QPointF(s * 0.28, s * 0.52), QPointF(s * 0.72, s * 0.52))
        p.drawLine(QPointF(s * 0.28, s * 0.68), QPointF(s * 0.72, s * 0.68))

    elif kind in ("detail_dimensions", "dimensions"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.64))
        p.setPen(QPen(QColor("#2B74B9"), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.22, s * 0.30), QPointF(s * 0.78, s * 0.30))
        p.drawLine(QPointF(s * 0.78, s * 0.30), QPointF(s * 0.78, s * 0.72))

    elif kind in ("detail_date_modified", "date_modified"):
        p.setPen(QPen(QColor("#6A85A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.70), 1.5, 1.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1976D2"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.22), 1.5, 1.5)
        p.drawRect(QRectF(s * 0.14, s * 0.28, s * 0.72, s * 0.10))
        p.setPen(QPen(QColor("#546E7A"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(s * 0.62, s * 0.64), s * 0.20, s * 0.20)
        p.drawLine(QPointF(s * 0.62, s * 0.64), QPointF(s * 0.62, s * 0.52))
        p.drawLine(QPointF(s * 0.62, s * 0.64), QPointF(s * 0.72, s * 0.64))

    elif kind in ("layout_grid", "thumbnail_view", "thumbnail_grid"):
        # Crisp 2x2 grid of framed photo thumbnails
        tile_w = s * 0.35
        tile_h = s * 0.35
        offsets = (0.11, 0.54)
        for r_i in range(2):
            for c_i in range(2):
                tx = s * offsets[c_i]
                ty = s * offsets[r_i]
                tr = QRectF(tx, ty, tile_w, tile_h)
                p.setPen(QPen(QColor("#1F5D99"), max(1.0, s * 0.055)))
                p.setBrush(QColor("#FFFFFF"))
                p.drawRoundedRect(tr, 1.2, 1.2)
                inner = tr.adjusted(1.1, 1.1, -1.1, -1.1)
                if inner.width() > 2.0 and inner.height() > 2.0:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor("#CFE6FC"))
                    p.drawRect(inner)
                    p.setBrush(QColor("#4B8AC9"))
                    p.drawPolygon(
                        QPolygonF(
                            [
                                QPointF(inner.left(), inner.bottom()),
                                QPointF(inner.left() + inner.width() * 0.45, inner.top() + inner.height() * 0.45),
                                QPointF(inner.right(), inner.bottom()),
                            ]
                        )
                    )

    elif kind == "layout_mosaic":
        p.setPen(QPen(QColor("#2B6299"), 1.1))
        p.setBrush(QColor("#69ACEA"))
        p.drawRect(QRectF(s * 0.12, s * 0.14, s * 0.44, s * 0.32))
        p.drawRect(QRectF(s * 0.62, s * 0.14, s * 0.26, s * 0.32))
        p.drawRect(QRectF(s * 0.12, s * 0.54, s * 0.26, s * 0.32))
        p.drawRect(QRectF(s * 0.44, s * 0.54, s * 0.44, s * 0.32))

    elif kind == "layout_tiles":
        p.setPen(QPen(QColor("#2B6299"), 1.0))
        p.setBrush(QColor("#69ACEA"))
        for r_i in range(3):
            for c_i in range(3):
                p.drawRoundedRect(
                    QRectF(s * (0.12 + c_i * 0.27), s * (0.12 + r_i * 0.27), s * 0.22, s * 0.22),
                    1.5,
                    1.5,
                )

    elif kind == "layout_masonry":
        p.setPen(QPen(QColor("#2B6299"), 1.1))
        p.setBrush(QColor("#69ACEA"))
        # Portrait-priority staggered vertical columns
        p.drawRect(QRectF(s * 0.12, s * 0.12, s * 0.22, s * 0.46))
        p.drawRect(QRectF(s * 0.12, s * 0.64, s * 0.22, s * 0.24))
        p.drawRect(QRectF(s * 0.40, s * 0.12, s * 0.22, s * 0.26))
        p.drawRect(QRectF(s * 0.40, s * 0.44, s * 0.22, s * 0.44))
        p.drawRect(QRectF(s * 0.68, s * 0.12, s * 0.20, s * 0.40))
        p.drawRect(QRectF(s * 0.68, s * 0.58, s * 0.20, s * 0.30))

    elif kind == "camera":
        p.setPen(QPen(QColor("#334155"), 1.2))
        p.setBrush(QColor("#64748B"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.28, s * 0.80, s * 0.54), 2.5, 2.5)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.32, s * 0.28),
            QPointF(s * 0.40, s * 0.16),
            QPointF(s * 0.60, s * 0.16),
            QPointF(s * 0.68, s * 0.28),
        ]))
        p.setBrush(QColor("#E2E8F0"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.55), s * 0.19, s * 0.19)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#38BDF8"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.55), s * 0.10, s * 0.10)

    elif kind == "subjects":
        def _sparkle(cx: float, cy: float, r: float, ir: float) -> QPolygonF:
            pts: list[QPointF] = []
            for idx in range(8):
                ang = math.radians(-90.0 + idx * 45.0)
                rad = r if idx % 2 == 0 else ir
                pts.append(QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
            return QPolygonF(pts)

        # Primary Aero sapphire sparkle + two warm gold companion sparkles (AI visual topics)
        p.setPen(QPen(QColor("#1D4ED8"), 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#60A5FA"))
        p.drawPolygon(_sparkle(s * 0.42, s * 0.56, s * 0.30, s * 0.09))
        p.setPen(QPen(QColor("#B45309"), 0.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#FBBF24"))
        p.drawPolygon(_sparkle(s * 0.74, s * 0.28, s * 0.16, s * 0.05))
        p.drawPolygon(_sparkle(s * 0.76, s * 0.72, s * 0.11, s * 0.035))

    elif kind in ("all_media", "all_photos_videos"):
        p.setPen(QPen(QColor("#356B9E"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.16, s * 0.80, s * 0.68), 2.0, 2.0)
        grad_sky = QLinearGradient(0, s * 0.22, 0, s * 0.55)
        grad_sky.setColorAt(0.0, QColor("#68A6E2"))
        grad_sky.setColorAt(1.0, QColor("#CAE4FB"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad_sky)
        p.drawRect(QRectF(s * 0.16, s * 0.22, s * 0.68, s * 0.36))
        p.setBrush(QColor("#54A045"))
        p.drawChord(QRectF(s * 0.10, s * 0.44, s * 0.80, s * 0.44), 0, 180 * 16)
        p.setBrush(QColor("#245380"))
        p.drawRoundedRect(QRectF(s * 0.08, s * 0.12, s * 0.84, s * 0.18), 1.5, 1.5)
        p.setBrush(QColor("#FFFFFF"))
        for sp_i in range(4):
            p.drawRect(QRectF(s * (0.14 + sp_i * 0.20), s * 0.15, s * 0.11, s * 0.10))

    elif kind in ("pictures_library", "picture_lib"):
        p.setPen(QPen(QColor("#2B689C"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.16, s * 0.80, s * 0.68), 2.0, 2.0)
        grad_sky = QLinearGradient(0, s * 0.22, 0, s * 0.55)
        grad_sky.setColorAt(0.0, QColor("#5DA2E8"))
        grad_sky.setColorAt(1.0, QColor("#D4E8FC"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad_sky)
        p.drawRect(QRectF(s * 0.16, s * 0.22, s * 0.68, s * 0.40))
        p.setBrush(QColor("#F5C342"))
        p.drawEllipse(QPointF(s * 0.32, s * 0.34), s * 0.10, s * 0.10)
        p.setBrush(QColor("#4EA03C"))
        p.drawChord(QRectF(s * 0.16, s * 0.42, s * 0.68, s * 0.44), 0, 180 * 16)

    elif kind in ("videos_library", "video_lib"):
        p.setPen(QPen(QColor("#1F4B78"), 1.0))
        p.setBrush(QColor("#356B9E"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        for sp_i in range(3):
            p.drawRect(QRectF(s * 0.16, s * (0.22 + sp_i * 0.20), s * 0.12, s * 0.12))
            p.drawRect(QRectF(s * 0.72, s * (0.22 + sp_i * 0.20), s * 0.12, s * 0.12))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F6FAFE"))
        tri = QPolygonF([
            QPointF(s * 0.40, s * 0.36),
            QPointF(s * 0.62, s * 0.50),
            QPointF(s * 0.40, s * 0.64),
        ])
        p.drawPolygon(tri)

    elif kind in ("pane_left", "pane_right", "tag_caption_pane"):
        # Window frame with blue titlebar and right panel
        p.setPen(QPen(QColor("#3A6A9C"), 1.1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.80, s * 0.72), 2.0, 2.0)
        # Blue title bar
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2468A8"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.80, s * 0.18), 2.0, 2.0)
        p.drawRect(QRectF(s * 0.10, s * 0.24, s * 0.80, s * 0.08))
        if kind == "pane_left":
            p.setBrush(QColor("#E1EFFC"))
            p.drawRect(QRectF(s * 0.10, s * 0.32, s * 0.32, s * 0.54))
            p.setPen(QPen(QColor("#8FBEE8"), 1.0))
            p.drawLine(QPointF(s * 0.42, s * 0.32), QPointF(s * 0.42, s * 0.86))
        else:
            # Right tag panel
            p.setBrush(QColor("#E1EFFC"))
            p.drawRect(QRectF(s * 0.58, s * 0.32, s * 0.32, s * 0.54))
            p.setPen(QPen(QColor("#8FBEE8"), 1.0))
            p.drawLine(QPointF(s * 0.58, s * 0.32), QPointF(s * 0.58, s * 0.86))
            # Blue Person silhouette badge overlay
            p.setPen(QPen(QColor("#185084"), 1.0))
            grad = QLinearGradient(0, s * 0.38, 0, s * 0.82)
            grad.setColorAt(0.0, QColor("#5CA4E2"))
            grad.setColorAt(1.0, QColor("#1F65A8"))
            p.setBrush(grad)
            p.drawEllipse(QPointF(s * 0.38, s * 0.44), s * 0.13, s * 0.13)
            body = QPainterPath()
            body.moveTo(s * 0.18, s * 0.84)
            body.quadTo(s * 0.20, s * 0.60, s * 0.38, s * 0.60)
            body.quadTo(s * 0.56, s * 0.60, s * 0.58, s * 0.84)
            body.closeSubpath()
            p.drawPath(body)

    elif kind == "auto_adjust":
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#6CB2E8"))
        p.drawRect(QRectF(s * 0.18, s * 0.22, s * 0.64, s * 0.56))
        p.setBrush(QColor("#48A038"))
        p.drawChord(QRectF(s * 0.16, s * 0.44, s * 0.68, s * 0.40), 0, 180 * 16)
        p.setBrush(QColor("#F9C846"))
        p.setPen(QPen(QColor("#D48817"), 0.8))
        cx, cy = s * 0.66, s * 0.34
        pts = [
            QPointF(cx, cy - s * 0.14), QPointF(cx + s * 0.04, cy - s * 0.04),
            QPointF(cx + s * 0.14, cy), QPointF(cx + s * 0.04, cy + s * 0.04),
            QPointF(cx, cy + s * 0.14), QPointF(cx - s * 0.04, cy + s * 0.04),
            QPointF(cx - s * 0.14, cy), QPointF(cx - s * 0.04, cy - s * 0.04),
        ]
        p.drawPolygon(QPolygonF(pts))

    elif kind == "line_straighten":
        # Horizon spirit-level icon: horizontal line with a centered circle & level dot
        cy = s * 0.5
        cx = s * 0.5
        r = s * 0.20
        line_col = QColor("#334E68")
        accent_col = QColor("#0078D7")
        p.setPen(QPen(line_col, max(1.4, s * 0.10), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.08, cy), QPointF(cx - r - s * 0.02, cy))
        p.drawLine(QPointF(cx + r + s * 0.02, cy), QPointF(s * 0.92, cy))
        # Subtle vertical end ticks
        p.setPen(QPen(line_col, max(1.1, s * 0.08), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.08, cy - s * 0.12), QPointF(s * 0.08, cy + s * 0.12))
        p.drawLine(QPointF(s * 0.92, cy - s * 0.12), QPointF(s * 0.92, cy + s * 0.12))
        # Center level circle + blue bubble dot
        p.setPen(QPen(accent_col, max(1.4, s * 0.10)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setPen(Qt.NoPen)
        p.setBrush(accent_col)
        p.drawEllipse(QPointF(cx, cy), max(1.2, s * 0.075), max(1.2, s * 0.075))

    elif kind == "straighten":
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-8)
        p.translate(-s * 0.5, -s * 0.5)
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.18, s * 0.68, s * 0.60), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#6CB2E8"))
        p.drawRect(QRectF(s * 0.22, s * 0.24, s * 0.56, s * 0.48))
        p.setBrush(QColor("#48A038"))
        p.drawChord(QRectF(s * 0.20, s * 0.44, s * 0.60, s * 0.36), 0, 180 * 16)
        p.restore()
        p.setPen(QPen(QColor("#0078D7"), 1.6, Qt.SolidLine, Qt.RoundCap))
        path = QPainterPath()
        path.arcMoveTo(QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88), 120)
        path.arcTo(QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88), 120, -50)
        p.drawPath(path)

    elif kind == "noise_reduction":
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#6EB4F0"))
        p.drawRect(QRectF(s * 0.18, s * 0.22, s * 0.64, s * 0.56))
        p.setBrush(QColor("#2C6BA8"))
        p.drawPolygon(QPolygonF([QPointF(s * 0.18, s * 0.78), QPointF(s * 0.42, s * 0.42), QPointF(s * 0.66, s * 0.78)]))
        p.setBrush(QColor("#4A88C4"))
        p.drawPolygon(QPolygonF([QPointF(s * 0.46, s * 0.78), QPointF(s * 0.68, s * 0.48), QPointF(s * 0.82, s * 0.78)]))

    elif kind in ("adjust_color", "color_adjust", "color"):
        cx, cy = s * 0.5, s * 0.5
        r = s * 0.34
        colors = [QColor("#E81123"), QColor("#FFB900"), QColor("#107C41"), QColor("#0078D7")]
        for i, c in enumerate(colors):
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawPie(QRectF(cx - r, cy - r, r * 2, r * 2), i * 90 * 16, 90 * 16)
        p.setPen(QPen(QColor("#404040"), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)

    elif kind == "theme":
        # Paired Aero application windows matching pane_left / tag_caption_pane chrome
        # Back window (dark slate window representing Dark themes)
        back_rect = QRectF(s * 0.28, s * 0.12, s * 0.62, s * 0.54)
        p.setPen(QPen(QColor("#2B4C73"), 1.0))
        p.setBrush(QColor("#2B3E54"))
        p.drawRoundedRect(back_rect, 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1D4B7A"))
        p.drawRoundedRect(QRectF(back_rect.left(), back_rect.top(), back_rect.width(), s * 0.14), 2.0, 2.0)
        p.drawRect(QRectF(back_rect.left(), back_rect.top() + s * 0.08, back_rect.width(), s * 0.06))
        p.setBrush(QColor("#475E78"))
        p.drawRoundedRect(QRectF(back_rect.left() + s * 0.08, back_rect.top() + s * 0.22, s * 0.44, s * 0.08), 1.0, 1.0)
        p.drawRoundedRect(QRectF(back_rect.left() + s * 0.08, back_rect.top() + s * 0.35, s * 0.32, s * 0.08), 1.0, 1.0)

        # Front window (classic Aero light window representing Light Aero / Modern themes)
        front_rect = QRectF(s * 0.10, s * 0.32, s * 0.64, s * 0.56)
        body_grad = QLinearGradient(0, front_rect.top(), 0, front_rect.bottom())
        body_grad.setColorAt(0.0, QColor("#FFFFFF"))
        body_grad.setColorAt(1.0, QColor("#E8F3FD"))
        p.setPen(QPen(QColor("#3A6A9C"), 1.1))
        p.setBrush(body_grad)
        p.drawRoundedRect(front_rect, 2.0, 2.0)
        p.setPen(Qt.NoPen)
        title_grad = QLinearGradient(0, front_rect.top(), 0, front_rect.top() + s * 0.15)
        title_grad.setColorAt(0.0, QColor("#4489C8"))
        title_grad.setColorAt(1.0, QColor("#2468A8"))
        p.setBrush(title_grad)
        p.drawRoundedRect(QRectF(front_rect.left(), front_rect.top(), front_rect.width(), s * 0.15), 2.0, 2.0)
        p.drawRect(QRectF(front_rect.left(), front_rect.top() + s * 0.09, front_rect.width(), s * 0.06))
        # Soft Aero pane strip & tiny harmonious theme swatch accent bars inside front window
        p.setBrush(QColor("#E1EFFC"))
        p.drawRect(QRectF(front_rect.left() + 1.0, front_rect.top() + s * 0.15, s * 0.19, front_rect.height() - s * 0.16))
        p.setPen(QPen(QColor("#8FBEE8"), 0.9))
        p.drawLine(QPointF(front_rect.left() + s * 0.20, front_rect.top() + s * 0.15), QPointF(front_rect.left() + s * 0.20, front_rect.bottom() - 1.0))
        p.setPen(Qt.NoPen)
        for idx_c, col_hex in enumerate(("#3B82F6", "#F59E0B", "#10B981")):
            p.setBrush(QColor(col_hex))
            p.drawRoundedRect(
                QRectF(front_rect.left() + s * (0.26 + idx_c * 0.11), front_rect.top() + s * 0.25, s * 0.08, s * 0.18),
                1.0,
                1.0,
            )

    elif kind in ("color_spectrum", "rainbow_spectrum"):
        grad = QLinearGradient(s * 0.12, 0, s * 0.88, 0)
        grad.setColorAt(0.0, QColor("#E81123"))
        grad.setColorAt(0.2, QColor("#FF8C00"))
        grad.setColorAt(0.4, QColor("#FFD700"))
        grad.setColorAt(0.6, QColor("#107C41"))
        grad.setColorAt(0.8, QColor("#0078D7"))
        grad.setColorAt(1.0, QColor("#881798"))
        p.setPen(QPen(QColor("#708090"), 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76), 2.0, 2.0)

    elif kind in ("adjust_exposure", "exposure_adjust", "exposure"):
        cx, cy = s * 0.5, s * 0.5
        r = s * 0.34
        p.setPen(QPen(QColor("#242424"), 1.4))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPie(QRectF(cx - r, cy - r, r * 2, r * 2), 90 * 16, 180 * 16)
        p.setBrush(QColor("#242424"))
        p.drawPie(QRectF(cx - r, cy - r, r * 2, r * 2), 270 * 16, 180 * 16)

    elif kind == "red_eye":
        p.setPen(QPen(QColor("#2B5E8C"), 1.5))
        p.setBrush(QColor("#FFFFFF"))
        p.drawChord(QRectF(s * 0.12, s * 0.28, s * 0.76, s * 0.44), 0, 180 * 16)
        p.drawChord(QRectF(s * 0.12, s * 0.28, s * 0.76, s * 0.44), 180 * 16, 180 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#D82626"))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.14, s * 0.14)
        p.setBrush(QColor("#222222"))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.07, s * 0.07)

    elif kind in ("retouch", "spot_fix"):
        p.setPen(QPen(QColor("#B8860B"), 1.2))
        p.setBrush(QColor("#F5DEB3"))
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(45)
        p.drawRoundedRect(QRectF(-s * 0.34, -s * 0.14, s * 0.68, s * 0.28), 4.0, 4.0)
        p.setBrush(QColor("#DEB887"))
        p.drawRect(QRectF(-s * 0.10, -s * 0.14, s * 0.20, s * 0.28))
        p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D7"))
        p.drawEllipse(QPointF(s * 0.76, s * 0.24), s * 0.06, s * 0.06)
        p.drawEllipse(QPointF(s * 0.24, s * 0.76), s * 0.05, s * 0.05)

    elif kind == "markup":
        p.save()
        p.setPen(Qt.NoPen)
        # Highlight stroke behind tip
        p.setBrush(QColor(255, 215, 0, 190))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.74, s * 0.72, s * 0.16), 2.5, 2.5)

        p.translate(s * 0.52, s * 0.44)
        p.rotate(-45)
        pen_grad = QLinearGradient(-s * 0.10, -s * 0.36, s * 0.10, -s * 0.36)
        pen_grad.setColorAt(0.0, QColor("#60A5FA"))
        pen_grad.setColorAt(0.5, QColor("#2563EB"))
        pen_grad.setColorAt(1.0, QColor("#1D4ED8"))
        p.setPen(QPen(QColor("#1E3A8A"), 0.8))
        p.setBrush(pen_grad)
        p.drawRoundedRect(QRectF(-s * 0.12, -s * 0.38, s * 0.24, s * 0.44), 2.0, 2.0)

        p.setBrush(QColor("#CBD5E1"))
        p.drawRect(QRectF(-s * 0.09, s * 0.06, s * 0.18, s * 0.10))

        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FBBF24"))
        tip_poly = QPolygonF([
            QPointF(-s * 0.07, s * 0.16),
            QPointF(s * 0.07, s * 0.16),
            QPointF(s * 0.04, s * 0.28),
            QPointF(-s * 0.07, s * 0.23),
        ])
        p.drawPolygon(tip_poly)
        p.restore()

    elif kind == "pen":
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-45)
        p.setPen(QPen(QColor("#1E3A8A"), 0.8))
        p.setBrush(QColor("#2563EB"))
        p.drawRoundedRect(QRectF(-s * 0.10, -s * 0.40, s * 0.20, s * 0.50), 2.0, 2.0)
        p.setBrush(QColor("#CBD5E1"))
        p.drawPolygon(QPolygonF([
            QPointF(-s * 0.10, s * 0.10),
            QPointF(s * 0.10, s * 0.10),
            QPointF(0, s * 0.38),
        ]))
        p.setBrush(QColor("#1E293B"))
        p.drawEllipse(QPointF(0, s * 0.22), s * 0.03, s * 0.03)
        p.restore()

    elif kind == "highlighter":
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-45)
        p.setPen(QPen(QColor("#B45309"), 0.8))
        p.setBrush(QColor("#F59E0B"))
        p.drawRoundedRect(QRectF(-s * 0.14, -s * 0.38, s * 0.28, s * 0.46), 2.0, 2.0)
        p.setBrush(QColor("#FDE047"))
        p.drawPolygon(QPolygonF([
            QPointF(-s * 0.11, s * 0.08),
            QPointF(s * 0.11, s * 0.08),
            QPointF(s * 0.06, s * 0.32),
            QPointF(-s * 0.11, s * 0.24),
        ]))
        p.restore()

    elif kind == "arrow":
        p.setPen(QPen(QColor("#0078D7"), max(1.5, s * 0.10), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.18, s * 0.78), QPointF(s * 0.72, s * 0.26))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D7"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.84, s * 0.16),
            QPointF(s * 0.54, s * 0.24),
            QPointF(s * 0.74, s * 0.46),
        ]))

    elif kind == "line_plain":
        p.setPen(QPen(QColor("#0078D7"), max(1.6, s * 0.11), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.18, s * 0.80), QPointF(s * 0.82, s * 0.20))

    elif kind == "line_double_arrow":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.09), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.28, s * 0.72), QPointF(s * 0.72, s * 0.28))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D7"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.86, s * 0.14),
            QPointF(s * 0.58, s * 0.22),
            QPointF(s * 0.78, s * 0.42),
        ]))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.14, s * 0.86),
            QPointF(s * 0.42, s * 0.78),
            QPointF(s * 0.22, s * 0.58),
        ]))

    elif kind == "rect":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08)))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.20, s * 0.68, s * 0.60), 2.5, 2.5)

    elif kind == "ellipse":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08)))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawEllipse(QRectF(s * 0.16, s * 0.20, s * 0.68, s * 0.60))

    elif kind == "triangle_shape":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.50, s * 0.14),
            QPointF(s * 0.86, s * 0.82),
            QPointF(s * 0.14, s * 0.82),
        ]))

    elif kind == "pentagon_shape":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(0, 120, 215, 35))
        pts = [QPointF(s * 0.5 + s * 0.36 * math.cos(math.radians(-90 + 72 * i)),
                       s * 0.52 + s * 0.36 * math.sin(math.radians(-90 + 72 * i))) for i in range(5)]
        p.drawPolygon(QPolygonF(pts))

    elif kind == "hexagon_shape":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(0, 120, 215, 35))
        pts = [QPointF(s * 0.5 + s * 0.36 * math.cos(math.radians(-90 + 60 * i)),
                       s * 0.5 + s * 0.36 * math.sin(math.radians(-90 + 60 * i))) for i in range(6)]
        p.drawPolygon(QPolygonF(pts))

    elif kind in ("favourite", "favourites"):
        p.setPen(QPen(QColor("#BE123C"), max(1.1, s * 0.07), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#E11D48"))
        p.drawPath(build_heart_path_in_rect(QRectF(s * 0.12, s * 0.15, s * 0.76, s * 0.72)))

    elif kind == "heart_shape":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawPath(build_heart_path_in_rect(QRectF(s * 0.12, s * 0.14, s * 0.76, s * 0.74)))

    elif kind == "speech_bubble":
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawPath(build_speech_bubble_path_in_rect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.72)))

    elif kind == "star_shape":
        star_p = _build_star_polygon(s * 0.5, s * 0.5, s * 0.38, s * 0.16)
        p.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08)))
        p.setBrush(QColor(0, 120, 215, 35))
        p.drawPolygon(star_p)

    elif kind == "obscure":
        # Split droplet (blur) + mosaic tile (pixelate)
        drop_path = QPainterPath()
        drop_path.moveTo(s * 0.34, s * 0.16)
        drop_path.cubicTo(s * 0.36, s * 0.28, s * 0.56, s * 0.48, s * 0.56, s * 0.64)
        drop_path.cubicTo(s * 0.56, s * 0.80, s * 0.46, s * 0.86, s * 0.34, s * 0.86)
        drop_path.cubicTo(s * 0.22, s * 0.86, s * 0.12, s * 0.80, s * 0.12, s * 0.64)
        drop_path.cubicTo(s * 0.12, s * 0.48, s * 0.32, s * 0.28, s * 0.34, s * 0.16)
        drop_path.closeSubpath()
        p.setPen(QPen(QColor("#1D4ED8"), 1.0))
        p.setBrush(QColor("#60A5FA"))
        p.drawPath(drop_path)
        cell = s * 0.20
        p.setPen(QPen(QColor("#475569"), 0.7))
        for gx, c1 in ((s * 0.50, "#3B82F6"), (s * 0.70, "#E2E8F0")):
            for gy, c2 in ((s * 0.22, c1), (s * 0.42, "#94A3B8" if c1 == "#3B82F6" else "#3B82F6")):
                p.setBrush(QColor(c2))
                p.drawRect(QRectF(gx, gy, cell, cell))

    elif kind in ("block_arrow", "thought_bubble", "diamond", "octagon", "octagon_shape"):
        from src.ui.markup_assets import draw_extended_shape_icon

        draw_extended_shape_icon(p, kind, s)

    elif kind == "sticker":
        draw_vector_sticker(p, QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76), "smiley")

    elif kind.startswith("sticker_"):
        draw_vector_sticker(p, QRectF(s * 0.10, s * 0.10, s * 0.80, s * 0.80), kind.split("_", 1)[1])

    elif kind == "blur":
        # Professional digital imaging standard water droplet for soften/blur
        drop_path = QPainterPath()
        drop_path.moveTo(s * 0.5, s * 0.16)
        drop_path.cubicTo(s * 0.52, s * 0.26, s * 0.82, s * 0.52, s * 0.82, s * 0.68)
        drop_path.cubicTo(s * 0.82, s * 0.86, s * 0.68, s * 0.90, s * 0.5, s * 0.90)
        drop_path.cubicTo(s * 0.32, s * 0.90, s * 0.18, s * 0.86, s * 0.18, s * 0.68)
        drop_path.cubicTo(s * 0.18, s * 0.52, s * 0.48, s * 0.26, s * 0.5, s * 0.16)
        drop_path.closeSubpath()
        grad = QLinearGradient(s * 0.5, s * 0.16, s * 0.5, s * 0.90)
        grad.setColorAt(0.0, QColor("#60A5FA"))
        grad.setColorAt(1.0, QColor("#1D4ED8"))
        p.setPen(QPen(QColor("#1E40AF"), 1.0))
        p.setBrush(grad)
        p.drawPath(drop_path)
        # Specular glint
        glint_path = QPainterPath()
        glint_path.moveTo(s * 0.38, s * 0.42)
        glint_path.cubicTo(s * 0.32, s * 0.52, s * 0.30, s * 0.64, s * 0.34, s * 0.72)
        p.setPen(QPen(QColor(255, 255, 255, 180), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(glint_path)

    elif kind == "pixelate":
        p.setPen(QPen(QColor("#475569"), 0.8))
        half = s * 0.32
        for ix, c in [(s * 0.18, "#3B82F6"), (s * 0.50, "#E2E8F0")]:
            for iy, c2 in [(s * 0.18, c), (s * 0.50, "#94A3B8" if c == "#3B82F6" else "#3B82F6")]:
                p.setBrush(QColor(c2))
                p.drawRect(QRectF(ix, iy, half, half))

    elif kind == "magnify":
        p.setPen(QPen(QColor("#2563EB"), max(1.6, s * 0.10)))
        p.setBrush(QColor(96, 165, 250, 75))
        p.drawEllipse(QPointF(s * 0.42, s * 0.42), s * 0.26, s * 0.26)
        p.setPen(QPen(QColor("#E0F2FE"), max(1.0, s * 0.045), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * 0.24, s * 0.24, s * 0.28, s * 0.28), 115 * 16, 70 * 16)
        p.setPen(QPen(QColor("#64748B"), max(2.2, s * 0.12), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.85, s * 0.85))

    elif kind == "text":
        p.setPen(QPen(QColor("#93C5FD"), max(0.8, s * 0.03)))
        p.setBrush(QColor("#2563EB"))
        f = QFont("Segoe UI", max(1, int(s * 0.68)), QFont.Bold)
        p.setFont(f)
        p.setPen(QPen(QColor("#3B82F6"), 1.0))
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "T")

    elif kind in ("align_left", "align_center", "align_right"):
        p.setPen(QPen(QColor("#1E3A5F"), max(1.6, s * 0.115), Qt.SolidLine, Qt.RoundCap))
        rows = [
            (0.22, 0.86),
            (0.41, 0.56),
            (0.60, 0.86),
            (0.79, 0.62),
        ]
        margin = s * 0.12
        avail = s * 0.76
        for ry_f, span_f in rows:
            y = s * ry_f
            bar_w = avail * span_f
            if kind == "align_left":
                x1, x2 = margin, margin + bar_w
            elif kind == "align_right":
                x2 = s - margin
                x1 = x2 - bar_w
            else:
                x1 = (s - bar_w) * 0.5
                x2 = x1 + bar_w
            p.drawLine(QPointF(x1, y), QPointF(x2, y))

    elif kind == "fill_bucket":
        p.save()
        p.translate(s * 0.46, s * 0.50)
        p.rotate(-35)
        p.setPen(QPen(QColor("#1E4E8C"), max(1.1, s * 0.06)))
        p.setBrush(QColor("#93C5FD"))
        p.drawRoundedRect(QRectF(-s * 0.22, -s * 0.16, s * 0.40, s * 0.36), 2.0, 2.0)
        p.setPen(QPen(QColor("#475569"), max(1.2, s * 0.06), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(-s * 0.16, -s * 0.30, s * 0.28, s * 0.24), 0, 180 * 16)
        p.restore()
        # Paint droplet pouring from bucket spout
        drop = QPainterPath()
        drop.moveTo(s * 0.76, s * 0.48)
        drop.cubicTo(s * 0.88, s * 0.62, s * 0.88, s * 0.82, s * 0.76, s * 0.86)
        drop.cubicTo(s * 0.64, s * 0.82, s * 0.64, s * 0.62, s * 0.76, s * 0.48)
        p.setPen(QPen(QColor("#1D4ED8"), max(0.9, s * 0.04)))
        p.setBrush(QColor("#3B82F6"))
        p.drawPath(drop)

    elif kind == "stamp":
        # Glossy Aero rubber stamp & seal badge
        p.setPen(QPen(QColor("#1E4E8C"), max(1.0, s * 0.045)))
        knob_g = QLinearGradient(0, s * 0.12, 0, s * 0.44)
        knob_g.setColorAt(0.0, QColor("#7CC4F8"))
        knob_g.setColorAt(1.0, QColor("#2563EB"))
        p.setBrush(knob_g)
        p.drawEllipse(QPointF(s * 0.50, s * 0.26), s * 0.15, s * 0.14)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.41, s * 0.34),
            QPointF(s * 0.59, s * 0.34),
            QPointF(s * 0.64, s * 0.58),
            QPointF(s * 0.36, s * 0.58),
        ]))
        base_g = QLinearGradient(0, s * 0.56, 0, s * 0.78)
        base_g.setColorAt(0.0, QColor("#FDE68A"))
        base_g.setColorAt(1.0, QColor("#D97706"))
        p.setPen(QPen(QColor("#92400E"), max(1.0, s * 0.045)))
        p.setBrush(base_g)
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.56, s * 0.64, s * 0.20), 2.5, 2.5)
        p.setPen(QPen(QColor("#10B981"), max(1.8, s * 0.075), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.16, s * 0.84), QPointF(s * 0.84, s * 0.84))

    elif kind == "stamp_step":
        p.setPen(QPen(QColor("#1D4ED8"), max(1.2, s * 0.06)))
        p.setBrush(QColor("#2563EB"))
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
        p.setPen(QPen(QColor("#FFFFFF")))
        f = p.font()
        f.setBold(True)
        f.setPixelSize(max(9, int(round(s * 0.44))))
        p.setFont(f)
        p.drawText(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72), Qt.AlignCenter, "1")

    elif kind == "swap":
        p.setPen(QPen(QColor("#2563EB"), 1.4, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(s * 0.22, s * 0.35), QPointF(s * 0.72, s * 0.35))
        p.drawLine(QPointF(s * 0.60, s * 0.22), QPointF(s * 0.74, s * 0.35))
        p.drawLine(QPointF(s * 0.78, s * 0.65), QPointF(s * 0.28, s * 0.65))
        p.drawLine(QPointF(s * 0.40, s * 0.78), QPointF(s * 0.26, s * 0.65))

    elif kind == "fine_tune":
        p.setPen(QPen(QColor("#5A7A9A"), 1.4, Qt.SolidLine, Qt.RoundCap))
        for x_f in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(s * x_f, s * 0.20), QPointF(s * x_f, s * 0.80))
        p.setPen(QPen(QColor("#005A9E"), 1.0))
        p.setBrush(QColor("#0078D7"))
        p.drawRoundedRect(QRectF(s * 0.21, s * 0.32, s * 0.14, s * 0.10), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.43, s * 0.56, s * 0.14, s * 0.10), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.65, s * 0.38, s * 0.14, s * 0.10), 1.5, 1.5)

    elif kind == "depth_light":
        # Aero Depth & Light: defocused bokeh back plane + sharp relit foreground portrait plane + golden key light
        # 1. Far-plane frosted glass depth card with subtle bokeh discs
        back_rect = QRectF(s * 0.11, s * 0.20, s * 0.48, s * 0.54)
        back_grad = QLinearGradient(back_rect.topLeft(), back_rect.bottomRight())
        back_grad.setColorAt(0.0, QColor("#E2F0FC"))
        back_grad.setColorAt(1.0, QColor("#95BFE6"))
        p.setPen(QPen(QColor("#5B87B8"), max(0.9, s * 0.032)))
        p.setBrush(back_grad)
        p.drawRoundedRect(back_rect, max(1.5, s * 0.075), max(1.5, s * 0.075))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 165))
        p.drawEllipse(QPointF(s * 0.25, s * 0.34), s * 0.075, s * 0.075)
        p.setBrush(QColor(255, 255, 255, 115))
        p.drawEllipse(QPointF(s * 0.38, s * 0.46), s * 0.055, s * 0.055)

        # 2. Foreground sharp focal card illuminated by warm upper-right studio light
        front_rect = QRectF(s * 0.26, s * 0.34, s * 0.50, s * 0.54)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(15, 35, 65, 42))
        p.drawRoundedRect(
            front_rect.translated(s * 0.025, s * 0.03),
            max(1.5, s * 0.075),
            max(1.5, s * 0.075),
        )
        fg_grad = QRadialGradient(s * 0.72, s * 0.36, s * 0.62)
        fg_grad.setColorAt(0.0, QColor("#FFE89E"))
        fg_grad.setColorAt(0.32, QColor("#5CB3EE"))
        fg_grad.setColorAt(0.75, QColor("#2874BA"))
        fg_grad.setColorAt(1.0, QColor("#174780"))
        p.setPen(QPen(QColor("#174780"), max(1.0, s * 0.036)))
        p.setBrush(fg_grad)
        p.drawRoundedRect(front_rect, max(1.5, s * 0.075), max(1.5, s * 0.075))

        # Crisp white foreground portrait silhouette clipped to front card
        p.save()
        clip_fg = QPainterPath()
        clip_fg.addRoundedRect(front_rect.adjusted(1.0, 1.0, -1.0, -1.0), max(1.0, s * 0.06), max(1.0, s * 0.06))
        p.setClipPath(clip_fg)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawEllipse(QPointF(s * 0.51, s * 0.54), s * 0.095, s * 0.095)
        shoulders = QPainterPath()
        shoulders.addEllipse(QRectF(s * 0.34, s * 0.66, s * 0.34, s * 0.30))
        p.drawPath(shoulders)
        p.restore()

        # Crisp inner bevel gloss on front card
        p.setPen(QPen(QColor(255, 255, 255, 130), max(0.75, s * 0.025)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(
            front_rect.adjusted(s * 0.025, s * 0.025, -s * 0.025, -s * 0.025),
            max(1.0, s * 0.05),
            max(1.0, s * 0.05),
        )

        # 3. Golden directional key light orb + rays at top-right
        sx, sy = s * 0.77, s * 0.21
        halo = QRadialGradient(sx, sy, s * 0.24)
        halo.setColorAt(0.0, QColor(255, 226, 110, 180))
        halo.setColorAt(0.55, QColor(255, 193, 45, 75))
        halo.setColorAt(1.0, QColor(255, 180, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(sx, sy), s * 0.24, s * 0.24)

        ray_pen = QPen(QColor("#F59E0B"), max(1.0, s * 0.042), Qt.SolidLine, Qt.RoundCap)
        p.setPen(ray_pen)
        for angle_deg in (125.0, 150.0, 175.0):
            rad = math.radians(angle_deg)
            p.drawLine(
                QPointF(sx + math.cos(rad) * s * 0.135, sy + math.sin(rad) * s * 0.135),
                QPointF(sx + math.cos(rad) * s * 0.225, sy + math.sin(rad) * s * 0.225),
            )

        sun_grad = QRadialGradient(sx - s * 0.03, sy - s * 0.03, s * 0.15)
        sun_grad.setColorAt(0.0, QColor("#FFFCE0"))
        sun_grad.setColorAt(0.55, QColor("#FFCA3A"))
        sun_grad.setColorAt(1.0, QColor("#E07B00"))
        p.setPen(QPen(QColor("#B45309"), max(0.9, s * 0.032)))
        p.setBrush(sun_grad)
        p.drawEllipse(QPointF(sx, sy), s * 0.105, s * 0.105)

    elif kind == "save":
        p.setPen(QPen(QColor("#2B579A"), 1.2))
        p.setBrush(QColor("#4172B8"))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.28, s * 0.20, s * 0.44, s * 0.28))
        p.setBrush(QColor("#A0C4E8"))
        p.drawRect(QRectF(s * 0.30, s * 0.58, s * 0.40, s * 0.22))

    elif kind in ("revert_original", "revert"):
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.64), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EAF2FA"))
        p.drawRect(QRectF(s * 0.20, s * 0.24, s * 0.60, s * 0.52))
        p.setPen(QPen(QColor("#0078D7"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.arcMoveTo(QRectF(s * 0.24, s * 0.28, s * 0.52, s * 0.52), 40)
        path.arcTo(QRectF(s * 0.24, s * 0.28, s * 0.52, s * 0.52), 40, 160)
        p.drawPath(path)
        p.setBrush(QColor("#0078D7"))
        p.drawPolygon(QPolygonF([QPointF(s * 0.20, s * 0.48), QPointF(s * 0.38, s * 0.36), QPointF(s * 0.38, s * 0.60)]))

    elif kind == "view_file":
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.16, s * 0.76, s * 0.68), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5EA8E0"))
        p.drawRect(QRectF(s * 0.18, s * 0.22, s * 0.64, s * 0.56))
        p.setBrush(QColor("#3BA030"))
        p.drawChord(QRectF(s * 0.16, s * 0.44, s * 0.68, s * 0.42), 0, 180 * 16)
        p.setBrush(QColor("#F9C846"))
        p.drawEllipse(QPointF(s * 0.66, s * 0.36), s * 0.08, s * 0.08)

    elif kind == "make_copy":
        p.setPen(QPen(QColor("#7088A0"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.12, s * 0.62, s * 0.56), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.26, s * 0.62, s * 0.56), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#107C41"))
        p.drawEllipse(QPointF(s * 0.72, s * 0.72), s * 0.18, s * 0.18)
        p.setPen(QPen(QColor("#FFFFFF"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.62, s * 0.72), QPointF(s * 0.82, s * 0.72))
        p.drawLine(QPointF(s * 0.72, s * 0.62), QPointF(s * 0.72, s * 0.82))

    elif kind in ("close_file", "close_viewer"):
        p.setPen(QPen(QColor("#C42B1C"), 2.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.24, s * 0.24), QPointF(s * 0.76, s * 0.76))
        p.drawLine(QPointF(s * 0.76, s * 0.24), QPointF(s * 0.24, s * 0.76))

    elif kind == "crop":
        p.setPen(QPen(QColor("#2A5E8A"), 1.8))
        p.drawLine(QPointF(s * 0.26, s * 0.12), QPointF(s * 0.26, s * 0.74))
        p.drawLine(QPointF(s * 0.26, s * 0.74), QPointF(s * 0.88, s * 0.74))
        p.drawLine(QPointF(s * 0.12, s * 0.26), QPointF(s * 0.74, s * 0.26))
        p.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.74, s * 0.88))

    elif kind in ("options", "settings", "gear"):
        p.setPen(QPen(QColor("#244260"), 1.2))
        p.setBrush(QColor("#627D98"))
        center = QPointF(s * 0.5, s * 0.5)
        outer_r = s * 0.38
        inner_r = s * 0.28
        hole_r = s * 0.14
        num_teeth = 8
        cog_path = QPainterPath()
        for i in range(num_teeth * 2):
            angle = i * (math.pi / num_teeth)
            r = outer_r if (i % 2 == 0) else inner_r
            pt = QPointF(center.x() + r * math.cos(angle), center.y() + r * math.sin(angle))
            if i == 0:
                cog_path.moveTo(pt)
            else:
                cog_path.lineTo(pt)
        cog_path.closeSubpath()
        hole = QPainterPath()
        hole.addEllipse(center, hole_r, hole_r)
        p.drawPath(cog_path.subtracted(hole))

    elif kind in ("nav_back", "nav_forward"):
        grad = QLinearGradient(0, 0, 0, s)
        grad.setColorAt(0.0, QColor("#44A5F5"))
        grad.setColorAt(1.0, QColor("#0A68C2"))
        p.setPen(QPen(QColor("#0B4A8C"), 1.0))
        p.setBrush(grad)
        p.drawEllipse(QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
        p.setPen(QPen(QColor("#FFFFFF"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if kind == "nav_back":
            p.drawLine(QPointF(s * 0.58, s * 0.28), QPointF(s * 0.38, s * 0.50))
            p.drawLine(QPointF(s * 0.38, s * 0.50), QPointF(s * 0.58, s * 0.72))
        else:
            p.drawLine(QPointF(s * 0.42, s * 0.28), QPointF(s * 0.62, s * 0.50))
            p.drawLine(QPointF(s * 0.62, s * 0.50), QPointF(s * 0.42, s * 0.72))
        p.end()

        # Disabled pixmap
        dis_pix = QPixmap(size, size)
        dis_pix.fill(Qt.transparent)
        dp = QPainter(dis_pix)
        dp.setRenderHint(QPainter.Antialiasing, True)
        d_grad = QLinearGradient(0, 0, 0, s)
        d_grad.setColorAt(0.0, QColor("#E8EFF7"))
        d_grad.setColorAt(1.0, QColor("#D0DDEB"))
        dp.setPen(QPen(QColor("#B8CADB"), 1.0))
        dp.setBrush(d_grad)
        dp.drawEllipse(QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
        dp.setPen(QPen(QColor("#8FA5B8"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if kind == "nav_back":
            dp.drawLine(QPointF(s * 0.58, s * 0.28), QPointF(s * 0.38, s * 0.50))
            dp.drawLine(QPointF(s * 0.38, s * 0.50), QPointF(s * 0.58, s * 0.72))
        else:
            dp.drawLine(QPointF(s * 0.42, s * 0.28), QPointF(s * 0.62, s * 0.50))
            dp.drawLine(QPointF(s * 0.62, s * 0.50), QPointF(s * 0.42, s * 0.72))
        dp.end()

        icon = QIcon(pix)
        icon.addPixmap(dis_pix, QIcon.Disabled, QIcon.Off)
        icon.addPixmap(dis_pix, QIcon.Disabled, QIcon.On)
        _ICON_CACHE[key] = icon
        return icon

    elif kind in ("undo", "redo"):
        def _draw_undo_redo(painter: QPainter, col: QColor, is_undo: bool) -> None:
            painter.setRenderHint(QPainter.Antialiasing, True)
            stroke_w = max(1.9, s * 0.085)
            painter.setPen(QPen(col, stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            arc_r = QRectF(s * 0.22, s * 0.30, s * 0.56, s * 0.48)
            path = QPainterPath()
            if is_undo:
                # Classic curved Undo arrow: tail at bottom-right sweeping counter-clockwise up and left
                path.arcMoveTo(arc_r, -25)
                path.arcTo(arc_r, -25, 195)
                painter.drawPath(path)
                painter.setPen(QPen(col, 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.setBrush(col)
                # Crisp arrowhead pointing down-left at the left end of the arc
                tri = QPolygonF([
                    QPointF(s * 0.14, s * 0.52),
                    QPointF(s * 0.28, s * 0.31),
                    QPointF(s * 0.37, s * 0.52),
                ])
                painter.drawPolygon(tri)
            else:
                # Mirrored curved Redo arrow: tail at bottom-left sweeping clockwise up and right
                path.arcMoveTo(arc_r, 205)
                path.arcTo(arc_r, 205, -195)
                painter.drawPath(path)
                painter.setPen(QPen(col, 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.setBrush(col)
                tri = QPolygonF([
                    QPointF(s * 0.86, s * 0.52),
                    QPointF(s * 0.72, s * 0.31),
                    QPointF(s * 0.63, s * 0.52),
                ])
                painter.drawPolygon(tri)

        _draw_undo_redo(p, QColor("#1D5A92"), kind == "undo")
        p.end()

        dis_pix = QPixmap(size, size)
        dis_pix.fill(Qt.transparent)
        dp = QPainter(dis_pix)
        _draw_undo_redo(dp, QColor("#9EB4CA"), kind == "undo")
        dp.end()

        icon = QIcon(pix)
        icon.addPixmap(dis_pix, QIcon.Disabled, QIcon.Off)
        icon.addPixmap(dis_pix, QIcon.Disabled, QIcon.On)
        _ICON_CACHE[key] = icon
        return icon

    elif kind == "qat_menu":
        p.setPen(QPen(QColor("#2C4661"), 1.2, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QPointF(s * 0.15, s * 0.28), QPointF(s * 0.85, s * 0.28))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2C4661"))
        tri = QPolygonF([
            QPointF(s * 0.22, s * 0.44),
            QPointF(s * 0.78, s * 0.44),
            QPointF(s * 0.50, s * 0.74),
        ])
        p.drawPolygon(tri)

    elif kind == "select_all":
        p.setPen(QPen(QColor("#3B82C4"), 1.3, Qt.DashLine))
        p.setBrush(QColor("#F4F9FF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76), 2.2, 2.2)
        p.setPen(QPen(QColor("#16A34A"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.29, s * 0.52), QPointF(s * 0.44, s * 0.68))
        p.drawLine(QPointF(s * 0.44, s * 0.68), QPointF(s * 0.72, s * 0.32))

    elif kind == "deselect_all":
        # Empty rounded checkbox outline + subtle red/slate × badge in bottom-right
        p.setPen(QPen(QColor("#64748B"), max(1.4, s * 0.065)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.12, s * 0.68, s * 0.68), s * 0.10, s * 0.10)
        bx, by, br = s * 0.74, s * 0.74, s * 0.19
        p.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.045)))
        p.setBrush(QColor("#DC2626"))
        p.drawEllipse(QPointF(bx, by), br, br)
        arm = br * 0.44
        p.setPen(QPen(QColor("#FFFFFF"), max(1.3, s * 0.065), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(bx - arm, by - arm), QPointF(bx + arm, by + arm))
        p.drawLine(QPointF(bx + arm, by - arm), QPointF(bx - arm, by + arm))

    elif kind == "hide_imported":
        # Crisp blue/slate eye contour with bold diagonal slash across it
        eye = QPainterPath()
        eye.moveTo(s * 0.09, s * 0.50)
        eye.quadTo(s * 0.50, s * 0.14, s * 0.91, s * 0.50)
        eye.quadTo(s * 0.50, s * 0.86, s * 0.09, s * 0.50)
        eye.closeSubpath()
        p.setPen(QPen(QColor("#334155"), max(1.4, s * 0.062), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#EBF4FD"))
        p.drawPath(eye)
        # Iris / pupil
        p.setPen(QPen(QColor("#1E40AF"), max(1.0, s * 0.045)))
        p.setBrush(QColor("#3B82F6"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.50), s * 0.145, s * 0.145)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(s * 0.46, s * 0.46), s * 0.045, s * 0.045)
        # Bold diagonal slash with light halo for readability at 16px and 32px
        p.setPen(QPen(QColor("#FFFFFF"), max(3.0, s * 0.135), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.82, s * 0.18))
        p.setPen(QPen(QColor("#DC2626"), max(1.7, s * 0.075), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.82, s * 0.18))

    elif kind == "cut":
        p.setPen(QPen(QColor("#45729F"), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(QPointF(s * 0.32, s * 0.72), s * 0.13, s * 0.13)
        p.drawEllipse(QPointF(s * 0.68, s * 0.72), s * 0.13, s * 0.13)
        p.drawLine(QPointF(s * 0.38, s * 0.62), QPointF(s * 0.70, s * 0.20))
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.30, s * 0.20))
        p.setBrush(QColor("#2B7CD6"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.43), s * 0.04, s * 0.04)

    elif kind == "copy":
        p.setPen(QPen(QColor("#45729F"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.12, s * 0.56, s * 0.60), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.28, s * 0.56, s * 0.60), 1.5, 1.5)

    elif kind == "export_html_story":
        # Glossy Aero browser/story card with play triangle and </> HTML badge
        p.setPen(QPen(QColor("#35618C"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.72, s * 0.62), 2.0, 2.0)
        hdr_grad = QLinearGradient(0, s * 0.14, 0, s * 0.30)
        hdr_grad.setColorAt(0.0, QColor("#5BA4F2"))
        hdr_grad.setColorAt(1.0, QColor("#1D64B8"))
        p.setPen(Qt.NoPen)
        p.setBrush(hdr_grad)
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.72, s * 0.16), 2.0, 2.0)
        p.drawRect(QRectF(s * 0.10, s * 0.22, s * 0.72, s * 0.08))
        p.setBrush(QColor("#FFFFFF"))
        dr = max(0.8, s * 0.026)
        for dx in (0.19, 0.27, 0.35):
            p.drawEllipse(QPointF(s * dx, s * 0.22), dr, dr)
        play_grad = QLinearGradient(s * 0.38, s * 0.38, s * 0.58, s * 0.62)
        play_grad.setColorAt(0.0, QColor("#FB7185"))
        play_grad.setColorAt(1.0, QColor("#E11D64"))
        p.setBrush(play_grad)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.38, s * 0.39),
            QPointF(s * 0.38, s * 0.63),
            QPointF(s * 0.58, s * 0.51),
        ]))
        badge_grad = QLinearGradient(0, s * 0.60, 0, s * 0.88)
        badge_grad.setColorAt(0.0, QColor("#2563EB"))
        badge_grad.setColorAt(1.0, QColor("#1E40AF"))
        p.setPen(QPen(QColor("#FFFFFF"), 1.1))
        p.setBrush(badge_grad)
        p.drawRoundedRect(QRectF(s * 0.46, s * 0.60, s * 0.46, s * 0.28), 2.0, 2.0)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.1, s * 0.055), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.60, s * 0.68), QPointF(s * 0.53, s * 0.74))
        p.drawLine(QPointF(s * 0.53, s * 0.74), QPointF(s * 0.60, s * 0.80))
        p.drawLine(QPointF(s * 0.71, s * 0.66), QPointF(s * 0.67, s * 0.82))
        p.drawLine(QPointF(s * 0.78, s * 0.68), QPointF(s * 0.85, s * 0.74))
        p.drawLine(QPointF(s * 0.85, s * 0.74), QPointF(s * 0.78, s * 0.80))

    elif kind == "export_all_slides":
        # Stacked photo slides with clean export arrow badge
        p.setPen(QPen(QColor("#6B8EAD"), 1.0))
        p.setBrush(QColor("#EBF4FD"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.12, s * 0.62, s * 0.48), 2.0, 2.0)
        p.setPen(QPen(QColor("#35618C"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.22, s * 0.64, s * 0.50), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5BA4F2"))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.28, s * 0.52, s * 0.22), 1.0, 1.0)
        p.setBrush(QColor("#107C41"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.30, s * 0.66),
            QPointF(s * 0.42, s * 0.48),
            QPointF(s * 0.56, s * 0.66),
        ]))
        # Export arrow pill at bottom-right
        p.setPen(QPen(QColor("#1D64B8"), 1.1))
        p.setBrush(QColor("#0078D4"))
        p.drawEllipse(QPointF(s * 0.78, s * 0.76), s * 0.17, s * 0.17)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.3, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.70, s * 0.76), QPointF(s * 0.85, s * 0.76))
        p.drawLine(QPointF(s * 0.79, s * 0.69), QPointF(s * 0.86, s * 0.76))
        p.drawLine(QPointF(s * 0.79, s * 0.83), QPointF(s * 0.86, s * 0.76))

    elif kind == "save_smart_album":
        # Gold Smart Album star with a crisp '+' badge in the bottom-right corner
        import math as _math
        cx, cy, r_out, r_in = s * 0.44, s * 0.46, s * 0.36, s * 0.16
        star_pts = []
        for k in range(10):
            ang = -_math.pi / 2 + k * (_math.pi / 5)
            rad = r_out if k % 2 == 0 else r_in
            star_pts.append(QPointF(cx + rad * _math.cos(ang), cy + rad * _math.sin(ang)))
        star_grad = QLinearGradient(0, s * 0.10, 0, s * 0.82)
        star_grad.setColorAt(0.0, QColor("#FDE047"))
        star_grad.setColorAt(1.0, QColor("#F59E0B"))
        p.setPen(QPen(QColor("#B45309"), 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(star_grad)
        p.drawPolygon(QPolygonF(star_pts))
        # Crisp '+' badge at bottom-right
        bx, by, br = s * 0.74, s * 0.74, s * 0.21
        p.setPen(QPen(QColor("#FFFFFF"), 1.2))
        p.setBrush(QColor("#16A34A"))
        p.drawEllipse(QPointF(bx, by), br, br)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.4, s * 0.09), Qt.SolidLine, Qt.RoundCap))
        arm = br * 0.52
        p.drawLine(QPointF(bx - arm, by), QPointF(bx + arm, by))
        p.drawLine(QPointF(bx, by - arm), QPointF(bx, by + arm))

    elif kind in ("save_highlights_album", "albums"):
        # Photo album cover with spine and golden highlight star
        p.setPen(QPen(QColor("#2F5A84"), 1.0))
        alb_grad = QLinearGradient(0, s * 0.14, 0, s * 0.86)
        alb_grad.setColorAt(0.0, QColor("#67ADF5"))
        alb_grad.setColorAt(1.0, QColor("#256EC2"))
        p.setBrush(alb_grad)
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.14, s * 0.68, s * 0.72), 2.5, 2.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1B4978"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.14, s * 0.13, s * 0.72), 1.5, 1.5)
        # Inner photo frame
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.24, s * 0.38, s * 0.30), 1.2, 1.2)
        p.setBrush(QColor("#93C5FD"))
        p.drawRect(QRectF(s * 0.37, s * 0.27, s * 0.32, s * 0.24))
        # Golden star badge at bottom-right
        cx, cy, r_out, r_in = s * 0.75, s * 0.73, s * 0.19, s * 0.085
        star_pts = []
        import math as _math
        for k in range(10):
            ang = -_math.pi / 2 + k * (_math.pi / 5)
            rad = r_out if k % 2 == 0 else r_in
            star_pts.append(QPointF(cx + rad * _math.cos(ang), cy + rad * _math.sin(ang)))
        p.setPen(QPen(QColor("#B45309"), 0.9))
        p.setBrush(QColor("#FBBF24"))
        p.drawPolygon(QPolygonF(star_pts))

    elif kind == "paste":
        p.setPen(QPen(QColor("#8A6828"), 1.0))
        p.setBrush(QColor("#C99A46"))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.70), 2.0, 2.0)
        p.setPen(QPen(QColor("#45729F"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.32, s * 0.48, s * 0.52), 1.5, 1.5)
        p.setBrush(QColor("#C0C0C0"))
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.14, s * 0.28, s * 0.14), 1.5, 1.5)

    elif kind == "help":
        p.setPen(QPen(QColor("#246BB2"), 1.0))
        p.setBrush(QColor("#2B7CD6"))
        p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76))
        p.setPen(QPen(QColor("#FFFFFF"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.setFont(QFont("Segoe UI", int(s * 0.52), QFont.Bold))
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "?")

    elif kind in ("gallery", "wlpg_app", "photo_gallery"):
        # Overlapping orange & cyan photo cards
        # Back photo (orange)
        p.setPen(QPen(QColor("#D96B14"), 1.0))
        p.setBrush(QColor("#F58220"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.12, s * 0.58, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.14, s * 0.16, s * 0.50, s * 0.40))
        p.setBrush(QColor("#E87010"))
        p.drawEllipse(QPointF(s * 0.46, s * 0.28), s * 0.08, s * 0.08)

        # Front photo (cyan/blue)
        p.setPen(QPen(QColor("#1A6FA8"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.32, s * 0.30, s * 0.58, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#2D9BE8"))
        p.drawRect(QRectF(s * 0.36, s * 0.34, s * 0.50, s * 0.38))
        p.setBrush(QColor("#F5C538"))
        p.drawEllipse(QPointF(s * 0.48, s * 0.44), s * 0.07, s * 0.07)
        p.setBrush(QColor("#4EA632"))
        p.drawChord(QRectF(s * 0.36, s * 0.50, s * 0.50, s * 0.38), 0, 180 * 16)

    elif kind in ("duplicates", "find_duplicates"):
        # Twin overlapping photos with matching landscape elements and comparison badge
        # Back photo card
        p.setPen(QPen(QColor("#7A96B2"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.12, s * 0.56, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#6BA3D6"))
        p.drawRect(QRectF(s * 0.14, s * 0.16, s * 0.48, s * 0.40))
        p.setBrush(QColor("#F5C538"))
        p.drawEllipse(QPointF(s * 0.46, s * 0.28), s * 0.06, s * 0.06)

        # Front photo card (identical twin with vibrant Aero blue border)
        p.setPen(QPen(QColor("#2468A8"), 1.1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.30, s * 0.56, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#389BE8"))
        p.drawRect(QRectF(s * 0.38, s * 0.34, s * 0.48, s * 0.40))
        p.setBrush(QColor("#F5C538"))
        p.drawEllipse(QPointF(s * 0.70, s * 0.46), s * 0.06, s * 0.06)
        p.setBrush(QColor("#4EA632"))
        p.drawChord(QRectF(s * 0.38, s * 0.52, s * 0.48, s * 0.38), 0, 180 * 16)

        # Subtle twin match indicator badge in bottom-left
        p.setPen(QPen(QColor("#15803D"), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.12, s * 0.76), QPointF(s * 0.28, s * 0.76))
        p.drawLine(QPointF(s * 0.12, s * 0.83), QPointF(s * 0.28, s * 0.83))


    elif kind in ("rename", "rename_file", "rename_photo"):
        # Document sheet
        doc_pen = QPen(QColor("#7A96B2"), 1.0)
        p.setPen(doc_pen)
        p.setBrush(QColor("#FFFFFF"))
        path = QPainterPath()
        path.moveTo(s * 0.16, s * 0.12)
        path.lineTo(s * 0.54, s * 0.12)
        path.lineTo(s * 0.70, s * 0.28)
        path.lineTo(s * 0.70, s * 0.86)
        path.lineTo(s * 0.16, s * 0.86)
        path.closeSubpath()
        p.drawPath(path)
        flap = QPainterPath()
        flap.moveTo(s * 0.54, s * 0.12)
        flap.lineTo(s * 0.54, s * 0.28)
        flap.lineTo(s * 0.70, s * 0.28)
        p.setBrush(QColor("#D6E6F5"))
        p.drawPath(flap)
        p.setPen(QPen(QColor("#A0B8D0"), 1.0))
        p.drawLine(QPointF(s * 0.24, s * 0.40), QPointF(s * 0.62, s * 0.40))
        p.drawLine(QPointF(s * 0.24, s * 0.54), QPointF(s * 0.52, s * 0.54))
        p.save()
        p.translate(s * 0.60, s * 0.65)
        p.rotate(-45)
        p.setPen(QPen(QColor("#B87700"), 1.0))
        p.setBrush(QColor("#F5B82E"))
        p.drawRect(QRectF(-s * 0.08, -s * 0.32, s * 0.16, s * 0.36))
        wood = QPainterPath()
        wood.moveTo(-s * 0.08, s * 0.04)
        wood.lineTo(s * 0.08, s * 0.04)
        wood.lineTo(0, s * 0.18)
        wood.closeSubpath()
        p.setPen(QPen(QColor("#C89B65"), 1.0))
        p.setBrush(QColor("#F5D7B5"))
        p.drawPath(wood)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2C2C2C"))
        ptip = QPainterPath()
        ptip.moveTo(-s * 0.03, s * 0.12)
        ptip.lineTo(s * 0.03, s * 0.12)
        ptip.lineTo(0, s * 0.18)
        ptip.closeSubpath()
        p.drawPath(ptip)
        p.restore()

    elif kind in ("resize", "resize_photo"):
        p.setPen(QPen(QColor("#246BB2"), 1.0))
        p.setBrush(QColor("#E8F3FD"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.12, s * 0.56, s * 0.56), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F5C538"))
        p.drawEllipse(QPointF(s * 0.24, s * 0.26), s * 0.06, s * 0.06)
        p.setBrush(QColor("#4EA632"))
        mount = QPainterPath()
        mount.moveTo(s * 0.12, s * 0.66)
        mount.lineTo(s * 0.32, s * 0.40)
        mount.lineTo(s * 0.48, s * 0.56)
        mount.lineTo(s * 0.64, s * 0.38)
        mount.lineTo(s * 0.64, s * 0.66)
        mount.closeSubpath()
        p.drawPath(mount)
        arr_pen = QPen(QColor("#D9530F"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(arr_pen)
        p.drawLine(QPointF(s * 0.52, s * 0.52), QPointF(s * 0.88, s * 0.88))
        p.drawLine(QPointF(s * 0.88, s * 0.68), QPointF(s * 0.88, s * 0.88))
        p.drawLine(QPointF(s * 0.68, s * 0.88), QPointF(s * 0.88, s * 0.88))
        p.drawLine(QPointF(s * 0.52, s * 0.72), QPointF(s * 0.52, s * 0.52))
        p.drawLine(QPointF(s * 0.72, s * 0.52), QPointF(s * 0.52, s * 0.52))

    elif kind in ("rated_higher", "arrow_up"):
        p.setPen(QPen(QColor("#246BB2"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.50, s * 0.22), QPointF(s * 0.50, s * 0.78))
        p.drawLine(QPointF(s * 0.24, s * 0.46), QPointF(s * 0.50, s * 0.20))
        p.drawLine(QPointF(s * 0.76, s * 0.46), QPointF(s * 0.50, s * 0.20))

    elif kind in ("rated_lower", "arrow_down"):
        p.setPen(QPen(QColor("#246BB2"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.50, s * 0.22), QPointF(s * 0.50, s * 0.78))
        p.drawLine(QPointF(s * 0.24, s * 0.54), QPointF(s * 0.50, s * 0.80))
        p.drawLine(QPointF(s * 0.76, s * 0.54), QPointF(s * 0.50, s * 0.80))

    elif kind in ("rated_only", "equals"):
        p.setPen(QPen(QColor("#246BB2"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.20, s * 0.38), QPointF(s * 0.80, s * 0.38))
        p.drawLine(QPointF(s * 0.20, s * 0.62), QPointF(s * 0.80, s * 0.62))

    elif kind in ("boolean_and", "plus", "add"):
        p.setPen(QPen(QColor("#246BB2"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.50, s * 0.18), QPointF(s * 0.50, s * 0.82))
        p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.82, s * 0.50))

    elif kind in ("minus", "subtract"):
        p.setPen(QPen(QColor("#C9302C"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.82, s * 0.50))

    elif kind in ("eyedropper", "pipette", "color_picker"):
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-45)
        # Bulb at top
        p.setPen(QPen(QColor("#244E78"), 1.1))
        p.setBrush(QColor("#357EBD"))
        p.drawRoundedRect(QRectF(-s * 0.14, -s * 0.44, s * 0.28, s * 0.22), 2.0, 2.0)
        # Pipette glass tube
        p.setBrush(QColor(240, 246, 255, 220))
        p.drawRect(QRectF(-s * 0.08, -s * 0.22, s * 0.16, s * 0.38))
        # Color fluid inside glass
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#E81123"))
        p.drawRect(QRectF(-s * 0.06, -s * 0.06, s * 0.12, s * 0.22))
        # Pipette tapered tip
        p.setPen(QPen(QColor("#244E78"), 1.0))
        p.setBrush(QColor(240, 246, 255, 220))
        tip = QPolygonF([
            QPointF(-s * 0.08, s * 0.16),
            QPointF(s * 0.08, s * 0.16),
            QPointF(s * 0.03, s * 0.38),
            QPointF(-s * 0.03, s * 0.38),
        ])
        p.drawPolygon(tip)
        p.restore()
        # Liquid droplet at tip
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D7"))
        p.drawEllipse(QPointF(s * 0.18, s * 0.80), s * 0.07, s * 0.07)

    elif kind in ("brush", "paint_brush"):
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-45)
        # Handle
        p.setPen(QPen(QColor("#8C5A20"), 1.0))
        p.setBrush(QColor("#C68430"))
        p.drawRoundedRect(QRectF(-s * 0.06, -s * 0.44, s * 0.12, s * 0.42), 1.0, 1.0)
        # Ferrule
        p.setPen(QPen(QColor("#6A7885"), 1.0))
        p.setBrush(QColor("#CCD5DE"))
        p.drawRect(QRectF(-s * 0.09, -s * 0.02, s * 0.18, s * 0.16))
        # Bristles
        p.setPen(QPen(QColor("#1A5890"), 1.0))
        p.setBrush(QColor("#2B8EE8"))
        bristles = QPolygonF([
            QPointF(-s * 0.09, s * 0.14),
            QPointF(s * 0.09, s * 0.14),
            QPointF(s * 0.05, s * 0.38),
            QPointF(-s * 0.05, s * 0.38),
        ])
        p.drawPolygon(bristles)
        p.restore()

    elif kind in ("eraser",):
        p.save()
        p.translate(s * 0.5, s * 0.5)
        p.rotate(-35)
        p.setPen(QPen(QColor("#B24040"), 1.0))
        p.setBrush(QColor("#FF7A7A"))
        p.drawRoundedRect(QRectF(-s * 0.16, -s * 0.36, s * 0.32, s * 0.40), 2.0, 2.0)
        p.setPen(QPen(QColor("#6A7A8A"), 1.0))
        p.setBrush(QColor("#E8EDF2"))
        p.drawRoundedRect(QRectF(-s * 0.16, s * 0.04, s * 0.32, s * 0.32), 2.0, 2.0)
        p.restore()

    elif kind in ("compare", "split_view", "before_after"):
        p.setPen(QPen(QColor("#35618C"), 1.1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.16, s * 0.80, s * 0.68), 2.0, 2.0)
        p.setClipRect(QRectF(s * 0.10, s * 0.16, s * 0.40, s * 0.68))
        p.setBrush(QColor("#A0AAB5"))
        p.drawRect(QRectF(s * 0.10, s * 0.16, s * 0.40, s * 0.68))
        p.setClipping(False)
        p.setClipRect(QRectF(s * 0.50, s * 0.16, s * 0.40, s * 0.68))
        p.setBrush(QColor("#3A96E8"))
        p.drawRect(QRectF(s * 0.50, s * 0.16, s * 0.40, s * 0.68))
        p.setClipping(False)
        p.setPen(QPen(QColor("#1A3A60"), 1.5))
        p.drawLine(QPointF(s * 0.50, s * 0.12), QPointF(s * 0.50, s * 0.88))

    elif kind in ("boolean_or", "slash"):
        p.setPen(QPen(QColor("#246BB2"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.25, s * 0.80), QPointF(s * 0.75, s * 0.20))

    elif kind == "print":
        # Classic Aero Printer icon
        p.setPen(QPen(QColor("#406892"), 1.0))
        # Top paper feeder sheet
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.12, s * 0.44, s * 0.35), 1.0, 1.0)
        # Printer body
        p.setBrush(QColor("#E8F1FC"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.36, s * 0.72, s * 0.42), 2.5, 2.5)
        # Output slot
        p.setBrush(QColor("#244268"))
        p.drawRect(QRectF(s * 0.24, s * 0.60, s * 0.52, s * 0.12))
        # Paper coming out
        p.setBrush(QColor("#FFFFFF"))
        p.drawRect(QRectF(s * 0.28, s * 0.64, s * 0.44, s * 0.24))
        # Blue status LED
        p.setBrush(QColor("#3399FF"))
        p.drawEllipse(QRectF(s * 0.72, s * 0.44, s * 0.08, s * 0.08))

    elif kind in ("panoramic", "panorama"):
        # Panoramic Wide-Angle 3-Panel Ribbon Icon
        p.setPen(QPen(QColor("#24568C"), 1.0))
        p.setBrush(QColor("#CCE5FF"))
        p.drawRoundedRect(QRectF(s * 0.06, s * 0.25, s * 0.88, s * 0.50), 2.0, 2.0)
        p.setPen(QPen(QColor("#3A7CBD"), 1.0, Qt.DashLine))
        p.drawLine(QPointF(s * 0.35, s * 0.25), QPointF(s * 0.35, s * 0.75))
        p.drawLine(QPointF(s * 0.65, s * 0.25), QPointF(s * 0.65, s * 0.75))
        # Sun & mountains
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFAE19"))
        p.drawEllipse(QRectF(s * 0.72, s * 0.32, s * 0.14, s * 0.14))
        p.setBrush(QColor("#2A8F4A"))
        poly = [QPointF(s * 0.12, s * 0.75), QPointF(s * 0.38, s * 0.45), QPointF(s * 0.62, s * 0.75)]
        p.drawPolygon(poly)

    elif kind in ("collage", "auto_collage"):
        # Multi-frame collage icon
        p.setPen(QPen(QColor("#3C648F"), 1.0))
        p.setBrush(QColor("#D6E8FC"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.36, s * 0.34), 1.5, 1.5)
        p.setBrush(QColor("#EAF4FE"))
        p.drawRoundedRect(QRectF(s * 0.52, s * 0.14, s * 0.38, s * 0.42), 1.5, 1.5)
        p.setBrush(QColor("#BEDBFA"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.54, s * 0.38, s * 0.34), 1.5, 1.5)
        p.setBrush(QColor("#D6E8FC"))
        p.drawRoundedRect(QRectF(s * 0.54, s * 0.62, s * 0.36, s * 0.26), 1.5, 1.5)

    elif kind in ("photo_fuse", "fuse"):
        # Dual-frame face fuse icon with sparkle / swap arrow
        p.setPen(QPen(QColor("#35618C"), 1.0))
        p.setBrush(QColor("#E2EEFC"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.18, s * 0.45, s * 0.58), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.42, s * 0.26, s * 0.48, s * 0.60), 2.0, 2.0)
        # Face silhouette inside front card
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2572C4"))
        p.drawEllipse(QRectF(s * 0.58, s * 0.38, s * 0.16, s * 0.18))
        p.drawChord(QRectF(s * 0.50, s * 0.60, s * 0.32, s * 0.22), 0, 180 * 16)
        # Magic sparkle star
        p.setPen(QPen(QColor("#FF9900"), 1.5))
        p.drawLine(QPointF(s * 0.28, s * 0.10), QPointF(s * 0.28, s * 0.26))
        p.drawLine(QPointF(s * 0.20, s * 0.18), QPointF(s * 0.36, s * 0.18))

    elif kind == "year_in_review":
        # Calendar / story card with blue Aero header and golden sparkle star
        card_rect = QRectF(s * 0.10, s * 0.16, s * 0.72, s * 0.72)
        p.setPen(QPen(QColor("#35618C"), 1.0))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(card_rect, 2.2, 2.2)
        hdr_grad = QLinearGradient(0, s * 0.16, 0, s * 0.36)
        hdr_grad.setColorAt(0.0, QColor("#5BA4F2"))
        hdr_grad.setColorAt(1.0, QColor("#1D64B8"))
        p.setPen(Qt.NoPen)
        p.setBrush(hdr_grad)
        p.drawRoundedRect(QRectF(s * 0.11, s * 0.17, s * 0.70, s * 0.20), 1.8, 1.8)
        # Mini story photo blocks inside card
        p.setBrush(QColor("#DBEAFE"))
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.44, s * 0.28, s * 0.32), 1.2, 1.2)
        p.setBrush(QColor("#BFDBFE"))
        p.drawRoundedRect(QRectF(s * 0.50, s * 0.44, s * 0.24, s * 0.14), 1.0, 1.0)
        p.setBrush(QColor("#93C5FD"))
        p.drawRoundedRect(QRectF(s * 0.50, s * 0.62, s * 0.24, s * 0.14), 1.0, 1.0)
        # Golden sparkle accent at top-right
        cx, cy = s * 0.80, s * 0.24
        p.setPen(QPen(QColor("#D97706"), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx, cy - s * 0.14), QPointF(cx, cy + s * 0.14))
        p.drawLine(QPointF(cx - s * 0.14, cy), QPointF(cx + s * 0.14, cy))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FBBF24"))
        p.drawEllipse(QPointF(cx, cy), s * 0.055, s * 0.055)

    elif kind == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D4"))
        triangle = QPolygonF([
            QPointF(s * 0.25, s * 0.18),
            QPointF(s * 0.82, s * 0.50),
            QPointF(s * 0.25, s * 0.82),
        ])
        p.drawPolygon(triangle)

    elif kind == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D4"))
        p.drawRoundedRect(QRectF(s * 0.22, s * 0.20, s * 0.22, s * 0.60), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.56, s * 0.20, s * 0.22, s * 0.60), 1.5, 1.5)

    elif kind == "stop":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D4"))
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), 2.0, 2.0)

    elif kind in ("volume", "volume_low"):
        p.setPen(QPen(QColor("#0078D4"), 1.2))
        p.setBrush(QColor("#0078D4"))
        horn = QPolygonF([
            QPointF(s * 0.15, s * 0.35),
            QPointF(s * 0.32, s * 0.35),
            QPointF(s * 0.55, s * 0.15),
            QPointF(s * 0.55, s * 0.85),
            QPointF(s * 0.32, s * 0.65),
            QPointF(s * 0.15, s * 0.65),
        ])
        p.drawPolygon(horn)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * 0.58, s * 0.32, s * 0.26, s * 0.36), -50 * 16, 100 * 16)
        if kind == "volume":
            p.drawArc(QRectF(s * 0.58, s * 0.20, s * 0.38, s * 0.60), -60 * 16, 120 * 16)

    elif kind == "volume_mute":
        p.setPen(QPen(QColor("#777777"), 1.2))
        p.setBrush(QColor("#777777"))
        horn = QPolygonF([
            QPointF(s * 0.15, s * 0.35),
            QPointF(s * 0.32, s * 0.35),
            QPointF(s * 0.55, s * 0.15),
            QPointF(s * 0.55, s * 0.85),
            QPointF(s * 0.32, s * 0.65),
            QPointF(s * 0.15, s * 0.65),
        ])
        p.drawPolygon(horn)
        # Red/grey diagonal mute slash
        p.setPen(QPen(QColor("#C0392B"), 1.5))
        p.drawLine(QPointF(s * 0.62, s * 0.35), QPointF(s * 0.85, s * 0.65))
        p.drawLine(QPointF(s * 0.85, s * 0.35), QPointF(s * 0.62, s * 0.65))

    elif kind in ("shuffle", "random", "reorder"):
        p.setPen(QPen(QColor("#2468A8"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        # Top branch crossing down
        p.drawLine(QPointF(s * 0.16, s * 0.32), QPointF(s * 0.38, s * 0.32))
        p.drawLine(QPointF(s * 0.38, s * 0.32), QPointF(s * 0.64, s * 0.68))
        p.drawLine(QPointF(s * 0.64, s * 0.68), QPointF(s * 0.82, s * 0.68))
        # Bottom branch crossing up
        p.drawLine(QPointF(s * 0.16, s * 0.68), QPointF(s * 0.38, s * 0.68))
        p.drawLine(QPointF(s * 0.38, s * 0.68), QPointF(s * 0.64, s * 0.32))
        p.drawLine(QPointF(s * 0.64, s * 0.32), QPointF(s * 0.82, s * 0.32))
        # Arrow heads
        p.setBrush(QColor("#2468A8"))
        top_arrow = QPolygonF([QPointF(s * 0.84, s * 0.32), QPointF(s * 0.66, s * 0.20), QPointF(s * 0.66, s * 0.44)])
        bot_arrow = QPolygonF([QPointF(s * 0.84, s * 0.68), QPointF(s * 0.66, s * 0.56), QPointF(s * 0.66, s * 0.80)])
        p.drawPolygon(top_arrow)
        p.drawPolygon(bot_arrow)

    elif kind == "map_light":
        # Minimal folded light map sheet with crisp creases and azure pin
        for idx, (x0, x1, top_c, bot_c) in enumerate((
            (0.10, 0.36, "#F8FBFF", "#E6EFF9"),
            (0.36, 0.64, "#EDF4FC", "#DAE8F7"),
            (0.64, 0.90, "#F8FBFF", "#E6EFF9"),
        )):
            y_off = 0.04 if idx == 1 else 0.0
            poly = QPolygonF([
                QPointF(s * x0, s * (0.20 + (0.04 if idx == 2 else 0.0))),
                QPointF(s * x1, s * (0.20 + y_off)),
                QPointF(s * x1, s * (0.80 + y_off)),
                QPointF(s * x0, s * (0.80 + (0.04 if idx == 2 else 0.0))),
            ])
            grad = QLinearGradient(0, s * 0.2, 0, s * 0.84)
            grad.setColorAt(0.0, QColor(top_c))
            grad.setColorAt(1.0, QColor(bot_c))
            p.setPen(QPen(QColor("#8AA8C7"), 1.1))
            p.setBrush(grad)
            p.drawPolygon(poly)
        p.setPen(QPen(QColor("#78A9DA"), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.16, s * 0.56), QPointF(s * 0.84, s * 0.44))
        p.drawLine(QPointF(s * 0.44, s * 0.28), QPointF(s * 0.56, s * 0.76))
        # Subtle pin marker
        p.setPen(QPen(QColor("#FFFFFF"), 1.2))
        p.setBrush(QColor("#0078D4"))
        p.drawEllipse(QPointF(s * 0.62, s * 0.42), s * 0.10, s * 0.10)

    elif kind == "map_street":
        # Richly colored OpenStreetMap-style folded road map with parks, river & crimson pin
        panels = (
            (0.10, 0.36, "#FFF7E6"),
            (0.36, 0.64, "#E9F5E3"),
            (0.64, 0.90, "#FFF9EE"),
        )
        for idx, (x0, x1, fill_c) in enumerate(panels):
            y_top_l = 0.18 if idx != 2 else 0.23
            y_top_r = 0.23 if idx == 0 else (0.18 if idx == 2 else 0.23)
            y_bot_l = y_top_l + 0.60
            y_bot_r = y_top_r + 0.60
            poly = QPolygonF([
                QPointF(s * x0, s * y_top_l),
                QPointF(s * x1, s * y_top_r),
                QPointF(s * x1, s * y_bot_r),
                QPointF(s * x0, s * y_bot_l),
            ])
            p.setPen(QPen(QColor("#6E8E72"), 1.1))
            p.setBrush(QColor(fill_c))
            p.drawPolygon(poly)
        # River ribbon & arterial road
        p.setPen(QPen(QColor("#4EA3E3"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.16, s * 0.66), QPointF(s * 0.84, s * 0.34))
        p.setPen(QPen(QColor("#E69F22"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.20, s * 0.36), QPointF(s * 0.80, s * 0.68))
        # Coral map pin
        p.setPen(QPen(QColor("#8B1E14"), 1.0))
        p.setBrush(QColor("#E03E2D"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.42), s * 0.11, s * 0.11)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(s * 0.50, s * 0.42), s * 0.04, s * 0.04)

    elif kind == "map_satellite":
        # Satellite imagery globe tile + orbiting solar-winged satellite
        p.setPen(QPen(QColor("#1B4D7A"), 1.2))
        earth_grad = QLinearGradient(s * 0.15, s * 0.20, s * 0.85, s * 0.88)
        earth_grad.setColorAt(0.0, QColor("#1D5FA7"))
        earth_grad.setColorAt(1.0, QColor("#0E3868"))
        p.setBrush(earth_grad)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.24, s * 0.64, s * 0.64), 4.0, 4.0)
        # Aerial land imagery patches
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4F9D58"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.16, s * 0.42),
            QPointF(s * 0.40, s * 0.32),
            QPointF(s * 0.48, s * 0.52),
            QPointF(s * 0.28, s * 0.72),
            QPointF(s * 0.16, s * 0.60),
        ]))
        p.setBrush(QColor("#82B366"))
        p.drawEllipse(QRectF(s * 0.46, s * 0.56, s * 0.24, s * 0.22))
        # Orbiting satellite in upper-right
        p.setPen(QPen(QColor("#2C3E50"), 1.1))
        p.setBrush(QColor("#4DA3FF"))
        p.drawRect(QRectF(s * 0.56, s * 0.12, s * 0.12, s * 0.16))
        p.drawRect(QRectF(s * 0.78, s * 0.22, s * 0.14, s * 0.12))
        p.setBrush(QColor("#DCE4EC"))
        p.drawRect(QRectF(s * 0.66, s * 0.16, s * 0.14, s * 0.14))

    elif kind == "map_dark":
        for idx, (x0, x1, top_c, bot_c) in enumerate((
            (0.10, 0.36, "#2A303C", "#1E222B"),
            (0.36, 0.64, "#232834", "#181C24"),
            (0.64, 0.90, "#2A303C", "#1E222B"),
        )):
            y_off = 0.04 if idx == 1 else 0.0
            poly = QPolygonF([
                QPointF(s * x0, s * (0.20 + (0.04 if idx == 2 else 0.0))),
                QPointF(s * x1, s * (0.20 + y_off)),
                QPointF(s * x1, s * (0.80 + y_off)),
                QPointF(s * x0, s * (0.80 + (0.04 if idx == 2 else 0.0))),
            ])
            grad = QLinearGradient(0, s * 0.2, 0, s * 0.84)
            grad.setColorAt(0.0, QColor(top_c))
            grad.setColorAt(1.0, QColor(bot_c))
            p.setPen(QPen(QColor("#4B5565"), 1.1))
            p.setBrush(grad)
            p.drawPolygon(poly)
        p.setPen(QPen(QColor("#4B6484"), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.16, s * 0.56), QPointF(s * 0.84, s * 0.44))
        p.drawLine(QPointF(s * 0.44, s * 0.28), QPointF(s * 0.56, s * 0.76))
        p.setPen(QPen(QColor("#161A20"), 1.2))
        p.setBrush(QColor("#60A5FA"))
        p.drawEllipse(QPointF(s * 0.62, s * 0.42), s * 0.10, s * 0.10)

    elif kind == "view_area_grid":
        # 2x2 photo thumbnail grid with a crisp geotag accent
        p.setPen(QPen(QColor("#2B6CB0"), 1.1))
        for rx, ry, fc in (
            (0.16, 0.18, "#89C4F4"),
            (0.54, 0.18, "#6BB3EB"),
            (0.16, 0.54, "#6BB3EB"),
            (0.54, 0.54, "#4C9ED9"),
        ):
            p.setBrush(QColor(fc))
            p.drawRoundedRect(QRectF(s * rx, s * ry, s * 0.30, s * 0.30), 2.0, 2.0)

    elif kind == "sort":
        # Up / down Aero sort arrows
        p.setPen(QPen(QColor("#1E63B5"), max(1.5, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.34, s * 0.78), QPointF(s * 0.34, s * 0.22))
        p.drawLine(QPointF(s * 0.20, s * 0.36), QPointF(s * 0.34, s * 0.22))
        p.drawLine(QPointF(s * 0.48, s * 0.36), QPointF(s * 0.34, s * 0.22))
        p.setPen(QPen(QColor("#2F80ED"), max(1.5, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(s * 0.68, s * 0.22), QPointF(s * 0.68, s * 0.78))
        p.drawLine(QPointF(s * 0.54, s * 0.64), QPointF(s * 0.68, s * 0.78))
        p.drawLine(QPointF(s * 0.82, s * 0.64), QPointF(s * 0.68, s * 0.78))

    elif kind == "group_by":
        # Stacked Aero section header bars
        p.setPen(QPen(QColor("#1E63B5"), 1.1))
        for ry, fc in ((0.20, "#6BB3EB"), (0.46, "#89C4F4"), (0.72, "#AED7FA")):
            p.setBrush(QColor(fc))
            p.drawRoundedRect(QRectF(s * 0.14, s * ry, s * 0.72, s * 0.16), 2.0, 2.0)

    elif kind in ("pane_bottom", "filmstrip"):
        # Window frame with blue title bar and bottom thumbnail filmstrip
        p.setPen(QPen(QColor("#3A6A9C"), 1.1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.80, s * 0.72), 2.0, 2.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2468A8"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.80, s * 0.16), 2.0, 2.0)
        p.setBrush(QColor("#D8EAF9"))
        p.drawRect(QRectF(s * 0.11, s * 0.60, s * 0.78, s * 0.25))
        p.setPen(QPen(QColor("#5C94CE"), 1.0))
        p.drawLine(QPointF(s * 0.11, s * 0.60), QPointF(s * 0.89, s * 0.60))
        for rx in (0.16, 0.39, 0.62):
            p.setBrush(QColor("#3B82F6"))
            p.setPen(QPen(QColor("#1D4ED8"), 0.8))
            p.drawRect(QRectF(s * rx, s * 0.65, s * 0.18, s * 0.15))

    elif kind in ("image_basket", "image_basket_add", "image_basket_remove"):
        # Trapezoidal blue-glass photo basket with angled handles + optional +/- badge
        rim_y = s * 0.40
        bot_y = s * 0.82
        body = QPolygonF([
            QPointF(s * 0.13, rim_y),
            QPointF(s * 0.87, rim_y),
            QPointF(s * 0.77, bot_y),
            QPointF(s * 0.23, bot_y),
        ])
        bgrad = QLinearGradient(0, rim_y, 0, bot_y)
        bgrad.setColorAt(0.0, QColor("#EBF5FF"))
        bgrad.setColorAt(1.0, QColor("#A9CEF0"))
        p.setPen(QPen(QColor("#2D6296"), max(1.1, s * 0.055), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(bgrad)
        p.drawPolygon(body)
        # Inner slats
        p.setPen(QPen(QColor("#4A84BC"), max(0.9, s * 0.045), Qt.SolidLine, Qt.RoundCap))
        for tx_top, tx_bot in ((0.33, 0.37), (0.50, 0.50), (0.67, 0.63)):
            p.drawLine(QPointF(s * tx_top, s * 0.49), QPointF(s * tx_bot, s * 0.73))
        # Handles & rim
        p.setPen(QPen(QColor("#1E558A"), max(1.3, s * 0.065), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.31, rim_y), QPointF(s * 0.43, s * 0.17))
        p.drawLine(QPointF(s * 0.69, rim_y), QPointF(s * 0.57, s * 0.17))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2B6CB0"))
        p.drawRoundedRect(QRectF(s * 0.09, s * 0.36, s * 0.82, s * 0.10), 2.0, 2.0)
        if kind in ("image_basket_add", "image_basket_remove"):
            badge_col = QColor("#15803D") if kind == "image_basket_add" else QColor("#DC2626")
            cx, cy, r = s * 0.77, s * 0.73, s * 0.18
            p.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.05)))
            p.setBrush(badge_col)
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.setPen(QPen(QColor("#FFFFFF"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx - r * 0.52, cy), QPointF(cx + r * 0.52, cy))
            if kind == "image_basket_add":
                p.drawLine(QPointF(cx, cy - r * 0.52), QPointF(cx, cy + r * 0.52))

    elif kind == "add_region":
        # Dashed selection rectangle with green '+' badge
        p.setPen(QPen(QColor("#1E63B5"), max(1.4, s * 0.08), Qt.DashLine))
        p.setBrush(QColor(216, 234, 249, 90))
        p.drawRect(QRectF(s * 0.16, s * 0.18, s * 0.56, s * 0.54))
        p.setPen(QPen(QColor("#FFFFFF"), 1.2))
        p.setBrush(QColor("#15803D"))
        p.drawEllipse(QPointF(s * 0.72, s * 0.72), s * 0.18, s * 0.18)
        p.setPen(QPen(QColor("#FFFFFF"), max(1.6, s * 0.09), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.62, s * 0.72), QPointF(s * 0.82, s * 0.72))
        p.drawLine(QPointF(s * 0.72, s * 0.62), QPointF(s * 0.72, s * 0.82))

    elif kind == "select_cursor":
        # Crisp WLPG selection pointer arrow (white body with navy outline + subtle blue sheen)
        arrow_poly = QPolygonF([
            QPointF(s * 0.24, s * 0.14),
            QPointF(s * 0.24, s * 0.80),
            QPointF(s * 0.42, s * 0.63),
            QPointF(s * 0.56, s * 0.86),
            QPointF(s * 0.66, s * 0.81),
            QPointF(s * 0.52, s * 0.58),
            QPointF(s * 0.76, s * 0.56),
        ])
        grad = QLinearGradient(s * 0.24, s * 0.14, s * 0.74, s * 0.84)
        grad.setColorAt(0.0, QColor("#FFFFFF"))
        grad.setColorAt(1.0, QColor("#CFE4FA"))
        p.setPen(QPen(QColor("#1E395B"), max(1.3, s * 0.055), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(grad)
        p.drawPolygon(arrow_poly)

    elif kind == "duplicate":
        # Overlapping twin cards icon
        p.setPen(QPen(QColor("#2B6CB0"), max(1.1, s * 0.06)))
        p.setBrush(QColor("#EBF4FC"))
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.14, s * 0.48, s * 0.54), 2.0, 2.0)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.30, s * 0.50, s * 0.56), 2.0, 2.0)

    elif kind == "invert":
        # Half-dark / half-light contrast circle
        p.setPen(QPen(QColor("#1E63B5"), 1.2))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
        p.setBrush(QColor("#1E63B5"))
        p.drawPie(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 90 * 16, 180 * 16)

    elif kind == "face":
        # Friendly smiling face badge
        p.setPen(QPen(QColor("#1E63B5"), 1.2))
        p.setBrush(QColor("#E0F2FE"))
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
        p.setBrush(QColor("#1E63B5"))
        p.drawEllipse(QPointF(s * 0.38, s * 0.44), s * 0.05, s * 0.05)
        p.drawEllipse(QPointF(s * 0.62, s * 0.44), s * 0.05, s * 0.05)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * 0.32, s * 0.44, s * 0.36, s * 0.24), 200 * 16, 140 * 16)

    elif kind == "refresh":
        # Crisp circular Aero refresh arrows
        p.setBrush(Qt.NoBrush)
        pen = QPen(QColor("#1E63B5"), max(1.6, s * 0.095))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        arc_r = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
        p.drawArc(arc_r, 35 * 16, 285 * 16)
        p.setPen(QPen(QColor("#1E63B5"), 1.2))
        p.setBrush(QColor("#3B82F6"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.78, s * 0.16),
            QPointF(s * 0.85, s * 0.36),
            QPointF(s * 0.64, s * 0.33),
        ]))

    elif kind in ("swatch_red", "swatch_blue", "swatch_green", "swatch_warm", "swatch_cool"):
        # Glossy vivid colour swatch orb for Colour Pop Quick Styles
        pal = {
            "swatch_red": ("#FCA5A5", "#DC2626", "#991B1B"),
            "swatch_blue": ("#93C5FD", "#2563EB", "#1E40AF"),
            "swatch_green": ("#86EFAC", "#16A34A", "#166534"),
            "swatch_warm": ("#FDE68A", "#F59E0B", "#B45309"),
            "swatch_cool": ("#A5F3FC", "#0284C7", "#075985"),
        }[kind]
        grad = QLinearGradient(s * 0.2, s * 0.15, s * 0.8, s * 0.85)
        grad.setColorAt(0.0, QColor(pal[0]))
        grad.setColorAt(0.55, QColor(pal[1]))
        grad.setColorAt(1.0, QColor(pal[2]))
        p.setPen(QPen(QColor(pal[2]), 1.2))
        p.setBrush(grad)
        p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))

    elif kind in ("burst_stack", "photo_grouping"):
        # Crisp 3-layer stacked photo deck with miniature sky/mountain landscape on front photo
        p.setPen(QPen(QColor("#4A77A8"), 1.0))
        p.setBrush(QColor("#CBD5E1"))
        p.drawRoundedRect(QRectF(s * 0.30, s * 0.10, s * 0.56, s * 0.48), 2.2, 2.2)
        p.setPen(QPen(QColor("#3B6B9E"), 1.0))
        p.setBrush(QColor("#E2ECF7"))
        p.drawRoundedRect(QRectF(s * 0.21, s * 0.19, s * 0.56, s * 0.48), 2.2, 2.2)
        # Front framed photo
        front_r = QRectF(s * 0.11, s * 0.28, s * 0.58, s * 0.50)
        p.setPen(QPen(QColor("#1E4E8C"), 1.2))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(front_r, 2.4, 2.4)
        inner_r = front_r.adjusted(s * 0.05, s * 0.05, -s * 0.05, -s * 0.07)
        sky = QLinearGradient(inner_r.topLeft(), inner_r.bottomLeft())
        sky.setColorAt(0.0, QColor("#60A5FA"))
        sky.setColorAt(1.0, QColor("#BFDBFE"))
        p.setPen(Qt.NoPen)
        p.setBrush(sky)
        p.drawRoundedRect(inner_r, 1.2, 1.2)
        # Tiny golden sun + mountain peaks
        p.setBrush(QColor("#FBBF24"))
        p.drawEllipse(QRectF(inner_r.left() + inner_r.width() * 0.14, inner_r.top() + inner_r.height() * 0.14, s * 0.10, s * 0.10))
        mtn = QPolygonF([
            QPointF(inner_r.left(), inner_r.bottom()),
            QPointF(inner_r.left() + inner_r.width() * 0.34, inner_r.top() + inner_r.height() * 0.42),
            QPointF(inner_r.left() + inner_r.width() * 0.56, inner_r.top() + inner_r.height() * 0.68),
            QPointF(inner_r.left() + inner_r.width() * 0.76, inner_r.top() + inner_r.height() * 0.36),
            QPointF(inner_r.right(), inner_r.bottom()),
        ])
        p.setBrush(QColor("#1D4ED8"))
        p.drawPolygon(mtn)

    elif kind == "badges":
        # Classic Aero glossy photo frame with red pennant flag & ruby heart badge
        # Outer white photo border + subtle Aero drop shadow
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 34))
        p.drawRoundedRect(QRectF(s * 0.11, s * 0.17, s * 0.72, s * 0.66), 2.5, 2.5)
        frame = QRectF(s * 0.09, s * 0.14, s * 0.72, s * 0.66)
        frame_grad = QLinearGradient(frame.topLeft(), frame.bottomLeft())
        frame_grad.setColorAt(0.0, QColor("#FFFFFF"))
        frame_grad.setColorAt(1.0, QColor("#E2ECF7"))
        p.setPen(QPen(QColor("#5B82AB"), 1.0))
        p.setBrush(frame_grad)
        p.drawRoundedRect(frame, 2.2, 2.2)

        # Inner glossy sky + meadow landscape
        inner = frame.adjusted(s * 0.07, s * 0.07, -s * 0.07, -s * 0.09)
        sky = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        sky.setColorAt(0.0, QColor("#6BB6F5"))
        sky.setColorAt(0.60, QColor("#B9E0FC"))
        sky.setColorAt(0.62, QColor("#6BBF59"))
        sky.setColorAt(1.0, QColor("#3D8B37"))
        p.setPen(QPen(QColor("#7EA6CF"), 0.7))
        p.setBrush(sky)
        p.drawRect(inner)

        # Glossy Aero top sheen
        p.setPen(Qt.NoPen)
        sheen = QLinearGradient(inner.topLeft(), QPointF(inner.left(), inner.center().y()))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 110))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(sheen)
        p.drawRect(QRectF(inner.left(), inner.top(), inner.width(), inner.height() * 0.45))

        # Top-right classic WLPG glossy red pennant flag on silver pole
        pole_x = s * 0.66
        p.setPen(QPen(QColor("#475569"), max(1.2, s * 0.055), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(pole_x, s * 0.08), QPointF(pole_x, s * 0.48))
        flag_grad = QLinearGradient(pole_x, s * 0.08, s * 0.94, s * 0.32)
        flag_grad.setColorAt(0.0, QColor("#FF6B6B"))
        flag_grad.setColorAt(0.55, QColor("#DC2626"))
        flag_grad.setColorAt(1.0, QColor("#991B1B"))
        p.setPen(QPen(QColor("#7F1D1D"), 0.8))
        p.setBrush(flag_grad)
        pennant = QPolygonF([
            QPointF(pole_x + 0.5, s * 0.09),
            QPointF(s * 0.95, s * 0.21),
            QPointF(pole_x + 0.5, s * 0.34),
        ])
        p.drawPolygon(pennant)

        # Bottom-right glossy ruby heart badge
        hx, hy, hs = s * 0.75, s * 0.74, s * 0.16
        heart = QPainterPath()
        heart.moveTo(hx, hy + hs * 0.85)
        heart.cubicTo(hx - hs * 1.25, hy + hs * 0.15, hx - hs * 1.15, hy - hs * 0.85, hx, hy - hs * 0.20)
        heart.cubicTo(hx + hs * 1.15, hy - hs * 0.85, hx + hs * 1.25, hy + hs * 0.15, hx, hy + hs * 0.85)
        hgrad = QLinearGradient(hx, hy - hs, hx, hy + hs)
        hgrad.setColorAt(0.0, QColor("#FB7185"))
        hgrad.setColorAt(1.0, QColor("#BE123C"))
        p.setPen(QPen(QColor("#FFFFFF"), max(1.0, s * 0.045)))
        p.setBrush(hgrad)
        p.drawPath(heart)

    elif kind == "flip_h":
        # Two mirrored triangles across a vertical dashed symmetry axis
        p.setPen(QPen(QColor("#64748B"), max(1.0, s * 0.06), Qt.DashLine))
        p.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.50, s * 0.86))
        left_tri = QPolygonF([
            QPointF(s * 0.42, s * 0.22),
            QPointF(s * 0.12, s * 0.78),
            QPointF(s * 0.42, s * 0.78),
        ])
        p.setPen(QPen(QColor("#1D4ED8"), max(1.0, s * 0.06)))
        p.setBrush(QColor("#3B82F6"))
        p.drawPolygon(left_tri)
        right_tri = QPolygonF([
            QPointF(s * 0.58, s * 0.22),
            QPointF(s * 0.88, s * 0.78),
            QPointF(s * 0.58, s * 0.78),
        ])
        p.setPen(QPen(QColor("#3B82F6"), max(1.0, s * 0.06)))
        p.setBrush(QColor("#DBEAFE"))
        p.drawPolygon(right_tri)

    elif kind == "flip_v":
        # Two mirrored triangles across a horizontal dashed symmetry axis
        p.setPen(QPen(QColor("#64748B"), max(1.0, s * 0.06), Qt.DashLine))
        p.drawLine(QPointF(s * 0.14, s * 0.50), QPointF(s * 0.86, s * 0.50))
        top_tri = QPolygonF([
            QPointF(s * 0.22, s * 0.42),
            QPointF(s * 0.78, s * 0.12),
            QPointF(s * 0.78, s * 0.42),
        ])
        p.setPen(QPen(QColor("#1D4ED8"), max(1.0, s * 0.06)))
        p.setBrush(QColor("#3B82F6"))
        p.drawPolygon(top_tri)
        bot_tri = QPolygonF([
            QPointF(s * 0.22, s * 0.58),
            QPointF(s * 0.78, s * 0.88),
            QPointF(s * 0.78, s * 0.58),
        ])
        p.setPen(QPen(QColor("#3B82F6"), max(1.0, s * 0.06)))
        p.setBrush(QColor("#DBEAFE"))
        p.drawPolygon(bot_tri)

    elif kind == "swap_ratio":
        # Portrait & landscape rectangles with curved swap arrow
        p.setPen(QPen(QColor("#3B82F6"), max(1.0, s * 0.065)))
        p.setBrush(QColor("#EFF6FF"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.20, s * 0.40, s * 0.56), 1.8, 1.8)
        p.setPen(QPen(QColor("#1D4ED8"), max(1.1, s * 0.065)))
        p.setBrush(QColor("#BFDBFE"))
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.42, s * 0.54, s * 0.38), 1.8, 1.8)
        p.setPen(QPen(QColor("#0F172A"), max(1.1, s * 0.065), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.62, s * 0.22), QPointF(s * 0.82, s * 0.22))
        p.drawLine(QPointF(s * 0.75, s * 0.14), QPointF(s * 0.83, s * 0.22))
        p.drawLine(QPointF(s * 0.75, s * 0.30), QPointF(s * 0.83, s * 0.22))

    elif kind == "crop_grid":
        p.setPen(QPen(QColor("#2563EB"), max(1.1, s * 0.065)))
        p.setBrush(QColor("#EFF6FF"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72), 2.0, 2.0)
        p.setPen(QPen(QColor("#60A5FA"), max(0.9, s * 0.05)))
        p.drawLine(QPointF(s * 0.38, s * 0.16), QPointF(s * 0.38, s * 0.84))
        p.drawLine(QPointF(s * 0.62, s * 0.16), QPointF(s * 0.62, s * 0.84))
        p.drawLine(QPointF(s * 0.16, s * 0.38), QPointF(s * 0.84, s * 0.38))
        p.drawLine(QPointF(s * 0.16, s * 0.62), QPointF(s * 0.84, s * 0.62))

    elif kind == "straighten_line":
        p.setPen(QPen(QColor("#94A3B8"), max(0.9, s * 0.05), Qt.DashLine))
        p.drawLine(QPointF(s * 0.12, s * 0.50), QPointF(s * 0.88, s * 0.50))
        p.setPen(QPen(QColor("#2563EB"), max(1.4, s * 0.085), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.16, s * 0.66), QPointF(s * 0.84, s * 0.34))
        p.setPen(QPen(QColor("#1E3A8A"), max(0.9, s * 0.05)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(s * 0.16, s * 0.66), s * 0.08, s * 0.08)
        p.drawEllipse(QPointF(s * 0.84, s * 0.34), s * 0.08, s * 0.08)

    elif kind == "perspective_auto":
        # Trapezoid outline straightening into crisp blue rectangle + gold sparkle
        trap = QPolygonF([
            QPointF(s * 0.24, s * 0.20),
            QPointF(s * 0.76, s * 0.20),
            QPointF(s * 0.86, s * 0.82),
            QPointF(s * 0.14, s * 0.82),
        ])
        p.setPen(QPen(QColor("#64748B"), max(1.0, s * 0.055), Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(trap)
        p.setPen(QPen(QColor("#2563EB"), max(1.2, s * 0.065)))
        p.setBrush(QColor(59, 130, 246, 48))
        p.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.58))
        # Gold sparkle top-right
        sx, sy, sr = s * 0.78, s * 0.22, s * 0.14
        star = QPolygonF([
            QPointF(sx, sy - sr),
            QPointF(sx + sr * 0.3, sy - sr * 0.3),
            QPointF(sx + sr, sy),
            QPointF(sx + sr * 0.3, sy + sr * 0.3),
            QPointF(sx, sy + sr),
            QPointF(sx - sr * 0.3, sy + sr * 0.3),
            QPointF(sx - sr, sy),
            QPointF(sx - sr * 0.3, sy - sr * 0.3),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F59E0B"))
        p.drawPolygon(star)

    elif kind == "ai_expand":
        # Outer dashed expanded frame + inner photo + violet/gold sparkle
        p.setPen(QPen(QColor("#7C3AED"), max(1.1, s * 0.055), Qt.DashLine))
        p.setBrush(QColor(139, 92, 246, 26))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.14, s * 0.80, s * 0.72), 2.5, 2.5)
        p.setPen(QPen(QColor("#2563EB"), max(1.2, s * 0.06)))
        p.setBrush(QColor("#DBEAFE"))
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.26, s * 0.52, s * 0.48), 1.8, 1.8)
        # Sparkle badge
        sx, sy, sr = s * 0.78, s * 0.22, s * 0.15
        star = QPolygonF([
            QPointF(sx, sy - sr),
            QPointF(sx + sr * 0.3, sy - sr * 0.3),
            QPointF(sx + sr, sy),
            QPointF(sx + sr * 0.3, sy + sr * 0.3),
            QPointF(sx, sy + sr),
            QPointF(sx - sr * 0.3, sy + sr * 0.3),
            QPointF(sx - sr, sy),
            QPointF(sx - sr * 0.3, sy - sr * 0.3),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#8B5CF6"))
        p.drawPolygon(star)

    elif kind == "crop_apply":
        # Clean emerald green tick (no circle)
        p.setPen(QPen(QColor("#047857"), max(2.6, s * 0.145), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        tick = QPolygonF([
            QPointF(s * 0.18, s * 0.54),
            QPointF(s * 0.40, s * 0.76),
            QPointF(s * 0.82, s * 0.24),
        ])
        p.drawPolyline(tick)
        p.setPen(QPen(QColor("#10B981"), max(1.8, s * 0.095), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(tick)

    elif kind == "cloud":
        # Smooth rounded sky-blue Aero cloud readable at 16 px and 32 px
        cloud = QPainterPath()
        cloud.moveTo(s * 0.24, s * 0.76)
        cloud.cubicTo(s * 0.08, s * 0.76, s * 0.06, s * 0.52, s * 0.22, s * 0.48)
        cloud.cubicTo(s * 0.20, s * 0.28, s * 0.42, s * 0.16, s * 0.56, s * 0.28)
        cloud.cubicTo(s * 0.68, s * 0.18, s * 0.84, s * 0.30, s * 0.80, s * 0.46)
        cloud.cubicTo(s * 0.96, s * 0.48, s * 0.94, s * 0.76, s * 0.76, s * 0.76)
        cloud.closeSubpath()
        grad = QLinearGradient(0, s * 0.18, 0, s * 0.78)
        grad.setColorAt(0.0, QColor("#E0F2FE"))
        grad.setColorAt(0.45, QColor("#7DD3FC"))
        grad.setColorAt(1.0, QColor("#0EA5E9"))
        p.setPen(QPen(QColor("#0369A1"), max(1.0, s * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(grad)
        p.drawPath(cloud)
        # Subtle top gloss highlight
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 165))
        p.drawEllipse(QRectF(s * 0.32, s * 0.30, s * 0.26, s * 0.14))

    elif kind == "wifi_phone":
        # Smartphone body on lower-left with glowing Wi-Fi arcs top-right
        phone_rect = QRectF(s * 0.16, s * 0.24, s * 0.42, s * 0.66)
        body_grad = QLinearGradient(phone_rect.left(), phone_rect.top(), phone_rect.right(), phone_rect.bottom())
        body_grad.setColorAt(0.0, QColor("#334155"))
        body_grad.setColorAt(1.0, QColor("#0F172A"))
        p.setPen(QPen(QColor("#0F172A"), max(0.9, s * 0.045)))
        p.setBrush(body_grad)
        p.drawRoundedRect(phone_rect, s * 0.07, s * 0.07)
        scr_grad = QLinearGradient(0, s * 0.30, 0, s * 0.78)
        scr_grad.setColorAt(0.0, QColor("#BAE6FD"))
        scr_grad.setColorAt(1.0, QColor("#0EA5E9"))
        p.setPen(Qt.NoPen)
        p.setBrush(scr_grad)
        p.drawRoundedRect(QRectF(s * 0.21, s * 0.31, s * 0.32, s * 0.46), s * 0.03, s * 0.03)
        p.setBrush(QColor("#E2E8F0"))
        p.drawEllipse(QPointF(s * 0.37, s * 0.83), max(0.8, s * 0.03), max(0.8, s * 0.03))
        # Wi-Fi signal arcs top-right
        arc_pen = QPen(QColor("#0284C7"), max(1.2, s * 0.075), Qt.SolidLine, Qt.RoundCap)
        p.setPen(arc_pen)
        p.setBrush(Qt.NoBrush)
        ox, oy = s * 0.62, s * 0.48
        p.drawArc(QRectF(ox - s * 0.14, oy - s * 0.14, s * 0.28, s * 0.28), 20 * 16, 100 * 16)
        p.drawArc(QRectF(ox - s * 0.26, oy - s * 0.26, s * 0.52, s * 0.52), 20 * 16, 100 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0284C7"))
        p.drawEllipse(QPointF(ox, oy), max(1.0, s * 0.055), max(1.0, s * 0.055))

    elif kind == "phone_link":
        # Monitor/PC card behind a linked smartphone on the lower-right
        pc_rect = QRectF(s * 0.10, s * 0.20, s * 0.62, s * 0.46)
        pc_grad = QLinearGradient(0, s * 0.20, 0, s * 0.66)
        pc_grad.setColorAt(0.0, QColor("#E0F2FE"))
        pc_grad.setColorAt(1.0, QColor("#38BDF8"))
        p.setPen(QPen(QColor("#0369A1"), max(0.9, s * 0.05)))
        p.setBrush(pc_grad)
        p.drawRoundedRect(pc_rect, s * 0.06, s * 0.06)
        p.setPen(QPen(QColor("#475569"), max(1.0, s * 0.065), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.26, s * 0.74), QPointF(s * 0.52, s * 0.74))
        p.drawLine(QPointF(s * 0.39, s * 0.66), QPointF(s * 0.39, s * 0.74))
        # Overlapping smartphone bottom-right
        ph_rect = QRectF(s * 0.54, s * 0.34, s * 0.34, s * 0.56)
        p.setPen(QPen(QColor("#0F172A"), max(0.9, s * 0.045)))
        p.setBrush(QColor("#1E293B"))
        p.drawRoundedRect(ph_rect, s * 0.06, s * 0.06)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#7DD3FC"))
        p.drawRoundedRect(QRectF(s * 0.59, s * 0.41, s * 0.24, s * 0.36), s * 0.025, s * 0.025)
        p.setBrush(QColor("#E2E8F0"))
        p.drawEllipse(QPointF(s * 0.71, s * 0.83), max(0.7, s * 0.026), max(0.7, s * 0.026))

    elif kind == "trim_video":
        # Film timeline strip with crisp scissors cutting across the clip
        p.setPen(QPen(QColor("#64748B"), max(0.8, s * 0.04)))
        p.setBrush(QColor("#E2E8F0"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.62, s * 0.80, s * 0.24), s * 0.04, s * 0.04)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0078D7"))
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.64, s * 0.44, s * 0.20), s * 0.03, s * 0.03)
        # Handle brackets
        p.setBrush(QColor("#005A9E"))
        p.drawRect(QRectF(s * 0.22, s * 0.59, max(1.4, s * 0.08), s * 0.30))
        p.drawRect(QRectF(s * 0.66, s * 0.59, max(1.4, s * 0.08), s * 0.30))
        # Scissors blades
        blade_pen = QPen(QColor("#334155"), max(1.1, s * 0.07), Qt.SolidLine, Qt.RoundCap)
        p.setPen(blade_pen)
        p.drawLine(QPointF(s * 0.32, s * 0.24), QPointF(s * 0.72, s * 0.48))
        p.drawLine(QPointF(s * 0.72, s * 0.24), QPointF(s * 0.32, s * 0.48))
        # Scissors finger rings
        ring_pen = QPen(QColor("#0078D4"), max(1.1, s * 0.065))
        p.setPen(ring_pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(s * 0.26, s * 0.22), s * 0.10, s * 0.10)
        p.drawEllipse(QPointF(s * 0.26, s * 0.49), s * 0.10, s * 0.10)

    elif kind == "crop_reset":
        p.setPen(QPen(QColor("#2563EB"), max(1.3, s * 0.085), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 40 * 16, 260 * 16)
        head = QPolygonF([
            QPointF(s * 0.22, s * 0.16),
            QPointF(s * 0.44, s * 0.22),
            QPointF(s * 0.28, s * 0.38),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2563EB"))
        p.drawPolygon(head)

    elif kind == "motion_photo":
        cx, cy = s * 0.50, s * 0.50
        p.setBrush(Qt.NoBrush)
        outer_pen = QPen(QColor("#2468A8"), max(1.1, s * 0.068), Qt.DashLine, Qt.RoundCap)
        outer_pen.setDashPattern([2.0, 2.0])
        p.setPen(outer_pen)
        p.drawEllipse(QPointF(cx, cy), s * 0.37, s * 0.37)
        p.setPen(QPen(QColor("#D97706"), max(1.2, s * 0.075), Qt.SolidLine))
        p.drawEllipse(QPointF(cx, cy), s * 0.22, s * 0.22)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F59E0B"))
        p.drawEllipse(QPointF(cx, cy), s * 0.09, s * 0.09)

    elif kind == "hdr_badge":
        pill = QRectF(s * 0.06, s * 0.24, s * 0.88, s * 0.52)
        p.setPen(QPen(QColor("#B45309"), max(1.0, s * 0.055)))
        p.setBrush(QColor("#FEF3C7"))
        p.drawRoundedRect(pill, s * 0.14, s * 0.14)
        hf = QFont("Segoe UI", max(5, int(s * 0.26)))
        hf.setBold(True)
        p.setFont(hf)
        p.setPen(QColor("#92400E"))
        p.drawText(pill, Qt.AlignCenter, "HDR")

    elif kind == "document":
        doc_pts = QPolygonF([
            QPointF(s * 0.18, s * 0.10),
            QPointF(s * 0.62, s * 0.10),
            QPointF(s * 0.82, s * 0.30),
            QPointF(s * 0.82, s * 0.90),
            QPointF(s * 0.18, s * 0.90),
        ])
        p.setPen(QPen(QColor("#2468A8"), max(1.0, s * 0.055), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPolygon(doc_pts)
        fold = QPolygonF([
            QPointF(s * 0.62, s * 0.10),
            QPointF(s * 0.62, s * 0.30),
            QPointF(s * 0.82, s * 0.30),
        ])
        p.setBrush(QColor("#DCECFB"))
        p.drawPolygon(fold)
        p.setPen(QPen(QColor("#64748B"), max(1.0, s * 0.055), Qt.SolidLine, Qt.RoundCap))
        for ry, rx2 in ((0.44, 0.68), (0.58, 0.70), (0.72, 0.56)):
            p.drawLine(QPointF(s * 0.30, s * ry), QPointF(s * rx2, s * ry))

    elif kind == "docs_all":
        # Back folded document page (top-left)
        doc_pts = QPolygonF([
            QPointF(s * 0.12, s * 0.10),
            QPointF(s * 0.48, s * 0.10),
            QPointF(s * 0.62, s * 0.24),
            QPointF(s * 0.62, s * 0.72),
            QPointF(s * 0.12, s * 0.72),
        ])
        p.setPen(QPen(QColor("#2468A8"), max(0.9, s * 0.05)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPolygon(doc_pts)
        # Front mini screenshot window (bottom-right)
        win = QRectF(s * 0.36, s * 0.40, s * 0.54, s * 0.46)
        p.setPen(QPen(QColor("#0F766E"), max(0.9, s * 0.05)))
        p.setBrush(QColor("#CCFBF1"))
        p.drawRoundedRect(win, 1.8, 1.8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0F766E"))
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.40, s * 0.54, s * 0.14), 1.4, 1.4)

    elif kind == "screenshot":
        # Monitor/window capture frame with corner brackets
        scr = QRectF(s * 0.10, s * 0.16, s * 0.80, s * 0.58)
        p.setPen(QPen(QColor("#0F766E"), max(1.0, s * 0.055)))
        p.setBrush(QColor("#E6FFFA"))
        p.drawRoundedRect(scr, 2.0, 2.0)
        # Top window titlebar
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#14B8A6"))
        p.drawRoundedRect(QRectF(s * 0.10, s * 0.16, s * 0.80, s * 0.14), 1.5, 1.5)
        # Inner capture corner marks
        cp = QPen(QColor("#0F766E"), max(1.1, s * 0.06), Qt.SolidLine, Qt.RoundCap)
        p.setPen(cp)
        for cx, cy, dx, dy in (
            (0.24, 0.40, 0.11, 0.10),
            (0.76, 0.40, -0.11, 0.10),
            (0.24, 0.64, 0.11, -0.10),
            (0.76, 0.64, -0.11, -0.10),
        ):
            p.drawLine(QPointF(s * cx, s * cy), QPointF(s * (cx + dx), s * cy))
            p.drawLine(QPointF(s * cx, s * cy), QPointF(s * cx, s * (cy + dy)))
        # Monitor stand
        p.setPen(QPen(QColor("#475569"), max(1.1, s * 0.06), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s * 0.50, s * 0.74), QPointF(s * 0.50, s * 0.86))
        p.drawLine(QPointF(s * 0.34, s * 0.86), QPointF(s * 0.66, s * 0.86))

    elif kind == "best_shots":
        import math as _math
        # Crisp framed photo card
        card = QRectF(s * 0.09, s * 0.20, s * 0.72, s * 0.68)
        card_r = max(1.2, s * 0.07)
        p.setPen(QPen(QColor("#4A6F9A"), max(1.0, s * 0.055)))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(card, card_r, card_r)
        # Inner landscape sky + sun + mountain silhouettes
        inner = QRectF(s * 0.16, s * 0.27, s * 0.58, s * 0.46)
        p.save()
        p.setClipRect(inner)
        sky = QLinearGradient(0, inner.top(), 0, inner.bottom())
        sky.setColorAt(0.0, QColor("#3B82F6"))
        sky.setColorAt(1.0, QColor("#93C5FD"))
        p.setPen(Qt.NoPen)
        p.setBrush(sky)
        p.drawRect(inner)
        p.setBrush(QColor("#FEF08A"))
        p.drawEllipse(QPointF(s * 0.30, s * 0.39), s * 0.055, s * 0.055)
        p.setBrush(QColor("#2563EB"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.16, s * 0.73),
            QPointF(s * 0.37, s * 0.46),
            QPointF(s * 0.56, s * 0.73),
        ]))
        p.setBrush(QColor("#15803D"))
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.35, s * 0.73),
            QPointF(s * 0.55, s * 0.50),
            QPointF(s * 0.74, s * 0.73),
        ]))
        p.restore()
        # Bright gold/amber 4-point sparkle badge in top-right corner
        scx, scy, r_out, r_in = s * 0.77, s * 0.23, s * 0.22, s * 0.065
        sparkle = QPolygonF([
            QPointF(
                scx + (r_out if k % 2 == 0 else r_in) * _math.cos(-_math.pi / 2 + k * _math.pi / 4),
                scy + (r_out if k % 2 == 0 else r_in) * _math.sin(-_math.pi / 2 + k * _math.pi / 4),
            )
            for k in range(8)
        ])
        sg = QLinearGradient(scx, scy - r_out, scx, scy + r_out)
        sg.setColorAt(0.0, QColor("#FEF08A"))
        sg.setColorAt(1.0, QColor("#F59E0B"))
        p.setPen(QPen(QColor("#B45309"), max(0.9, s * 0.045), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(sg)
        p.drawPolygon(sparkle)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(scx, scy), s * 0.03, s * 0.03)

    else:
        p.setPen(QPen(QColor("#3E6B99"), 1.1))
        p.setBrush(QColor("#D8EAF9"))
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.18, s * 0.76, s * 0.64), 2.0, 2.0)

    p.end()
    icon = QIcon(pix)
    _ICON_CACHE[key] = icon
    return icon



def make_rainbow_color_wheel_icon(is_dark: bool = False, size: int = 32) -> QIcon:
    """Renders a crisp HiDPI MS Paint-style rainbow colour wheel with a top-right '+' badge."""
    scale = 2.0
    pm = QPixmap(int(size * scale), int(size * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.transparent)
    wp = QPainter(pm)
    wp.setRenderHint(QPainter.Antialiasing, True)
    cx, cy, rad = size * 0.47, size * 0.53, size * 0.38
    cg = QConicalGradient(cx, cy, 90.0)
    for stop, col_hex in (
        (0.00, "#FF2D2D"),
        (0.16, "#FF9900"),
        (0.33, "#FFE600"),
        (0.50, "#22C55E"),
        (0.66, "#06B6D4"),
        (0.83, "#3B82F6"),
        (0.92, "#A855F7"),
        (1.00, "#FF2D2D"),
    ):
        cg.setColorAt(stop, QColor(col_hex))
    wp.setPen(QPen(QColor("#64748B" if is_dark else "#94A3B8"), 0.9))
    wp.setBrush(cg)
    wp.drawEllipse(QPointF(cx, cy), rad, rad)
    rg = QRadialGradient(cx, cy, rad)
    rg.setColorAt(0.0, QColor(255, 255, 255, 215))
    rg.setColorAt(0.45, QColor(255, 255, 255, 70))
    rg.setColorAt(1.0, QColor(255, 255, 255, 0))
    wp.setPen(Qt.NoPen)
    wp.setBrush(rg)
    wp.drawEllipse(QPointF(cx, cy), rad, rad)
    # Crisp top-right '+' badge
    bx, by, br = size * 0.765, size * 0.25, size * 0.175
    wp.setPen(QPen(QColor("#CBD5E1" if is_dark else "#475569"), 1.1))
    wp.setBrush(QColor("#1E293B" if is_dark else "#FFFFFF"))
    wp.drawEllipse(QPointF(bx, by), br, br)
    arm = br * 0.46
    wp.setPen(QPen(QColor("#F8FAFC" if is_dark else "#334155"), 1.35, Qt.SolidLine, Qt.RoundCap))
    wp.drawLine(QPointF(bx - arm, by), QPointF(bx + arm, by))
    wp.drawLine(QPointF(bx, by - arm), QPointF(bx, by + arm))
    wp.end()
    return QIcon(pm)



def make_symbol_icon(kind: str, size: int = 14) -> QIcon:
    """Draws a crisp antialiased checkmark or cross icon into a QIcon without font glyph clipping."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    if kind in ("check", "confirm"):
        p.setPen(QPen(QColor("#2E7D32"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(size * 0.20, size * 0.52), QPointF(size * 0.42, size * 0.74))
        p.drawLine(QPointF(size * 0.42, size * 0.74), QPointF(size * 0.82, size * 0.26))
    elif kind in ("cross", "delete", "reject", "cancel"):
        p.setPen(QPen(QColor("#C50F1F"), 2.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(size * 0.28, size * 0.28), QPointF(size * 0.72, size * 0.72))
        p.drawLine(QPointF(size * 0.72, size * 0.28), QPointF(size * 0.28, size * 0.72))
    p.end()
    return QIcon(pm)


def make_contrast_circle_icon(
    is_dark: bool,
    size: int = 15,
    *,
    stroke_color: str | None = None,
    fill_color: str | None = None,
) -> QIcon:
    """Renders a crisp 2x DPR half-filled contrast circle (◐/◑) for the Light/Dark toggle."""
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(is_dark=is_dark)
    stroke_col = QColor(stroke_color or tok.text_secondary)
    fill_col = QColor(fill_color or tok.text_primary)
    px = max(16, int(size) * 2)
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pad = px * 0.14
    rect = QRectF(pad, pad, px - 2.0 * pad, px - 2.0 * pad)
    p.setPen(Qt.NoPen)
    p.setBrush(fill_col)
    # Fill right half in dark mode (hint switch to light), left half in light mode.
    start_angle = -90 * 16 if is_dark else 90 * 16
    p.drawPie(rect, start_angle, 180 * 16)
    p.setPen(QPen(stroke_col, max(1.8, px * 0.068), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(rect)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def make_person_avatar_pixmap(
    name: str, blob: bytes | None, size: int = 38, circular: bool = False, framed: bool = False
) -> QPixmap:
    """Renders a face avatar pixmap from JPEG/PNG bytes (or a silhouette fallback)."""
    canvas = QPixmap(size, size)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    if framed:
        frame_rect = QRectF(1.0, 1.0, size - 2.0, size - 2.0)
        painter.setPen(QPen(QColor("#9EB6CE"), 1.0))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRoundedRect(frame_rect, 3.0, 3.0)

        inner_rect = QRectF(2.5, 2.5, size - 5.0, size - 5.0)
        clip = QPainterPath()
        clip.addRoundedRect(inner_rect, 2.0, 2.0)
        painter.setClipPath(clip)
    else:
        inner_rect = QRectF(0.0, 0.0, float(size), float(size))
        clip = QPainterPath()
        if circular:
            clip.addEllipse(inner_rect)
        else:
            clip.addRoundedRect(inner_rect, 2.0, 2.0)
        painter.setClipPath(clip)

    drew_img = False
    if blob:
        qimg = QImage.fromData(blob)
        if not qimg.isNull():
            scaled = qimg.scaled(
                int(inner_rect.width()),
                int(inner_rect.height()),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(inner_rect.width())) // 2)
            sy = max(0, (scaled.height() - int(inner_rect.height())) // 2)
            painter.drawImage(
                inner_rect.topLeft(),
                scaled,
                QRectF(sx, sy, inner_rect.width(), inner_rect.height()),
            )
            drew_img = True

    if not drew_img:
        painter.fillRect(inner_rect, QColor("#DCEBFA"))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#5B9BD5"))
        s = float(size)
        painter.drawEllipse(QPointF(s * 0.5, s * 0.38), s * 0.17, s * 0.17)
        painter.drawEllipse(QPointF(s * 0.5, s * 0.82), s * 0.28, s * 0.24)

    painter.end()
    return canvas


_FEATURE_ICON_CACHE: dict[tuple[str, bool, int], QIcon] = {}


def _make_feature_icon(kind: str, enabled: bool, size: int = 16) -> QIcon:
    """Paint crisp HiDPI indicator icons for Faces, OCR, AI, and Private."""
    key = (kind, bool(enabled), int(size))
    cached = _FEATURE_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 16.0, size / 16.0)

    if kind == "private":
        if enabled:
            color = QColor("#D97706")
            p.setPen(QPen(color, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(5, 2, 6, 6), 0, 180 * 16)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(3.5, 6.5, 9, 7.5), 1.5, 1.5)
        else:
            color = QColor("#94A3B8")
            p.setPen(QPen(color, 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(5.5, 1.5, 6, 6), 20 * 16, 160 * 16)
            p.drawRoundedRect(QRectF(3.5, 7.0, 9, 7.0), 1.5, 1.5)
    elif kind == "faces":
        color = QColor("#2563EB") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(5.0, 2.5, 6.0, 6.0))
        p.drawArc(QRectF(2.5, 9.0, 11.0, 7.0), 0, 180 * 16)
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    elif kind == "ocr":
        color = QColor("#0D9488") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(2.5, 2.0, 11.0, 12.0), 1.5, 1.5)
        f = QFont()
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(2.5, 2.0, 11.0, 12.0), Qt.AlignCenter, "T")
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    elif kind == "ai":
        color = QColor("#7C3AED") if enabled else QColor("#CBD5E1")
        p.setPen(QPen(color, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(color if enabled else Qt.NoBrush)
        spark = QPolygonF([
            QPointF(8.0, 1.8),
            QPointF(9.6, 6.4),
            QPointF(14.2, 8.0),
            QPointF(9.6, 9.6),
            QPointF(8.0, 14.2),
            QPointF(6.4, 9.6),
            QPointF(1.8, 8.0),
            QPointF(6.4, 6.4),
        ])
        p.drawPolygon(spark)
        if not enabled:
            p.setPen(QPen(QColor("#94A3B8"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(3, 13, 13, 3)
    p.end()
    icon = QIcon(pm)
    _FEATURE_ICON_CACHE[key] = icon
    return icon


_UPDATE_BADGE_ICON_CACHE: dict[tuple[str, int], QIcon] = {}


def make_update_badge_icon(color: str, size: int = 12) -> QIcon:
    """Paint a crisp HiDPI (2x DPR) circular ring with an upward arrow for update notices."""
    col_key = str(color or "#059669").strip()
    sz = max(8, int(size))
    key = (col_key, sz)
    cached = _UPDATE_BADGE_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(sz * 2, sz * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(sz / 12.0, sz / 12.0)
    qcol = QColor(col_key)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(qcol, 1.25))
    p.drawEllipse(QPointF(6.0, 6.0), 4.8, 4.8)
    p.setPen(QPen(qcol, 1.35, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(QPointF(6.0, 8.6), QPointF(6.0, 3.6))
    p.drawLine(QPointF(3.8, 5.7), QPointF(6.0, 3.5))
    p.drawLine(QPointF(6.0, 3.5), QPointF(8.2, 5.7))
    p.end()
    icon = QIcon(pm)
    _UPDATE_BADGE_ICON_CACHE[key] = icon
    return icon



