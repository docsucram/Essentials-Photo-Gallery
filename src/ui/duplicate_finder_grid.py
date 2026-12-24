"""
Virtualized Grid View for Find Duplicates & Bursts:
- _DupGridModel: fast packed-row model supporting collapsible group_by sections
- _DupGridDelegate: QPainter renderer with bounded scaled-pixmap cache and crisp overlays
- DuplicateGridView: QListView with viewport-only thumbnail loading, hit-testing, and context menus
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import (
    QAbstractListModel,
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
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QMenu,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from src.core.duplicate_finder import DuplicateGroup, DuplicateMediaItem
from src.db.repository import ThumbnailRepository
from src.ui.duplicate_finder_focus import _VIDEO_EXTENSIONS, _decode_video_frame_qimage
from src.ui.duplicate_finder_widgets import (
    _compact_folder_display,
    _get_card_detail_prefs,
    _set_card_detail_pref,
    make_trash_badge_icon,
)
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, menu_stylesheet, scrollbar_qss
from src.utils.paths import is_cloud_only_stat


@dataclass
class _SectionRow:
    bucket: Any
    title: str
    group_count: int
    reclaimable_text: str
    groups: list[DuplicateGroup]
    collapsed: bool = False
    height: int = 38


@dataclass
class _PackedCluster:
    group: DuplicateGroup
    x: int
    width: int
    height: int
    subrows: list[list[DuplicateMediaItem]] = field(default_factory=list)


@dataclass
class _ClusterRow:
    clusters: list[_PackedCluster]
    height: int


_GridRow = _SectionRow | _ClusterRow

_HDR_H = 32
_CLUSTER_PAD = 8
_CARD_GAP = 8
_CLUSTER_GAP = 10
_ROW_GAP = 10


def _format_bytes(val: float) -> str:
    if val >= 1024 ** 3:
        return f"{val / (1024 ** 3):.2f} GB"
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.1f} MB"
    if val >= 1024:
        return f"{val / 1024:.0f} KB"
    return f"{int(val)} B"


def _card_text_height(prefs: dict[str, bool]) -> int:
    h = 4
    if prefs.get("filename", True):
        h += 19
    if prefs.get("folder", True):
        h += 17
    if prefs.get("metrics", True):
        h += 18
    return max(8, h)


def _group_bucket(grp: DuplicateGroup, group_by: str) -> tuple[Any, str]:
    if group_by == "match_type":
        b = grp.match_type
        lbl = {
            "exact": "Exact Duplicates (100%)",
            "visual": "Visual Matches",
            "burst": "Burst Sequences",
            "similar": "Similar Photos",
        }.get(b, b.title())
        return b, lbl
    if group_by == "folder":
        b = str(grp.items[0].folder_path) if grp.items else ""
        return b, (b if b else "Unknown Folder")
    if group_by == "month":
        ts = max(((it.date_taken if (it.date_taken is not None and it.date_taken != 0) else it.mtime) for it in grp.items), default=0.0)
        if ts is not None and ts != 0:
            from src.utils.runtime_helpers import safe_fromtimestamp
            dt = safe_fromtimestamp(ts)
            if dt is not None:
                return (dt.year, dt.month), dt.strftime("%B %Y")
        return (0, 0), "Unknown Date"
    return None, ""


class _GridThumbDecodeSignals(QObject):
    decoded = Signal(int, int, QImage)


class _GridThumbDecodeWorker(QRunnable):
    """Background QRunnable decoding uncached Grid thumbnails off the UI thread."""

    def __init__(
        self,
        generation: int,
        media_id: int,
        full_path: Path,
        cancel_event: threading.Event,
        signals: _GridThumbDecodeSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = int(generation)
        self._mid = int(media_id)
        self._path = full_path
        self._cancel = cancel_event
        self._signals = signals

    def run(self) -> None:
        if self._cancel.is_set():
            return
        try:
            st = self._path.stat()
        except OSError:
            return
        if is_cloud_only_stat(st) or self._cancel.is_set():
            return
        if self._path.suffix.lower() in _VIDEO_EXTENSIONS:
            qimg = _decode_video_frame_qimage(self._path)
        else:
            qimg = QImage()
            try:
                reader = QImageReader(str(self._path))
                reader.setAutoTransform(True)
                orig = reader.size()
                if orig.isValid() and max(orig.width(), orig.height()) > 400:
                    reader.setScaledSize(orig.scaled(400, 400, Qt.KeepAspectRatio))
                qimg = reader.read()
            except Exception:
                qimg = QImage()
        if not self._cancel.is_set() and not qimg.isNull():
            try:
                self._signals.decoded.emit(self._gen, self._mid, qimg)
            except RuntimeError:
                pass


class _DupGridModel(QAbstractListModel):
    """Virtual row model packing duplicate clusters side-by-side to fit the viewport."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._groups: list[DuplicateGroup] = []
        self._rows: list[_GridRow] = []
        self._group_by: str = "none"
        self._card_width: int = 240
        self._viewport_width: int = 900
        self._collapsed_buckets: set[Any] = set()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid() or role != Qt.UserRole:
            return None
        r = index.row()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def row_at(self, idx: int) -> _GridRow | None:
        return self._rows[idx] if 0 <= idx < len(self._rows) else None

    def set_groups(
        self,
        groups: Sequence[DuplicateGroup],
        *,
        group_by: str = "none",
        card_width: int = 240,
        viewport_width: int = 900,
    ) -> None:
        self._groups = list(groups)
        self._group_by = group_by
        self._card_width = max(140, int(card_width))
        self._viewport_width = max(260, int(viewport_width))
        self._rebuild_rows()

    def relayout(self, viewport_width: int, card_width: int, *, force: bool = False) -> None:
        vw = max(260, int(viewport_width))
        cw = max(140, int(card_width))
        if not force and vw == self._viewport_width and cw == self._card_width:
            return
        self._viewport_width = vw
        self._card_width = cw
        self._rebuild_rows()

    def toggle_section(self, row_idx: int) -> None:
        row = self.row_at(row_idx)
        if not isinstance(row, _SectionRow):
            return
        if row.bucket in self._collapsed_buckets:
            self._collapsed_buckets.discard(row.bucket)
        else:
            self._collapsed_buckets.add(row.bucket)
        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        self.beginResetModel()
        self._rows = self._compute_rows()
        self.endResetModel()

    def _compute_rows(self) -> list[_GridRow]:
        if not self._groups:
            return []
        avail_w = max(220, self._viewport_width - 16)
        cw = self._card_width
        ph = int(cw * 0.72)
        prefs = _get_card_detail_prefs()
        card_h = ph + _card_text_height(prefs)
        cols_max = max(1, (avail_w - _CLUSTER_PAD * 2 + _CARD_GAP) // (cw + _CARD_GAP))

        def _make_cluster(g: DuplicateGroup) -> _PackedCluster:
            items = g.items
            n = max(1, len(items))
            nat_w = n * cw + max(0, n - 1) * _CARD_GAP + _CLUSTER_PAD * 2
            if nat_w <= avail_w:
                subrows = [list(items)]
                cl_w = nat_w
            else:
                subrows = [list(items[i : i + cols_max]) for i in range(0, len(items), cols_max)]
                used_cols = min(cols_max, len(items))
                cl_w = max(cw + _CLUSTER_PAD * 2, min(avail_w, used_cols * cw + max(0, used_cols - 1) * _CARD_GAP + _CLUSTER_PAD * 2))
            sr_cnt = max(1, len(subrows))
            cl_h = _CLUSTER_PAD * 2 + _HDR_H + 6 + sr_cnt * card_h + max(0, sr_cnt - 1) * _CARD_GAP
            return _PackedCluster(group=g, x=0, width=cl_w, height=cl_h, subrows=subrows)

        def _pack_clusters(clusters: list[_PackedCluster]) -> list[_ClusterRow]:
            out: list[_ClusterRow] = []
            cur: list[_PackedCluster] = []
            cur_x = 8
            max_h = 0
            for cl in clusters:
                if cur and cur_x + cl.width > avail_w + 8:
                    out.append(_ClusterRow(clusters=cur, height=max_h + _ROW_GAP))
                    cur = []
                    cur_x = 8
                    max_h = 0
                cl.x = cur_x
                cur.append(cl)
                cur_x += cl.width + _CLUSTER_GAP
                if cl.height > max_h:
                    max_h = cl.height
            if cur:
                out.append(_ClusterRow(clusters=cur, height=max_h + _ROW_GAP))
            return out

        if self._group_by not in ("match_type", "folder", "month"):
            return _pack_clusters([_make_cluster(g) for g in self._groups])

        buckets: list[tuple[Any, str, list[DuplicateGroup]]] = []
        bucket_map: dict[Any, int] = {}
        for g in self._groups:
            bk, lbl = _group_bucket(g, self._group_by)
            if bk not in bucket_map:
                bucket_map[bk] = len(buckets)
                buckets.append((bk, lbl, [g]))
            else:
                buckets[bucket_map[bk]][2].append(g)

        rows: list[_GridRow] = []
        for bk, lbl, grps in buckets:
            tot_b = sum(int(g.reclaimable_bytes) for g in grps)
            collapsed = bk in self._collapsed_buckets
            rows.append(
                _SectionRow(
                    bucket=bk,
                    title=lbl,
                    group_count=len(grps),
                    reclaimable_text=_format_bytes(float(tot_b)),
                    groups=grps,
                    collapsed=collapsed,
                )
            )
            if not collapsed:
                rows.extend(_pack_clusters([_make_cluster(g) for g in grps]))
        return rows


class _DupGridDelegate(QStyledItemDelegate):
    """QPainter delegate rendering virtualized section headers and packed cluster cards."""

    def __init__(self, grid_view: DuplicateGridView, theme_name: str = "wlpg_aero") -> None:
        super().__init__(grid_view)
        self._view = grid_view
        self._tok: ThemeTokens = get_theme_tokens(theme_name)
        self._scaled_cache: OrderedDict[tuple[int, int, int, bool, bool], QPixmap] = OrderedDict()
        self._max_scaled = 240

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tok = get_theme_tokens(theme_name)
        self._scaled_cache.clear()

    def clear_scaled_cache(self) -> None:
        self._scaled_cache.clear()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        row = index.data(Qt.UserRole)
        w = max(260, option.rect.width())
        if isinstance(row, _SectionRow):
            return QSize(w, row.height)
        if isinstance(row, _ClusterRow):
            return QSize(w, row.height)
        return QSize(w, 120)

    def _get_card_pixmap(self, item: DuplicateMediaItem, pw: int, ph: int) -> QPixmap | None:
        raw = self._view._thumb_map.get(int(item.media_id))
        if raw is None or raw.isNull():
            return None
        marked = bool(item.is_selected_for_removal)
        key = (int(item.media_id), pw, ph, marked, self._tok.is_dark)
        cached = self._scaled_cache.get(key)
        if cached is not None and not cached.isNull():
            self._scaled_cache.move_to_end(key)
            return cached
        scaled = raw.scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        sw, sh = max(1, scaled.width()), max(1, scaled.height())
        out = QPixmap(sw, sh)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.0, 0.0, float(sw), float(sh)), 8.0, 8.0)
        p.setClipPath(path)
        p.drawPixmap(0, 0, scaled)
        if marked:
            overlay = QColor(0, 0, 0, 105) if self._tok.is_dark else QColor(255, 255, 255, 115)
            p.fillRect(out.rect(), overlay)
        p.end()
        self._scaled_cache[key] = out
        if len(self._scaled_cache) > self._max_scaled:
            self._scaled_cache.popitem(last=False)
        return out

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        row = index.data(Qt.UserRole)
        if row is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if isinstance(row, _SectionRow):
            self._paint_section(painter, option.rect, row)
        elif isinstance(row, _ClusterRow):
            self._paint_cluster_row(painter, option.rect, row)
        painter.restore()

    def _paint_section(self, p: QPainter, rect: QRect, row: _SectionRow) -> None:
        tok = self._tok
        bar = QRectF(rect.left() + 8, rect.top() + 2, max(100, rect.width() - 16), rect.height() - 6)
        p.setBrush(QColor(tok.bg_card))
        p.setPen(QPen(QColor(tok.border_subtle), 1.0))
        p.drawRoundedRect(bar, 8.0, 8.0)

        chev = "\u25b6" if row.collapsed else "\u25bc"
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.setPen(QColor(tok.text_secondary))
        p.drawText(QRectF(bar.left() + 10, bar.top(), 16, bar.height()), Qt.AlignVCenter | Qt.AlignLeft, chev)

        mc = sum(1 for g in row.groups for it in g.items if it.is_selected_for_removal)
        btn_w = 148
        btn_r = QRectF(bar.right() - btn_w - 8, bar.top() + 4, btn_w, bar.height() - 8)
        p.setBrush(QColor("#DC2626" if mc > 0 else "transparent"))
        p.setPen(QPen(QColor("#DC2626" if mc > 0 else tok.border_subtle), 1.0))
        p.drawRoundedRect(btn_r, 5.0, 5.0)
        p.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        p.setPen(QColor("#FFFFFF" if mc > 0 else tok.text_secondary))
        p.drawText(btn_r, Qt.AlignCenter, f"Recycle Section ({mc})")

        title_f = QFont("Segoe UI", 9.5, QFont.Weight.Bold)
        p.setFont(title_f)
        p.setPen(QColor(tok.text_primary))
        sub_txt = f"  ({row.group_count} groups, {row.reclaimable_text} recoverable)"
        title_w = QFontMetrics(title_f).horizontalAdvance(row.title)
        max_tw = max(60, int(btn_r.left() - bar.left() - 36))
        elided_t = QFontMetrics(title_f).elidedText(row.title, Qt.ElideRight, max_tw)
        p.drawText(QRectF(bar.left() + 28, bar.top(), min(title_w + 4, max_tw), bar.height()), Qt.AlignVCenter | Qt.AlignLeft, elided_t)
        rem_x = bar.left() + 28 + min(title_w + 4, max_tw)
        if rem_x + 40 < btn_r.left():
            p.setFont(QFont("Segoe UI", 8.5))
            p.setPen(QColor(tok.text_secondary))
            p.drawText(QRectF(rem_x, bar.top(), btn_r.left() - rem_x - 8, bar.height()), Qt.AlignVCenter | Qt.AlignLeft, sub_txt)

    def _paint_cluster_row(self, p: QPainter, rect: QRect, row: _ClusterRow) -> None:
        tok = self._tok
        cw = self._view._card_width
        ph = int(cw * 0.72)
        prefs = _get_card_detail_prefs()
        card_bg = tok.bg_elevated if tok.is_dark else "#F4F6F9"
        pill_colors = {
            "exact": "#4ADE80" if tok.is_dark else "#16A34A",
            "burst": "#C084FC" if tok.is_dark else "#7E22CE",
            "similar": "#5EEAD4" if tok.is_dark else "#0F766E",
        }

        for cl in row.clusters:
            g = cl.group
            cr = QRectF(rect.left() + cl.x, rect.top(), cl.width, cl.height)
            p.setBrush(QColor(card_bg))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(cr, 10.0, 10.0)

            # Cluster header (32 px)
            hx = cr.left() + _CLUSTER_PAD + 4
            hy = cr.top() + _CLUSTER_PAD
            mt = g.match_type
            pill_txt = (
                ("\u25cf Exact (meta diff)" if getattr(g, "metadata_ignored", False) else "\u25cf Exact")
                if mt == "exact"
                else f"\u25cf Burst {g.time_span_sec}s" if mt == "burst"
                else f"\u25cf Similar {int(g.similarity * 100)}%" if mt == "similar"
                else f"\u25cf Visual {int(g.similarity * 100)}%"
            )
            pill_f = QFont("Segoe UI", 9, QFont.Weight.Bold)
            pw_txt = QFontMetrics(pill_f).horizontalAdvance(pill_txt) + 8
            p.setFont(pill_f)
            p.setPen(QColor(pill_colors.get(mt, tok.accent)))
            p.drawText(QRectF(hx, hy, pw_txt, _HDR_H), Qt.AlignVCenter | Qt.AlignLeft, pill_txt)

            mc = sum(1 for it in g.items if it.is_selected_for_removal)
            clean_w = 84
            cmp_w = 72
            clean_r = QRectF(cr.right() - _CLUSTER_PAD - clean_w, hy + 3, clean_w, 26)
            cmp_r = QRectF(clean_r.left() - 6 - cmp_w, hy + 3, cmp_w, 26)

            # Header buttons
            for br, lbl, active_danger in ((cmp_r, "Compare", False), (clean_r, f"Clean ({mc})", mc > 0)):
                hovered = self._view._hover_rect == br
                if active_danger and hovered:
                    p.setBrush(QColor("#DC2626"))
                elif hovered:
                    p.setBrush(QColor(tok.bg_hover))
                else:
                    p.setBrush(Qt.NoBrush)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(br, 5.0, 5.0)
                p.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold if active_danger else QFont.Weight.Normal))
                fg = "#FFFFFF" if (active_danger and hovered) else (tok.accent if (not active_danger and hovered) else tok.text_secondary)
                p.setPen(QColor(fg))
                p.drawText(br, Qt.AlignCenter, lbl)

            # Header summary
            cnt = len(g.items)
            all_marked = cnt > 0 and mc == cnt
            if mt == "exact" and g.items:
                it0 = g.items[0]
                sum_txt = f"{it0.width}\u00d7{it0.height} \u00b7 {it0.formatted_size}" + (f" \u00b7 {cnt} photos" if cnt > 2 else "")
            else:
                sum_txt = f"{cnt} {'photo' if cnt == 1 else 'photos'} \u00b7 {g.formatted_reclaimable_size}"
            if all_marked:
                sum_txt += " \u00b7 All marked!"
            sum_x = hx + pw_txt + 6
            sum_w = max(20, int(cmp_r.left() - sum_x - 6))
            sum_f = QFont("Segoe UI", 9.5, QFont.Weight.DemiBold)
            p.setFont(sum_f)
            p.setPen(QColor(tok.warning if all_marked else tok.text_secondary))
            p.drawText(QRectF(sum_x, hy, sum_w, _HDR_H), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(sum_f).elidedText(sum_txt, Qt.ElideRight, sum_w))

            # Precompute group-level diff highlights
            all_folders = [str(x.folder_path) for x in g.items]
            fn_differs = len(g.items) > 1 and len({x.filename.strip().lower() for x in g.items if x.filename}) > 1
            max_res = max((x.width * x.height for x in g.items), default=0)
            res_differs = len(g.items) > 1 and min((x.width * x.height for x in g.items), default=0) < max_res
            max_sz = max((x.file_size for x in g.items), default=0)
            sz_differs = len(g.items) > 1 and min((x.file_size for x in g.items), default=0) < max_sz
            max_sh = max((x.sharpness for x in g.items), default=0.0)
            sh_differs = len(g.items) > 1 and min((x.sharpness for x in g.items), default=0.0) < max_sh

            # Cards
            card_h = ph + _card_text_height(prefs)
            cy0 = hy + _HDR_H + 6
            for r_i, subrow in enumerate(cl.subrows):
                cy = cy0 + r_i * (card_h + _CARD_GAP)
                for c_i, it in enumerate(subrow):
                    cx = cr.left() + _CLUSTER_PAD + c_i * (cw + _CARD_GAP)
                    self._paint_card(
                        p, cx, cy, cw, ph, it, g, all_folders, fn_differs,
                        res_differs, max_res, sz_differs, max_sz, sh_differs, max_sh, prefs
                    )

    def _paint_card(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        cw: int,
        ph: int,
        it: DuplicateMediaItem,
        g: DuplicateGroup,
        all_folders: list[str],
        fn_differs: bool,
        res_differs: bool,
        max_res: int,
        sz_differs: bool,
        max_sz: int,
        sh_differs: bool,
        max_sh: float,
        prefs: dict[str, bool],
    ) -> None:
        tok = self._tok
        prev_r = QRectF(cx, cy, cw, ph)
        p.setBrush(QColor(tok.bg_surface))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(prev_r, 8.0, 8.0)

        pm = self._get_card_pixmap(it, cw, ph)
        if pm is not None and not pm.isNull():
            px = cx + (cw - pm.width()) * 0.5
            py = cy + (ph - pm.height()) * 0.5
            p.drawPixmap(QPoint(int(px), int(py)), pm)
        else:
            p.setFont(QFont("Segoe UI", 8.5))
            p.setPen(QColor(tok.text_secondary))
            p.drawText(prev_r, Qt.AlignCenter, "Loading\u2026" if self._view.thumb_repo else "No Preview")

        # Selection / focus border
        if it.is_selected_for_removal:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(tok.danger), 2.0))
            p.drawRoundedRect(prev_r.adjusted(1, 1, -1, -1), 8.0, 8.0)
        elif self._view._selected_media_id == it.media_id:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(tok.accent), 2.0))
            p.drawRoundedRect(prev_r.adjusted(1, 1, -1, -1), 8.0, 8.0)

        # Top-left 18x18 checkbox
        chk_r = QRectF(cx + 8, cy + 8, 18, 18)
        if it.is_selected_for_removal:
            p.setBrush(QColor("#DC2626"))
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.drawRoundedRect(chk_r, 4.0, 4.0)
            p.setPen(QPen(QColor("#FFFFFF"), 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(chk_r.left() + 4.3, chk_r.top() + 9.2)
            path.lineTo(chk_r.left() + 7.7, chk_r.top() + 12.6)
            path.lineTo(chk_r.left() + 13.7, chk_r.top() + 5.6)
            p.drawPath(path)
        else:
            p.setBrush(QColor(15, 23, 42, 135))
            p.setPen(QPen(QColor(255, 255, 255, 195), 1.5))
            p.drawRoundedRect(chk_r, 4.0, 4.0)

        # Top-right 24x24 trash icon
        tr_r = QRectF(cx + cw - 32, cy + 8, 24, 24)
        tr_hov = self._view._hover_rect == tr_r
        p.setBrush(QColor("#DC2626") if tr_hov else QColor(15, 23, 42, 145))
        p.setPen(QPen(QColor("#DC2626") if tr_hov else QColor(255, 255, 255, 70), 1.0))
        p.drawRoundedRect(tr_r, 6.0, 6.0)
        make_trash_badge_icon(14, "#FFFFFF").paint(p, tr_r.toRect())

        # Bottom-left video badge
        if it.full_path.suffix.lower() in _VIDEO_EXTENSIONS:
            vr = QRectF(cx + 8, cy + max(8, ph - 30), 22, 22)
            p.setBrush(QColor(15, 23, 42, 170))
            p.setPen(Qt.NoPen)
            p.drawEllipse(vr)
            p.setPen(QColor("#FFFFFF"))
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            p.drawText(vr, Qt.AlignCenter, "\u25b6")

        # Text lines below preview
        ty = cy + ph + 4
        if prefs.get("filename", True):
            fn_f = QFont("Segoe UI", 9.5, QFont.Weight.Bold)
            p.setFont(fn_f)
            p.setPen(QColor(tok.warning if fn_differs else tok.text_primary))
            p.drawText(QRectF(cx, ty, cw, 19), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(fn_f).elidedText(it.filename, Qt.ElideMiddle, cw))
            ty += 19
        if prefs.get("folder", True):
            fld_txt, fld_diff = _compact_folder_display(str(it.folder_path), all_folders)
            fl_f = QFont("Segoe UI", 8.5)
            p.setFont(fl_f)
            p.setPen(QColor(tok.accent if fld_diff else tok.text_secondary))
            p.drawText(QRectF(cx, ty, cw, 17), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(fl_f).elidedText(fld_txt, Qt.ElideMiddle, cw))
            ty += 17
        if prefs.get("metrics", True):
            is_best_res = res_differs and (it.width * it.height) == max_res and max_res > 0
            is_best_sz = sz_differs and it.file_size == max_sz and max_sz > 0
            is_best_sh = g.match_type == "burst" and sh_differs and it.sharpness == max_sh and max_sh > 0.0
            hl = is_best_res or is_best_sz or is_best_sh
            badge = "BEST" if is_best_res else ("SHARPEST" if is_best_sh else ("LARGEST" if is_best_sz else ""))
            parts = [f"{it.width}\u00d7{it.height}", it.formatted_size]
            tv = it.date_taken if (it.date_taken is not None and it.date_taken != 0) else it.mtime
            if tv is not None and tv != 0:
                from src.utils.runtime_helpers import safe_fromtimestamp
                _dt = safe_fromtimestamp(tv)
                if _dt is not None:
                    parts.append(_dt.strftime("%d %b %Y"))
            sp_txt = " \u00b7 ".join(parts)
            sp_f = QFont("Segoe UI", 8.5, QFont.Weight.DemiBold if hl else QFont.Weight.Normal)
            bw = 0
            if badge:
                bf = QFont("Segoe UI", 6.5, QFont.Weight.Bold)
                bw = QFontMetrics(bf).horizontalAdvance(badge) + 10
                br = QRectF(cx + cw - bw, ty + 2, bw, 14)
                p.setBrush(QColor(("#1E3A5F" if tok.is_dark else "#EFF6FF") if badge == "LARGEST" else ("#14532D" if tok.is_dark else "#DCFCE7")))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(br, 3.0, 3.0)
                p.setFont(bf)
                p.setPen(QColor(("#93C5FD" if tok.is_dark else "#1D4ED8") if badge == "LARGEST" else ("#86EFAC" if tok.is_dark else "#166534")))
                p.drawText(br, Qt.AlignCenter, badge)
            p.setFont(sp_f)
            p.setPen(QColor(tok.success if hl else tok.text_secondary))
            avail_sw = max(40, cw - (bw + 4 if bw else 0))
            p.drawText(QRectF(cx, ty, avail_sw, 18), Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(sp_f).elidedText(sp_txt, Qt.ElideRight, avail_sw))


class DuplicateGridView(QListView):
    """Virtualized QListView replacing the widget-based Grid feed."""

    toggled_keep = Signal(object, int)
    recycle_single_requested = Signal(object, int)
    recycle_group_requested = Signal(object)
    recycle_section_requested = Signal(object)
    compare_group_requested = Signal(object)
    find_similar_requested = Signal(int)
    media_selected = Signal(int)
    background_context_menu_requested = Signal(QPoint)
    zoom_delta_requested = Signal(int)

    def __init__(
        self,
        thumb_repo: ThumbnailRepository | None = None,
        theme_name: str = "wlpg_aero",
        card_width: int = 240,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.thumb_repo = thumb_repo
        self._theme_name = theme_name
        self._card_width = max(140, int(card_width))
        self._group_by: str = "none"
        self._selected_media_id: int | None = None
        self._hover_rect: QRectF | None = None
        self._thumb_map: dict[int, QPixmap] = {}
        self._thumb_gen: int = 0
        self._thumb_cancel = threading.Event()
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_workers: list[_GridThumbDecodeWorker] = []
        self._enqueued_mids: set[int] = set()
        self._thumb_signals = _GridThumbDecodeSignals(self)
        self._thumb_signals.decoded.connect(self._on_thumb_decoded, Qt.ConnectionType.QueuedConnection)

        self._model = _DupGridModel(self)
        self._delegate = _DupGridDelegate(self, theme_name=theme_name)
        self.setModel(self._model)
        self.setItemDelegate(self._delegate)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setUniformItemSizes(False)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.verticalScrollBar().valueChanged.connect(self._on_scrolled)

        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(40)
        self._relayout_timer.timeout.connect(self._do_relayout)

        self.apply_theme_mode(theme_name)

    def set_groups(
        self,
        visible_groups: Sequence[DuplicateGroup],
        *,
        group_by: str = "none",
        card_width: int | None = None,
        preserve_scroll: bool = False,
    ) -> None:
        if card_width is not None:
            self._card_width = max(140, int(card_width))
        self._group_by = group_by
        sb = self.verticalScrollBar()
        saved_scroll = sb.value() if preserve_scroll else 0
        self.cancel_pending_decodes()
        self._model.set_groups(
            visible_groups,
            group_by=group_by,
            card_width=self._card_width,
            viewport_width=max(260, self.viewport().width()),
        )
        if preserve_scroll and saved_scroll > 0:
            sb.setValue(min(saved_scroll, sb.maximum()))
        self._schedule_viewport_thumbs()

    def refresh_selection_states(self) -> None:
        self.viewport().update()

    def set_selected_media_id(self, media_id: int | None) -> None:
        self._selected_media_id = int(media_id) if media_id is not None else None
        self.viewport().update()

    def set_card_size(self, size_px: int) -> None:
        self._card_width = max(140, int(size_px))
        self._delegate.clear_scaled_cache()
        self._model.relayout(max(260, self.viewport().width()), self._card_width)
        self._schedule_viewport_thumbs()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        tok = get_theme_tokens(theme_name)
        sb_css = scrollbar_qss(theme_name=tok.name)
        self.setStyleSheet(f"QListView {{ background-color: {tok.bg_surface}; border: none; outline: none; }} {sb_css}")
        self._delegate.apply_theme_mode(tok.name)
        self.viewport().update()

    def cancel_pending_decodes(self) -> None:
        self._thumb_cancel.set()
        self._thumb_gen += 1
        self._thumb_cancel = threading.Event()
        self._thumb_workers.clear()
        self._enqueued_mids.clear()
        self._thumb_pool.clear()

    def closeEvent(self, event: Any) -> None:
        self.cancel_pending_decodes()
        self._thumb_pool.waitForDone(500)
        super().closeEvent(event)

    def _on_scrolled(self, _value: int) -> None:
        self._schedule_viewport_thumbs()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._relayout_timer.start()

    def _do_relayout(self) -> None:
        self._model.relayout(max(260, self.viewport().width()), self._card_width)
        self._schedule_viewport_thumbs()

    def _schedule_viewport_thumbs(self) -> None:
        cnt = self._model.rowCount()
        if cnt <= 0:
            return
        top_idx = self.indexAt(QPoint(4, 4))
        bot_idx = self.indexAt(QPoint(4, max(4, self.viewport().height() - 4)))
        r0 = max(0, (top_idx.row() if top_idx.isValid() else 0) - 2)
        r1 = min(cnt - 1, (bot_idx.row() if bot_idx.isValid() else min(cnt - 1, 12)) + 2)

        missing_ids: list[int] = []
        missing_items: list[tuple[DuplicateGroup, DuplicateMediaItem]] = []
        for r in range(r0, r1 + 1):
            row = self._model.row_at(r)
            if not isinstance(row, _ClusterRow):
                continue
            for cl in row.clusters:
                for it in cl.group.items:
                    mid = int(it.media_id)
                    if mid not in self._thumb_map:
                        missing_ids.append(mid)
                        missing_items.append((cl.group, it))
        if not missing_items:
            return

        if self.thumb_repo is not None:
            try:
                blobs = self.thumb_repo.get_webp_blobs_batch(list(dict.fromkeys(missing_ids)))
            except Exception:
                blobs = {}
            for mid, blob in blobs.items():
                if blob:
                    qimg = QImage.fromData(blob, "WEBP")
                    if not qimg.isNull():
                        self._thumb_map[int(mid)] = QPixmap.fromImage(qimg)
            for grp, it in missing_items:
                mid = int(it.media_id)
                if mid not in self._thumb_map and grp.match_type == "exact":
                    for sib in grp.items:
                        sp = self._thumb_map.get(int(sib.media_id))
                        if sp is not None and not sp.isNull():
                            self._thumb_map[mid] = sp
                            break

        for _grp, it in missing_items:
            mid = int(it.media_id)
            if mid not in self._thumb_map and mid not in self._enqueued_mids:
                self._enqueued_mids.add(mid)
                w = _GridThumbDecodeWorker(self._thumb_gen, mid, it.full_path, self._thumb_cancel, self._thumb_signals)
                self._thumb_workers.append(w)
                self._thumb_pool.start(w)
        self.viewport().update()

    @Slot(int, int, QImage)
    def _on_thumb_decoded(self, gen: int, media_id: int, qimg: QImage) -> None:
        if gen != self._thumb_gen or qimg.isNull():
            return
        pm = QPixmap.fromImage(qimg)
        if not pm.isNull():
            self._thumb_map[int(media_id)] = pm
            self.viewport().update()

    def _hit_test(self, pos: QPoint) -> tuple[str, Any, QRectF | None]:
        idx = self.indexAt(pos)
        if not idx.isValid():
            return ("empty", None, None)
        row = self._model.row_at(idx.row())
        vr = self.visualRect(idx)
        px, py = float(pos.x()), float(pos.y())

        if isinstance(row, _SectionRow):
            bar = QRectF(vr.left() + 8, vr.top() + 2, max(100, vr.width() - 16), vr.height() - 6)
            btn_r = QRectF(bar.right() - 156, bar.top() + 4, 148, bar.height() - 8)
            if btn_r.contains(px, py):
                return ("section_recycle", row.groups, btn_r)
            if bar.contains(px, py):
                return ("section_toggle", idx.row(), bar)
            return ("empty", None, None)

        if not isinstance(row, _ClusterRow):
            return ("empty", None, None)
        cw = self._card_width
        ph = int(cw * 0.72)
        card_h = ph + _card_text_height(_get_card_detail_prefs())
        for cl in row.clusters:
            cr = QRectF(vr.left() + cl.x, vr.top(), cl.width, cl.height)
            if not cr.contains(px, py):
                continue
            hy = cr.top() + _CLUSTER_PAD
            clean_r = QRectF(cr.right() - _CLUSTER_PAD - 84, hy + 3, 84, 26)
            cmp_r = QRectF(clean_r.left() - 6 - 72, hy + 3, 72, 26)
            if clean_r.contains(px, py):
                return ("clean_group", cl.group, clean_r)
            if cmp_r.contains(px, py):
                return ("compare", cl.group, cmp_r)
            cy0 = hy + _HDR_H + 6
            for r_i, subrow in enumerate(cl.subrows):
                cy = cy0 + r_i * (card_h + _CARD_GAP)
                for c_i, it in enumerate(subrow):
                    cx = cr.left() + _CLUSTER_PAD + c_i * (cw + _CARD_GAP)
                    card_r = QRectF(cx, cy, cw, card_h)
                    if not card_r.contains(px, py):
                        continue
                    chk_r = QRectF(cx + 8, cy + 8, 22, 22)
                    tr_r = QRectF(cx + cw - 32, cy + 8, 24, 24)
                    if chk_r.contains(px, py):
                        return ("checkbox", (cl.group, it), chk_r)
                    if tr_r.contains(px, py):
                        return ("trash", (cl.group, it), tr_r)
                    return ("card", (cl.group, it), card_r)
        return ("empty", None, None)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        kind, _payload, r = self._hit_test(event.position().toPoint())
        new_hr = r if kind in ("trash", "compare", "clean_group") else None
        if new_hr != self._hover_rect:
            self._hover_rect = new_hr
            self.viewport().update()
        self.setCursor(Qt.PointingHandCursor if kind != "empty" else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            kind, payload, _r = self._hit_test(event.position().toPoint())
            if kind == "checkbox":
                grp, it = payload
                self.toggled_keep.emit(grp, int(it.media_id))
                return
            if kind == "trash":
                grp, it = payload
                self.recycle_single_requested.emit(grp, int(it.media_id))
                return
            if kind == "compare":
                self.compare_group_requested.emit([int(x.media_id) for x in payload.items])
                return
            if kind == "clean_group":
                self.recycle_group_requested.emit(payload)
                return
            if kind == "section_toggle":
                self._model.toggle_section(int(payload))
                self._schedule_viewport_thumbs()
                return
            if kind == "section_recycle":
                self.recycle_section_requested.emit(payload)
                return
            if kind == "card":
                grp, it = payload
                self._selected_media_id = int(it.media_id)
                self.media_selected.emit(int(it.media_id))
                self.viewport().update()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            kind, payload, _r = self._hit_test(event.position().toPoint())
            if kind == "card":
                grp, _it = payload
                self.compare_group_requested.emit([int(x.media_id) for x in grp.items])
                return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta != 0:
                self.zoom_delta_requested.emit(delta)
            event.accept()
            return
        super().wheelEvent(event)

    def _on_context_menu(self, pos: QPoint) -> None:
        kind, payload, _r = self._hit_test(pos)
        if kind not in ("card", "checkbox", "trash"):
            self.background_context_menu_requested.emit(self.viewport().mapToGlobal(pos))
            return
        grp, it = payload
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))
        act_tog = menu.addAction("Unselect" if it.is_selected_for_removal else "Select for Delete / Move")
        act_tog.triggered.connect(lambda: self.toggled_keep.emit(grp, int(it.media_id)))
        act_cmp = menu.addAction("View in Compare Mode")
        act_cmp.triggered.connect(lambda: self.compare_group_requested.emit([int(x.media_id) for x in grp.items]))
        act_sim = menu.addAction("Find Visually Similar Photos")
        act_sim.triggered.connect(lambda: self.find_similar_requested.emit(int(it.media_id)))
        menu.addSeparator()
        act_exp = menu.addAction("Show in Explorer")
        act_exp.triggered.connect(lambda: self._reveal_in_explorer(it.full_path))

        details_sub = menu.addMenu("Show Card Details")
        prefs = _get_card_detail_prefs()
        for label, key in (("Filename", "filename"), ("Folder Path", "folder"), ("Dimensions & File Size", "metrics")):
            act = details_sub.addAction(label)
            act.setCheckable(True)
            act.setChecked(prefs.get(key, True))
            act.triggered.connect(
                lambda chk, k=key: (
                    _set_card_detail_pref(k, chk),
                    self._model.relayout(max(260, self.viewport().width()), self._card_width, force=True),
                    self.viewport().update(),
                )
            )

        menu.addSeparator()
        act_del = menu.addAction("Move File to Recycle Bin")
        act_del.triggered.connect(lambda: self.recycle_single_requested.emit(grp, int(it.media_id)))
        menu.exec(self.viewport().mapToGlobal(pos))

    @staticmethod
    def _reveal_in_explorer(path: Path) -> None:
        try:
            if sys.platform.startswith("win"):
                subprocess.Popen(["explorer", "/select,", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except Exception:
            pass
