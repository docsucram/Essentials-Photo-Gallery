"""Pure-vector QPainter geometry & sticker assets for Markup shapes, stickers, and icons."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

EXTENDED_SHAPE_KINDS: tuple[str, ...] = (
    "block_arrow",
    "thought_bubble",
    "diamond",
    "octagon",
)

EXTENDED_STICKER_IDS: tuple[str, ...] = (
    "laugh",
    "heart_eyes",
    "cool",
    "surprised",
    "sad",
    "thinking",
    "thumbs_up",
    "cross",
    "warning",
    "pin",
    "sparkles",
)

RIBBON_SHAPE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("rect", "rect", "Box (Rectangle) — hold Shift for square"),
    ("ellipse", "ellipse", "Oval / Circle — hold Shift for circle"),
    ("triangle", "triangle_shape", "Triangle"),
    ("diamond", "diamond", "Diamond (Rhombus)"),
    ("pentagon", "pentagon_shape", "Pentagon"),
    ("hexagon", "hexagon_shape", "Hexagon"),
    ("octagon", "octagon_shape", "Octagon"),
    ("star", "star_shape", "5-Point Star"),
    ("heart_shape", "heart_shape", "Heart"),
    ("block_arrow", "block_arrow", "Block Arrow"),
    ("speech_bubble", "speech_bubble", "Speech Bubble"),
    ("thought_bubble", "thought_bubble", "Thought Bubble"),
)

RIBBON_STICKER_SPECS: tuple[tuple[str, str, str], ...] = (
    ("heart", "Heart", "sticker_heart"),
    ("smiley", "Smiley", "sticker_smiley"),
    ("laugh", "Laugh", "sticker_laugh"),
    ("heart_eyes", "Heart Eyes", "sticker_heart_eyes"),
    ("cool", "Cool", "sticker_cool"),
    ("surprised", "Surprised", "sticker_surprised"),
    ("sad", "Sad", "sticker_sad"),
    ("thinking", "Thinking", "sticker_thinking"),
    ("thumbs_up", "Thumbs Up", "sticker_thumbs_up"),
    ("star", "Star", "sticker_star"),
    ("fire", "Fire", "sticker_fire"),
    ("check", "Check", "sticker_check"),
    ("cross", "Cross", "sticker_cross"),
    ("warning", "Warning", "sticker_warning"),
    ("pin", "Pin", "sticker_pin"),
    ("sparkles", "Sparkles", "sticker_sparkles"),
)


def build_diamond_polygon_in_rect(rect: QRectF) -> QPolygonF:
    r = rect.normalized()
    cx, cy = r.center().x(), r.center().y()
    return QPolygonF(
        [
            QPointF(cx, r.top()),
            QPointF(r.right(), cy),
            QPointF(cx, r.bottom()),
            QPointF(r.left(), cy),
        ]
    )


def build_octagon_polygon_in_rect(rect: QRectF) -> QPolygonF:
    r = rect.normalized()
    cx, cy = r.center().x(), r.center().y()
    rx, ry = r.width() * 0.5, r.height() * 0.5
    pts: list[QPointF] = []
    for i in range(8):
        ang = math.radians(-67.5 + 45.0 * i)
        pts.append(QPointF(cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    return QPolygonF(pts)


def build_block_arrow_polygon_in_rect(rect: QRectF) -> QPolygonF:
    r = rect.normalized()
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    head_x = x + w * 0.54
    shaft_top = y + h * 0.27
    shaft_bot = y + h * 0.73
    return QPolygonF(
        [
            QPointF(x, shaft_top),
            QPointF(head_x, shaft_top),
            QPointF(head_x, y + h * 0.06),
            QPointF(x + w, y + h * 0.50),
            QPointF(head_x, y + h * 0.94),
            QPointF(head_x, shaft_bot),
            QPointF(x, shaft_bot),
        ]
    )


def build_thought_bubble_path_in_rect(rect: QRectF) -> QPainterPath:
    """Builds a cloud callout with two trailing thought circles."""
    r = rect.normalized()
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    path = QPainterPath()
    # Main cloud lobes inside upper ~74% of rect
    cloud = QPainterPath()
    cloud.addEllipse(QRectF(x + w * 0.14, y + h * 0.16, w * 0.34, h * 0.36))
    lobe2 = QPainterPath()
    lobe2.addEllipse(QRectF(x + w * 0.34, y + h * 0.04, w * 0.36, h * 0.38))
    lobe3 = QPainterPath()
    lobe3.addEllipse(QRectF(x + w * 0.56, y + h * 0.16, w * 0.34, h * 0.38))
    lobe4 = QPainterPath()
    lobe4.addEllipse(QRectF(x + w * 0.50, y + h * 0.34, w * 0.42, h * 0.36))
    lobe5 = QPainterPath()
    lobe5.addEllipse(QRectF(x + w * 0.18, y + h * 0.34, w * 0.42, h * 0.36))
    lobe6 = QPainterPath()
    lobe6.addEllipse(QRectF(x + w * 0.06, y + h * 0.26, w * 0.30, h * 0.34))
    for lobe in (lobe2, lobe3, lobe4, lobe5, lobe6):
        cloud = cloud.united(lobe)
    path.addPath(cloud)
    # Trailing thought circles
    path.addEllipse(QRectF(x + w * 0.20, y + h * 0.72, w * 0.13, h * 0.13))
    path.addEllipse(QRectF(x + w * 0.08, y + h * 0.85, w * 0.08, h * 0.08))
    return path


def draw_extended_shape(painter: QPainter, kind: str, rect: QRectF) -> bool:
    """Draws one of the extended Markup shapes inside *rect*. Returns True if handled."""
    k = (kind or "").strip().lower()
    if k == "diamond":
        painter.drawPolygon(build_diamond_polygon_in_rect(rect))
        return True
    if k == "octagon":
        painter.drawPolygon(build_octagon_polygon_in_rect(rect))
        return True
    if k == "block_arrow":
        painter.drawPolygon(build_block_arrow_polygon_in_rect(rect))
        return True
    if k == "thought_bubble":
        painter.drawPath(build_thought_bubble_path_in_rect(rect))
        return True
    return False


def draw_extended_shape_icon(painter: QPainter, kind: str, s: float) -> bool:
    """Draws the ribbon/gallery preview icon for extended shapes."""
    k = (kind or "").strip().lower()
    norm_map = {
        "block_arrow": "block_arrow",
        "thought_bubble": "thought_bubble",
        "diamond": "diamond",
        "octagon": "octagon",
        "octagon_shape": "octagon",
    }
    target = norm_map.get(k)
    if not target:
        return False
    painter.setPen(QPen(QColor("#0078D7"), max(1.4, s * 0.08), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(0, 120, 215, 35))
    draw_extended_shape(painter, target, QRectF(s * 0.12, s * 0.14, s * 0.76, s * 0.72))
    return True


def _draw_face_base(painter: QPainter, rect: QRectF, shadow_off: float, edge_w: float) -> None:
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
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

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 255, 255, 95))
    painter.drawEllipse(QRectF(x + w * 0.24, y + h * 0.10, w * 0.44, h * 0.16))


def _mini_heart_path(cx: float, cy: float, w: float, h: float) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(cx, cy + h * 0.45)
    p.cubicTo(cx - w * 0.55, cy + h * 0.12, cx - w * 0.55, cy - h * 0.38, cx, cy - h * 0.12)
    p.cubicTo(cx + w * 0.55, cy - h * 0.38, cx + w * 0.55, cy + h * 0.12, cx, cy + h * 0.45)
    p.closeSubpath()
    return p


def draw_extended_vector_sticker(painter: QPainter, rect: QRectF, sticker_id: str) -> bool:
    """Renders the 11 extended pure-vector stickers inside *rect*. Returns True if handled."""
    sid = (sticker_id or "").strip().lower()
    if sid not in EXTENDED_STICKER_IDS:
        return False

    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    edge_w = max(1.4, min(w, h) * 0.032)
    shadow_off = max(1.0, min(w, h) * 0.04)
    dark_ink = QColor("#1E293B")

    if sid == "laugh":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(244, 63, 94, 72))
        painter.drawEllipse(QRectF(x + w * 0.14, y + h * 0.46, w * 0.17, h * 0.12))
        painter.drawEllipse(QRectF(x + w * 0.69, y + h * 0.46, w * 0.17, h * 0.12))
        # Happy ^ ^ eyes
        painter.setPen(QPen(dark_ink, max(2.0, min(w, h) * 0.06), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        for ex in (0.25, 0.57):
            painter.drawPolyline(
                QPolygonF(
                    [
                        QPointF(x + w * ex, y + h * 0.40),
                        QPointF(x + w * (ex + 0.09), y + h * 0.31),
                        QPointF(x + w * (ex + 0.18), y + h * 0.40),
                    ]
                )
            )
        # Wide open laughing mouth
        mouth = QPainterPath()
        mouth.moveTo(x + w * 0.25, y + h * 0.53)
        mouth.lineTo(x + w * 0.75, y + h * 0.53)
        mouth.cubicTo(x + w * 0.74, y + h * 0.84, x + w * 0.26, y + h * 0.84, x + w * 0.25, y + h * 0.53)
        mouth.closeSubpath()
        painter.setPen(QPen(dark_ink, max(1.4, min(w, h) * 0.03)))
        painter.setBrush(QColor("#7F1D1D"))
        painter.drawPath(mouth)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRect(QRectF(x + w * 0.30, y + h * 0.54, w * 0.40, h * 0.09))
        painter.setBrush(QColor("#FB7185"))
        painter.drawEllipse(QRectF(x + w * 0.36, y + h * 0.68, w * 0.28, h * 0.12))
        return True

    if sid == "heart_eyes":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        painter.setPen(QPen(QColor("#9F1239"), max(1.0, min(w, h) * 0.02)))
        painter.setBrush(QColor("#E11D48"))
        painter.drawPath(_mini_heart_path(x + w * 0.33, y + h * 0.37, w * 0.22, h * 0.22))
        painter.drawPath(_mini_heart_path(x + w * 0.67, y + h * 0.37, w * 0.22, h * 0.22))
        painter.setPen(QPen(dark_ink, max(2.0, min(w, h) * 0.065), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(x + w * 0.26, y + h * 0.42, w * 0.48, h * 0.34), 200 * 16, 140 * 16)
        return True

    if sid == "cool":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        # Sleek sunglasses
        painter.setPen(QPen(QColor("#0F172A"), max(1.8, min(w, h) * 0.045), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(QColor("#0F172A"))
        painter.drawLine(QPointF(x + w * 0.10, y + h * 0.35), QPointF(x + w * 0.90, y + h * 0.35))
        painter.drawRoundedRect(QRectF(x + w * 0.17, y + h * 0.31, w * 0.28, h * 0.19), 4.0, 4.0)
        painter.drawRoundedRect(QRectF(x + w * 0.55, y + h * 0.31, w * 0.28, h * 0.19), 4.0, 4.0)
        painter.setPen(QPen(QColor(255, 255, 255, 175), max(1.2, min(w, h) * 0.03), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x + w * 0.21, y + h * 0.36), QPointF(x + w * 0.29, y + h * 0.44))
        painter.drawLine(QPointF(x + w * 0.59, y + h * 0.36), QPointF(x + w * 0.67, y + h * 0.44))
        painter.setPen(QPen(dark_ink, max(2.0, min(w, h) * 0.06), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(x + w * 0.28, y + h * 0.44, w * 0.44, h * 0.30), 210 * 16, 120 * 16)
        return True

    if sid == "surprised":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        painter.setPen(QPen(dark_ink, max(1.6, min(w, h) * 0.045), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(x + w * 0.23, y + h * 0.20, w * 0.18, h * 0.10), 20 * 16, 140 * 16)
        painter.drawArc(QRectF(x + w * 0.59, y + h * 0.20, w * 0.18, h * 0.10), 20 * 16, 140 * 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(dark_ink)
        painter.drawEllipse(QRectF(x + w * 0.27, y + h * 0.31, w * 0.12, h * 0.16))
        painter.drawEllipse(QRectF(x + w * 0.61, y + h * 0.31, w * 0.12, h * 0.16))
        painter.setBrush(QColor("#7F1D1D"))
        painter.setPen(QPen(dark_ink, max(1.4, min(w, h) * 0.035)))
        painter.drawEllipse(QRectF(x + w * 0.39, y + h * 0.55, w * 0.22, h * 0.25))
        return True

    if sid == "sad":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        painter.setPen(Qt.NoPen)
        painter.setBrush(dark_ink)
        painter.drawEllipse(QRectF(x + w * 0.27, y + h * 0.33, w * 0.11, h * 0.14))
        painter.drawEllipse(QRectF(x + w * 0.62, y + h * 0.33, w * 0.11, h * 0.14))
        # Frown arc
        painter.setPen(QPen(dark_ink, max(2.0, min(w, h) * 0.06), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(x + w * 0.28, y + h * 0.58, w * 0.44, h * 0.26), 25 * 16, 130 * 16)
        # Teardrop
        tear = QPainterPath()
        tear.moveTo(x + w * 0.72, y + h * 0.47)
        tear.cubicTo(x + w * 0.80, y + h * 0.58, x + w * 0.80, y + h * 0.67, x + w * 0.72, y + h * 0.67)
        tear.cubicTo(x + w * 0.64, y + h * 0.67, x + w * 0.64, y + h * 0.58, x + w * 0.72, y + h * 0.47)
        painter.setPen(QPen(QColor("#1D4ED8"), max(1.0, min(w, h) * 0.025)))
        painter.setBrush(QColor("#60A5FA"))
        painter.drawPath(tear)
        return True

    if sid == "thinking":
        _draw_face_base(painter, rect, shadow_off, edge_w)
        painter.setPen(QPen(dark_ink, max(1.6, min(w, h) * 0.045), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QRectF(x + w * 0.23, y + h * 0.21, w * 0.18, h * 0.10), 20 * 16, 140 * 16)
        painter.drawLine(QPointF(x + w * 0.58, y + h * 0.28), QPointF(x + w * 0.76, y + h * 0.28))
        painter.setPen(Qt.NoPen)
        painter.setBrush(dark_ink)
        painter.drawEllipse(QRectF(x + w * 0.27, y + h * 0.34, w * 0.11, h * 0.13))
        painter.drawEllipse(QRectF(x + w * 0.61, y + h * 0.34, w * 0.11, h * 0.13))
        painter.setPen(QPen(dark_ink, max(1.8, min(w, h) * 0.055), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x + w * 0.36, y + h * 0.60), QPointF(x + w * 0.64, y + h * 0.57))
        # Stylized chin hand
        painter.setPen(QPen(QColor("#B45309"), max(1.2, min(w, h) * 0.03), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QColor("#FDE047"))
        painter.drawRoundedRect(QRectF(x + w * 0.20, y + h * 0.68, w * 0.28, h * 0.22), 4.0, 4.0)
        return True

    if sid == "thumbs_up":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 42))
        painter.drawRoundedRect(QRectF(x + w * 0.14, y + h * 0.44 + shadow_off, w * 0.72, h * 0.46), 6.0, 6.0)
        # Cuff
        painter.setPen(QPen(QColor("#1E3A8A"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QColor("#2563EB"))
        painter.drawRoundedRect(QRectF(x + w * 0.10, y + h * 0.46, w * 0.22, h * 0.42), 3.0, 3.0)
        # Hand + thumb
        hand = QPainterPath()
        hand.moveTo(x + w * 0.32, y + h * 0.48)
        hand.lineTo(x + w * 0.44, y + h * 0.16)
        hand.cubicTo(x + w * 0.47, y + h * 0.08, x + w * 0.59, y + h * 0.10, x + w * 0.58, y + h * 0.22)
        hand.lineTo(x + w * 0.54, y + h * 0.42)
        hand.lineTo(x + w * 0.80, y + h * 0.42)
        hand.cubicTo(x + w * 0.90, y + h * 0.42, x + w * 0.90, y + h * 0.88, x + w * 0.76, y + h * 0.88)
        hand.lineTo(x + w * 0.32, y + h * 0.88)
        hand.closeSubpath()
        hgrad = QLinearGradient(x, y + h * 0.12, x, y + h * 0.88)
        hgrad.setColorAt(0.0, QColor("#FEF08A"))
        hgrad.setColorAt(1.0, QColor("#F59E0B"))
        painter.setPen(QPen(QColor("#B45309"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(hgrad)
        painter.drawPath(hand)
        return True

    if sid == "cross":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 46))
        painter.drawEllipse(rect.translated(0.0, shadow_off))
        cgrad = QRadialGradient(QPointF(x + w * 0.35, y + h * 0.28), max(w, h) * 0.72)
        cgrad.setColorAt(0.0, QColor("#FCA5A5"))
        cgrad.setColorAt(0.4, QColor("#EF4444"))
        cgrad.setColorAt(1.0, QColor("#B91C1C"))
        painter.setPen(QPen(QColor("#7F1D1D"), edge_w))
        painter.setBrush(cgrad)
        painter.drawEllipse(rect)
        painter.setPen(QPen(QColor("#FFFFFF"), max(2.6, min(w, h) * 0.11), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.30), QPointF(x + w * 0.70, y + h * 0.70))
        painter.drawLine(QPointF(x + w * 0.70, y + h * 0.30), QPointF(x + w * 0.30, y + h * 0.70))
        return True

    if sid == "warning":
        tri = QPolygonF(
            [
                QPointF(x + w * 0.50, y + h * 0.08),
                QPointF(x + w * 0.92, y + h * 0.88),
                QPointF(x + w * 0.08, y + h * 0.88),
            ]
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 44))
        painter.drawPolygon(tri.translated(0.0, shadow_off))
        wgrad = QLinearGradient(x, y + h * 0.1, x, y + h * 0.9)
        wgrad.setColorAt(0.0, QColor("#FDE047"))
        wgrad.setColorAt(1.0, QColor("#F59E0B"))
        painter.setPen(QPen(QColor("#92400E"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(wgrad)
        painter.drawPolygon(tri)
        painter.setPen(QPen(dark_ink, max(2.4, min(w, h) * 0.095), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x + w * 0.50, y + h * 0.36), QPointF(x + w * 0.50, y + h * 0.62))
        painter.setPen(Qt.NoPen)
        painter.setBrush(dark_ink)
        d = max(2.6, min(w, h) * 0.10)
        painter.drawEllipse(QRectF(x + w * 0.50 - d * 0.5, y + h * 0.72, d, d))
        return True

    if sid == "pin":
        pin = QPainterPath()
        pin.moveTo(x + w * 0.50, y + h * 0.94)
        pin.cubicTo(x + w * 0.20, y + h * 0.62, x + w * 0.18, y + h * 0.48, x + w * 0.18, y + h * 0.38)
        pin.cubicTo(x + w * 0.18, y + h * 0.16, x + w * 0.34, y + h * 0.06, x + w * 0.50, y + h * 0.06)
        pin.cubicTo(x + w * 0.66, y + h * 0.06, x + w * 0.82, y + h * 0.16, x + w * 0.82, y + h * 0.38)
        pin.cubicTo(x + w * 0.82, y + h * 0.48, x + w * 0.80, y + h * 0.62, x + w * 0.50, y + h * 0.94)
        pin.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 44))
        painter.drawPath(pin.translated(0.0, shadow_off))
        pgrad = QLinearGradient(x, y + h * 0.06, x, y + h * 0.94)
        pgrad.setColorAt(0.0, QColor("#FB7185"))
        pgrad.setColorAt(0.5, QColor("#E11D48"))
        pgrad.setColorAt(1.0, QColor("#9F1239"))
        painter.setPen(QPen(QColor("#881337"), edge_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(pgrad)
        painter.drawPath(pin)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(x + w * 0.36, y + h * 0.24, w * 0.28, h * 0.28))
        return True

    if sid == "sparkles":
        def _four_pt(cx: float, cy: float, rx: float, ry: float) -> QPolygonF:
            return QPolygonF(
                [
                    QPointF(cx, cy - ry),
                    QPointF(cx + rx * 0.28, cy - ry * 0.28),
                    QPointF(cx + rx, cy),
                    QPointF(cx + rx * 0.28, cy + ry * 0.28),
                    QPointF(cx, cy + ry),
                    QPointF(cx - rx * 0.28, cy + ry * 0.28),
                    QPointF(cx - rx, cy),
                    QPointF(cx - rx * 0.28, cy - ry * 0.28),
                ]
            )

        painter.setPen(QPen(QColor("#D97706"), max(1.2, min(w, h) * 0.025), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QColor("#FACC15"))
        painter.drawPolygon(_four_pt(x + w * 0.44, y + h * 0.46, w * 0.36, h * 0.36))
        painter.setBrush(QColor("#FDE047"))
        painter.drawPolygon(_four_pt(x + w * 0.78, y + h * 0.24, w * 0.16, h * 0.16))
        painter.drawPolygon(_four_pt(x + w * 0.74, y + h * 0.76, w * 0.14, h * 0.14))
        return True

    return False
