"""
ThemeTokens-styled widgets for Find Duplicates & Bursts:
- _FlowLayout: responsive wrapping layout for cards and group clusters
- _ImageComparisonCard: diff-highlighted comparison card with Keep/Remove visual hierarchy
- DupGroupCluster: compact multi-column group cluster with 30px header
- _WLPGSectionHeader: collapsible group-by section header
"""

from __future__ import annotations

import datetime
import functools
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.duplicate_finder import DuplicateGroup, DuplicateMediaItem
from src.db.repository import ThumbnailRepository
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import ThemeTokens, draw_chevron, get_theme_tokens, menu_stylesheet
from src.utils.paths import is_cloud_only_stat


class _FlowLayout(QLayout):
    """Responsive wrapping layout so cards and group clusters wrap cleanly without horizontal cutoff."""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, spacing: int = 10) -> None:
        super().__init__(parent)
        self._items: list[Any] = []
        self._spacing = spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self._items:
            self.takeAt(0)

    def addItem(self, item: Any) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Any:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Any:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            w = item.widget()
            if w is not None and not w.isVisible():
                continue
            sz = item.sizeHint()
            next_x = x + sz.width() + self._spacing
            if next_x - self._spacing > eff.right() + 1 and line_h > 0:
                x = eff.x()
                y = y + line_h + self._spacing
                next_x = x + sz.width() + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), sz))
            x = next_x
            line_h = max(line_h, sz.height())
        return (y + line_h - rect.y()) + m.bottom()


_CARD_DETAIL_KEYS: tuple[tuple[str, str], ...] = (
    ("filename", "Filename"),
    ("folder", "Folder Path"),
    ("metrics", "Specs (Resolution, Size & Date)"),
)


def _get_card_detail_prefs() -> dict[str, bool]:
    s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    return {
        k: bool(s.value(f"dup_finder/show_{k}", True, type=bool))
        for k, _ in _CARD_DETAIL_KEYS
    }


def _set_card_detail_pref(key: str, enabled: bool) -> None:
    s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    s.setValue(f"dup_finder/show_{key}", bool(enabled))


@functools.lru_cache(maxsize=32)
def make_trash_badge_icon(size: int = 16, color: str = "#FFFFFF") -> QIcon:
    """Draw a crisp HiDPI (2x DPR) minimalist outline trash can icon."""
    dpr = 2
    px = max(12, int(size)) * dpr
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), 1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    s = float(size)
    # Lid & handle
    p.drawLine(QPoint(int(round(s * 0.18)), int(round(s * 0.27))), QPoint(int(round(s * 0.82)), int(round(s * 0.27))))
    p.drawRoundedRect(QRectF(s * 0.37, s * 0.14, s * 0.26, s * 0.13), 1.5, 1.5)
    # Body
    p.drawRoundedRect(QRectF(s * 0.24, s * 0.27, s * 0.52, s * 0.59), 2.0, 2.0)
    # 2 vertical lines inside body
    p.drawLine(QPoint(int(round(s * 0.41)), int(round(s * 0.42))), QPoint(int(round(s * 0.41)), int(round(s * 0.72))))
    p.drawLine(QPoint(int(round(s * 0.59)), int(round(s * 0.42))), QPoint(int(round(s * 0.59)), int(round(s * 0.72))))
    p.end()
    return QIcon(pm)


class _DupSelectCheckBox(QCheckBox):
    """Custom-painted 18x18 rounded checkbox with a crisp vector checkmark across all 4 themes."""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, overlay_mode: bool = False) -> None:
        super().__init__(text, parent)
        self._overlay_mode = overlay_mode
        self._bg_color = QColor("#181B20")
        self._border_color = QColor("#64748B")

    def set_theme_colors(self, bg_hex: str, border_hex: str) -> None:
        self._bg_color = QColor(bg_hex)
        self._border_color = QColor(border_hex)
        self.update()

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        sz = 18.0
        x = (self.width() - sz) * 0.5
        y = (self.height() - sz) * 0.5
        r = QRectF(x, y, sz, sz)
        if self.isChecked():
            p.setPen(QPen(QColor("#FFFFFF" if self._overlay_mode else "#DC2626"), 1.5))
            p.setBrush(QColor("#DC2626"))
            p.drawRoundedRect(r, 4.0, 4.0)
            chk_pen = QPen(QColor("#FFFFFF"), 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(chk_pen)
            p.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(x + 4.3, y + 9.2)
            path.lineTo(x + 7.7, y + 12.6)
            path.lineTo(x + 13.7, y + 5.6)
            p.drawPath(path)
        else:
            bg = QColor(15, 23, 42, 135) if self._overlay_mode else self._bg_color
            bd = QColor(255, 255, 255, 195) if self._overlay_mode else self._border_color
            p.setPen(QPen(bd, 1.5))
            p.setBrush(bg)
            p.drawRoundedRect(r, 4.0, 4.0)
        p.end()


def _compact_folder_display(folder_str: str, all_folders: list[str]) -> tuple[str, bool]:
    """Return (display_text, differs_within_group) for a card's folder path."""
    norm_set = {f.strip().lower() for f in all_folders if f.strip()}
    differs = len(norm_set) > 1
    clean = folder_str.strip()
    if not clean:
        return "Unknown folder", differs
    if differs:
        try:
            non_empty = [f for f in all_folders if f.strip()]
            common = os.path.commonpath(non_empty) if len(non_empty) > 1 else ""
            if common and len(common) > 3:
                rel = os.path.relpath(clean, common)
                if rel and rel != ".":
                    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
                    if parts:
                        return " \u203a ".join(parts), True
        except Exception:
            pass
    parts = [p for p in clean.replace("\\", "/").split("/") if p]
    if len(parts) >= 2:
        return f"{parts[-2]} \u203a {parts[-1]}", differs
    return clean, differs


class _ClickablePillLabel(QLabel):
    """Status pill label that emits clicked() when pressed."""

    clicked = Signal()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class _ImageComparisonCard(QFrame):
    """Side-by-side card presenting one photo with Keep/Remove hierarchy, diff-highlighted specs, and calm actions."""

    toggled_keep = Signal(int)  # media_id
    recycle_single_requested = Signal(int)  # media_id
    find_similar_requested = Signal(int)  # media_id
    compare_requested = Signal(int)  # media_id
    card_selected = Signal(int)  # media_id

    def __init__(
        self,
        item: DuplicateMediaItem,
        group: DuplicateGroup,
        thumb_repo: ThumbnailRepository | None,
        is_dark: bool = False,
        card_width: int = 240,
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
        preloaded_pixmap: QPixmap | None = None,
        skip_sync_thumb_load: bool = False,
        apply_theme_now: bool = True,
    ) -> None:
        super().__init__(parent)
        self.item = item
        self.group = group
        self.thumb_repo = thumb_repo
        self._theme_name = theme_name or ("dark" if is_dark else "wlpg_aero")
        self._tok: ThemeTokens = get_theme_tokens(self._theme_name, is_dark=is_dark)
        self.is_dark = self._tok.is_dark
        self.card_width = card_width
        self._skip_sync_thumb_load = bool(skip_sync_thumb_load)
        self._apply_theme_now = bool(apply_theme_now)
        self._orig_pixmap: QPixmap | None = (
            preloaded_pixmap if (preloaded_pixmap is not None and not preloaded_pixmap.isNull()) else None
        )
        self._is_selected: bool = False
        self._is_hovered: bool = False
        self._full_folder_str: str = str(self.item.folder_path)
        self.setObjectName("DupComparisonCard")
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedWidth(card_width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        pw = max(140, self.card_width)
        ph = int(pw * 0.72)
        self.lbl_preview = QLabel(self)
        self.lbl_preview.setObjectName("DupCardPreview")
        self.lbl_preview.setFixedSize(pw, ph)
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        self.lbl_preview.setCursor(Qt.PointingHandCursor)
        self.lbl_preview.setToolTip("Double-click to inspect this group in Compare Mode")
        self.lbl_preview.mouseDoubleClickEvent = lambda _: self.compare_requested.emit(self.item.media_id)
        layout.addWidget(self.lbl_preview)

        # Hidden backward-compat pill & toggle (replaced by always-visible corner Trash toggle)
        self.lbl_status_pill = _ClickablePillLabel(self.lbl_preview)
        self.lbl_status_pill.setVisible(False)

        self.btn_toggle = QPushButton(self.lbl_preview)
        self.btn_toggle.setVisible(False)

        # Top-left checkbox for batch Delete / Move selection
        self.chk_select = _DupSelectCheckBox("", self.lbl_preview, overlay_mode=True)
        self.chk_select.setObjectName("CardSelectCheck")
        self.chk_select.setFixedSize(22, 22)
        self.chk_select.setCursor(Qt.PointingHandCursor)
        self.chk_select.setToolTip("Select this item for batch Delete / Move")
        self.chk_select.clicked.connect(lambda: self.toggled_keep.emit(self.item.media_id))

        # Top-right single-item Recycle Bin button
        self.btn_recycle_single = QToolButton(self.lbl_preview)
        self.btn_recycle_single.setObjectName("CardRecycleSingleBtn")
        self.btn_recycle_single.setFixedSize(24, 24)
        self.btn_recycle_single.setIcon(make_trash_badge_icon(14, "#FFFFFF"))
        self.btn_recycle_single.setIconSize(QSize(14, 14))
        self.btn_recycle_single.setCursor(Qt.PointingHandCursor)
        self.btn_recycle_single.setToolTip("Delete this item to Recycle Bin")
        self.btn_recycle_single.clicked.connect(lambda: self.recycle_single_requested.emit(self.item.media_id))
        self.btn_delete_single = self.btn_recycle_single

        # Line 1: Filename (highlight when filenames differ within group)
        fn_set = {it.filename.strip().lower() for it in self.group.items if it.filename}
        self._filename_differs = len(self.group.items) > 1 and len(fn_set) > 1
        self.lbl_filename = QLabel(self.item.filename, self)
        self.lbl_filename.setObjectName("DupCardFilename")
        self.lbl_filename.setFont(QFont("Segoe UI", 9.5, QFont.Weight.Bold))
        self.lbl_filename.setWordWrap(False)
        self.lbl_filename.setMinimumHeight(QFontMetrics(self.lbl_filename.font()).height() + 3)
        self.lbl_filename.setToolTip(f"{self.item.filename}\n{self.item.full_path}")
        layout.addWidget(self.lbl_filename)

        # Line 2: Folder / Location (highlight when folders differ; muted "Same folder" otherwise)
        all_folders = [str(it.folder_path) for it in self.group.items]
        self._folder_display_str, self._folder_differs = _compact_folder_display(self._full_folder_str, all_folders)
        self.lbl_folder = QLabel(self._folder_display_str, self)
        self.lbl_folder.setObjectName("DupCardFolder")
        self.lbl_folder.setFont(QFont("Segoe UI", 8.5))
        self.lbl_folder.setWordWrap(False)
        self.lbl_folder.setMinimumHeight(QFontMetrics(self.lbl_folder.font()).height() + 3)
        self.lbl_folder.setToolTip(self._full_folder_str)
        layout.addWidget(self.lbl_folder)

        # Line 3: Compact Specs (W×H · Size · Date + optional Sharp/Match%) + diff badge only when differing
        res_vals = [it.width * it.height for it in self.group.items]
        max_res = max(res_vals, default=0)
        min_res = min(res_vals, default=0)
        res_differs = len(self.group.items) > 1 and min_res < max_res
        is_max_res = (self.item.width * self.item.height) == max_res and max_res > 0

        size_vals = [it.file_size for it in self.group.items]
        max_size = max(size_vals, default=0)
        min_size = min(size_vals, default=0)
        size_differs = len(self.group.items) > 1 and min_size < max_size
        is_max_size = self.item.file_size == max_size and max_size > 0

        sharp_vals = [it.sharpness for it in self.group.items]
        max_sharp = max(sharp_vals, default=0.0)
        min_sharp = min(sharp_vals, default=0.0)
        sharp_differs = len(self.group.items) > 1 and min_sharp < max_sharp
        is_max_sharp = self.item.sharpness == max_sharp and max_sharp > 0.0

        self._specs_highlight = (res_differs and is_max_res) or (size_differs and is_max_size) or (
            self.group.match_type == "burst" and sharp_differs and is_max_sharp
        )

        self.metrics_widget = QWidget(self)
        self.metrics_widget.setObjectName("DupCardMetricsRow")
        self.metrics_widget.setStyleSheet("QWidget#DupCardMetricsRow { background: transparent; border: none; }")
        metrics_row = QHBoxLayout(self.metrics_widget)
        metrics_row.setContentsMargins(0, 0, 0, 0)
        metrics_row.setSpacing(4)

        spec_parts = [f"{self.item.width}×{self.item.height}", self.item.formatted_size]
        t_val = self.item.date_taken if (self.item.date_taken is not None and self.item.date_taken != 0) else self.item.mtime
        if t_val is not None and t_val != 0:
            from src.utils.runtime_helpers import safe_fromtimestamp
            _dt = safe_fromtimestamp(t_val)
            if _dt is not None:
                spec_parts.append(_dt.strftime("%d %b %Y"))
        if self.group.match_type == "burst" and self.item.sharpness > 0:
            sharp_lbl = "Face" if getattr(self.item, "has_faces", False) else "Sharp"
            sharp_val = int(self.item.face_sharpness if getattr(self.item, "has_faces", False) else self.item.sharpness)
            spec_parts.append(f"{sharp_lbl} {sharp_val}" + (" ★" if (sharp_differs and is_max_sharp) else ""))
        elif getattr(self.item, "similarity_score", 0.0) > 0.0:
            spec_parts.append(f"{int(round(self.item.similarity_score * 100))}%")

        self._full_specs_str = " · ".join(spec_parts)
        self.lbl_metrics = QLabel(self._full_specs_str, self)
        self.lbl_metrics.setObjectName("DupCardMetrics")
        self.lbl_metrics.setFont(
            QFont("Segoe UI", 8.5, QFont.Weight.DemiBold if self._specs_highlight else QFont.Weight.Normal)
        )
        self.lbl_metrics.setMinimumHeight(QFontMetrics(self.lbl_metrics.font()).height() + 3)
        self.lbl_metrics.setToolTip(self._full_specs_str)
        metrics_row.addWidget(self.lbl_metrics, 1)

        self._diff_badge: QLabel | None = None
        if res_differs and is_max_res:
            self._diff_badge = QLabel("BEST", self)
        elif self.group.match_type == "burst" and sharp_differs and is_max_sharp:
            self._diff_badge = QLabel("SHARPEST", self)
        elif size_differs and is_max_size:
            self._diff_badge = QLabel("LARGEST", self)

        if self._diff_badge is not None:
            self._diff_badge.setFont(QFont("Segoe UI", 6.5, QFont.Weight.Bold))
            metrics_row.addWidget(self._diff_badge, 0)

        layout.addWidget(self.metrics_widget)

        # Kept for backward compatibility if external code inspects lbl_sub
        self.lbl_sub = QLabel("", self)
        self.lbl_sub.setVisible(False)

        # Hidden backward-compat buttons (actions live on floating hover overlays & context menu)
        self.btn_similar = QPushButton("Similar", self)
        self.btn_similar.setVisible(False)
        self.btn_similar.clicked.connect(lambda: self.find_similar_requested.emit(self.item.media_id))

        self.btn_folder = QPushButton(self)
        self.btn_folder.setVisible(False)
        self.btn_folder.clicked.connect(self._reveal_in_explorer)

        self.lbl_preview.setToolTip(
            f"{self.item.filename}\n{self._full_folder_str}\n{self._full_specs_str}\n"
            "Double-click to inspect this group in Compare Mode"
        )
        if self._orig_pixmap is None and not self._skip_sync_thumb_load:
            self._load_thumbnail(update_pixmap=False)
        self._update_elided_labels()
        self.apply_detail_visibility()
        if self._apply_theme_now:
            self.apply_theme_mode(self._theme_name)

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        self.is_dark = self._tok.is_dark
        tok = self._tok

        self.setStyleSheet(
            "QFrame#DupComparisonCard { background: transparent; border: none; }"
            "_ImageComparisonCard { background: transparent; border: none; }"
        )
        fn_color = tok.warning if self._filename_differs else tok.text_primary
        self.lbl_filename.setStyleSheet(
            f"QLabel#DupCardFilename {{ color: {fn_color}; background: transparent; border: none; padding: 1px 0px; }}"
        )
        fld_color = tok.accent if self._folder_differs else tok.text_secondary
        self.lbl_folder.setStyleSheet(
            f"QLabel#DupCardFolder {{ color: {fld_color}; background: transparent; border: none; padding: 1px 0px; }}"
        )
        spec_color = tok.success if self._specs_highlight else tok.text_secondary
        self.lbl_metrics.setStyleSheet(
            f"QLabel#DupCardMetrics {{ color: {spec_color}; background: transparent; border: none; }}"
        )
        if self._diff_badge is not None:
            if self._diff_badge.text() == "LARGEST":
                bg_b = "#1E3A5F" if tok.is_dark else "#EFF6FF"
                fg_b = "#93C5FD" if tok.is_dark else "#1D4ED8"
            else:
                bg_b = "#14532D" if tok.is_dark else "#DCFCE7"
                fg_b = "#86EFAC" if tok.is_dark else "#166534"
            self._diff_badge.setStyleSheet(
                f"background: {bg_b}; color: {fg_b}; border-radius: 3px; padding: 1px 4px; border: none;"
            )

        self.update_selection_state()

    def apply_detail_visibility(self) -> None:
        prefs = _get_card_detail_prefs()
        self.lbl_filename.setVisible(prefs.get("filename", True))
        self.lbl_folder.setVisible(prefs.get("folder", True))
        self.metrics_widget.setVisible(prefs.get("metrics", True))

    def _update_elided_labels(self) -> None:
        avail_w = max(110, self.card_width - 8)
        fm_fn = QFontMetrics(self.lbl_filename.font())
        self.lbl_filename.setText(fm_fn.elidedText(self.item.filename, Qt.TextElideMode.ElideMiddle, avail_w))
        fm_fld = QFontMetrics(self.lbl_folder.font())
        self.lbl_folder.setText(fm_fld.elidedText(self._folder_display_str, Qt.TextElideMode.ElideMiddle, avail_w))
        badge_w = (self._diff_badge.sizeHint().width() + 6) if self._diff_badge is not None else 0
        fm_sp = QFontMetrics(self.lbl_metrics.font())
        self.lbl_metrics.setText(fm_sp.elidedText(self._full_specs_str, Qt.TextElideMode.ElideRight, max(80, avail_w - badge_w)))

    def _update_folder_label(self) -> None:
        self._update_elided_labels()

    def set_selected(self, selected: bool) -> None:
        self._is_selected = bool(selected)
        self.update_selection_state()

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton:
            self.card_selected.emit(self.item.media_id)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        self.card_selected.emit(self.item.media_id)
        menu = QMenu(self)
        menu_qss = menu_stylesheet(theme_name=self._theme_name)
        menu.setStyleSheet(menu_qss)

        act_keep = menu.addAction("✓ Select to Keep" if not self.item.is_recommended_keep else "✓ Keeping This Copy")
        act_keep.triggered.connect(lambda: self.toggled_keep.emit(self.item.media_id))
        act_cmp = menu.addAction("View in Compare Mode")
        act_cmp.triggered.connect(lambda: self.compare_requested.emit(self.item.media_id))
        act_sim = menu.addAction("Find Visually Similar Photos")
        act_sim.triggered.connect(lambda: self.find_similar_requested.emit(self.item.media_id))
        act_exp = menu.addAction("Show in Explorer")
        act_exp.triggered.connect(self._reveal_in_explorer)

        menu.addSeparator()
        details_menu = menu.addMenu("Show Card Details")
        details_menu.setStyleSheet(menu_qss)
        prefs = _get_card_detail_prefs()
        for key, label in _CARD_DETAIL_KEYS:
            act_d = details_menu.addAction(label)
            act_d.setCheckable(True)
            act_d.setChecked(prefs.get(key, True))
            act_d.toggled.connect(lambda checked, k=key: self._on_toggle_card_detail(k, checked))

        menu.addSeparator()
        act_del = menu.addAction("🗑 Move File to Recycle Bin")
        act_del.triggered.connect(lambda: self.recycle_single_requested.emit(self.item.media_id))
        menu.exec(event.globalPos())

    def _on_toggle_card_detail(self, key: str, checked: bool) -> None:
        _set_card_detail_pref(key, checked)
        root = self.window() or self.parent()
        if root is not None:
            for card in root.findChildren(_ImageComparisonCard):
                card.apply_detail_visibility()
        else:
            self.apply_detail_visibility()

    def enterEvent(self, event: Any) -> None:
        self._is_hovered = True
        self._update_hover_overlays()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._is_hovered = False
        self._update_hover_overlays()
        super().leaveEvent(event)

    def _update_hover_overlays(self) -> None:
        self.lbl_status_pill.setVisible(False)
        self.btn_toggle.setVisible(False)
        self.chk_select.setVisible(True)
        self.btn_recycle_single.setVisible(True)

    def _reposition_floating_overlays(self) -> None:
        pw = self.lbl_preview.width()
        self.chk_select.move(8, 8)
        self.chk_select.raise_()
        bw = self.btn_recycle_single.width()
        self.btn_recycle_single.move(max(8, pw - bw - 8), 8)
        self.btn_recycle_single.raise_()
        self._update_hover_overlays()

    def set_zoom(self, card_width: int) -> None:
        """Dynamically rescales card and preview image for live side-by-side zoom."""
        self.card_width = card_width
        self.setFixedWidth(card_width)
        pw = max(140, card_width)
        ph = int(pw * 0.72)
        self.lbl_preview.setFixedSize(pw, ph)
        self._update_elided_labels()
        if card_width > 340 and (not self._orig_pixmap or self._orig_pixmap.width() <= 256):
            self._load_thumbnail()
        else:
            self._update_preview_pixmap()
        self.update_selection_state()

    def update_selection_state(self) -> None:
        """Updates preview frame border, top-left checkbox, top-right trash button, and dimming scrim."""
        tok = self._tok
        self.lbl_status_pill.setVisible(False)
        self.lbl_status_pill.setText("REMOVE" if self.item.is_selected_for_removal else "\u2713 KEEP")
        self.btn_toggle.setVisible(False)

        checked = bool(self.item.is_selected_for_removal)
        self.chk_select.blockSignals(True)
        self.chk_select.setChecked(checked)
        self.chk_select.blockSignals(False)
        self.chk_select.update()
        self.btn_recycle_single.setStyleSheet(
            "QToolButton#CardRecycleSingleBtn { background-color: rgba(15, 23, 42, 145); "
            "border: 1px solid rgba(255, 255, 255, 70); border-radius: 6px; }"
            "QToolButton#CardRecycleSingleBtn:hover { background-color: #DC2626; border-color: #DC2626; }"
        )

        if checked:
            bd = f"2px solid {tok.danger}"
        elif self._is_selected:
            bd = f"2px solid {tok.accent}"
        else:
            bd = "none"
        self.lbl_preview.setStyleSheet(
            f"QLabel#DupCardPreview {{ background-color: {tok.bg_surface}; border: {bd}; border-radius: 8px; }}"
        )
        self._reposition_floating_overlays()
        self._update_preview_pixmap()

    def _is_cloud_placeholder(self) -> bool:
        try:
            st = os.stat(self.item.full_path)
            return is_cloud_only_stat(st)
        except OSError:
            return False

    def set_pixmap(self, pix: QPixmap | None) -> None:
        if pix is not None and not pix.isNull():
            self._orig_pixmap = pix
            self._update_preview_pixmap()

    def _load_thumbnail(self, *, update_pixmap: bool = True) -> None:
        pix: QPixmap | None = None
        if self.thumb_repo:
            blob = self.thumb_repo.get_webp_blob(self.item.media_id)
            if blob:
                qimg = QImage.fromData(blob, "WEBP")
                if not qimg.isNull():
                    pix = QPixmap.fromImage(qimg)
            if pix is None and self.group.match_type == "exact":
                for sib in self.group.items:
                    if sib.media_id == self.item.media_id:
                        continue
                    s_blob = self.thumb_repo.get_webp_blob(sib.media_id)
                    if s_blob:
                        qimg = QImage.fromData(s_blob, "WEBP")
                        if not qimg.isNull():
                            pix = QPixmap.fromImage(qimg)
                            break

        self._orig_pixmap = pix
        if update_pixmap:
            self._update_preview_pixmap()

    def _update_preview_pixmap(self) -> None:
        if self._orig_pixmap and not self._orig_pixmap.isNull():
            pw = self.lbl_preview.width()
            ph = self.lbl_preview.height()
            scaled = self._orig_pixmap.scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            rounded = QPixmap(scaled.size())
            rounded.fill(Qt.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            path = QPainterPath()
            path.addRoundedRect(0.0, 0.0, float(scaled.width()), float(scaled.height()), 8.0, 8.0)
            painter.setClipPath(path)
            painter.drawPixmap(0, 0, scaled)
            if self.item.is_selected_for_removal:
                overlay = QColor(0, 0, 0, 105) if self.is_dark else QColor(255, 255, 255, 115)
                painter.fillRect(rounded.rect(), overlay)
            if self.item.filename.lower().endswith(
                (".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".webm", ".mts", ".m2ts", ".3gp", ".mpg", ".mpeg")
            ):
                rw, rh = rounded.width(), rounded.height()
                badge_r = QRectF(8.0, max(8.0, rh - 30.0), 22.0, 22.0)
                painter.setBrush(QColor(15, 23, 42, 170))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(badge_r)
                painter.setPen(QColor("#FFFFFF"))
                painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                painter.drawText(badge_r, Qt.AlignCenter, "\u25b6")
            painter.end()
            self.lbl_preview.setPixmap(rounded)
            self.lbl_preview.setText("")
        else:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText("No Preview")

    def _reveal_in_explorer(self) -> None:
        p = self.item.full_path
        if p.exists() and sys.platform == "win32":
            subprocess.run(f'explorer /select,"{p}"', shell=True)

    def _open_file(self) -> None:
        p = self.item.full_path
        if p.exists() and sys.platform == "win32":
            os.startfile(str(p))


class DupGroupCluster(QFrame):
    """Self-contained multi-column group cluster with a slim 30px header and wrapping cards."""

    def __init__(
        self,
        group: DuplicateGroup,
        thumb_repo: ThumbnailRepository | None,
        theme_name: str = "wlpg_aero",
        card_width: int = 240,
        preloaded_thumbs: dict[int, QPixmap] | None = None,
        parent: QWidget | None = None,
        *,
        skip_sync_thumb_load: bool = False,
    ) -> None:
        super().__init__(parent)
        self.group = group
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        self._card_width = card_width
        self._cards: list[_ImageComparisonCard] = []
        self.setObjectName("DupGroupCluster")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        sv = QVBoxLayout(self)
        sv.setContentsMargins(8, 8, 8, 8)
        sv.setSpacing(6)

        # 32px borderless Cluster Header
        self.hdr_bar = QFrame(self)
        self.hdr_bar.setObjectName("DupGroupHeaderBar")
        self.hdr_bar.setFixedHeight(32)
        hdr = QHBoxLayout(self.hdr_bar)
        hdr.setContentsMargins(4, 2, 4, 2)
        hdr.setSpacing(6)

        self.lbl_match_pill = QLabel(self._match_pill_text(), self.hdr_bar)
        self.lbl_match_pill.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.lbl_match_pill.setFixedHeight(22)
        self.lbl_match_pill.setAlignment(Qt.AlignCenter)
        hdr.addWidget(self.lbl_match_pill)

        self.lbl_hdr = QLabel(self._summary_text(), self.hdr_bar)
        self.lbl_hdr.setFont(QFont("Segoe UI", 9.5, QFont.Weight.DemiBold))
        hdr.addWidget(self.lbl_hdr, 1)

        self.btn_compare = QPushButton("Compare", self.hdr_bar)
        self.btn_compare.setFixedHeight(26)
        self.btn_compare.setFont(QFont("Segoe UI", 8.5))
        self.btn_compare.setCursor(Qt.PointingHandCursor)
        self.btn_compare.setToolTip("Open this group in Light Table Compare Mode")
        hdr.addWidget(self.btn_compare)

        self.btn_clean_grp = QPushButton(self.hdr_bar)
        self.btn_clean_grp.setObjectName("GroupDeleteBtn")
        self.btn_clean_grp.setFixedHeight(26)
        self.btn_clean_grp.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.btn_clean_grp.setIcon(make_wlpg_icon("recycle_bin", 12))
        self.btn_clean_grp.setIconSize(QSize(12, 12))
        self.btn_clean_grp.setCursor(Qt.PointingHandCursor)
        self.btn_clean_grp.setToolTip("Move photos marked for removal in this group to the Recycle Bin")
        hdr.addWidget(self.btn_clean_grp)

        sv.addWidget(self.hdr_bar)

        self.row_container = QWidget(self)
        self.row_container.setObjectName(self.row_container.objectName() or 'DuplicateFinderWidgets_row_container')
        self.row_container.setStyleSheet("QWidget#" + self.row_container.objectName() + " { " + ("background: transparent;") + " }")
        self._flow_layout = _FlowLayout(self.row_container, margin=0, spacing=8)

        thumbs = preloaded_thumbs or {}
        for it in group.items:
            card = _ImageComparisonCard(
                item=it,
                group=group,
                thumb_repo=thumb_repo,
                is_dark=self._tok.is_dark,
                card_width=card_width,
                parent=self.row_container,
                theme_name=theme_name,
                preloaded_pixmap=thumbs.get(int(it.media_id)),
                skip_sync_thumb_load=skip_sync_thumb_load,
                apply_theme_now=False,
            )
            self._cards.append(card)
            self._flow_layout.addWidget(card)
        sv.addWidget(self.row_container)

        self.refresh_header()
        self.apply_theme_mode(theme_name)
        self._update_cluster_width()

    def _match_pill_text(self) -> str:
        mt = self.group.match_type
        if mt == "exact":
            return "● Exact (meta diff)" if getattr(self.group, "metadata_ignored", False) else "● Exact"
        if mt == "burst":
            return f"● Burst {self.group.time_span_sec}s"
        if mt == "similar":
            return f"● Similar {int(self.group.similarity * 100)}%"
        return f"● Visual {int(self.group.similarity * 100)}%"

    def _summary_text(self) -> str:
        cnt = len(self.group.items)
        all_marked = cnt > 0 and all(it.is_selected_for_removal for it in self.group.items)
        if self.group.match_type == "exact" and self.group.items:
            it0 = self.group.items[0]
            base = f"{it0.width}×{it0.height} · {it0.formatted_size}"
            if cnt > 2:
                base += f" · {cnt} photos"
        else:
            word = "photo" if cnt == 1 else "photos"
            base = f"{cnt} {word} · {self.group.formatted_reclaimable_size}"
        return f"{base} · All marked!" if all_marked else base

    def refresh_header(self) -> None:
        tok = self._tok
        all_marked = bool(self.group.items) and all(it.is_selected_for_removal for it in self.group.items)
        self.lbl_hdr.setText(self._summary_text())
        hdr_fg = tok.warning if all_marked else tok.text_secondary
        self.lbl_hdr.setStyleSheet(f"color: {hdr_fg}; background: transparent; border: none;")
        mc = sum(1 for it in self.group.items if it.is_selected_for_removal)
        self.btn_clean_grp.setText(f"Clean ({mc})" if mc > 0 else "Clean (0)")
        self.btn_clean_grp.setEnabled(mc > 0)

    def _update_cluster_width(self) -> None:
        n = max(1, len(self._cards))
        # Natural width fits up to n cards side by side (capped if parent viewport is narrower)
        natural_w = n * self._card_width + max(0, n - 1) * 8 + 18
        parent_w = self.parentWidget().width() - 24 if self.parentWidget() and self.parentWidget().width() > 240 else natural_w
        target_w = min(natural_w, max(self._card_width + 20, parent_w))
        self.setMinimumWidth(min(natural_w, self._card_width + 20))
        self.setMaximumWidth(target_w)
        self.row_container.updateGeometry()
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        n = max(1, len(self._cards))
        natural_w = n * self._card_width + max(0, n - 1) * 8 + 18
        parent_w = self.parentWidget().width() - 24 if self.parentWidget() and self.parentWidget().width() > 240 else natural_w
        w = min(natural_w, max(self._card_width + 20, parent_w))
        inner_w = max(self._card_width, w - 16)
        flow_h = self._flow_layout.heightForWidth(inner_w)
        return QSize(w, flow_h + 30 + 22)

    def set_zoom(self, card_width: int) -> None:
        self._card_width = card_width
        for card in self._cards:
            card.set_zoom(card_width)
        self._update_cluster_width()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        tok = self._tok

        card_bg = tok.bg_elevated if tok.is_dark else "#F4F6F9"
        self.setStyleSheet(
            f"QFrame#DupGroupCluster {{ background-color: {card_bg}; border: none; border-radius: 10px; }}"
        )
        self.hdr_bar.setStyleSheet("QFrame#DupGroupHeaderBar { background: transparent; border: none; }")

        mt = self.group.match_type
        if mt == "exact":
            dot_fg = "#4ADE80" if tok.is_dark else "#16A34A"
        elif mt == "burst":
            dot_fg = "#C084FC" if tok.is_dark else "#7E22CE"
        elif mt == "similar":
            dot_fg = "#5EEAD4" if tok.is_dark else "#0F766E"
        else:
            dot_fg = tok.accent

        self.lbl_match_pill.setStyleSheet(
            f"background: transparent; color: {dot_fg}; border: none; padding: 0px 4px; font-weight: 600;"
        )
        all_marked = bool(self.group.items) and all(it.is_selected_for_removal for it in self.group.items)
        hdr_fg = tok.warning if all_marked else tok.text_secondary
        self.lbl_hdr.setStyleSheet(
            f"color: {hdr_fg}; background: transparent; border: none;"
        )
        self.btn_compare.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid transparent; "
            f"color: {tok.text_secondary}; border-radius: 5px; padding: 2px 8px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; color: {tok.accent}; }}"
        )
        self.btn_clean_grp.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid transparent; "
            f"color: {tok.text_secondary}; border-radius: 5px; padding: 2px 8px; }}"
            f"QPushButton:hover {{ background-color: #DC2626; color: #FFFFFF; }}"
            f"QPushButton:disabled {{ background: transparent; color: {tok.text_secondary}; }}"
        )
        for card in self._cards:
            card.apply_theme_mode(theme_name)


class _WLPGSectionHeader(QFrame):
    """Collapsible section header styled with ThemeTokens."""

    recycle_section_requested = Signal(object)  # list[DuplicateGroup]

    def __init__(
        self,
        title: str,
        group_count: int = 0,
        reclaimable_text: str = "",
        is_dark: bool = False,
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.title = title
        self.group_count = group_count
        self.reclaimable_text = reclaimable_text
        self._theme_name = theme_name or ("dark" if is_dark else "wlpg_aero")
        self._tok = get_theme_tokens(self._theme_name, is_dark=is_dark)
        self.is_dark = self._tok.is_dark
        self.collapsed = False
        self.child_sections: list[QWidget] = []
        self.section_groups: list[DuplicateGroup] = []
        self.setMinimumHeight(38)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("WLPGSectionHeaderFrame")

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 8, 4)
        row.setSpacing(6)

        self.lbl_chevron = QLabel("▼", self)
        self.lbl_chevron.setObjectName("DupSectionChevron")
        self.lbl_chevron.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        row.addWidget(self.lbl_chevron)

        self.lbl_title = QLabel(self.title, self)
        self.lbl_title.setObjectName("DupSectionTitle")
        self.lbl_title.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        self.lbl_title.setMinimumHeight(QFontMetrics(self.lbl_title.font()).height() + 4)
        row.addWidget(self.lbl_title)

        self.lbl_sub = QLabel(self._format_sub(), self)
        self.lbl_sub.setObjectName("DupSectionSub")
        self.lbl_sub.setFont(QFont("Segoe UI", 9))
        self.lbl_sub.setMinimumHeight(QFontMetrics(self.lbl_sub.font()).height() + 4)
        row.addWidget(self.lbl_sub, 1)

        self.btn_recycle_section = QPushButton("🗑 Recycle Section", self)
        self.btn_recycle_section.setFixedHeight(26)
        self.btn_recycle_section.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.btn_recycle_section.setCursor(Qt.PointingHandCursor)
        self.btn_recycle_section.setToolTip("Move all marked duplicate photos in this section to the Recycle Bin")
        self.btn_recycle_section.clicked.connect(lambda: self.recycle_section_requested.emit(list(self.section_groups)))
        row.addWidget(self.btn_recycle_section)
        self.refresh_recycle_button()
        self.apply_theme_mode(self._theme_name)

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        self.is_dark = self._tok.is_dark
        tok = self._tok

        self.setStyleSheet(
            f"QFrame#WLPGSectionHeaderFrame {{ background-color: {tok.bg_header or tok.bg_card}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_md}px; }}"
        )
        self.lbl_chevron.setStyleSheet(
            f"QLabel#DupSectionChevron {{ color: {tok.accent}; background: transparent; border: none; }}"
        )
        self.lbl_title.setStyleSheet(
            f"QLabel#DupSectionTitle {{ color: {tok.text_primary}; background: transparent; border: none; padding: 1px 0px 2px 0px; }}"
        )
        self.lbl_sub.setStyleSheet(
            f"QLabel#DupSectionSub {{ color: {tok.text_secondary}; background: transparent; border: none; padding: 1px 0px 2px 0px; }}"
        )
        self.btn_recycle_section.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_primary}; border-radius: 4px; padding: 2px 10px; }}"
            f"QPushButton:hover {{ background-color: #DC2626; border-color: #B91C1C; color: #FFFFFF; }}"
            f"QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}"
        )

    def _format_sub(self) -> str:
        g_word = "group" if self.group_count == 1 else "groups"
        if self.reclaimable_text:
            return f"({self.group_count} {g_word}, {self.reclaimable_text} recoverable)"
        return f"({self.group_count} {g_word})"

    def refresh_recycle_button(self) -> None:
        marked = sum(1 for g in self.section_groups for it in g.items if it.is_selected_for_removal)
        self.btn_recycle_section.setText(f"🗑 Recycle Section ({marked})" if marked > 0 else "🗑 Recycle Section")
        self.btn_recycle_section.setEnabled(marked > 0)

    def set_summary(self, group_count: int, reclaimable_text: str) -> None:
        self.group_count = group_count
        self.reclaimable_text = reclaimable_text
        self.lbl_sub.setText(self._format_sub())

    def toggle_collapsed(self) -> None:
        self.collapsed = not self.collapsed
        self.lbl_chevron.setText("▶" if self.collapsed else "▼")
        for w in self.child_sections:
            w.setVisible(not self.collapsed)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.LeftButton:
            self.toggle_collapsed()
            event.accept()
            return
        super().mousePressEvent(event)


class _ScopePickerTree(QTreeWidget):
    """Tree widget that paints crisp vector disclosure chevrons under left_nav_qss."""

    def __init__(self, *, is_dark: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_dark = bool(is_dark)

    def drawBranches(self, painter: QPainter, rect: QRect, index: Any) -> None:
        model = self.model()
        if not index.isValid() or model is None or not model.hasChildren(index):
            return
        indent = max(12, self.indentation())
        chev_rect = QRect(rect.right() - indent + 1, rect.top(), indent, rect.height())
        col = "#94A3B8" if self._is_dark else "#64748B"
        draw_chevron(
            painter,
            chev_rect,
            expanded=self.isExpanded(index),
            color=col,
            size=7.0,
            stroke=1.4,
        )


class _ScanScopePickerDialog(QDialog):
    """Searchable folder/album/smart-album picker dialog for Find Duplicates & Bursts."""

    def __init__(
        self,
        catalog_repo: Any,
        *,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import QLineEdit
        from src.ui.theme_tokens import dialog_base_qss, left_nav_qss, scrollbar_qss
        from src.ui.win32_frame import apply_windows_dark_titlebar

        self.setWindowTitle("Choose Folder or Album")
        self.resize(460, 520)
        tok = get_theme_tokens(theme_name)
        apply_windows_dark_titlebar(self, tok.is_dark)
        sb_css = scrollbar_qss(theme_name=tok.name)
        self.setStyleSheet(dialog_base_qss(theme_name=tok.name) + sb_css)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self.txt_search = QLineEdit(self)
        self.txt_search.setPlaceholderText("Filter folders & albums…")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedHeight(30)
        self.txt_search.setStyleSheet(
            f"QLineEdit {{ background-color: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 15px; padding: 2px 12px; }}"
            f"QLineEdit:focus {{ border-color: {tok.accent}; }}"
        )
        self.txt_search.textChanged.connect(self._filter_tree)
        lay.addWidget(self.txt_search)

        self.tree = _ScopePickerTree(is_dark=tok.is_dark, parent=self)
        self.tree.setObjectName("LeftNavTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setStyleSheet(left_nav_qss(tok) + sb_css)
        self.tree.currentItemChanged.connect(self._on_current_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(self._on_double_clicked)
        lay.addWidget(self.tree, 1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setFixedHeight(30)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_primary}; border-radius: {tok.radius_sm}px; padding: 4px 16px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; }}"
        )
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_scan_selected = QPushButton("Scan Selected", self)
        self.btn_scan_selected.setFixedHeight(30)
        self.btn_scan_selected.setEnabled(False)
        self.btn_scan_selected.setCursor(Qt.PointingHandCursor)
        self.btn_scan_selected.setStyleSheet(
            f"QPushButton {{ background-color: {tok.accent}; border: 1px solid {tok.accent}; "
            f"color: {tok.text_on_accent}; font-weight: 600; border-radius: {tok.radius_sm}px; padding: 4px 16px; }}"
            f"QPushButton:hover {{ background-color: {tok.accent_hover}; }}"
            f"QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}"
        )
        self.btn_scan_selected.clicked.connect(self.accept)

        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_scan_selected)
        lay.addLayout(btn_row)

        self._populate(catalog_repo, QTreeWidgetItem)

    def _populate(self, catalog_repo: Any, QTreeWidgetItem: Any) -> None:
        self.tree.clear()
        section_font = QFont(self.tree.font())
        section_font.setBold(True)

        def _make_section(label: str, icon_name: str) -> Any:
            item = QTreeWidgetItem(self.tree, [label])
            item.setFont(0, section_font)
            item.setIcon(0, make_wlpg_icon(icon_name, 16))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            item.setExpanded(True)
            return item

        def _folder_icon_name(name: str, fpath: str) -> str:
            low = (name or Path(fpath).name or "").strip().lower()
            if low in ("pictures", "my pictures", "photos"):
                return "pictures_library"
            if low in ("videos", "my videos", "movies"):
                return "videos_library"
            return "folder"

        folders_root = _make_section("Library Folders", "all_media")
        if catalog_repo and hasattr(catalog_repo, "get_folders"):
            try:
                folders = list(catalog_repo.get_folders() or [])
            except Exception:
                folders = []
            sorted_folders = sorted(folders, key=lambda r: str(r.get("path") or "").lower())
            nodes_by_id: dict[int, Any] = {}
            nodes_by_norm: dict[str, Any] = {}
            entries: list[tuple[dict[str, Any], Any, str]] = []

            # Pass 1: create all folder nodes and index by id and normalized path.
            for f in sorted_folders:
                fpath = str(f.get("path") or "")
                if not fpath:
                    continue
                fname = str(f.get("name") or Path(fpath).name or fpath)
                is_private = bool(f.get("is_private"))
                label = f"\U0001f512 {fname}" if is_private else fname
                node = QTreeWidgetItem([label])
                node.setIcon(0, make_wlpg_icon(_folder_icon_name(fname, fpath), 16))
                node.setData(0, Qt.UserRole, {"type": "folder", "path": fpath, "name": fname})
                node.setToolTip(0, fpath)
                node.setExpanded(False)
                norm = os.path.normcase(fpath.rstrip("\\/"))
                nodes_by_norm[norm] = node
                fid = f.get("id")
                if fid is not None:
                    try:
                        nodes_by_id[int(fid)] = node
                    except (TypeError, ValueError):
                        pass
                entries.append((f, node, norm))

            # Pass 2: attach each folder node using parent_id first, then normalized parent path.
            for f, node, norm in entries:
                fpath = str(f.get("path") or "")
                parent_node = None
                pid = f.get("parent_id")
                if pid is not None:
                    try:
                        parent_node = nodes_by_id.get(int(pid))
                    except (TypeError, ValueError):
                        parent_node = None
                if parent_node is None:
                    parent_path = str(Path(fpath).parent)
                    pnorm = os.path.normcase(parent_path.rstrip("\\/"))
                    if pnorm and pnorm != norm:
                        parent_node = nodes_by_norm.get(pnorm)
                if parent_node is None or parent_node is node:
                    parent_node = folders_root
                parent_node.addChild(node)

        albums_root = _make_section("Albums", "pictures_library")
        if catalog_repo and hasattr(catalog_repo, "get_albums_with_counts"):
            try:
                for alb in catalog_repo.get_albums_with_counts() or []:
                    aid = int(alb["id"])
                    aname = str(alb.get("name") or f"Album {aid}")
                    cnt = int(alb.get("item_count") or alb.get("media_count") or alb.get("count") or 0)
                    node = QTreeWidgetItem(albums_root, [f"{aname} ({cnt})"])
                    node.setIcon(0, make_wlpg_icon("pictures_library", 16))
                    node.setData(0, Qt.UserRole, {"type": "album", "album_id": aid, "name": aname})
            except Exception:
                pass

        smart_root = _make_section("Smart Albums", "star_filled")
        if catalog_repo and hasattr(catalog_repo, "get_smart_albums_with_counts"):
            try:
                for sa in catalog_repo.get_smart_albums_with_counts() or []:
                    sid = int(sa["id"])
                    sname = str(sa.get("name") or f"Smart Album {sid}")
                    cnt = int(sa.get("item_count") or sa.get("media_count") or sa.get("count") or 0)
                    node = QTreeWidgetItem(smart_root, [f"{sname} ({cnt})"])
                    node.setIcon(0, make_wlpg_icon("star_filled", 16))
                    node.setData(0, Qt.UserRole, {"type": "smart_album", "smart_album_id": sid, "name": sname})
            except Exception:
                pass

    def _filter_tree(self, text: str) -> None:
        q = text.strip().lower()

        def _walk(item: Any, depth: int) -> bool:
            child_match = False
            for i in range(item.childCount()):
                if _walk(item.child(i), depth + 1):
                    child_match = True
            self_match = (not q) or (q in item.text(0).lower())
            visible = self_match or child_match
            item.setHidden(not visible)
            if q and child_match:
                item.setExpanded(True)
            elif not q:
                item.setExpanded(depth == 0)
            return visible

        for i in range(self.tree.topLevelItemCount()):
            _walk(self.tree.topLevelItem(i), 0)

    def _on_item_clicked(self, item: Any, _col: int = 0) -> None:
        if item is not None and not isinstance(item.data(0, Qt.UserRole), dict) and item.childCount() > 0:
            item.setExpanded(not item.isExpanded())

    def _on_current_changed(self, current: Any, _prev: Any = None) -> None:
        data = current.data(0, Qt.UserRole) if current is not None else None
        self.btn_scan_selected.setEnabled(isinstance(data, dict))

    def _on_double_clicked(self, item: Any, _col: int = 0) -> None:
        data = item.data(0, Qt.UserRole) if item is not None else None
        if isinstance(data, dict):
            self.accept()

    def selected_scope_data(self) -> dict[str, Any] | None:
        cur = self.tree.currentItem()
        data = cur.data(0, Qt.UserRole) if cur is not None else None
        return data if isinstance(data, dict) else None
