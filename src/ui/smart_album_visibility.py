"""
Shared visibility preferences, vector glyphs, and menu builder for built-in
Smart Albums and Library Maintenance views across LeftNavigationDock and AlbumsView.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QMenu

from src.db.library_maintenance_ops import MAINTENANCE_SMART_ALBUMS

SETTINGS_ORG = "EssentialsPhotoGallery"
SETTINGS_APP = "EssentialsPhotoGallery"

BUILTIN_SMART_PREF_DEFS: tuple[tuple[str, str, str, bool], ...] = (
    ("favourites", "smart_show_favourites", "Show Favourites", True),
    ("picked", "smart_show_picked", "Show Picked", True),
    ("rejected", "smart_show_rejected", "Show Rejected", True),
    ("unflagged", "smart_show_unflagged", "Show Unflagged", False),
    ("recently_added", "smart_show_recently_added", "Show Recently Added", True),
    ("last_import", "smart_show_last_import", "Show Last Import", True),
)

MAINT_PREF_PREFIX = "smart_show_maint_"


def _to_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return default


def load_builtin_smart_visibility_prefs(settings: QSettings | None = None) -> dict[str, Any]:
    """Load built-in Smart Album and per-item Library Maintenance visibility flags."""
    s = settings if settings is not None else QSettings(SETTINGS_ORG, SETTINGS_APP)
    builtins: dict[str, bool] = {}
    for key, qkey, _label, default in BUILTIN_SMART_PREF_DEFS:
        builtins[key] = _to_bool(s.value(qkey, default), default)
    maint: dict[str, bool] = {}
    for item in MAINTENANCE_SMART_ALBUMS:
        mkey = item["key"]
        maint[mkey] = _to_bool(s.value(f"{MAINT_PREF_PREFIX}{mkey}", False), False)
    return {"builtins": builtins, "maintenance": maint}


def save_builtin_smart_visibility_prefs(
    *,
    builtins: dict[str, bool] | None = None,
    maintenance: dict[str, bool] | None = None,
    settings: QSettings | None = None,
) -> None:
    """Persist built-in Smart Album and Library Maintenance visibility flags to QSettings."""
    s = settings if settings is not None else QSettings(SETTINGS_ORG, SETTINGS_APP)
    if builtins is not None:
        for key, qkey, _label, _default in BUILTIN_SMART_PREF_DEFS:
            if key in builtins:
                s.setValue(qkey, bool(builtins[key]))
    if maintenance is not None:
        for item in MAINTENANCE_SMART_ALBUMS:
            mkey = item["key"]
            if mkey in maintenance:
                s.setValue(f"{MAINT_PREF_PREFIX}{mkey}", bool(maintenance[mkey]))


_GLYPH_CACHE: dict[tuple[str, int, str], QPixmap] = {}


def make_maintenance_glyph_pixmap(kind: str, size: int = 13, *, color_hex: str = "#64748B") -> QPixmap:
    """Render a crisp 2x-DPR colourful vector glyph for a built-in Smart Album or Library Maintenance item."""
    cache_key = (kind, int(size), str(color_hex))
    cached = _GLYPH_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached

    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(dpr, dpr)
    s = size / 16.0
    col = QColor(color_hex)

    if kind == "unflagged":
        p.setPen(QPen(col, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(4.0 * s, 2.2 * s), QPointF(4.0 * s, 13.8 * s))
        banner = QPolygonF([QPointF(4.0 * s, 2.5 * s), QPointF(13.0 * s, 5.5 * s), QPointF(4.0 * s, 8.8 * s)])
        p.drawPolygon(banner)
    elif kind == "maintenance:ungeotagged":
        # Sky-blue map pin with crisp coral slash
        pin_grad = QLinearGradient(8.0 * s, 2.0 * s, 8.0 * s, 13.6 * s)
        pin_grad.setColorAt(0.0, QColor("#38BDF8"))
        pin_grad.setColorAt(1.0, QColor("#0284C7"))
        p.setPen(QPen(QColor("#0369A1"), 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(pin_grad)
        pin = QPainterPath()
        pin.moveTo(8.0 * s, 13.6 * s)
        pin.cubicTo(4.2 * s, 9.8 * s, 3.6 * s, 7.6 * s, 3.6 * s, 6.2 * s)
        pin.arcTo(3.6 * s, 2.0 * s, 8.8 * s, 8.4 * s, 180, -180)
        pin.cubicTo(12.4 * s, 7.6 * s, 11.8 * s, 9.8 * s, 8.0 * s, 13.6 * s)
        p.drawPath(pin)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(8.0 * s, 6.0 * s), 1.6 * s, 1.6 * s)
        p.setPen(QPen(QColor("#EF4444"), 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(2.5 * s, 13.5 * s), QPointF(13.5 * s, 2.5 * s))
    elif kind == "maintenance:missing_date":
        # Blue calendar body with warm coral header bar & rings
        p.setPen(QPen(QColor("#2563EB"), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QColor("#EFF6FF"))
        p.drawRoundedRect(int(2.4 * s), int(3.6 * s), int(11.2 * s), int(10.0 * s), 1.8 * s, 1.8 * s)
        hdr = QPainterPath()
        hdr.addRoundedRect(2.4 * s, 3.6 * s, 11.2 * s, 3.3 * s, 1.5 * s, 1.5 * s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#EF4444"))
        p.drawPath(hdr)
        p.setPen(QPen(QColor("#60A5FA"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(5.5 * s, 2.1 * s), QPointF(5.5 * s, 4.4 * s))
        p.drawLine(QPointF(10.5 * s, 2.1 * s), QPointF(10.5 * s, 4.4 * s))
        # Coral missing-date mark
        p.setPen(QPen(QColor("#EF4444"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(6.0 * s, 10.2 * s), QPointF(10.0 * s, 10.2 * s))
    elif kind == "maintenance:unrated":
        # Warm gold outline star with soft inner sheen
        pts = []
        for i in range(10):
            ang = -math.pi / 2.0 + i * (math.pi / 5.0)
            rad = (6.0 if i % 2 == 0 else 2.6) * s
            pts.append(QPointF(8.0 * s + rad * math.cos(ang), 8.2 * s + rad * math.sin(ang)))
        star_grad = QLinearGradient(8.0 * s, 2.2 * s, 8.0 * s, 13.8 * s)
        star_grad.setColorAt(0.0, QColor("#FDE047"))
        star_grad.setColorAt(1.0, QColor("#F59E0B"))
        p.setPen(QPen(star_grad, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QColor(251, 191, 36, 48))
        p.drawPolygon(QPolygonF(pts))
    elif kind == "maintenance:untagged":
        # Teal/cyan luggage tag with white eyelet hole
        tag_grad = QLinearGradient(2.6 * s, 2.6 * s, 13.2 * s, 13.2 * s)
        tag_grad.setColorAt(0.0, QColor("#38BDF8"))
        tag_grad.setColorAt(1.0, QColor("#0EA5E9"))
        p.setPen(QPen(QColor("#0369A1"), 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(tag_grad)
        tag = QPolygonF([
            QPointF(2.5 * s, 8.2 * s), QPointF(8.1 * s, 2.6 * s),
            QPointF(13.4 * s, 2.6 * s), QPointF(13.4 * s, 7.9 * s), QPointF(7.8 * s, 13.5 * s),
        ])
        p.drawPolygon(tag)
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(10.8 * s, 5.2 * s), 1.2 * s, 1.2 * s)
    elif kind == "maintenance:untagged_people":
        # Indigo/blue person silhouette with warm amber badge dot
        p_grad = QLinearGradient(7.2 * s, 2.6 * s, 7.2 * s, 13.6 * s)
        p_grad.setColorAt(0.0, QColor("#60A5FA"))
        p_grad.setColorAt(1.0, QColor("#3B82F6"))
        p.setPen(QPen(QColor("#1D4ED8"), 0.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(p_grad)
        p.drawEllipse(QPointF(7.0 * s, 5.2 * s), 2.5 * s, 2.5 * s)
        arc = QPainterPath()
        arc.moveTo(2.4 * s, 13.5 * s)
        arc.cubicTo(2.4 * s, 9.2 * s, 11.6 * s, 9.2 * s, 11.6 * s, 13.5 * s)
        arc.closeSubpath()
        p.drawPath(arc)
        # Warm amber unconfirmed badge
        p.setPen(QPen(QColor("#FFFFFF"), 0.9))
        p.setBrush(QColor("#F59E0B"))
        p.drawEllipse(QPointF(12.2 * s, 4.4 * s), 2.2 * s, 2.2 * s)
    elif kind == "maintenance:broom":
        # Diagonal wood handle (top-right -> center) with specular highlight
        handle_grad = QLinearGradient(13.2 * s, 2.0 * s, 8.2 * s, 7.6 * s)
        handle_grad.setColorAt(0.0, QColor("#D97706"))
        handle_grad.setColorAt(1.0, QColor("#92400E"))
        p.setPen(QPen(handle_grad, 2.0 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(13.2 * s, 2.2 * s), QPointF(8.6 * s, 7.3 * s))
        p.setPen(QPen(QColor("#FDE68A"), 0.65 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(12.8 * s, 2.1 * s), QPointF(8.9 * s, 6.4 * s))

        # Lower-left sweeping bristles fan (golden-amber gradient)
        bristle_grad = QLinearGradient(6.2 * s, 8.0 * s, 4.2 * s, 14.0 * s)
        bristle_grad.setColorAt(0.0, QColor("#FDE047"))
        bristle_grad.setColorAt(1.0, QColor("#F59E0B"))
        bristles = QPolygonF([
            QPointF(5.6 * s, 7.8 * s),
            QPointF(9.9 * s, 10.3 * s),
            QPointF(7.9 * s, 14.2 * s),
            QPointF(2.1 * s, 11.7 * s),
        ])
        p.setPen(QPen(QColor("#B45309"), 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(bristle_grad)
        p.drawPolygon(bristles)
        # Fine bristle divider lines
        p.setPen(QPen(QColor("#B45309"), 0.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(5.8 * s, 9.7 * s), QPointF(4.0 * s, 12.5 * s))
        p.drawLine(QPointF(7.5 * s, 10.5 * s), QPointF(5.7 * s, 13.3 * s))
        p.drawLine(QPointF(8.8 * s, 11.1 * s), QPointF(7.1 * s, 13.8 * s))

        # Vibrant azure/teal binding collar angled perpendicular to handle
        collar_grad = QLinearGradient(6.2 * s, 6.2 * s, 10.6 * s, 9.8 * s)
        collar_grad.setColorAt(0.0, QColor("#38BDF8"))
        collar_grad.setColorAt(1.0, QColor("#0284C7"))
        collar = QPolygonF([
            QPointF(6.5 * s, 6.1 * s),
            QPointF(10.8 * s, 8.6 * s),
            QPointF(9.8 * s, 10.3 * s),
            QPointF(5.5 * s, 7.8 * s),
        ])
        p.setPen(QPen(QColor("#0369A1"), 0.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(collar_grad)
        p.drawPolygon(collar)

        # Crisp 4-point sparkle accent in upper-left empty space
        cx, cy = 3.8 * s, 4.1 * s
        sp = QPainterPath()
        sp.moveTo(cx, cy - 2.3 * s)
        sp.quadTo(cx + 0.35 * s, cy - 0.35 * s, cx + 2.3 * s, cy)
        sp.quadTo(cx + 0.35 * s, cy + 0.35 * s, cx, cy + 2.3 * s)
        sp.quadTo(cx - 0.35 * s, cy + 0.35 * s, cx - 2.3 * s, cy)
        sp.quadTo(cx - 0.35 * s, cy - 0.35 * s, cx, cy - 2.3 * s)
        sp.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#38BDF8"))
        p.drawPath(sp)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, cy), 0.7 * s, 0.7 * s)
    elif kind == "maintenance:offline_missing":
        warn_grad = QLinearGradient(8.0 * s, 2.2 * s, 8.0 * s, 13.4 * s)
        warn_grad.setColorAt(0.0, QColor("#FBBF24"))
        warn_grad.setColorAt(1.0, QColor("#F59E0B"))
        p.setPen(QPen(QColor("#B45309"), 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(warn_grad)
        tri = QPolygonF([QPointF(8.0 * s, 2.2 * s), QPointF(14.2 * s, 13.4 * s), QPointF(1.8 * s, 13.4 * s)])
        p.drawPolygon(tri)
        p.setPen(QPen(QColor("#FFFFFF"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(8.0 * s, 6.2 * s), QPointF(8.0 * s, 9.6 * s))
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(8.0 * s, 11.4 * s), 0.85 * s, 0.85 * s)
    elif kind == "favourites":
        p.setPen(Qt.PenStyle.NoPen)
        cx, cy, r = size / 2.0, size / 2.0, size * 0.36
        grad = QLinearGradient(cx, cy - r, cx, cy + r)
        grad.setColorAt(0.0, QColor("#FB7185"))
        grad.setColorAt(1.0, QColor("#E11D48"))
        p.setBrush(grad)
        hpath = QPainterPath()
        hpath.moveTo(cx, cy + 1.0 * r)
        hpath.cubicTo(cx - 1.15 * r, cy + 0.30 * r, cx - 1.20 * r, cy - 0.72 * r, cx - 0.64 * r, cy - 0.96 * r)
        hpath.cubicTo(cx - 0.28 * r, cy - 1.12 * r, cx - 0.06 * r, cy - 0.76 * r, cx, cy - 0.46 * r)
        hpath.cubicTo(cx + 0.06 * r, cy - 0.76 * r, cx + 0.28 * r, cy - 1.12 * r, cx + 0.64 * r, cy - 0.96 * r)
        hpath.cubicTo(cx + 1.20 * r, cy - 0.72 * r, cx + 1.15 * r, cy + 0.30 * r, cx, cy + 1.0 * r)
        p.drawPath(hpath)
    elif kind == "picked":
        banner = QPolygonF([QPointF(4.5 * s, 2.5 * s), QPointF(13.5 * s, 5.5 * s), QPointF(4.5 * s, 8.8 * s)])
        grad = QLinearGradient(4.5 * s, 2.5 * s, 4.5 * s, 9.0 * s)
        grad.setColorAt(0.0, QColor("#F87171"))
        grad.setColorAt(1.0, QColor("#DC2626"))
        p.setPen(QPen(QColor("#991B1B"), 0.8))
        p.setBrush(grad)
        p.drawPolygon(banner)
        p.setPen(QPen(QColor("#94A3B8"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(4.0 * s, 2.2 * s), QPointF(4.0 * s, 13.8 * s))
    elif kind == "rejected":
        p.setPen(QPen(QColor("#94A3B8"), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(4.0 * s, 2.2 * s), QPointF(4.0 * s, 13.8 * s))
        banner = QPolygonF([QPointF(4.0 * s, 2.5 * s), QPointF(13.0 * s, 5.5 * s), QPointF(4.0 * s, 8.8 * s)])
        p.drawPolygon(banner)
        p.setPen(QPen(QColor("#EF4444"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(2.5 * s, 13.2 * s), QPointF(13.5 * s, 2.5 * s))
    elif kind == "recently_added":
        p.setPen(QPen(QColor("#2563EB"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(8.0 * s, 8.0 * s), 5.6 * s, 5.6 * s)
        p.drawLine(QPointF(8.0 * s, 4.6 * s), QPointF(8.0 * s, 8.2 * s))
        p.drawLine(QPointF(8.0 * s, 8.2 * s), QPointF(10.8 * s, 9.6 * s))

    p.end()
    pm.setDevicePixelRatio(dpr)
    _GLYPH_CACHE[cache_key] = pm
    return pm


def make_maintenance_icon(mkey: str, size: int = 16, *, color_hex: str = "#64748B") -> QIcon:
    """Return a cached QIcon for a Library Maintenance item key."""
    return QIcon(make_maintenance_glyph_pixmap(f"maintenance:{mkey}", size, color_hex=color_hex))


def populate_maintenance_visibility_submenu(
    parent_menu: QMenu,
    maint_prefs: dict[str, bool],
    on_toggle_one: Callable[[str, bool], None],
    on_set_all: Callable[[bool], None],
    *,
    menu_style: str = "",
) -> QMenu:
    """Attach a checkable 'Library Maintenance ▸' submenu with Show all / Hide all."""
    sub = parent_menu.addMenu(make_maintenance_icon("broom", 16), "Library Maintenance")
    if menu_style:
        sub.setStyleSheet(menu_style)
    for item in MAINTENANCE_SMART_ALBUMS:
        mkey = item["key"]
        act = QAction(item["name"], sub)
        act.setCheckable(True)
        act.setChecked(bool(maint_prefs.get(mkey, False)))
        act.toggled.connect(lambda checked, k=mkey: on_toggle_one(k, checked))
        sub.addAction(act)
    sub.addSeparator()
    act_all = QAction("Show all", sub)
    act_all.triggered.connect(lambda _c=False: on_set_all(True))
    sub.addAction(act_all)
    act_none = QAction("Hide all", sub)
    act_none.triggered.connect(lambda _c=False: on_set_all(False))
    sub.addAction(act_none)
    return sub
