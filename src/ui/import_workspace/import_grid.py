"""
Virtualized 60 FPS Import Review Grid (`src/ui/import_workspace/import_grid.py`).

Uses a packed group-row model (`QListView` + `QAbstractListModel` + `QStyledItemDelegate`)
so thousands of camera/SD/cloud candidates render smoothly with:
- Collapsible Date / Event group headers with tri-state checkbox & clickable inline event pill
- Rounded photo/video tiles (`8 px` radius) with top-left checkbox, top-right format badges,
  duplicate dim + bottom pill (`Imported`, `In library`, `In library · edited`), and footer
- Dynamic card zoom (`104–280 px`, persisted in `get_app_settings()` `"ui/import_card_size"`)
- Viewport-only lazy thumbnail decoding (bounded 2-thread local pool + serialized MTP worker)
- Bounded LRU pixmap cache (`max_items=600`)
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QByteArray,
    QBuffer,
    QEvent,
    QIODevice,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLineEdit,
    QListView,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
    QWidget,
)

from src.core.import_engine import ImportCandidate
from src.imaging.raw_fast_thumb import extract_tiff_embedded_jpeg
from src.ui.app_state_helper import get_app_settings
from src.ui.theme_tokens import ThemeTokens, draw_chevron, get_theme_tokens, menu_stylesheet, scrollbar_qss
from src.utils.paths import is_cloud_only_file
from src.utils.wpd_mtp import MtpDeviceSession

logger = logging.getLogger(__name__)

MIN_CARD_SIZE = 104
MAX_CARD_SIZE = 280
DEFAULT_CARD_SIZE = 152

_CARD_PAD = 12
_CARD_GAP = 10
_FOOTER_H = 34
_HEADER_H = 38
_HEADER_GAP = 6
_MAX_CACHE_ITEMS = 600


@dataclass
class ImportGroupData:
    group_key: str
    title: str
    items: list[ImportCandidate] = field(default_factory=list)
    event_name: str = ""
    suggested_location: str = ""
    collapsed: bool = False


@dataclass
class _ImportRow:
    kind: str  # "header" | "tiles"
    group: ImportGroupData
    items: list[ImportCandidate] = field(default_factory=list)


class _ThumbSignals(QObject):
    ready = Signal(int, str, object)  # (gen, item_id, QImage)
    pending = Signal(int, str)  # (gen, item_id) — WTS_E_EXTRACTIONPENDING retryable


class _LocalThumbWorker(QRunnable):
    """Decodes a single local/RAW/cloud-safe thumbnail off the GUI thread."""

    def __init__(
        self,
        gen: int,
        cand: ImportCandidate,
        max_px: int,
        cancel_ev: threading.Event,
        signals: _ThumbSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._cand = cand
        self._max_px = max(96, int(max_px))
        self._cancel = cancel_ev
        self._signals = signals

    def run(self) -> None:
        if self._cancel.is_set():
            return
        cand = self._cand
        img: QImage | None = None
        try:
            if cand.thumbnail_bytes:
                img = _decode_qimage_from_bytes(cand.thumbnail_bytes, self._max_px)
            elif cand.is_video or cand.is_cloud_only or is_cloud_only_file(cand.source_path):
                # Use Windows Shell thumbnail provider without hydrating OneDrive placeholders
                # or cold-loading cv2/FFmpeg for local videos
                from src.utils.shell_thumbnail import get_shell_thumbnail_bgra_status

                res, status = get_shell_thumbnail_bgra_status(cand.source_path, size=self._max_px)
                if status == "pending":
                    if not self._cancel.is_set():
                        try:
                            self._signals.pending.emit(self._gen, cand.item_id)
                        except RuntimeError:
                            pass
                    return
                if res is not None:
                    w, h, bgra = res
                    raw_img = QImage(bgra, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied)
                    if not raw_img.isNull():
                        img = raw_img.copy()
            else:
                if cand.is_raw:
                    raw_jpeg = extract_tiff_embedded_jpeg(cand.source_path, min_bytes=4096)
                    if raw_jpeg:
                        img = _decode_qimage_from_bytes(raw_jpeg, self._max_px)
                if img is None or img.isNull():
                    reader = QImageReader(str(cand.source_path))
                    reader.setAutoTransform(True)
                    orig_sz = reader.size()
                    if orig_sz.isValid() and max(orig_sz.width(), orig_sz.height()) > self._max_px:
                        scaled = orig_sz.scaled(self._max_px, self._max_px, Qt.AspectRatioMode.KeepAspectRatio)
                        reader.setScaledSize(scaled)
                    decoded = reader.read()
                    if not decoded.isNull():
                        img = decoded
        except Exception:
            return
        if self._cancel.is_set() or img is None or img.isNull():
            return
        try:
            self._signals.ready.emit(self._gen, cand.item_id, img)
        except RuntimeError:
            pass


class _MtpThumbBatchWorker(QRunnable):
    """Single serialized MTP worker fetching visible thumbnails without contesting copy transfers."""

    def __init__(
        self,
        gen: int,
        device_id: str,
        items: list[ImportCandidate],
        max_px: int,
        cancel_ev: threading.Event,
        signals: _ThumbSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._device_id = device_id
        self._items = items
        self._max_px = max(96, int(max_px))
        self._cancel = cancel_ev
        self._signals = signals

    def run(self) -> None:
        if self._cancel.is_set() or not self._items:
            return
        try:
            with MtpDeviceSession(self._device_id) as sess:
                for cand in self._items:
                    if self._cancel.is_set():
                        break
                    if not cand.mtp_object_id or cand.is_video:
                        continue
                    raw = sess.fetch_thumbnail(cand.mtp_object_id)
                    if not raw or self._cancel.is_set():
                        continue
                    img = _decode_qimage_from_bytes(raw, self._max_px)
                    if img is not None and not img.isNull():
                        try:
                            self._signals.ready.emit(self._gen, cand.item_id, img)
                        except RuntimeError:
                            break
        except Exception as exc:
            logger.debug("MTP thumbnail batch stopped: %s", exc)


def _decode_qimage_from_bytes(data: bytes, max_px: int) -> QImage | None:
    if not data:
        return None
    buf = QBuffer()
    buf.setData(data)
    if buf.open(QIODevice.OpenModeFlag.ReadOnly):
        reader = QImageReader(buf)
        reader.setAutoTransform(True)
        orig_sz = reader.size()
        if orig_sz.isValid() and max(orig_sz.width(), orig_sz.height()) > max_px:
            reader.setScaledSize(orig_sz.scaled(max_px, max_px, Qt.AspectRatioMode.KeepAspectRatio))
        img = reader.read()
        buf.close()
        if not img.isNull():
            return img
    fallback = QImage.fromData(data)
    if fallback.isNull():
        return None
    if max(fallback.width(), fallback.height()) > max_px:
        fallback = fallback.scaled(max_px, max_px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return fallback


def _paint_checkbox(p: QPainter, rect: QRect, state: Qt.CheckState, tok: ThemeTokens) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = QRectF(rect)
    if state in (Qt.CheckState.Checked, Qt.CheckState.PartiallyChecked):
        p.setBrush(QColor(tok.accent))
        p.setPen(QPen(QColor(tok.accent), 1.0))
    else:
        bg = QColor(18, 22, 28, 170) if tok.is_dark else QColor(255, 255, 255, 220)
        border = QColor(220, 228, 240, 210) if tok.is_dark else QColor(90, 102, 120, 200)
        p.setBrush(bg)
        p.setPen(QPen(border, 1.25))
    p.drawRoundedRect(r, 4.0, 4.0)

    pen = QPen(QColor("#FFFFFF"), 1.9)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if state == Qt.CheckState.Checked:
        p.drawLine(QPoint(rect.left() + 4, rect.center().y()), QPoint(rect.center().x() - 1, rect.bottom() - 4))
        p.drawLine(QPoint(rect.center().x() - 1, rect.bottom() - 4), QPoint(rect.right() - 4, rect.top() + 4))
    elif state == Qt.CheckState.PartiallyChecked:
        y = rect.center().y()
        p.drawLine(QPoint(rect.left() + 4, y), QPoint(rect.right() - 4, y))
    p.restore()


def _group_check_state(group: ImportGroupData) -> Qt.CheckState:
    if not group.items:
        return Qt.CheckState.Unchecked
    sel = sum(1 for it in group.items if it.selected)
    if sel == 0:
        return Qt.CheckState.Unchecked
    if sel == len(group.items):
        return Qt.CheckState.Checked
    return Qt.CheckState.PartiallyChecked


def _dup_badge_label(status: str) -> str:
    if status == "imported_before":
        return "Imported ✓"
    if status == "in_library_exact":
        return "In library ✓"
    if status == "in_library_modified":
        return "In library · edited"
    return ""


def _dup_tooltip_text(cand: ImportCandidate) -> str:
    if cand.dup_status == "imported_before":
        return (
            f"{cand.filename}\n\n"
            "Already imported previously (matched in import history).\n"
            "Unchecked by default — check the box manually to re-import."
        )
    if cand.dup_status == "in_library_exact":
        return (
            f"{cand.filename}\n\n"
            "Already in your library (exact match).\n"
            "Unchecked by default — check the box manually to re-import."
        )
    if cand.dup_status == "in_library_modified":
        return (
            f"{cand.filename}\n\n"
            "Already in your library (tagged or edited since import).\n"
            "Unchecked by default — check the box manually to re-import."
        )
    return ""


class _ImportGridModel(QAbstractListModel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[_ImportRow] = []

    def set_rows(self, rows: list[_ImportRow]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_at(self, row: int) -> _ImportRow | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._rows[index.row()]
        return None


class _ImportGridDelegate(QStyledItemDelegate):
    def __init__(self, view: ImportGridView) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        row: _ImportRow | None = index.data(Qt.ItemDataRole.UserRole)
        vp_w = max(240, self._view.viewport().width())
        if row is None:
            return QSize(vp_w, 0)
        if row.kind == "header":
            return QSize(vp_w, _HEADER_H + _HEADER_GAP)
        tile_h = self._view.card_size() + _FOOTER_H
        return QSize(vp_w, tile_h + _CARD_GAP)

    def header_hit_rects(self, rect: QRect, row: _ImportRow) -> dict[str, QRect]:
        y = rect.top() + 4
        h = _HEADER_H - 4
        hdr = QRect(rect.left() + _CARD_PAD, y, max(120, rect.width() - 2 * _CARD_PAD), h)
        chev = QRect(hdr.left() + 8, hdr.center().y() - 9, 18, 18)
        chk = QRect(chev.right() + 6, hdr.center().y() - 9, 18, 18)

        # Compute event pill area near right-middle
        g = row.group
        label = g.event_name.strip() or (f"📍 {g.suggested_location}" if g.suggested_location else "Add event name…")
        pill_w = min(max(130, len(label) * 7 + 26), max(130, hdr.width() // 2))
        pill_x = max(chk.right() + 180, hdr.right() - pill_w - 10)
        if pill_x + pill_w > hdr.right() - 8:
            pill_w = max(90, hdr.right() - 8 - pill_x)
        pill = QRect(pill_x, hdr.center().y() - 12, pill_w, 24)
        return {"header": hdr, "chevron": chev, "checkbox": chk, "event_pill": pill}

    def tile_rect(self, row_rect: QRect, col_idx: int) -> QRect:
        sz = self._view.card_size()
        x = row_rect.left() + _CARD_PAD + col_idx * (sz + _CARD_GAP)
        return QRect(x, row_rect.top(), sz, sz + _FOOTER_H)

    def tile_checkbox_rect(self, tile_rect: QRect) -> QRect:
        return QRect(tile_rect.left() + 8, tile_rect.top() + 8, 18, 18)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        row: _ImportRow | None = index.data(Qt.ItemDataRole.UserRole)
        if row is None:
            return
        tok = self._view.tokens()
        if row.kind == "header":
            self._paint_header(painter, option.rect, row, tok)
        else:
            for col_idx, cand in enumerate(row.items):
                self._paint_tile(painter, self.tile_rect(option.rect, col_idx), cand, tok)

    def _paint_header(self, p: QPainter, rect: QRect, row: _ImportRow, tok: ThemeTokens) -> None:
        g = row.group
        hits = self.header_hit_rects(rect, row)
        hdr = hits["header"]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Borderless gallery-style header: chevron + checkbox + 13.5pt blue title + subtitle + single divider line
        draw_chevron(p, hits["chevron"], expanded=not g.collapsed, color=tok.text_secondary, size=8.0)

        # Group checkbox
        _paint_checkbox(p, hits["checkbox"], _group_check_state(g), tok)

        # Date title (matching main gallery Segoe UI section header)
        title_font = QFont("Segoe UI", 13)
        title_font.setBold(False)
        p.setFont(title_font)
        p.setPen(QColor("#60A5FA" if tok.is_dark else "#29588C"))
        tx = hits["checkbox"].right() + 10
        title_fm = QFontMetrics(title_font)
        title_w = title_fm.horizontalAdvance(g.title)
        p.drawText(QRect(tx, hdr.top(), title_w + 8, hdr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, g.title)

        new_cnt = sum(1 for it in g.items if it.dup_status == "new")
        sel_cnt = sum(1 for it in g.items if it.selected)
        if g.items and new_cnt == 0:
            sub_text = (
                f"({len(g.items)} items · all imported · {sel_cnt} selected)"
                if sel_cnt > 0
                else f"({len(g.items)} items · all imported)"
            )
        elif new_cnt != len(g.items):
            sub_text = f"({new_cnt} new · {sel_cnt} selected)"
        else:
            sub_text = f"({len(g.items)} items · {sel_cnt} selected)"
        sub_font = QFont("Segoe UI", 9)
        sub_font.setBold(False)
        p.setFont(sub_font)
        p.setPen(QColor(tok.text_secondary))
        sub_fm = QFontMetrics(sub_font)
        sub_w = sub_fm.horizontalAdvance(sub_text) + 6
        sx = tx + title_w + 10
        pill = hits["event_pill"]
        avail_sub = max(0, pill.left() - sx - 10)
        if avail_sub > 24:
            draw_w = min(sub_w, avail_sub)
            p.drawText(QRect(sx, hdr.top() + 1, draw_w, hdr.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sub_text)
            # Subtle single horizontal divider line between subtitle and event pill
            line_x = sx + draw_w + 10
            line_right = pill.left() - 12
            if line_x < line_right - 16:
                line_y = hdr.center().y() + 2
                p.setPen(QPen(QColor("#2E3440" if tok.is_dark else "#E5EEF7"), 1.0))
                p.drawLine(line_x, line_y, line_right, line_y)

        # Event name pill (subtle when empty, accented when set)
        has_ev = bool(g.event_name.strip())
        pill_bg = QColor(tok.selection_bg) if has_ev else QColor(tok.bg_elevated)
        pill_border = QColor(tok.accent) if has_ev else QColor(tok.border_subtle)
        p.setBrush(pill_bg)
        p.setPen(QPen(pill_border, 1.0))
        p.drawRoundedRect(QRectF(pill), 11.0, 11.0)

        ev_text = g.event_name.strip() or (f"📍 {g.suggested_location}" if g.suggested_location else "Add event name…")
        p.setPen(QColor(tok.text_primary if has_ev else tok.text_secondary))
        ev_fm = QFontMetrics(sub_font)
        elided = ev_fm.elidedText(ev_text, Qt.TextElideMode.ElideRight, max(20, pill.width() - 18))
        p.drawText(pill.adjusted(9, 0, -9, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        p.restore()

    def _paint_tile(self, p: QPainter, rect: QRect, cand: ImportCandidate, tok: ThemeTokens) -> None:
        sz = self._view.card_size()
        thumb_rect = QRect(rect.left(), rect.top(), sz, sz)
        footer_rect = QRect(rect.left() + 2, thumb_rect.bottom() + 4, sz - 4, _FOOTER_H - 4)

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Borderless unselected tiles (matching main gallery); crisp highlight box only when focused/highlighted
        is_highlighted = self._view.is_item_highlighted(cand.item_id) or (
            not self._view.highlighted_item_ids() and self._view.focused_item_id() == cand.item_id
        )
        if is_highlighted:
            p.setBrush(QColor(tok.selection_bg))
            p.setPen(QPen(QColor(tok.accent), 2.0))
            p.drawRoundedRect(QRectF(rect).adjusted(-2.0, -2.0, 2.0, 2.0), 6.0, 6.0)

        # Clipped rounded thumbnail directly on canvas (no permanent outer card box)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(thumb_rect), 4.0, 4.0)
        p.save()
        p.setClipPath(clip)
        p.fillRect(thumb_rect, QColor(tok.bg_input))

        is_dimmed = cand.dup_status != "new" or cand.flag == -1
        pm = self._view.cached_pixmap(cand.item_id)
        if is_dimmed:
            p.setOpacity(0.48)
        if pm is not None and not pm.isNull():
            rot = int(cand.rotation_deg or 0) % 360
            if rot != 0:
                pm = pm.transformed(QTransform().rotate(rot), Qt.TransformationMode.SmoothTransformation)
            scaled = pm.scaled(thumb_rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            sx = max(0, (scaled.width() - thumb_rect.width()) // 2)
            sy = max(0, (scaled.height() - thumb_rect.height()) // 2)
            p.drawPixmap(thumb_rect.topLeft(), scaled, QRect(sx, sy, thumb_rect.width(), thumb_rect.height()))
        else:
            p.setPen(QColor(tok.text_secondary))
            ph = "▶ Video" if cand.is_video else ("☁ Cloud" if cand.is_cloud_only else cand.ext.lstrip(".").upper())
            p.drawText(thumb_rect, Qt.AlignmentFlag.AlignCenter, ph)
        if is_dimmed:
            p.setOpacity(1.0)
        p.restore()

        # Top-left checkbox
        chk_rect = self.tile_checkbox_rect(rect)
        _paint_checkbox(p, chk_rect, Qt.CheckState.Checked if cand.selected else Qt.CheckState.Unchecked, tok)

        # Top-right compact badge(s) — flag pill stacked cleanly next to format badge
        badge = ""
        if cand.companion_item is not None:
            badge = "RAW+JPG"
        elif cand.is_raw:
            badge = "RAW"
        elif cand.is_video:
            badge = "▶"
        elif cand.is_cloud_only:
            badge = "☁"
        right_x = thumb_rect.right() - 6
        if badge:
            w_fmt = self._draw_pill(p, right_x, thumb_rect.top() + 6, badge, align_right=True, bg=QColor(15, 20, 28, 195), fg=QColor("#FFFFFF"))
            right_x -= (w_fmt + 4)
        if cand.flag == 1:
            self._draw_pill(p, right_x, thumb_rect.top() + 6, "⚑", align_right=True, bg=QColor(22, 130, 74, 230), fg=QColor("#FFFFFF"))
        elif cand.flag == -1:
            self._draw_pill(p, right_x, thumb_rect.top() + 6, "✕", align_right=True, bg=QColor(196, 43, 43, 230), fg=QColor("#FFFFFF"))

        # Bottom-right rotation pill if rotated
        rot = int(cand.rotation_deg or 0) % 360
        if rot != 0:
            self._draw_pill(p, thumb_rect.right() - 6, thumb_rect.bottom() - 22, f"↻{rot}°", align_right=True, bg=QColor(15, 20, 28, 205), fg=QColor("#FFFFFF"))

        # Bottom-left gold star pill or duplicate pill
        bottom_x = thumb_rect.left() + 6
        if cand.rating > 0:
            w_star = self._draw_pill(p, bottom_x, thumb_rect.bottom() - 22, f"★{cand.rating}", align_right=False, bg=QColor(15, 20, 28, 205), fg=QColor("#FBBF24"))
            bottom_x += w_star + 4
        dup_lbl = _dup_badge_label(cand.dup_status)
        if dup_lbl:
            if cand.dup_status == "in_library_modified":
                bg_col = QColor(180, 106, 12, 238)
                fg_col = QColor("#FFFFFF")
            else:
                bg_col = QColor(51, 65, 85, 240) if tok.is_dark else QColor(30, 41, 59, 230)
                fg_col = QColor("#F8FAFC") if tok.is_dark else QColor("#FFFFFF")
            self._draw_pill(p, bottom_x, thumb_rect.bottom() - 22, dup_lbl, align_right=False, bg=bg_col, fg=fg_col)

        # Filename & capture time footer (Segoe UI matching main gallery)
        fn_font = QFont("Segoe UI", 8.5)
        fn_font.setBold(False)
        p.setFont(fn_font)
        p.setPen(QColor(tok.text_secondary if cand.dup_status != "new" else tok.text_primary))
        fm = QFontMetrics(fn_font)
        fn_elided = fm.elidedText(cand.filename, Qt.TextElideMode.ElideMiddle, footer_rect.width())
        p.drawText(QRect(footer_rect.left(), footer_rect.top(), footer_rect.width(), 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, fn_elided)

        time_font = QFont("Segoe UI", 8)
        p.setFont(time_font)
        p.setPen(QColor(tok.text_secondary))
        time_str = cand.date_taken.strftime("%H:%M") if cand.date_taken else ""
        p.drawText(QRect(footer_rect.left(), footer_rect.top() + 15, footer_rect.width(), 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, time_str)
        p.restore()

    def _draw_pill(self, p: QPainter, x: int, y: int, text: str, *, align_right: bool, bg: QColor, fg: QColor) -> int:
        f = QFont(p.font())
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(text) + 10
        h = 17
        left = (x - w) if align_right else x
        pill = QRectF(left, y, w, h)
        p.setBrush(bg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(pill, 4.0, 4.0)
        p.setPen(fg)
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        return w


class ImportGridView(QListView):
    """Virtualized 60 FPS grid for reviewing import candidates grouped by date/event."""

    MIN_CARD_SIZE = MIN_CARD_SIZE
    MAX_CARD_SIZE = MAX_CARD_SIZE
    DEFAULT_CARD_SIZE = DEFAULT_CARD_SIZE

    selection_changed = Signal()
    card_size_changed = Signal(int)
    group_event_name_changed = Signal(str, str)  # (group_key, event_name)
    quick_preview_requested = Signal(str)  # item_id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._groups: list[ImportGroupData] = []
        self._focused_item_id: str | None = None
        self._highlighted_ids: set[str] = set()
        self._highlight_anchor_id: str | None = None
        self._last_checked_item_id: str | None = None
        self._card_size: int = self._load_saved_card_size()
        self._pix_cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._inflight_ids: set[str] = set()
        self._cloud_thumb_retries: dict[str, int] = {}
        self._pending_retry_ids: set[str] = set()
        self._thumb_gen: int = 0
        self._cancel_ev = threading.Event()
        self._active_workers: list[QRunnable] = []
        self._local_pool = QThreadPool(self)
        self._local_pool.setMaxThreadCount(2)
        self._mtp_pool = QThreadPool(self)
        self._mtp_pool.setMaxThreadCount(1)
        self._thumb_signals = _ThumbSignals(self)
        self._thumb_signals.ready.connect(self._on_thumb_ready, Qt.ConnectionType.QueuedConnection)
        self._thumb_signals.pending.connect(self._on_thumb_pending, Qt.ConnectionType.QueuedConnection)
        self._pending_retry_timer = QTimer(self)
        self._pending_retry_timer.setSingleShot(True)
        self._pending_retry_timer.timeout.connect(self._flush_pending_cloud_retries)
        self._event_editor: QLineEdit | None = None
        self._editing_group_key: str | None = None

        self._model = _ImportGridModel(self)
        self._delegate = _ImportGridDelegate(self)
        self.setModel(self._model)
        self.setItemDelegate(self._delegate)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(False)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(45)
        self._scroll_timer.timeout.connect(self._schedule_visible_thumbnails)
        self.verticalScrollBar().valueChanged.connect(self._scroll_timer.start)
        self.apply_theme_mode(self._tokens.name)

    def _load_saved_card_size(self) -> int:
        try:
            raw = int(get_app_settings().value("ui/import_card_size", DEFAULT_CARD_SIZE))
        except Exception:
            raw = DEFAULT_CARD_SIZE
        return max(MIN_CARD_SIZE, min(MAX_CARD_SIZE, raw))

    def tokens(self) -> ThemeTokens:
        return self._tokens

    def card_size(self) -> int:
        return self._card_size

    def set_card_size(self, px: int) -> None:
        clamped = max(MIN_CARD_SIZE, min(MAX_CARD_SIZE, int(px)))
        if clamped == self._card_size:
            return
        self._card_size = clamped
        try:
            get_app_settings().setValue("ui/import_card_size", clamped)
        except Exception:
            pass
        self._rebuild_rows()
        self.card_size_changed.emit(clamped)
        self._scroll_timer.start()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tokens = get_theme_tokens(theme_name)
        tok = self._tokens
        self.setStyleSheet(
            f"QListView {{ background: {tok.bg_surface}; border: none; outline: none; }}"
            + scrollbar_qss(theme_name=tok.name)
        )
        self.viewport().update()

    def set_groups(self, groups: list[ImportGroupData], *, clear_cache: bool = False) -> None:
        self._commit_event_editor()
        self._groups = groups
        self._cloud_thumb_retries.clear()
        self._pending_retry_ids.clear()
        if self._pending_retry_timer.isActive():
            self._pending_retry_timer.stop()
        if clear_cache:
            self.cancel_thumbnails()
            self._pix_cache.clear()
        self._rebuild_rows()
        QTimer.singleShot(0, self._schedule_visible_thumbnails)
        self._scroll_timer.start()

    def cancel_thumbnails(self) -> None:
        self._thumb_gen += 1
        self._cancel_ev.set()
        self._cancel_ev = threading.Event()
        self._inflight_ids.clear()
        self._pending_retry_ids.clear()
        if self._pending_retry_timer.isActive():
            self._pending_retry_timer.stop()
        self._active_workers.clear()

    def shutdown_workers(self) -> None:
        self.cancel_thumbnails()
        self._local_pool.waitForDone(250)
        self._mtp_pool.waitForDone(250)

    def cached_pixmap(self, item_id: str) -> QPixmap | None:
        pm = self._pix_cache.get(item_id)
        if pm is not None:
            self._pix_cache.move_to_end(item_id)
        return pm

    def _columns_per_row(self) -> int:
        vp_w = max(200, self.viewport().width() - 2 * _CARD_PAD)
        step = self._card_size + _CARD_GAP
        return max(1, (vp_w + _CARD_GAP) // step)

    def _rebuild_rows(self) -> None:
        cols = self._columns_per_row()
        rows: list[_ImportRow] = []
        for g in self._groups:
            rows.append(_ImportRow(kind="header", group=g))
            if not g.collapsed:
                for idx in range(0, len(g.items), cols):
                    rows.append(_ImportRow(kind="tiles", group=g, items=g.items[idx : idx + cols]))
        self._model.set_rows(rows)
        self.doItemsLayout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._commit_event_editor()
        self._rebuild_rows()
        self._scroll_timer.start()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                step = 14 if delta > 0 else -14
                self.set_card_size(self._card_size + step)
                event.accept()
                return
        super().wheelEvent(event)

    def _all_displayed_candidates(self) -> list[ImportCandidate]:
        out: list[ImportCandidate] = []
        for g in self._groups:
            if not g.collapsed:
                out.extend(g.items)
        return out

    def focused_item_id(self) -> str | None:
        return self._focused_item_id

    def highlighted_item_ids(self) -> set[str]:
        return set(self._highlighted_ids)

    def is_item_highlighted(self, item_id: str) -> bool:
        return item_id in self._highlighted_ids

    def set_highlighted_item_ids(
        self, item_ids: set[str] | list[str] | tuple[str, ...], *, anchor_id: str | None = None
    ) -> None:
        self._highlighted_ids = {str(x) for x in item_ids if x}
        if anchor_id is not None:
            self._highlight_anchor_id = anchor_id
            self._focused_item_id = anchor_id
        elif self._highlighted_ids and self._focused_item_id not in self._highlighted_ids:
            self._focused_item_id = next(iter(self._highlighted_ids))
        self.viewport().update()

    def set_focused_item_id(self, item_id: str | None) -> None:
        self._focused_item_id = item_id
        if item_id is not None:
            self._highlighted_ids = {item_id}
            self._highlight_anchor_id = item_id
        else:
            self._highlighted_ids.clear()
            self._highlight_anchor_id = None
        self.viewport().update()

    def focused_candidate(self) -> ImportCandidate | None:
        displayed = self._all_displayed_candidates()
        if not displayed:
            return None
        if self._focused_item_id is not None:
            for c in displayed:
                if c.item_id == self._focused_item_id:
                    return c
        return displayed[0]

    def _action_target_candidates(self) -> list[ImportCandidate]:
        """Returns highlighted candidates for review actions; falls back to focused candidate."""
        displayed = self._all_displayed_candidates()
        if self._highlighted_ids:
            targets = [c for c in displayed if c.item_id in self._highlighted_ids]
            if targets:
                return targets
        focused = self.focused_candidate()
        return [focused] if focused is not None else []

    def rotate_focused(self, delta_deg: int) -> None:
        targets = [c for c in self._action_target_candidates() if not c.is_video]
        if not targets:
            return
        for c in targets:
            c.rotation_deg = (int(c.rotation_deg or 0) + int(delta_deg)) % 360
            if c.companion_item is not None and not c.companion_item.is_video:
                c.companion_item.rotation_deg = c.rotation_deg
        self.viewport().update()
        self.selection_changed.emit()

    def set_focused_rating(self, rating: int) -> None:
        targets = self._action_target_candidates()
        if not targets:
            return
        r = max(0, min(5, int(rating)))
        for cand in targets:
            cand.rating = r
            if cand.companion_item is not None:
                cand.companion_item.rating = r
        self.viewport().update()
        self.selection_changed.emit()

    def set_focused_flag(self, flag: int) -> None:
        targets = self._action_target_candidates()
        if not targets:
            return
        f = 1 if flag > 0 else (-1 if flag < 0 else 0)
        for cand in targets:
            cand.flag = f
            if f == 1:
                cand.selected = True
            elif f == -1:
                cand.selected = False
            if cand.companion_item is not None:
                cand.companion_item.flag = f
                cand.companion_item.selected = cand.selected
        self.viewport().update()
        self.selection_changed.emit()

    def _hit_tile_at(self, pos: QPoint) -> tuple[ImportCandidate, QRect] | None:
        idx = self.indexAt(pos)
        if not idx.isValid():
            return None
        row = self._model.row_at(idx.row())
        if row is None or row.kind != "tiles":
            return None
        rect = self.visualRect(idx)
        for col_idx, cand in enumerate(row.items):
            trect = self._delegate.tile_rect(rect, col_idx)
            if trect.contains(pos):
                return cand, trect
        return None

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            hit = self._hit_tile_at(event.pos())
            if hit is not None:
                cand, trect = hit
                tip = _dup_tooltip_text(cand)
                if tip:
                    QToolTip.showText(event.globalPos(), tip, self.viewport(), trect)
                    return True
            QToolTip.hideText()
        return super().viewportEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            pos = event.position().toPoint()
            idx = self.indexAt(pos)
            if idx.isValid():
                row = self._model.row_at(idx.row())
                if row is not None and row.kind == "header":
                    self._show_group_header_context_menu(row.group, event.globalPosition().toPoint())
                    return
            hit = self._hit_tile_at(pos)
            if hit is not None:
                cand, _trect = hit
                if cand.item_id not in self._highlighted_ids:
                    self._highlighted_ids = {cand.item_id}
                    self._highlight_anchor_id = cand.item_id
                self._focused_item_id = cand.item_id
                self.viewport().update()
                self._show_tile_context_menu(cand, event.globalPosition().toPoint())
                return
            super().mousePressEvent(event)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._commit_event_editor()
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        row = self._model.row_at(idx.row())
        if row is None:
            return
        rect = self.visualRect(idx)
        if row.kind == "header":
            hits = self._delegate.header_hit_rects(rect, row)
            if hits["checkbox"].adjusted(-4, -4, 4, 4).contains(pos):
                st = _group_check_state(row.group)
                new_val = st != Qt.CheckState.Checked
                for it in row.group.items:
                    it.selected = new_val
                    if it.companion_item is not None:
                        it.companion_item.selected = new_val
                self.viewport().update()
                self.selection_changed.emit()
                return
            if hits["event_pill"].contains(pos):
                self._open_event_editor(hits["event_pill"], row.group)
                return
            if hits["header"].contains(pos):
                row.group.collapsed = not row.group.collapsed
                self._rebuild_rows()
                self._scroll_timer.start()
                return
        else:
            for col_idx, cand in enumerate(row.items):
                trect = self._delegate.tile_rect(rect, col_idx)
                if trect.contains(pos):
                    chk = self._delegate.tile_checkbox_rect(trect).adjusted(-4, -4, 4, 4)
                    mods = event.modifiers()
                    if chk.contains(pos):
                        # Checkbox click: toggles import checkmark WITHOUT altering highlight selection
                        new_val = not cand.selected
                        if (mods & Qt.KeyboardModifier.ShiftModifier) and self._last_checked_item_id:
                            self._toggle_range_selection(self._last_checked_item_id, cand.item_id, new_val)
                        else:
                            cand.selected = new_val
                            if cand.companion_item is not None:
                                cand.companion_item.selected = new_val
                        self._last_checked_item_id = cand.item_id
                        self.viewport().update()
                        self.selection_changed.emit()
                    else:
                        # Tile body click: manages review highlight WITHOUT altering import checkmarks
                        self._focused_item_id = cand.item_id
                        if mods & Qt.KeyboardModifier.ControlModifier:
                            if cand.item_id in self._highlighted_ids:
                                self._highlighted_ids.discard(cand.item_id)
                            else:
                                self._highlighted_ids.add(cand.item_id)
                            self._highlight_anchor_id = cand.item_id
                        elif (mods & Qt.KeyboardModifier.ShiftModifier) and self._highlight_anchor_id:
                            self._highlighted_ids = set(self._range_item_ids(self._highlight_anchor_id, cand.item_id))
                        else:
                            self._highlighted_ids = {cand.item_id}
                            self._highlight_anchor_id = cand.item_id
                        self.viewport().update()
                    return

    def _range_item_ids(self, start_id: str, end_id: str) -> list[str]:
        displayed = self._all_displayed_candidates()
        idx_map = {c.item_id: i for i, c in enumerate(displayed)}
        if start_id not in idx_map or end_id not in idx_map:
            return [end_id]
        lo, hi = sorted((idx_map[start_id], idx_map[end_id]))
        return [c.item_id for c in displayed[lo : hi + 1]]

    def _toggle_range_selection(self, start_id: str, end_id: str, value: bool) -> None:
        displayed = self._all_displayed_candidates()
        idx_map = {c.item_id: i for i, c in enumerate(displayed)}
        if start_id not in idx_map or end_id not in idx_map:
            return
        lo, hi = sorted((idx_map[start_id], idx_map[end_id]))
        for c in displayed[lo : hi + 1]:
            c.selected = bool(value)
            if c.companion_item is not None:
                c.companion_item.selected = bool(value)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            hit = self._hit_tile_at(pos)
            if hit is not None:
                cand, trect = hit
                chk = self._delegate.tile_checkbox_rect(trect).adjusted(-4, -4, 4, 4)
                if not chk.contains(pos):
                    self._focused_item_id = cand.item_id
                    self.quick_preview_requested.emit(cand.item_id)
                    return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if self._event_editor is not None:
            super().keyPressEvent(event)
            return
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cand = self.focused_candidate()
            if cand is not None:
                self.quick_preview_requested.emit(cand.item_id)
                event.accept()
                return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Comma:
            self.rotate_focused(-90)
            event.accept()
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Period:
            self.rotate_focused(90)
            event.accept()
            return
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_5 and not mods:
            self.set_focused_rating(key - Qt.Key.Key_0)
            event.accept()
            return
        if key == Qt.Key.Key_Z and not mods:
            self.set_focused_flag(1)
            event.accept()
            return
        if key == Qt.Key.Key_X and not mods:
            self.set_focused_flag(-1)
            event.accept()
            return
        if key == Qt.Key.Key_U and not mods:
            self.set_focused_flag(0)
            event.accept()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            displayed = self._all_displayed_candidates()
            if not displayed:
                return
            cur_idx = 0
            if self._focused_item_id is not None:
                for i, c in enumerate(displayed):
                    if c.item_id == self._focused_item_id:
                        cur_idx = i
                        break
            cols = self._columns_per_row()
            delta = -1 if key == Qt.Key.Key_Left else (1 if key == Qt.Key.Key_Right else (-cols if key == Qt.Key.Key_Up else cols))
            new_idx = max(0, min(len(displayed) - 1, cur_idx + delta))
            target_id = displayed[new_idx].item_id
            self._focused_item_id = target_id
            if (mods & Qt.KeyboardModifier.ShiftModifier) and self._highlight_anchor_id:
                self._highlighted_ids = set(self._range_item_ids(self._highlight_anchor_id, target_id))
            else:
                self._highlighted_ids = {target_id}
                self._highlight_anchor_id = target_id
            for r_idx in range(self._model.rowCount()):
                row = self._model.row_at(r_idx)
                if row is not None and row.kind == "tiles" and any(it.item_id == target_id for it in row.items):
                    self.scrollTo(self._model.index(r_idx), QAbstractItemView.ScrollHint.EnsureVisible)
                    break
            self.viewport().update()
            event.accept()
            return
        super().keyPressEvent(event)

    def select_only_group(self, group_key: str) -> None:
        for g in self._groups:
            val = g.group_key == group_key
            for it in g.items:
                it.selected = val
                if it.companion_item is not None:
                    it.companion_item.selected = val
        self.viewport().update()
        self.selection_changed.emit()

    def set_group_checked(self, group_key: str, checked: bool) -> None:
        val = bool(checked)
        for g in self._groups:
            if g.group_key == group_key:
                for it in g.items:
                    it.selected = val
                    if it.companion_item is not None:
                        it.companion_item.selected = val
                break
        self.viewport().update()
        self.selection_changed.emit()

    def expand_all_groups(self) -> None:
        for g in self._groups:
            g.collapsed = False
        self._rebuild_rows()
        self._scroll_timer.start()

    def collapse_all_groups(self) -> None:
        for g in self._groups:
            g.collapsed = True
        self._rebuild_rows()

    def scroll_to_item_id(self, item_id: str) -> bool:
        target_group: ImportGroupData | None = None
        for g in self._groups:
            if any(it.item_id == item_id for it in g.items):
                target_group = g
                break
        if target_group is None:
            return False
        if target_group.collapsed:
            target_group.collapsed = False
            self._rebuild_rows()
        self.set_focused_item_id(item_id)
        for r_idx in range(self._model.rowCount()):
            row = self._model.row_at(r_idx)
            if row is not None and row.kind == "tiles" and any(it.item_id == item_id for it in row.items):
                self.scrollTo(self._model.index(r_idx), QAbstractItemView.ScrollHint.PositionAtCenter)
                self._scroll_timer.start()
                return True
        return False

    def _show_group_header_context_menu(self, group: ImportGroupData, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        gkey = group.group_key
        menu.addAction("Select only this group").triggered.connect(
            lambda _c=False, k=gkey: self.select_only_group(k)
        )
        menu.addAction("Check all in group").triggered.connect(
            lambda _c=False, k=gkey: self.set_group_checked(k, True)
        )
        menu.addAction("Uncheck all in group").triggered.connect(
            lambda _c=False, k=gkey: self.set_group_checked(k, False)
        )
        menu.addSeparator()
        menu.addAction("Expand all groups").triggered.connect(self.expand_all_groups)
        menu.addAction("Collapse all groups").triggered.connect(self.collapse_all_groups)
        menu.exec(global_pos)

    def _show_tile_context_menu(self, cand: ImportCandidate, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        targets = self._action_target_candidates()
        multi = len(targets) > 1 and cand.item_id in self._highlighted_ids
        n = len(targets)

        a_prev = menu.addAction("Quick Preview\tSpace")
        a_prev.triggered.connect(lambda: self.quick_preview_requested.emit(cand.item_id))

        if multi:
            any_unchecked = any(not c.selected for c in targets)
            tog_lbl = f"Check {n} highlighted for import" if any_unchecked else f"Uncheck {n} highlighted from import"
            def _toggle_multi() -> None:
                for c in targets:
                    c.selected = any_unchecked
                    if c.companion_item is not None:
                        c.companion_item.selected = any_unchecked
                self.viewport().update()
                self.selection_changed.emit()
            menu.addAction(tog_lbl).triggered.connect(_toggle_multi)
        else:
            a_tog = menu.addAction("Uncheck from Import" if cand.selected else "Include in Import")
            a_tog.triggered.connect(
                lambda: (
                    setattr(cand, "selected", not cand.selected),
                    setattr(cand.companion_item, "selected", cand.selected) if cand.companion_item is not None else None,
                    self.viewport().update(),
                    self.selection_changed.emit(),
                )
            )

        menu.addSeparator()
        has_rotatable = any(not c.is_video for c in targets) if multi else not cand.is_video
        act_rot_l = menu.addAction(
            (f"Rotate {n} highlighted Left\tCtrl+," if multi else "Rotate Left\tCtrl+,")
            if has_rotatable
            else "Rotate Left (unavailable for videos)"
        )
        act_rot_l.setEnabled(has_rotatable)
        act_rot_l.triggered.connect(lambda: self.rotate_focused(-90))
        act_rot_r = menu.addAction(
            (f"Rotate {n} highlighted Right\tCtrl+." if multi else "Rotate Right\tCtrl+.")
            if has_rotatable
            else "Rotate Right (unavailable for videos)"
        )
        act_rot_r.setEnabled(has_rotatable)
        act_rot_r.triggered.connect(lambda: self.rotate_focused(90))
        menu.addSeparator()
        menu.addAction(f"Pick {n} highlighted\tZ" if multi else "Pick\tZ").triggered.connect(
            lambda: self.set_focused_flag(1)
        )
        menu.addAction(f"Reject {n} highlighted\tX" if multi else "Reject & Uncheck\tX").triggered.connect(
            lambda: self.set_focused_flag(-1)
        )
        rate_menu = menu.addMenu(f"Rate {n} highlighted" if multi else "Rate")
        rate_menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        for stars in range(6):
            lbl = "Clear Rating (0)" if stars == 0 else f"{'★' * stars} ({stars})"
            act = rate_menu.addAction(lbl)
            act.triggered.connect(lambda _c=False, st=stars: self.set_focused_rating(st))
        menu.exec(global_pos)

    def _open_event_editor(self, pill_rect: QRect, group: ImportGroupData) -> None:
        self._commit_event_editor()
        tok = self._tokens
        ed = QLineEdit(self.viewport())
        initial_text = group.event_name if group.event_name else (group.suggested_location or "")
        ed.setText(initial_text)
        ed.setPlaceholderText(group.suggested_location or "Event / folder name…")
        ed.setGeometry(pill_rect.adjusted(-2, -1, 2, 1))
        ed.setStyleSheet(
            f"QLineEdit {{ background: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1.5px solid {tok.accent}; border-radius: 11px; padding: 0 8px; font-size: 9pt; }}"
        )
        ed.editingFinished.connect(self._commit_event_editor)
        ed.show()
        ed.setFocus()
        ed.selectAll()
        self._event_editor = ed
        self._editing_group_key = group.group_key

    def _commit_event_editor(self) -> None:
        ed = self._event_editor
        gkey = self._editing_group_key
        if ed is None or gkey is None:
            return
        self._event_editor = None
        self._editing_group_key = None
        text = ed.text().strip()
        ed.deleteLater()
        for g in self._groups:
            if g.group_key == gkey:
                if g.event_name != text:
                    g.event_name = text
                    self.group_event_name_changed.emit(gkey, text)
                break
        self.viewport().update()

    def _visible_candidates(self) -> list[ImportCandidate]:
        rcount = self._model.rowCount()
        if rcount == 0:
            return []
        vp = self.viewport().rect()
        top_idx = self.indexAt(QPoint(10, vp.top() + 4))
        bot_idx = self.indexAt(QPoint(10, max(vp.top() + 4, vp.bottom() - 4)))
        start_r = top_idx.row() if top_idx.isValid() else 0
        end_r = bot_idx.row() if bot_idx.isValid() else min(rcount - 1, start_r + 8)
        out: list[ImportCandidate] = []
        for r in range(max(0, start_r - 1), min(rcount, end_r + 2)):
            row = self._model.row_at(r)
            if row is not None and row.kind == "tiles":
                out.extend(row.items)
        return out

    def _schedule_visible_thumbnails(self) -> None:
        visible = self._visible_candidates()
        if not visible:
            return
        gen = self._thumb_gen
        cancel_ev = self._cancel_ev
        max_px = 280
        mtp_by_dev: dict[str, list[ImportCandidate]] = {}

        for cand in visible:
            if cand.item_id in self._pix_cache or cand.item_id in self._inflight_ids:
                continue
            if cand.is_video and cand.mtp_device_id and not cand.thumbnail_bytes:
                continue
            self._inflight_ids.add(cand.item_id)
            if cand.mtp_device_id and cand.mtp_object_id and not cand.thumbnail_bytes:
                mtp_by_dev.setdefault(cand.mtp_device_id, []).append(cand)
            else:
                w = _LocalThumbWorker(gen, cand, max_px, cancel_ev, self._thumb_signals)
                self._active_workers.append(w)
                self._local_pool.start(w)

        for dev_id, items in mtp_by_dev.items():
            w = _MtpThumbBatchWorker(gen, dev_id, items, max_px, cancel_ev, self._thumb_signals)
            self._active_workers.append(w)
            self._mtp_pool.start(w)

    def _on_thumb_pending(self, gen: int, item_id: str) -> None:
        if gen != self._thumb_gen:
            return
        self._inflight_ids.discard(item_id)
        if item_id in self._pix_cache:
            return
        attempt = self._cloud_thumb_retries.get(item_id, 0) + 1
        if attempt > 3:
            return
        self._cloud_thumb_retries[item_id] = attempt
        self._pending_retry_ids.add(item_id)
        backoff_ms = (600, 1500, 3000)[attempt - 1]
        if not self._pending_retry_timer.isActive() or self._pending_retry_timer.remainingTime() > backoff_ms:
            self._pending_retry_timer.start(backoff_ms)

    def _flush_pending_cloud_retries(self) -> None:
        if not self._pending_retry_ids:
            return
        pending = set(self._pending_retry_ids)
        self._pending_retry_ids.clear()
        visible = self._visible_candidates()
        if not visible:
            return
        gen = self._thumb_gen
        cancel_ev = self._cancel_ev
        for cand in visible:
            if cand.item_id not in pending:
                continue
            if cand.item_id in self._pix_cache or cand.item_id in self._inflight_ids:
                continue
            self._inflight_ids.add(cand.item_id)
            w = _LocalThumbWorker(gen, cand, 280, cancel_ev, self._thumb_signals)
            self._active_workers.append(w)
            self._local_pool.start(w)

    def _on_thumb_ready(self, gen: int, item_id: str, img_obj: object) -> None:
        if gen != self._thumb_gen:
            return
        self._inflight_ids.discard(item_id)
        self._pending_retry_ids.discard(item_id)
        self._cloud_thumb_retries.pop(item_id, None)
        if not isinstance(img_obj, QImage) or img_obj.isNull():
            return
        pm = QPixmap.fromImage(img_obj)
        if pm.isNull():
            return
        self._pix_cache[item_id] = pm
        self._pix_cache.move_to_end(item_id)
        while len(self._pix_cache) > _MAX_CACHE_ITEMS:
            self._pix_cache.popitem(last=False)
        self.viewport().update()
