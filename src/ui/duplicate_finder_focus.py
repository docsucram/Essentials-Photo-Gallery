"""
Essentials Photo Gallery — Side-by-Side Duplicate & Burst Focus Stage:
- _StorageSavingsCard: sleek horizontal storage savings card with progress bar
- _FocusGroupListModel / _FocusGroupListView / _FocusGroupDelegate:
  instant <5 ms QAbstractListModel + QListView + QPainter delegate
- _FocusThumbDecodeWorker: async 2-thread QRunnable decode for uncached thumbnails
- _FocusPhotoPane: per-pane 2-line metadata header with explicit Keep/Delete pills,
  synchronized zoom/pan, clean video frame decode, and inline QtMultimedia playback
- DuplicateFocusStage: left virtualized groups list + savings card + action row,
  right 1:1 side-by-side panes + multi-photo strip + zoom/triage footer
"""

from __future__ import annotations

import datetime
import html
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import (
    QAbstractListModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.core.duplicate_finder import DuplicateGroup, DuplicateMediaItem
from src.db.repository import ThumbnailRepository
from src.ui.duplicate_finder_widgets import _DupSelectCheckBox, make_trash_badge_icon
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, menu_stylesheet, scrollbar_qss
from src.utils.paths import is_cloud_only_stat

_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".webm", ".mts", ".m2ts", ".3gp", ".mpg", ".mpeg"}
)

_MATCH_DOT_COLORS = {
    "exact": "#22C55E",
    "visual": "#3B82F6",
    "similar": "#3B82F6",
    "burst": "#A855F7",
}


def _format_bytes(num_bytes: int) -> str:
    s = float(max(0, num_bytes))
    if s >= 1024 ** 3:
        return f"{s / (1024 ** 3):.2f} GB"
    if s >= 1024 ** 2:
        return f"{s / (1024 ** 2):.1f} MB"
    if s >= 1024:
        return f"{s / 1024:.0f} KB"
    return f"{int(s)} B"


def _match_label(group: DuplicateGroup) -> str:
    mt = group.match_type
    if mt == "exact":
        return "Exact (meta diff)" if getattr(group, "metadata_ignored", False) else "Exact"
    if mt == "burst":
        return f"Burst {group.time_span_sec}s"
    if mt == "similar":
        return f"Similar {int(group.similarity * 100)}%"
    return f"Visual {int(group.similarity * 100)}%"


def _format_date(item: DuplicateMediaItem) -> str:
    ts = item.date_taken if (item.date_taken is not None and item.date_taken != 0) else item.mtime
    if ts is None or ts == 0:
        return "Unknown"
    from src.utils.runtime_helpers import safe_fromtimestamp
    dt = safe_fromtimestamp(ts)
    return dt.strftime("%d %b %Y, %H:%M") if dt is not None else "Unknown"


def _format_folder_crumbs(folder_path: str) -> str:
    parts = [p for p in Path(folder_path).parts if p not in ("/", "\\")]
    if len(parts) > 3:
        parts = ["…", *parts[-3:]]
    return " \u203a ".join(parts) if parts else folder_path


def _differing_folder_display(folder_str: str, all_folders: list[str]) -> str:
    """Return relative folder path from commonpath so differing root folders stay visible."""
    clean = folder_str.strip()
    if not clean:
        return "Unknown folder"
    try:
        non_empty = [f.strip() for f in all_folders if f.strip()]
        common = os.path.commonpath(non_empty) if len(non_empty) > 1 else ""
        if common and len(common) >= 2:
            rel = os.path.relpath(clean, common)
            if rel and rel != ".":
                parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
                if parts:
                    return " \u203a ".join(parts)
    except Exception:
        pass
    parts = [p for p in clean.replace("\\", "/").split("/") if p]
    return " \u203a ".join(parts) if parts else clean


def _default_pair_indices(group: DuplicateGroup) -> tuple[int, int]:
    """Return (left_idx, right_idx) putting the kept photo on the left and a marked duplicate on the right."""
    n = len(group.items)
    if n == 0:
        return (0, -1)
    left_idx = next((i for i, it in enumerate(group.items) if not it.is_selected_for_removal), 0)
    if n == 1:
        return (left_idx, -1)
    right_idx = next((i for i, it in enumerate(group.items) if i != left_idx and it.is_selected_for_removal), -1)
    if right_idx < 0:
        right_idx = next((i for i in range(n) if i != left_idx), -1)
    return (left_idx, right_idx)


def _rounded_pixmap(src: QPixmap, w: int, h: int, radius: float) -> QPixmap:
    if src.isNull() or w <= 0 or h <= 0:
        return QPixmap()
    scaled = src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    if scaled.width() > w or scaled.height() > h:
        sx = max(0, (scaled.width() - w) // 2)
        sy = max(0, (scaled.height() - h) // 2)
        scaled = scaled.copy(sx, sy, w, h)
    out = QPixmap(w, h)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, scaled)
    p.end()
    return out


def _decode_video_frame_qimage(path: Path) -> QImage:
    """Decode a clean raw frame from a video file using lazy cv2."""
    try:
        import cv2

        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            cap.release()
            return QImage()
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total_frames > 10:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(1, total_frames // 10))
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            return QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
    except Exception:
        pass
    return QImage()


class _FocusThumbDecodeSignals(QObject):
    decoded = Signal(int, int, QImage)  # generation, media_id, qimage


class _FocusThumbDecodeWorker(QRunnable):
    """Background QRunnable decoding uncached image/video thumbnails off the UI thread."""

    def __init__(
        self,
        generation: int,
        media_id: int,
        full_path: Path,
        cancel_event: threading.Event,
        signals: _FocusThumbDecodeSignals,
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
                if orig.isValid() and max(orig.width(), orig.height()) > 160:
                    reader.setScaledSize(orig.scaled(160, 160, Qt.KeepAspectRatio))
                qimg = reader.read()
            except Exception:
                qimg = QImage()

        if not self._cancel.is_set() and not qimg.isNull():
            try:
                self._signals.decoded.emit(self._gen, self._mid, qimg)
            except RuntimeError:
                pass


class _StorageSavingsCard(QFrame):
    """Compact horizontal storage savings card with slim 6 px progress bar."""

    def __init__(self, theme_name: str = "wlpg_aero", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FocusSavingsCard")
        self._tok: ThemeTokens = get_theme_tokens(theme_name)
        self._group_count: int = 0
        self._marked_count: int = 0
        self._total_files: int = 0
        self._marked_bytes: int = 0
        self._total_bytes: int = 0
        self._filter_note: str = ""
        self.setFixedHeight(96)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)
        self.lbl_bytes = QLabel("0 B selected", self)
        self.lbl_bytes.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.lbl_reclaim = QLabel("", self)
        self.lbl_reclaim.setFont(QFont("Segoe UI", 9))
        self.lbl_reclaim.setVisible(False)
        top_row.addWidget(self.lbl_bytes)
        top_row.addWidget(self.lbl_reclaim)
        top_row.addStretch(1)
        lay.addLayout(top_row)

        self._bar = QWidget(self)
        self._bar.setFixedHeight(6)
        lay.addWidget(self._bar)

        self.lbl_sub = QLabel("0 of 0 files", self)
        self.lbl_sub.setFont(QFont("Segoe UI", 8.5))
        lay.addWidget(self.lbl_sub)

        self.apply_theme_mode(theme_name)

    def set_stats(
        self,
        group_count: int,
        marked_count: int,
        marked_bytes: int,
        total_bytes: int,
        total_files: int = 0,
        filter_note: str = "",
    ) -> None:
        self._group_count = int(group_count)
        self._marked_count = int(marked_count)
        self._marked_bytes = int(marked_bytes)
        self._total_bytes = int(total_bytes)
        self._total_files = int(total_files)
        self._filter_note = filter_note
        self.lbl_bytes.setText(f"{_format_bytes(self._marked_bytes)} selected")
        sub = f"{self._marked_count:,} of {self._total_files:,} files"
        if filter_note:
            sub += f" \u00b7 {filter_note}"
        self.lbl_sub.setText(sub)
        self.update()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tok = get_theme_tokens(theme_name)
        tok = self._tok
        self.setStyleSheet(
            f"QFrame#FocusSavingsCard {{ background-color: {tok.bg_elevated}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
        )
        self.lbl_bytes.setStyleSheet(f"color: {tok.text_primary}; background: transparent; border: none;")
        sub_col = "#CBD5E1" if tok.is_dark else tok.text_secondary
        self.lbl_reclaim.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")
        self.lbl_sub.setStyleSheet(f"color: {sub_col}; background: transparent; border: none;")
        self.update()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        bar_rect = self._bar.geometry()
        r = QRectF(bar_rect)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self._tok.border_subtle))
        p.drawRoundedRect(r, 3.0, 3.0)
        if self._total_bytes > 0 and self._marked_bytes > 0:
            frac = max(0.02, min(1.0, float(self._marked_bytes) / float(self._total_bytes)))
            fill_r = QRectF(r.left(), r.top(), r.width() * frac, r.height())
            p.setBrush(QColor(self._tok.danger))
            p.drawRoundedRect(fill_r, 3.0, 3.0)
        p.end()


class _FocusGroupListModel(QAbstractListModel):
    """Lightweight virtualized model for instant <5 ms group list resets."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._groups: list[DuplicateGroup] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._groups)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if not (0 <= row < len(self._groups)):
            return None
        if role == Qt.UserRole:
            return self._groups[row]
        if role == Qt.UserRole + 1:
            return row
        return None

    def set_groups(self, groups: Sequence[DuplicateGroup]) -> None:
        self.beginResetModel()
        self._groups = list(groups)
        self.endResetModel()


class _FocusGroupListView(QListView):
    """QListView with QListWidget-compatible count/currentRow/setCurrentRow helpers."""

    currentRowChanged = Signal(int)

    def __init__(self, model: _FocusGroupListModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = model
        self.setModel(model)

    def count(self) -> int:
        return self._model.rowCount()

    def currentRow(self) -> int:
        idx = self.currentIndex()
        return idx.row() if idx.isValid() else -1

    def setCurrentRow(self, row: int) -> None:
        if 0 <= row < self._model.rowCount():
            idx = self._model.index(row, 0)
            self.setCurrentIndex(idx)
            sm = self.selectionModel()
            if sm is not None:
                sm.select(idx, QItemSelectionModel.ClearAndSelect)
        else:
            self.setCurrentIndex(QModelIndex())

    def item(self, row: int) -> QModelIndex | None:
        return self._model.index(row, 0) if 0 <= row < self._model.rowCount() else None

    def itemWidget(self, _item: Any) -> None:
        return None

    def selectionChanged(self, selected: QItemSelection, deselected: QItemSelection) -> None:
        super().selectionChanged(selected, deselected)
        self.currentRowChanged.emit(self.currentRow())


class _FocusGroupDelegate(QStyledItemDelegate):
    """Virtualized QPainter delegate for FocusGroupList rows (62 px tall, Essentials Photo Gallery style)."""

    def __init__(self, thumb_map: dict[int, QPixmap], theme_name: str = "wlpg_aero", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._thumb_map = thumb_map
        self._tok = get_theme_tokens(theme_name)
        self._rounded_cache: dict[int, QPixmap] = {}

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tok = get_theme_tokens(theme_name)

    def clear_thumb_cache(self) -> None:
        self._rounded_cache.clear()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(max(240, option.rect.width()), 62)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        group = index.data(Qt.UserRole)
        if not isinstance(group, DuplicateGroup):
            return
        tok = self._tok

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        outer = QRectF(option.rect).adjusted(4, 2, -4, -2)
        is_sel = bool(option.state & QStyle.State_Selected)
        is_hover = bool(option.state & QStyle.State_MouseOver)
        if is_sel:
            painter.setBrush(QColor(tok.selection_bg))
            painter.setPen(QPen(QColor(tok.accent), 1.0))
            painter.drawRoundedRect(outer, 7.0, 7.0)
        elif is_hover:
            painter.setBrush(QColor(tok.bg_hover))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(outer, 7.0, 7.0)

        # 48x48 rounded thumbnail on left
        tx = int(outer.left() + 6)
        ty = int(outer.top() + (outer.height() - 48) / 2)
        thumb_rect = QRectF(tx, ty, 48, 48)
        rounded: QPixmap | None = None
        for it in group.items:
            mid = int(it.media_id)
            rounded = self._rounded_cache.get(mid)
            if rounded is not None and not rounded.isNull():
                break
            raw_pm = self._thumb_map.get(mid)
            if raw_pm is not None and not raw_pm.isNull():
                rounded = _rounded_pixmap(raw_pm, 48, 48, 6.0)
                self._rounded_cache[mid] = rounded
                break

        if rounded is not None and not rounded.isNull():
            painter.drawPixmap(tx, ty, rounded)
        else:
            painter.setBrush(QColor(tok.bg_surface))
            painter.setPen(QPen(QColor(tok.border_subtle), 1.0))
            painter.drawRoundedRect(thumb_rect, 6.0, 6.0)

        text_left = tx + 56
        right_edge = int(outer.right() - 8)
        sub_col = "#CBD5E1" if tok.is_dark else tok.text_secondary

        # Line 1: 6px colored status dot + Match label (left) | Reclaimable size (right)
        dot_color = _MATCH_DOT_COLORS.get(group.match_type, tok.accent)
        painter.setBrush(QColor(dot_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(text_left, outer.top() + 15, 6, 6))

        sz_font = QFont("Segoe UI", 8.5)
        fm_sz = QFontMetrics(sz_font)
        sz_txt = group.formatted_reclaimable_size
        sz_w = fm_sz.horizontalAdvance(sz_txt) + 4
        painter.setFont(sz_font)
        painter.setPen(QColor(sub_col))
        painter.drawText(QRectF(right_edge - sz_w, outer.top() + 8, sz_w, 20), Qt.AlignVCenter | Qt.AlignRight, sz_txt)

        title_font = QFont("Segoe UI", 9.5, QFont.Weight.DemiBold)
        fm_title = QFontMetrics(title_font)
        title_w = max(40, int(right_edge - sz_w - 6 - (text_left + 11)))
        title_str = fm_title.elidedText(_match_label(group), Qt.ElideRight, title_w)
        painter.setFont(title_font)
        painter.setPen(QColor(tok.text_primary))
        painter.drawText(QRectF(text_left + 11, outer.top() + 8, title_w, 20), Qt.AlignVCenter | Qt.AlignLeft, title_str)

        # Line 2: "N photos" (left) | "N selected" (coral/red) only when N > 0
        marked = sum(1 for it in group.items if it.is_selected_for_removal)
        st_w = 0
        if marked > 0:
            status_txt = f"{marked} selected"
            status_col = "#F87171" if tok.is_dark else "#DC2626"
            st_font = QFont("Segoe UI", 8.5, QFont.Weight.DemiBold)
            fm_st = QFontMetrics(st_font)
            st_w = fm_st.horizontalAdvance(status_txt) + 4
            painter.setFont(st_font)
            painter.setPen(QColor(status_col))
            painter.drawText(QRectF(right_edge - st_w, outer.top() + 31, st_w, 18), Qt.AlignVCenter | Qt.AlignRight, status_txt)

        cnt = len(group.items)
        cnt_font = QFont("Segoe UI", 8.5)
        painter.setFont(cnt_font)
        painter.setPen(QColor(sub_col))
        cnt_w = max(40, int(right_edge - (st_w + 6 if st_w > 0 else 0) - text_left))
        painter.drawText(
            QRectF(text_left, outer.top() + 31, cnt_w, 18),
            Qt.AlignVCenter | Qt.AlignLeft,
            f"{cnt} {'photo' if cnt == 1 else 'photos'}",
        )

        painter.restore()


class _FocusPhotoPane(QFrame):
    """Side-by-side pane with 2-line metadata header, Keep/Delete pill, sync zoom/pan, and inline video playback."""

    toggled_keep = Signal(int)  # media_id
    recycle_single_requested = Signal(int)  # media_id
    compare_requested = Signal(int)  # media_id
    find_similar_requested = Signal(int)  # media_id
    pane_selected = Signal(int)  # media_id
    preview_decoded = Signal(int, QPixmap)  # media_id, decoded pixmap
    zoom_pan_changed = Signal(float, float, float)  # zoom, pan_x, pan_y

    _HI_RES_CACHE: OrderedDict[tuple[str, int, int], QPixmap] = OrderedDict()
    _MAX_CACHE = 48

    def __init__(
        self,
        thumb_repo: ThumbnailRepository | None = None,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FocusPhotoPane")
        self.thumb_repo = thumb_repo
        self._tok = get_theme_tokens(theme_name)
        self.item: DuplicateMediaItem | None = None
        self._sibling: DuplicateMediaItem | None = None
        self.group: DuplicateGroup | None = None
        self._fallback_pm: QPixmap | None = None
        self._raw_pm: QPixmap | None = None
        self._zoom: float = 1.0
        self._pan_x: float = 0.5
        self._pan_y: float = 0.5
        self._drag_start: QPoint | None = None
        self._drag_pan_start: tuple[float, float] = (0.5, 0.5)
        self._is_video: bool = False
        self._media_player: Any = None
        self._audio_output: Any = None
        self._video_widget: Any = None
        self._is_playing: bool = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # 2-line per-pane header directly above photo
        self.hdr_card = QFrame(self)
        self.hdr_card.setObjectName("FocusPaneHeader")
        hl = QVBoxLayout(self.hdr_card)
        hl.setContentsMargins(10, 6, 10, 6)
        hl.setSpacing(3)

        line1 = QHBoxLayout()
        line1.setContentsMargins(0, 0, 0, 0)
        line1.setSpacing(6)
        self.chk_select = _DupSelectCheckBox("", self.hdr_card, overlay_mode=False)
        self.chk_select.setFixedSize(20, 20)
        self.chk_select.setCursor(Qt.PointingHandCursor)
        self.chk_select.setToolTip("Select this item for batch Delete / Move (1 / 2)")
        self.chk_select.clicked.connect(self._on_trash_clicked)
        self.lbl_filename = QLabel("", self.hdr_card)
        self.lbl_filename.setFont(QFont("Segoe UI", 9.5, QFont.Weight.DemiBold))
        self.btn_video_header = QPushButton("\u25b6 Play", self.hdr_card)
        self.btn_video_header.setFixedHeight(22)
        self.btn_video_header.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.btn_video_header.setCursor(Qt.PointingHandCursor)
        self.btn_video_header.setToolTip("Play video inline")
        self.btn_video_header.setVisible(False)
        self.btn_video_header.clicked.connect(self._toggle_video_playback)
        self.lbl_best_chip = QLabel("Best", self.hdr_card)
        self.lbl_best_chip.setFont(QFont("Segoe UI", 7.5, QFont.Weight.Bold))
        self.lbl_best_chip.setFixedHeight(18)
        self.lbl_best_chip.setVisible(False)
        self.btn_delete_single = QToolButton(self.hdr_card)
        self.btn_delete_single.setFixedSize(24, 24)
        self.btn_delete_single.setIconSize(QSize(14, 14))
        self.btn_delete_single.setCursor(Qt.PointingHandCursor)
        self.btn_delete_single.setToolTip("Delete this item to Recycle Bin")
        self.btn_delete_single.clicked.connect(self._on_delete_single_clicked)
        line1.addWidget(self.chk_select)
        line1.addWidget(self.lbl_filename, 1)
        line1.addWidget(self.btn_video_header)
        line1.addWidget(self.lbl_best_chip)
        line1.addWidget(self.btn_delete_single)
        hl.addLayout(line1)

        line2 = QHBoxLayout()
        line2.setContentsMargins(0, 0, 0, 0)
        line2.setSpacing(8)
        self.lbl_meta = QLabel("", self.hdr_card)
        self.lbl_meta.setFont(QFont("Segoe UI", 8.5))
        self.lbl_meta.setTextFormat(Qt.RichText)
        self.lbl_folder = QLabel("", self.hdr_card)
        self.lbl_folder.setFont(QFont("Segoe UI", 8.5))
        self.lbl_folder.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        line2.addWidget(self.lbl_meta)
        line2.addWidget(self.lbl_folder, 1)
        hl.addLayout(line2)
        lay.addWidget(self.hdr_card)

        self.canvas = QLabel(self)
        self.canvas.setAlignment(Qt.AlignCenter)
        self.canvas.setMinimumSize(180, 180)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._on_context_menu)
        lay.addWidget(self.canvas, 1)

        self.btn_video_play = QToolButton(self.canvas)
        self.btn_video_play.setFixedSize(48, 48)
        self.btn_video_play.setText("\u25b6")
        self.btn_video_play.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.btn_video_play.setCursor(Qt.PointingHandCursor)
        self.btn_video_play.setToolTip("Play video inline")
        self.btn_video_play.setVisible(False)
        self.btn_video_play.clicked.connect(self._toggle_video_playback)

        self.apply_theme_mode(theme_name)

    def set_item(
        self,
        item: DuplicateMediaItem | None,
        group: DuplicateGroup | None,
        fallback_pixmap: QPixmap | None = None,
        sibling: DuplicateMediaItem | None = None,
    ) -> None:
        self.stop_video()
        self.item = item
        self._sibling = sibling
        self.group = group
        self._fallback_pm = fallback_pixmap
        self._is_video = bool(item and item.full_path.suffix.lower() in _VIDEO_EXTENSIONS)
        self._raw_pm = self._load_preview_pixmap(item, fallback_pixmap, group) if item else None
        if item is not None and self._raw_pm is not None and not self._raw_pm.isNull():
            self.preview_decoded.emit(int(item.media_id), self._raw_pm)
        self.hdr_card.setVisible(item is not None)
        self.btn_video_play.setVisible(self._is_video and item is not None)
        self.btn_video_header.setVisible(self._is_video and item is not None)
        self.update_selection_state()
        self._render_canvas()

    def set_zoom_pan(self, zoom: float, pan_x: float, pan_y: float) -> None:
        self._zoom = max(1.0, min(4.0, float(zoom)))
        self._pan_x = max(0.0, min(1.0, float(pan_x)))
        self._pan_y = max(0.0, min(1.0, float(pan_y)))
        self.canvas.setCursor(Qt.OpenHandCursor if self._zoom > 1.0 else Qt.ArrowCursor)
        self._render_canvas()

    def stop_video(self) -> None:
        self._is_playing = False
        if self._media_player is not None:
            try:
                self._media_player.stop()
                self._media_player.setSource(QUrl())
            except Exception:
                pass
        if self._video_widget is not None:
            self._video_widget.setVisible(False)
        if self._is_video and self.item is not None:
            self.btn_video_play.setText("\u25b6")
            self.btn_video_play.setVisible(True)
            self.btn_video_header.setText("\u25b6 Play")
            self.btn_video_header.setToolTip("Play video inline")
            self.btn_video_header.setVisible(True)
        else:
            self.btn_video_header.setVisible(False)

    def _on_media_status_changed(self, status: Any) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer

            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self.stop_video()
        except Exception:
            pass

    def _toggle_video_playback(self) -> None:
        if self.item is None or not self._is_video:
            return
        if self._is_playing:
            self.stop_video()
            return
        try:
            st = self.item.full_path.stat()
            if is_cloud_only_stat(st):
                return
        except OSError:
            return

        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget
        except Exception:
            return

        if self._video_widget is None:
            self._video_widget = QVideoWidget(self.canvas)
            self._video_widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self._audio_output = QAudioOutput(self)
            self._media_player = QMediaPlayer(self)
            self._media_player.setAudioOutput(self._audio_output)
            self._media_player.setVideoOutput(self._video_widget)
            self._media_player.mediaStatusChanged.connect(self._on_media_status_changed)

        self._video_widget.setGeometry(self.canvas.rect())
        self._video_widget.setVisible(True)
        self._media_player.setSource(QUrl.fromLocalFile(str(self.item.full_path)))
        self._media_player.play()
        self._is_playing = True
        self.btn_video_play.setVisible(False)
        self.btn_video_header.setText("\u25a0 Stop")
        self.btn_video_header.setToolTip("Stop video")
        self.btn_video_header.setVisible(True)

    def _load_preview_pixmap(
        self,
        item: DuplicateMediaItem,
        fallback: QPixmap | None,
        group: DuplicateGroup | None = None,
    ) -> QPixmap | None:
        p = item.full_path
        is_video = p.suffix.lower() in _VIDEO_EXTENSIONS
        key = (str(p), int(item.mtime), 1200)
        cached = self._HI_RES_CACHE.get(key)
        if cached is not None and not cached.isNull():
            self._HI_RES_CACHE.move_to_end(key)
            return cached

        try:
            st = p.stat()
        except OSError:
            st = None
        if st is not None and not is_cloud_only_stat(st):
            if is_video:
                qimg = _decode_video_frame_qimage(p)
                if not qimg.isNull():
                    pm = QPixmap.fromImage(qimg)
                    self._HI_RES_CACHE[key] = pm
                    while len(self._HI_RES_CACHE) > self._MAX_CACHE:
                        self._HI_RES_CACHE.popitem(last=False)
                    return pm
            else:
                try:
                    reader = QImageReader(str(p))
                    reader.setAutoTransform(True)
                    orig = reader.size()
                    if orig.isValid() and max(orig.width(), orig.height()) > 1200:
                        reader.setScaledSize(orig.scaled(1200, 1200, Qt.KeepAspectRatio))
                    img = reader.read()
                    if not img.isNull():
                        pm = QPixmap.fromImage(img)
                        self._HI_RES_CACHE[key] = pm
                        while len(self._HI_RES_CACHE) > self._MAX_CACHE:
                            self._HI_RES_CACHE.popitem(last=False)
                        return pm
                except Exception:
                    pass

        if fallback is not None and not fallback.isNull():
            return fallback
        if self.thumb_repo is not None:
            try:
                blob = self.thumb_repo.get_webp_blob(int(item.media_id))
                if blob:
                    pm = QPixmap()
                    if pm.loadFromData(blob):
                        return pm
            except Exception:
                pass
            if group is not None and group.match_type == "exact":
                for sib in group.items:
                    if sib.media_id == item.media_id:
                        continue
                    try:
                        blob = self.thumb_repo.get_webp_blob(int(sib.media_id))
                        if blob:
                            pm = QPixmap()
                            if pm.loadFromData(blob):
                                return pm
                    except Exception:
                        pass
        return None

    def _update_header_labels(self) -> None:
        it = self.item
        if it is None:
            return
        tok = self._tok
        sib = self._sibling
        sub_col = "#CBD5E1" if tok.is_dark else "#475569"

        # Line 1: filename + Best chip
        fn_differs = sib is not None and it.filename != sib.filename
        fn_col = tok.warning if fn_differs else tok.text_primary
        self.lbl_filename.setStyleSheet(f"color: {fn_col}; background: transparent; border: none;")
        fm_fn = QFontMetrics(self.lbl_filename.font())
        self.lbl_filename.setText(fm_fn.elidedText(it.filename, Qt.ElideMiddle, max(100, self.width() - 140)))
        self.lbl_filename.setToolTip(it.filename)

        my_px = (it.width or 0) * (it.height or 0)
        sib_px = ((sib.width or 0) * (sib.height or 0)) if sib else my_px
        is_best = sib is not None and (my_px > sib_px or (my_px == sib_px and it.file_size > sib.file_size))
        self.lbl_best_chip.setVisible(is_best)
        if is_best:
            self.lbl_best_chip.setStyleSheet(
                f"color: {tok.success}; background-color: rgba(22, 163, 74, 28); "
                f"border: 1px solid {tok.success}; border-radius: 4px; padding: 0px 5px;"
            )

        # Line 2: resolution · size · date
        res_txt = f"{it.width} \u00d7 {it.height}" if (it.width and it.height) else "Unknown"
        sib_res = (f"{sib.width} \u00d7 {sib.height}" if (sib.width and sib.height) else "Unknown") if sib else res_txt
        res_col = sub_col
        if sib is not None and res_txt != sib_res and my_px != sib_px:
            res_col = tok.success if my_px > sib_px else tok.warning

        sz_txt = _format_bytes(it.file_size)
        sz_col = sub_col
        if sib is not None and it.file_size != sib.file_size:
            sz_col = tok.success if it.file_size > sib.file_size else tok.warning

        dt_txt = _format_date(it)
        sib_dt = _format_date(sib) if sib else dt_txt
        dt_col = tok.warning if (sib is not None and dt_txt != sib_dt) else sub_col

        self.lbl_meta.setText(
            f"<span style='color:{res_col};font-weight:600;'>{html.escape(res_txt)}</span>"
            f"<span style='color:{sub_col};'> \u00b7 </span>"
            f"<span style='color:{sz_col};font-weight:600;'>{html.escape(sz_txt)}</span>"
            f"<span style='color:{sub_col};'> \u00b7 </span>"
            f"<span style='color:{dt_col};'>{html.escape(dt_txt)}</span>"
        )

        # Folder breadcrumb
        all_folders = [x.folder_path for x in self.group.items] if self.group else [it.folder_path]
        diff_folders = len({f.strip().lower() for f in all_folders if f.strip()}) > 1
        self.lbl_folder.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold if diff_folders else QFont.Weight.Normal))
        raw_display = (
            _differing_folder_display(it.folder_path, all_folders)
            if diff_folders
            else _format_folder_crumbs(it.folder_path)
        )
        fm_fd = QFontMetrics(self.lbl_folder.font())
        avail_fd = max(80, self.width() - self.lbl_meta.sizeHint().width() - 36)
        self.lbl_folder.setText(fm_fd.elidedText(raw_display, Qt.TextElideMode.ElideMiddle, avail_fd))
        self.lbl_folder.setToolTip(it.folder_path)
        f_col = ("#60A5FA" if tok.is_dark else "#1D4ED8") if diff_folders else sub_col
        self.lbl_folder.setStyleSheet(f"color: {f_col}; background: transparent; border: none;")

    def update_selection_state(self) -> None:
        it = self.item
        if it is None:
            self.lbl_folder.setText("")
            return
        tok = self._tok
        checked = bool(it.is_selected_for_removal)
        self.chk_select.blockSignals(True)
        self.chk_select.setChecked(checked)
        self.chk_select.blockSignals(False)
        self.chk_select.set_theme_colors(tok.bg_surface, tok.border_subtle)
        bd = f"2px solid {tok.danger}" if checked else "2px solid transparent"
        self.canvas.setStyleSheet(f"background: transparent; color: {tok.text_secondary}; border: {bd}; border-radius: 8px;")
        self._update_header_labels()
        self._render_canvas()

    def _render_canvas(self) -> None:
        cw = max(1, self.canvas.width())
        ch = max(1, self.canvas.height())
        if self._is_video and self.item is not None:
            self.btn_video_play.move(max(4, (cw - 48) // 2), max(4, (ch - 48) // 2))
            self.btn_video_play.raise_()
        if self._video_widget is not None and self._is_playing:
            self._video_widget.setGeometry(self.canvas.rect())

        if self._raw_pm is None or self._raw_pm.isNull():
            self.canvas.setPixmap(QPixmap())
            self.canvas.setText("Preview unavailable" if self.item else "")
            return

        if self._zoom <= 1.01:
            scaled = self._raw_pm.scaled(cw, ch, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            sw, sh = max(1, scaled.width()), max(1, scaled.height())
            out = QPixmap(sw, sh)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.Antialiasing, True)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, sw, sh), 8.0, 8.0)
            p.setClipPath(path)
            p.drawPixmap(0, 0, scaled)
            if self.item and self.item.is_selected_for_removal:
                p.fillRect(0, 0, sw, sh, QColor(0, 0, 0, 105))
            p.end()
        else:
            fit_sz = self._raw_pm.size().scaled(cw, ch, Qt.KeepAspectRatio)
            zw = max(1, int(fit_sz.width() * self._zoom))
            zh = max(1, int(fit_sz.height() * self._zoom))
            vw = min(cw, zw)
            vh = min(ch, zh)
            scaled = self._raw_pm.scaled(zw, zh, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            sx = int(max(0, min(zw - vw, round(self._pan_x * (zw - vw)))))
            sy = int(max(0, min(zh - vh, round(self._pan_y * (zh - vh)))))
            cropped = scaled.copy(sx, sy, vw, vh)
            out = QPixmap(vw, vh)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.Antialiasing, True)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, vw, vh), 8.0, 8.0)
            p.setClipPath(path)
            p.drawPixmap(0, 0, cropped)
            if self.item and self.item.is_selected_for_removal:
                p.fillRect(0, 0, vw, vh, QColor(0, 0, 0, 105))
            p.end()

        self.canvas.setText("")
        self.canvas.setPixmap(out)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_header_labels()
        self._render_canvas()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.item is None or self._raw_pm is None:
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.18 if delta > 0 else (1.0 / 1.18)
        new_zoom = max(1.0, min(4.0, self._zoom * factor))
        if new_zoom <= 1.02:
            new_zoom = 1.0
        self.zoom_pan_changed.emit(new_zoom, self._pan_x, self._pan_y)
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.item is not None and event.button() == Qt.LeftButton:
            self.pane_selected.emit(int(self.item.media_id))
            if self._is_video and self._zoom <= 1.01 and self.canvas.geometry().contains(event.pos()):
                self._toggle_video_playback()
                event.accept()
                return
            if self._zoom > 1.0:
                self._drag_start = event.pos()
                self._drag_pan_start = (self._pan_x, self._pan_y)
                self.canvas.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_start is not None and self._zoom > 1.0 and self._raw_pm is not None:
            dx = event.pos().x() - self._drag_start.x()
            dy = event.pos().y() - self._drag_start.y()
            cw = max(1, self.canvas.width())
            ch = max(1, self.canvas.height())
            fit_sz = self._raw_pm.size().scaled(cw, ch, Qt.KeepAspectRatio)
            max_px = max(1.0, fit_sz.width() * self._zoom - cw)
            max_py = max(1.0, fit_sz.height() * self._zoom - ch)
            npx = max(0.0, min(1.0, self._drag_pan_start[0] - dx / max_px))
            npy = max(0.0, min(1.0, self._drag_pan_start[1] - dy / max_py))
            self.zoom_pan_changed.emit(self._zoom, npx, npy)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_start is not None:
            self._drag_start = None
            self.canvas.setCursor(Qt.OpenHandCursor if self._zoom > 1.0 else Qt.ArrowCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.item is not None and event.button() == Qt.LeftButton:
            new_zoom = 2.0 if self._zoom <= 1.05 else 1.0
            self.zoom_pan_changed.emit(new_zoom, 0.5, 0.5)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _on_trash_clicked(self) -> None:
        if self.item is not None:
            self.toggled_keep.emit(int(self.item.media_id))

    def _on_delete_single_clicked(self) -> None:
        if self.item is not None:
            self.stop_video()
            self.recycle_single_requested.emit(int(self.item.media_id))

    def _on_context_menu(self, pos: QPoint) -> None:
        if self.item is None:
            return
        it = self.item
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tok.name))
        lbl_toggle = "Keep This Photo" if it.is_selected_for_removal else "Mark for Delete"
        act_toggle = menu.addAction(lbl_toggle)
        act_toggle.triggered.connect(lambda: self.toggled_keep.emit(int(it.media_id)))

        act_cmp = menu.addAction("View in Compare Mode")
        act_cmp.triggered.connect(lambda: self.compare_requested.emit(int(it.media_id)))

        act_sim = menu.addAction("Find Similar")
        act_sim.triggered.connect(lambda: self.find_similar_requested.emit(int(it.media_id)))

        menu.addSeparator()
        act_exp = menu.addAction("Show in Explorer")
        act_exp.triggered.connect(lambda: self._reveal_in_explorer(it.full_path))

        act_del = menu.addAction("Move File to Recycle Bin")
        act_del.triggered.connect(lambda: self.recycle_single_requested.emit(int(it.media_id)))
        menu.exec(self.canvas.mapToGlobal(pos))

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

    def apply_theme_mode(self, theme_name: str) -> None:
        self._tok = get_theme_tokens(theme_name)
        tok = self._tok
        self.setStyleSheet("QFrame#FocusPhotoPane { background: transparent; border: none; }")
        self.hdr_card.setStyleSheet(
            f"QFrame#FocusPaneHeader {{ background-color: {tok.bg_card}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
        )
        self.btn_delete_single.setIcon(make_trash_badge_icon(14, tok.text_secondary))
        self.btn_delete_single.setStyleSheet(
            f"QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; }}"
            f"QToolButton:hover {{ background-color: #DC2626; border-color: #DC2626; }}"
        )
        self.btn_video_header.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 11px; padding: 1px 10px; }}"
            f"QPushButton:hover {{ background-color: {tok.accent}; color: {tok.text_on_accent}; border-color: {tok.accent}; }}"
        )
        self.btn_video_play.setStyleSheet(
            "QToolButton { background-color: rgba(15, 23, 42, 165); color: #FFFFFF; "
            "border: 2px solid rgba(255, 255, 255, 200); border-radius: 24px; padding-left: 3px; }"
            "QToolButton:hover { background-color: rgba(0, 120, 212, 220); }"
        )
        self.update_selection_state()


class DuplicateFocusStage(QWidget):
    """Side-by-Side stage with virtualized QListView, savings card, per-pane headers, sync zoom, and video playback."""

    toggled_keep = Signal(object, int)  # group, media_id
    recycle_single_requested = Signal(object, int)  # group, media_id
    recycle_group_requested = Signal(object)  # group
    recycle_all_requested = Signal()
    unmark_all_requested = Signal()
    unmark_group_requested = Signal(object)  # group
    compare_group_requested = Signal(object)  # list[int] media_ids
    find_similar_requested = Signal(int)  # media_id
    media_selected = Signal(int)  # media_id
    active_group_changed = Signal(object)  # DuplicateGroup | None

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
        self._tok = get_theme_tokens(theme_name)
        self._card_width = card_width
        self._visible_groups: list[DuplicateGroup] = []
        self._all_groups: list[DuplicateGroup] = []
        self._filter_mode: str = "all"
        self._thumb_map: dict[int, QPixmap] = {}
        self._active_group: DuplicateGroup | None = None
        self._left_idx: int = 0
        self._right_idx: int = 1
        self._strip_buttons: list[QToolButton] = []
        self._sync_zoom: float = 1.0
        self._sync_pan_x: float = 0.5
        self._sync_pan_y: float = 0.5

        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_decode_gen: int = 0
        self._thumb_cancel_event = threading.Event()
        self._inflight_thumb_ids: set[int] = set()
        self._active_thumb_workers: list[_FocusThumbDecodeWorker] = []
        self._thumb_signals = _FocusThumbDecodeSignals(self)
        self._thumb_signals.decoded.connect(self._on_bg_thumb_decoded, Qt.ConnectionType.QueuedConnection)

        self.setFocusPolicy(Qt.StrongFocus)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Left Pane (276px, single hairline right border)
        self.left_pane = QFrame(self)
        self.left_pane.setObjectName("FocusLeftPane")
        self.left_pane.setFixedWidth(276)
        lv = QVBoxLayout(self.left_pane)
        lv.setContentsMargins(6, 4, 6, 6)
        lv.setSpacing(6)

        self._group_model = _FocusGroupListModel(self)
        self.group_list = _FocusGroupListView(self._group_model, self.left_pane)
        self.group_list.setObjectName("FocusGroupList")
        self.group_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.group_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.group_list.setUniformItemSizes(True)
        self.group_list.setMouseTracking(True)
        self._delegate = _FocusGroupDelegate(self._thumb_map, theme_name=theme_name, parent=self.group_list)
        self.group_list.setItemDelegate(self._delegate)
        self.group_list.currentRowChanged.connect(self._on_row_changed)
        self.group_list.verticalScrollBar().valueChanged.connect(self._ensure_visible_group_thumbs)
        lv.addWidget(self.group_list, 1)

        self.savings_card = _StorageSavingsCard(theme_name=theme_name, parent=self.left_pane)
        self.donut = self.savings_card  # compatibility alias
        lv.addWidget(self.savings_card)

        left_act_row = QHBoxLayout()
        left_act_row.setContentsMargins(0, 0, 0, 0)
        left_act_row.setSpacing(6)
        self.btn_unmark_all = QPushButton("Clear Selection", self.left_pane)
        self.btn_unmark_all.setFixedHeight(28)
        self.btn_unmark_all.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.btn_unmark_all.setCursor(Qt.PointingHandCursor)
        self.btn_unmark_all.clicked.connect(self.unmark_all_requested.emit)
        self.btn_trash_marked = QPushButton("Delete Selected", self.left_pane)
        self.btn_trash_marked.setFixedHeight(28)
        self.btn_trash_marked.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.btn_trash_marked.setCursor(Qt.PointingHandCursor)
        self.btn_trash_marked.setEnabled(False)
        self.btn_trash_marked.clicked.connect(self.recycle_all_requested.emit)
        left_act_row.addWidget(self.btn_unmark_all, 1)
        left_act_row.addWidget(self.btn_trash_marked, 1)
        lv.addLayout(left_act_row)
        root.addWidget(self.left_pane)

        # Right Pane (Main Side-by-Side Stage)
        self.right_pane = QWidget(self)
        rv = QVBoxLayout(self.right_pane)
        rv.setContentsMargins(12, 6, 12, 8)
        rv.setSpacing(8)

        panes_row = QHBoxLayout()
        panes_row.setContentsMargins(0, 0, 0, 0)
        panes_row.setSpacing(12)
        self.left_photo_pane = _FocusPhotoPane(thumb_repo=thumb_repo, theme_name=theme_name, parent=self.right_pane)
        self.right_photo_pane = _FocusPhotoPane(thumb_repo=thumb_repo, theme_name=theme_name, parent=self.right_pane)
        for pane in (self.left_photo_pane, self.right_photo_pane):
            pane.toggled_keep.connect(self._on_pane_toggled_keep)
            pane.recycle_single_requested.connect(self._on_pane_recycle_single)
            pane.compare_requested.connect(lambda _mid: self._on_compare_clicked())
            pane.find_similar_requested.connect(self.find_similar_requested.emit)
            pane.pane_selected.connect(self.media_selected.emit)
            pane.preview_decoded.connect(self._on_pane_preview_decoded)
            pane.zoom_pan_changed.connect(self._on_pane_zoom_pan_changed)
        panes_row.addWidget(self.left_photo_pane, 1)
        panes_row.addWidget(self.right_photo_pane, 1)
        rv.addLayout(panes_row, 1)

        # Bottom Group Strip (shown when active group has > 2 photos)
        self.strip_scroll = QScrollArea(self.right_pane)
        self.strip_scroll.setFixedHeight(68)
        self.strip_scroll.setWidgetResizable(True)
        self.strip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip_host = QWidget(self.strip_scroll)
        self._strip_layout = QHBoxLayout(self.strip_host)
        self._strip_layout.setContentsMargins(4, 4, 4, 4)
        self._strip_layout.setSpacing(6)
        self._strip_layout.addStretch(1)
        self.strip_scroll.setWidget(self.strip_host)
        self.strip_scroll.setVisible(False)
        rv.addWidget(self.strip_scroll)

        # Triage & Zoom Footer
        self.triage_bar = QFrame(self.right_pane)
        self.triage_bar.setObjectName("FocusTriageBar")
        self.triage_bar.setFixedHeight(36)
        tb = QHBoxLayout(self.triage_bar)
        tb.setContentsMargins(4, 2, 4, 2)
        tb.setSpacing(6)

        self.btn_prev = QPushButton("\u2190 Prev", self.triage_bar)
        self.btn_next = QPushButton("Next \u2192", self.triage_bar)
        self.btn_prev.clicked.connect(lambda: self._step_group(-1))
        self.btn_next.clicked.connect(lambda: self._step_group(1))

        self.lbl_group_status = QLabel("", self.triage_bar)
        self.lbl_group_status.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))

        self.btn_zoom_out = QPushButton("\u2212", self.triage_bar)
        self.btn_zoom_out.setFixedWidth(28)
        self.btn_zoom_out.setToolTip("Zoom out")
        self.btn_zoom_out.clicked.connect(lambda: self.set_sync_zoom(self._sync_zoom / 1.25))
        self.btn_zoom_fit = QPushButton("Fit", self.triage_bar)
        self.btn_zoom_fit.setMinimumWidth(44)
        self.btn_zoom_fit.setToolTip("Reset zoom to Fit (1.0\u00d7)")
        self.btn_zoom_fit.clicked.connect(lambda: self.set_sync_zoom(1.0))
        self.btn_zoom_in = QPushButton("+", self.triage_bar)
        self.btn_zoom_in.setFixedWidth(28)
        self.btn_zoom_in.setToolTip("Zoom in")
        self.btn_zoom_in.clicked.connect(lambda: self.set_sync_zoom(self._sync_zoom * 1.25))

        self.btn_unmark_group = QPushButton("Clear Group", self.triage_bar)
        self.btn_unmark_group.setToolTip("Clear selection in this group (U)")
        self.btn_unmark_group.clicked.connect(self._on_unmark_group_clicked)

        self.btn_compare = QPushButton("Compare (C)", self.triage_bar)
        self.btn_compare.setToolTip("Open in Light Table Compare Mode (C)")
        self.btn_compare.clicked.connect(self._on_compare_clicked)

        self.btn_delete_group = QPushButton("Delete Selected (0)", self.triage_bar)
        self.btn_delete_group.setToolTip("Move marked photos in this group to Recycle Bin and advance (Enter)")
        self.btn_delete_group.clicked.connect(self._on_delete_group_clicked)

        for b in (
            self.btn_prev,
            self.btn_next,
            self.btn_zoom_out,
            self.btn_zoom_fit,
            self.btn_zoom_in,
            self.btn_unmark_group,
            self.btn_compare,
            self.btn_delete_group,
        ):
            b.setFixedHeight(28)
            b.setFont(QFont("Segoe UI", 9))
            b.setCursor(Qt.PointingHandCursor)

        tb.addWidget(self.btn_prev)
        tb.addWidget(self.btn_next)
        tb.addSpacing(6)
        tb.addWidget(self.lbl_group_status, 1)
        tb.addWidget(self.btn_zoom_out)
        tb.addWidget(self.btn_zoom_fit)
        tb.addWidget(self.btn_zoom_in)
        tb.addSpacing(6)
        tb.addWidget(self.btn_unmark_group)
        tb.addWidget(self.btn_compare)
        tb.addWidget(self.btn_delete_group)
        rv.addWidget(self.triage_bar)

        root.addWidget(self.right_pane, 1)
        self.apply_theme_mode(theme_name)

    def set_sync_zoom(self, zoom: float, pan_x: float = 0.5, pan_y: float = 0.5) -> None:
        self._on_pane_zoom_pan_changed(zoom, pan_x, pan_y)

    def _on_pane_zoom_pan_changed(self, zoom: float, pan_x: float, pan_y: float) -> None:
        self._sync_zoom = max(1.0, min(4.0, float(zoom)))
        if self._sync_zoom <= 1.02:
            self._sync_zoom = 1.0
            self._sync_pan_x = 0.5
            self._sync_pan_y = 0.5
        else:
            self._sync_pan_x = max(0.0, min(1.0, float(pan_x)))
            self._sync_pan_y = max(0.0, min(1.0, float(pan_y)))
        self.left_photo_pane.set_zoom_pan(self._sync_zoom, self._sync_pan_x, self._sync_pan_y)
        self.right_photo_pane.set_zoom_pan(self._sync_zoom, self._sync_pan_x, self._sync_pan_y)
        self.btn_zoom_fit.setText("Fit" if self._sync_zoom <= 1.02 else f"{self._sync_zoom:.1f}\u00d7")

    def _cancel_pending_thumb_decodes(self) -> None:
        self._thumb_decode_gen += 1
        self._thumb_cancel_event.set()
        self._thumb_pool.clear()
        self._inflight_thumb_ids.clear()
        self._active_thumb_workers.clear()
        self._thumb_cancel_event = threading.Event()

    def _enqueue_bg_thumb_decode(self, items: Sequence[DuplicateMediaItem]) -> None:
        for it in items:
            mid = int(it.media_id)
            if mid in self._thumb_map or mid in self._inflight_thumb_ids:
                continue
            self._inflight_thumb_ids.add(mid)
            w = _FocusThumbDecodeWorker(
                self._thumb_decode_gen,
                mid,
                it.full_path,
                self._thumb_cancel_event,
                self._thumb_signals,
            )
            self._active_thumb_workers.append(w)
            self._thumb_pool.start(w)

    def _on_bg_thumb_decoded(self, gen: int, media_id: int, qimg: QImage) -> None:
        self._inflight_thumb_ids.discard(int(media_id))
        if gen != self._thumb_decode_gen or qimg.isNull():
            return
        self._thumb_map[int(media_id)] = QPixmap.fromImage(qimg)
        self.group_list.viewport().update()
        if self._active_group and len(self._active_group.items) > 2:
            if any(int(it.media_id) == int(media_id) for it in self._active_group.items):
                self._rebuild_strip()

    def _on_pane_preview_decoded(self, media_id: int, pm: QPixmap) -> None:
        if pm.isNull() or int(media_id) in self._thumb_map:
            return
        self._thumb_map[int(media_id)] = pm.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.group_list.viewport().update()

    def hideEvent(self, event: Any) -> None:
        self._cancel_pending_thumb_decodes()
        self.left_photo_pane.stop_video()
        self.right_photo_pane.stop_video()
        super().hideEvent(event)

    def closeEvent(self, event: Any) -> None:
        self._cancel_pending_thumb_decodes()
        self.left_photo_pane.stop_video()
        self.right_photo_pane.stop_video()
        self._thumb_pool.waitForDone(500)
        super().closeEvent(event)

    def set_groups(
        self,
        visible_groups: Sequence[DuplicateGroup],
        all_groups: Sequence[DuplicateGroup],
        thumb_map: dict[int, QPixmap],
        *,
        active_group: DuplicateGroup | None = None,
        card_width: int | None = None,
        filter_mode: str = "all",
    ) -> None:
        if card_width is not None:
            self._card_width = int(card_width)
        self._cancel_pending_thumb_decodes()
        self._visible_groups = list(visible_groups)
        self._all_groups = list(all_groups)
        self._filter_mode = filter_mode or "all"
        if thumb_map:
            self._thumb_map.update(thumb_map)

        target_row = 0
        if active_group is not None:
            for idx, g in enumerate(self._visible_groups):
                if g.group_id == active_group.group_id:
                    target_row = idx
                    break

        self.group_list.blockSignals(True)
        self._group_model.set_groups(self._visible_groups)
        if self._visible_groups:
            self.group_list.setCurrentRow(target_row)
            self._active_group = self._visible_groups[target_row]
            self._left_idx, self._right_idx = _default_pair_indices(self._active_group)
        else:
            self._active_group = None
            self._left_idx, self._right_idx = (0, -1)
        self.group_list.blockSignals(False)

        self._sync_zoom = 1.0
        self._sync_pan_x = 0.5
        self._sync_pan_y = 0.5
        self.btn_zoom_fit.setText("Fit")
        self._ensure_visible_group_thumbs()
        self._render_active_group()
        self.refresh_donut(self._all_groups)

    def _ensure_visible_group_thumbs(self, _scroll_val: int = 0) -> None:
        """Lazily backfill group-list thumbnails for visible rows (+-10 buffer) from DB or async decode."""
        if not self._visible_groups:
            return
        vp_h = max(300, self.group_list.viewport().height())
        scroll_y = max(0, self.group_list.verticalScrollBar().value())
        first_vis = scroll_y // 62
        vis_cnt = max(1, (vp_h // 62) + 1)
        start = max(0, first_vis - 10)
        end = min(len(self._visible_groups), first_vis + vis_cnt + 10)

        missing_groups: list[DuplicateGroup] = []
        missing_ids: list[int] = []
        for idx in range(start, end):
            g = self._visible_groups[idx]
            if any(int(it.media_id) in self._thumb_map for it in g.items):
                continue
            missing_groups.append(g)
            for it in g.items:
                missing_ids.append(int(it.media_id))

        if not missing_ids:
            return
        if self.thumb_repo is not None:
            try:
                blobs = self.thumb_repo.get_webp_blobs_batch(list(dict.fromkeys(missing_ids)))
            except Exception:
                blobs = {}
            updated = False
            for mid, blob in blobs.items():
                pm = QPixmap()
                if blob and pm.loadFromData(blob):
                    self._thumb_map[int(mid)] = pm
                    updated = True
            if updated:
                self.group_list.viewport().update()

        still_missing = [
            g.items[0]
            for g in missing_groups
            if g.items and not any(int(it.media_id) in self._thumb_map for it in g.items)
        ]
        if still_missing:
            self._enqueue_bg_thumb_decode(still_missing)

    def refresh_donut(self, all_groups: Sequence[DuplicateGroup] | None = None) -> None:
        if all_groups is not None:
            self._all_groups = list(all_groups)
        scope_groups = self._visible_groups if self._filter_mode != "all" else self._all_groups
        tot_bytes = sum(it.file_size for g in scope_groups for it in g.items)
        tot_files = sum(len(g.items) for g in scope_groups)
        marked_bytes = sum(it.file_size for g in scope_groups for it in g.items if it.is_selected_for_removal)
        marked_cnt = sum(1 for g in scope_groups for it in g.items if it.is_selected_for_removal)
        filter_names = {"exact": "Exact", "visual": "Visual", "burst": "Bursts", "similar": "Similar"}
        f_note = filter_names.get(self._filter_mode, "")
        self.savings_card.set_stats(len(scope_groups), marked_cnt, marked_bytes, tot_bytes, tot_files, f_note)
        self.btn_trash_marked.setEnabled(marked_cnt > 0)
        if f_note:
            self.btn_trash_marked.setText(f"Delete {f_note} ({marked_cnt:,})" if marked_cnt > 0 else f"Delete {f_note}")
        else:
            self.btn_trash_marked.setText(f"Delete Selected ({marked_cnt:,})" if marked_cnt > 0 else "Delete Selected")
        self.btn_unmark_all.setEnabled(
            any(it.is_selected_for_removal for g in self._all_groups for it in g.items)
        )

    def refresh_active_group(self) -> None:
        self.left_photo_pane.update_selection_state()
        self.right_photo_pane.update_selection_state()
        self._rebuild_strip()
        self._update_triage_footer()
        self.group_list.viewport().update()
        self.refresh_donut()

    def set_zoom(self, card_width: int) -> None:
        self._card_width = int(card_width)

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._visible_groups):
            self._active_group = self._visible_groups[row]
            self._left_idx, self._right_idx = _default_pair_indices(self._active_group)
        else:
            self._active_group = None
            self._left_idx, self._right_idx = (0, -1)
        self._sync_zoom = 1.0
        self._sync_pan_x = 0.5
        self._sync_pan_y = 0.5
        self.btn_zoom_fit.setText("Fit")
        self.left_photo_pane.set_zoom_pan(1.0, 0.5, 0.5)
        self.right_photo_pane.set_zoom_pan(1.0, 0.5, 0.5)
        self._render_active_group()
        self.active_group_changed.emit(self._active_group)

    def _step_group(self, delta: int) -> None:
        if not self._visible_groups:
            return
        cur = self.group_list.currentRow()
        nxt = max(0, min(len(self._visible_groups) - 1, cur + delta))
        if nxt != cur:
            self.group_list.setCurrentRow(nxt)

    def _render_active_group(self) -> None:
        g = self._active_group
        if g is None or not g.items:
            self.left_photo_pane.set_item(None, None)
            self.right_photo_pane.set_item(None, None)
            self.strip_scroll.setVisible(False)
            self._update_triage_footer()
            return

        n = len(g.items)
        self._left_idx = max(0, min(n - 1, self._left_idx))
        self._right_idx = max(0, min(n - 1, self._right_idx)) if n > 1 else -1
        if n > 1 and self._right_idx == self._left_idx:
            self._right_idx = 1 if self._left_idx == 0 else 0

        l_it = g.items[self._left_idx]
        r_it = g.items[self._right_idx] if self._right_idx >= 0 else None
        self.left_photo_pane.set_item(l_it, g, self._thumb_map.get(int(l_it.media_id)), sibling=r_it)
        self.right_photo_pane.set_item(
            r_it, g, self._thumb_map.get(int(r_it.media_id)) if r_it else None, sibling=l_it
        )
        self.right_photo_pane.setVisible(r_it is not None)
        self._rebuild_strip()
        self._update_triage_footer()

    def _rebuild_strip(self) -> None:
        for b in self._strip_buttons:
            self._strip_layout.removeWidget(b)
            b.hide()
            b.deleteLater()
        self._strip_buttons.clear()

        g = self._active_group
        if g is None or len(g.items) <= 2:
            self.strip_scroll.setVisible(False)
            return

        missing_items: list[DuplicateMediaItem] = [
            it for it in g.items if int(it.media_id) not in self._thumb_map
        ]
        if missing_items and self.thumb_repo is not None:
            try:
                blobs = self.thumb_repo.get_webp_blobs_batch([int(it.media_id) for it in missing_items])
                for mid, blob in blobs.items():
                    pm = QPixmap()
                    if blob and pm.loadFromData(blob):
                        self._thumb_map[int(mid)] = pm
            except Exception:
                pass

        still_missing = [it for it in missing_items if int(it.media_id) not in self._thumb_map]
        if still_missing:
            self._enqueue_bg_thumb_decode(still_missing)

        tok = self._tok
        for idx, it in enumerate(g.items):
            btn = QToolButton(self.strip_host)
            btn.setFixedSize(72, 54)
            btn.setIconSize(QSize(68, 50))
            btn.setCursor(Qt.PointingHandCursor)
            pm = self._thumb_map.get(int(it.media_id))
            if pm is not None and not pm.isNull():
                rounded = _rounded_pixmap(pm, 68, 50, 5.0)
                if it.is_selected_for_removal:
                    p = QPainter(rounded)
                    p.setRenderHint(QPainter.Antialiasing, True)
                    p.setBrush(QColor("#DC2626"))
                    p.setPen(QPen(QColor("#FFFFFF"), 1.0))
                    p.drawEllipse(52, 4, 12, 12)
                    p.end()
                btn.setIcon(rounded)
            is_active = idx in (self._left_idx, self._right_idx)
            bd = tok.accent if is_active else tok.border_subtle
            bw = "2px" if is_active else "1px"
            btn.setStyleSheet(
                f"QToolButton {{ background-color: {tok.bg_card}; border: {bw} solid {bd}; border-radius: 6px; padding: 1px; }}"
                f"QToolButton:hover {{ border-color: {tok.accent}; }}"
            )
            btn.setToolTip(it.filename)
            btn.clicked.connect(lambda _c=False, i=idx: self._on_strip_clicked(i))
            self._strip_layout.insertWidget(self._strip_layout.count() - 1, btn)
            self._strip_buttons.append(btn)
        self.strip_scroll.setVisible(True)

    def _on_strip_clicked(self, idx: int) -> None:
        if self._active_group is None or not (0 <= idx < len(self._active_group.items)):
            return
        if idx == self._left_idx:
            return
        self._right_idx = idx
        self._render_active_group()

    def _update_triage_footer(self) -> None:
        g = self._active_group
        row = self.group_list.currentRow()
        total = len(self._visible_groups)
        self.btn_prev.setEnabled(total > 0 and row > 0)
        self.btn_next.setEnabled(total > 0 and 0 <= row < total - 1)
        if g is None:
            self.lbl_group_status.setText("No group selected")
            self.btn_unmark_group.setEnabled(False)
            self.btn_compare.setEnabled(False)
            self.btn_delete_group.setText("Delete Selected (0)")
            self.btn_delete_group.setEnabled(False)
            return

        mc = sum(1 for it in g.items if it.is_selected_for_removal)
        cnt = len(g.items)
        self.lbl_group_status.setText(
            f"Group {row + 1} of {total} \u00b7 {_match_label(g)} \u00b7 {cnt} {'photo' if cnt == 1 else 'photos'}"
        )
        self.btn_unmark_group.setEnabled(mc > 0)
        self.btn_compare.setEnabled(True)
        self.btn_delete_group.setText(f"Delete Selected ({mc})")
        self.btn_delete_group.setEnabled(mc > 0)

    def _on_pane_toggled_keep(self, media_id: int) -> None:
        if self._active_group is not None:
            self.toggled_keep.emit(self._active_group, media_id)

    def _on_pane_recycle_single(self, media_id: int) -> None:
        if self._active_group is not None:
            self.recycle_single_requested.emit(self._active_group, media_id)

    def _on_unmark_group_clicked(self) -> None:
        if self._active_group is None:
            return
        for it in self._active_group.items:
            it.is_selected_for_removal = False
        self.unmark_group_requested.emit(self._active_group)
        self.refresh_active_group()

    def _on_compare_clicked(self) -> None:
        if self._active_group and self._active_group.items:
            self.compare_group_requested.emit([int(it.media_id) for it in self._active_group.items])

    def _on_delete_group_clicked(self) -> None:
        if self._active_group:
            self.left_photo_pane.stop_video()
            self.right_photo_pane.stop_video()
            self.recycle_group_requested.emit(self._active_group)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key_Up:
            self._step_group(-1)
            event.accept()
            return
        if key == Qt.Key_Down:
            self._step_group(1)
            event.accept()
            return
        if key == Qt.Key_1 and self.left_photo_pane.item is not None and self._active_group is not None:
            self.toggled_keep.emit(self._active_group, int(self.left_photo_pane.item.media_id))
            event.accept()
            return
        if key == Qt.Key_2 and self.right_photo_pane.item is not None and self._active_group is not None:
            self.toggled_keep.emit(self._active_group, int(self.right_photo_pane.item.media_id))
            event.accept()
            return
        if key == Qt.Key_U and self._active_group is not None:
            self._on_unmark_group_clicked()
            event.accept()
            return
        if key == Qt.Key_C and self._active_group is not None:
            self._on_compare_clicked()
            event.accept()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and self._active_group is not None:
            if any(it.is_selected_for_removal for it in self._active_group.items):
                self._on_delete_group_clicked()
                event.accept()
                return
        super().keyPressEvent(event)

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        tok = self._tok
        sb_css = scrollbar_qss(theme_name=tok.name)

        self.left_pane.setStyleSheet(
            f"QFrame#FocusLeftPane {{ background-color: {tok.bg_card}; border: none; "
            f"border-right: 1px solid {tok.border_subtle}; }}"
        )
        self.group_list.setStyleSheet(
            f"QListView#FocusGroupList {{ background: transparent; border: none; outline: none; }} {sb_css}"
        )
        self.right_pane.setStyleSheet(f"background-color: {tok.bg_surface};")
        self.strip_scroll.setStyleSheet(f"QScrollArea {{ background: transparent; border: none; }} {sb_css}")
        self.strip_host.setObjectName(self.strip_host.objectName() or 'DuplicateFinderFocus_strip_host')
        self.strip_host.setStyleSheet("QWidget#" + self.strip_host.objectName() + " { " + ("background: transparent;") + " }")
        self.triage_bar.setStyleSheet("QFrame#FocusTriageBar { background: transparent; border: none; }")
        status_col = "#CBD5E1" if tok.is_dark else tok.text_secondary
        self.lbl_group_status.setStyleSheet(f"color: {status_col}; background: transparent; border: none;")

        ghost_css = (
            f"QPushButton {{ background: transparent; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_secondary}; border-radius: 5px; padding: 2px 10px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.text_primary}; border-color: {tok.accent}; }}"
            f"QPushButton:disabled {{ color: {tok.text_secondary}; border-color: {tok.border_subtle}; }}"
        )
        danger_ghost_css = (
            f"QPushButton {{ background: transparent; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_secondary}; border-radius: 5px; padding: 2px 10px; }}"
            f"QPushButton:hover {{ background-color: #DC2626; color: #FFFFFF; border-color: #DC2626; }}"
            f"QPushButton:disabled {{ color: {tok.text_secondary}; border-color: {tok.border_subtle}; }}"
        )
        for b in (
            self.btn_unmark_all,
            self.btn_prev,
            self.btn_next,
            self.btn_zoom_out,
            self.btn_zoom_fit,
            self.btn_zoom_in,
            self.btn_unmark_group,
            self.btn_compare,
        ):
            b.setStyleSheet(ghost_css)
        self.btn_trash_marked.setStyleSheet(danger_ghost_css)
        self.btn_delete_group.setStyleSheet(danger_ghost_css)

        self._delegate.apply_theme_mode(tok.name)
        self.savings_card.apply_theme_mode(tok.name)
        self.left_photo_pane.apply_theme_mode(tok.name)
        self.right_photo_pane.apply_theme_mode(tok.name)
        self._rebuild_strip()
        self.group_list.viewport().update()
