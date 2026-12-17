"""
ThemeTokens-styled widgets for Find Duplicates & Bursts:
- _FlowLayout: responsive wrapping layout for cards and group clusters
- _ImageComparisonCard: diff-highlighted comparison card with Keep/Remove visual hierarchy
- DupGroupCluster: compact multi-column group cluster with 30px header
- _WLPGSectionHeader: collapsible group-by section header
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
from typing import Any

from PySide6.QtCore import QPoint, QRect, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.duplicate_finder import DuplicateGroup, DuplicateMediaItem
from src.db.repository import ThumbnailRepository
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens, menu_stylesheet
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
    s = QSettings("PhotoGallery64", "PhotoGallery64")
    return {
        k: bool(s.value(f"dup_finder/show_{k}", True, type=bool))
        for k, _ in _CARD_DETAIL_KEYS
    }


def _set_card_detail_pref(key: str, enabled: bool) -> None:
    s = QSettings("PhotoGallery64", "PhotoGallery64")
    s.setValue(f"dup_finder/show_{key}", bool(enabled))


def _compact_folder_display(folder_str: str, all_folders: list[str]) -> tuple[str, bool]:
    """Return (display_text, differs_within_group) for a card's folder path."""
    norm_set = {f.strip().lower() for f in all_folders if f.strip()}
    if len(norm_set) <= 1:
        return "Same folder", False
    clean = folder_str.strip()
    if not clean:
        return "Unknown folder", True
    try:
        non_empty = [f for f in all_folders if f.strip()]
        common = os.path.commonpath(non_empty) if len(non_empty) > 1 else ""
        if common and len(common) > 3:
            rel = os.path.relpath(clean, common)
            if rel and rel != ".":
                return rel, True
    except Exception:
        pass
    parts = [p for p in clean.replace("\\", "/").split("/") if p]
    if len(parts) >= 2:
        return os.path.join(parts[-2], parts[-1]), True
    return clean, True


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
    ) -> None:
        super().__init__(parent)
        self.item = item
        self.group = group
        self.thumb_repo = thumb_repo
        self._theme_name = theme_name or ("dark" if is_dark else "wlpg_aero")
        self._tok: ThemeTokens = get_theme_tokens(self._theme_name, is_dark=is_dark)
        self.is_dark = self._tok.is_dark
        self.card_width = card_width
        self._orig_pixmap: QPixmap | None = (
            preloaded_pixmap if (preloaded_pixmap is not None and not preloaded_pixmap.isNull()) else None
        )
        self._is_selected: bool = False
        self._full_folder_str: str = str(self.item.folder_path)
        self.setObjectName("DupComparisonCard")
        self.setFixedWidth(card_width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(5)

        pw = max(140, self.card_width - 16)
        ph = int(pw * 0.72)
        self.lbl_preview = QLabel(self)
        self.lbl_preview.setObjectName("DupCardPreview")
        self.lbl_preview.setFixedSize(pw, ph)
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        self.lbl_preview.setCursor(Qt.PointingHandCursor)
        self.lbl_preview.setToolTip("Double-click to inspect this group in Compare Mode")
        self.lbl_preview.mouseDoubleClickEvent = lambda _: self.compare_requested.emit(self.item.media_id)
        layout.addWidget(self.lbl_preview)

        self.lbl_status_pill = _ClickablePillLabel(self.lbl_preview)
        self.lbl_status_pill.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.lbl_status_pill.setAlignment(Qt.AlignCenter)
        self.lbl_status_pill.setCursor(Qt.PointingHandCursor)
        self.lbl_status_pill.setToolTip("Click to toggle Keep / Remove")
        self.lbl_status_pill.move(6, 6)
        self.lbl_status_pill.clicked.connect(lambda: self.toggled_keep.emit(self.item.media_id))

        # Line 1: Filename (highlight when filenames differ within group)
        fn_set = {it.filename.strip().lower() for it in self.group.items if it.filename}
        self._filename_differs = len(self.group.items) > 1 and len(fn_set) > 1
        self.lbl_filename = QLabel(self.item.filename, self)
        self.lbl_filename.setObjectName("DupCardFilename")
        self.lbl_filename.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.lbl_filename.setWordWrap(False)
        self.lbl_filename.setMinimumHeight(QFontMetrics(self.lbl_filename.font()).height() + 3)
        self.lbl_filename.setToolTip(f"{self.item.filename}\n{self.item.full_path}")
        layout.addWidget(self.lbl_filename)

        # Line 2: Folder / Location (highlight when folders differ; muted "Same folder" otherwise)
        all_folders = [str(it.folder_path) for it in self.group.items]
        self._folder_display_str, self._folder_differs = _compact_folder_display(self._full_folder_str, all_folders)
        self.lbl_folder = QLabel(self._folder_display_str, self)
        self.lbl_folder.setObjectName("DupCardFolder")
        self.lbl_folder.setFont(QFont("Segoe UI", 8))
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
        t_val = self.item.date_taken if self.item.date_taken > 0 else self.item.mtime
        if t_val > 0:
            spec_parts.append(datetime.datetime.fromtimestamp(t_val).strftime("%d %b %Y"))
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
            QFont("Segoe UI", 8, QFont.Weight.DemiBold if self._specs_highlight else QFont.Weight.Normal)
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

        # Calm Card Footer (26 px)
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 2, 0, 0)
        act_row.setSpacing(5)

        self.btn_toggle = QPushButton(self)
        self.btn_toggle.setFixedHeight(26)
        self.btn_toggle.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.clicked.connect(lambda: self.toggled_keep.emit(self.item.media_id))
        act_row.addWidget(self.btn_toggle, 1)

        # Hidden backward-compat button (action lives in card context menu)
        self.btn_similar = QPushButton("Similar", self)
        self.btn_similar.setVisible(False)
        self.btn_similar.clicked.connect(lambda: self.find_similar_requested.emit(self.item.media_id))

        self.btn_folder = QPushButton(self)
        self.btn_folder.setFixedSize(26, 26)
        self.btn_folder.setCursor(Qt.PointingHandCursor)
        self.btn_folder.setToolTip("Show in Explorer")
        try:
            from src.ui.icon_provider import make_wlpg_icon
            self.btn_folder.setIcon(make_wlpg_icon("folder", 14))
            self.btn_folder.setIconSize(QSize(14, 14))
        except Exception:
            self.btn_folder.setText("📁")
        self.btn_folder.clicked.connect(self._reveal_in_explorer)
        act_row.addWidget(self.btn_folder)

        self.btn_recycle_single = QPushButton("🗑", self)
        self.btn_recycle_single.setObjectName("CardDeleteBtn")
        self.btn_recycle_single.setFixedSize(26, 26)
        self.btn_recycle_single.setFont(QFont("Segoe UI", 9))
        self.btn_recycle_single.setCursor(Qt.PointingHandCursor)
        self.btn_recycle_single.setToolTip("Delete this file (move to Recycle Bin)")
        self.btn_recycle_single.clicked.connect(lambda: self.recycle_single_requested.emit(self.item.media_id))
        act_row.addWidget(self.btn_recycle_single)
        layout.addLayout(act_row)

        if self._orig_pixmap is None:
            self._load_thumbnail()
        else:
            self._update_preview_pixmap()
        self._update_elided_labels()
        self.apply_theme_mode(self._theme_name)
        self.apply_detail_visibility()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        self.is_dark = self._tok.is_dark
        tok = self._tok

        self.lbl_preview.setStyleSheet(
            f"QLabel#DupCardPreview {{ background-color: {tok.bg_surface}; border-radius: 5px; }}"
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

        neutral_btn = (
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_secondary}; border-radius: 3px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; color: {tok.text_primary}; }}"
        )
        self.btn_folder.setStyleSheet(neutral_btn)
        self.btn_recycle_single.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_secondary}; border-radius: 3px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: #DC2626; border-color: #B91C1C; color: #FFFFFF; }}"
        )
        self.update_selection_state()

    def apply_detail_visibility(self) -> None:
        prefs = _get_card_detail_prefs()
        self.lbl_filename.setVisible(prefs.get("filename", True))
        self.lbl_folder.setVisible(prefs.get("folder", True))
        self.metrics_widget.setVisible(prefs.get("metrics", True))

    def _update_elided_labels(self) -> None:
        avail_w = max(110, self.card_width - 20)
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

    def set_zoom(self, card_width: int) -> None:
        """Dynamically rescales card and preview image for live side-by-side zoom."""
        self.card_width = card_width
        self.setFixedWidth(card_width)
        pw = max(140, card_width - 16)
        ph = int(pw * 0.72)
        self.lbl_preview.setFixedSize(pw, ph)
        self.lbl_status_pill.raise_()
        self._update_elided_labels()
        if card_width > 340 and (not self._orig_pixmap or self._orig_pixmap.width() <= 256):
            self._load_thumbnail()
        else:
            self._update_preview_pixmap()
        self.update_selection_state()

    def update_selection_state(self) -> None:
        """Updates borders, dimming overlay, status pill, and button states based on keep/remove flag."""
        tok = self._tok
        compact = self.card_width < 225
        if self.item.is_recommended_keep:
            self.lbl_status_pill.setText("✓ KEEP")
            self.lbl_status_pill.setStyleSheet(
                "background: rgba(21, 128, 61, 232); color: #FFFFFF; border-radius: 9px; "
                "padding: 2px 8px; border: 1px solid rgba(255,255,255,90);"
            )
            self.btn_toggle.setText("✓ Keep" if compact else "✓ Keeping")
            if tok.is_dark:
                self.btn_toggle.setStyleSheet(
                    "QPushButton { background-color: #14532D; color: #DCFCE7; border: 1px solid #22C55E; border-radius: 3px; padding: 2px 6px; }"
                    "QPushButton:hover { background-color: #166534; }"
                )
                card_bg = "#102316"
                card_bd = "2px solid #22C55E"
            else:
                self.btn_toggle.setStyleSheet(
                    "QPushButton { background-color: #E8F5E9; color: #166534; border: 1px solid #22C55E; border-radius: 3px; padding: 2px 6px; }"
                    "QPushButton:hover { background-color: #DCFCE7; }"
                )
                card_bg = "#F2FBF4"
                card_bd = "2px solid #16A34A"
            self.setStyleSheet(
                f"_ImageComparisonCard {{ background-color: {card_bg}; border: {card_bd}; border-radius: 7px; }}"
            )
        elif self.item.is_selected_for_removal:
            self.lbl_status_pill.setText("REMOVE")
            self.lbl_status_pill.setStyleSheet(
                "background: rgba(185, 28, 28, 215); color: #FFFFFF; border-radius: 9px; "
                "padding: 2px 8px; border: 1px solid rgba(255,255,255,80);"
            )
            self.btn_toggle.setText("Keep" if compact else "Keep Instead")
            self.btn_toggle.setStyleSheet(
                f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 3px; padding: 2px 6px; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; color: {tok.accent}; }}"
            )
            bd = f"2px solid {tok.accent}" if self._is_selected else f"1px solid {tok.border_subtle}"
            self.setStyleSheet(
                f"_ImageComparisonCard {{ background-color: {tok.bg_elevated}; border: {bd}; border-radius: 7px; }}"
            )
        else:
            self.lbl_status_pill.setText("≈ SIMILAR")
            self.lbl_status_pill.setStyleSheet(
                "background: rgba(15, 118, 110, 225); color: #FFFFFF; border-radius: 9px; "
                "padding: 2px 8px; border: 1px solid rgba(255,255,255,80);"
            )
            self.btn_toggle.setText("Remove" if compact else "Mark Remove")
            self.btn_toggle.setStyleSheet(
                f"QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 3px; padding: 2px 6px; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            )
            bd = f"2px solid {tok.accent}" if self._is_selected else f"1px solid {tok.border_subtle}"
            self.setStyleSheet(
                f"_ImageComparisonCard {{ background-color: {tok.bg_elevated}; border: {bd}; border-radius: 7px; }}"
            )
        self.lbl_status_pill.adjustSize()
        self.lbl_status_pill.raise_()
        self._update_preview_pixmap()

    def _is_cloud_placeholder(self) -> bool:
        try:
            st = os.stat(self.item.full_path)
            return is_cloud_only_stat(st)
        except OSError:
            return False

    def _load_thumbnail(self) -> None:
        pix: QPixmap | None = None
        is_video = self.item.filename.lower().endswith((".mp4", ".mov", ".avi", ".mkv", ".wmv"))
        pw = max(140, self.card_width - 16)
        ph = int(pw * 0.72)

        if self.thumb_repo and self.card_width <= 380:
            blob = self.thumb_repo.get_webp_blob(self.item.media_id)
            if blob:
                qimg = QImage.fromData(blob, "WEBP")
                if not qimg.isNull():
                    pix = QPixmap.fromImage(qimg)

        if pix is None and not is_video and self.item.full_path.exists() and not self._is_cloud_placeholder():
            try:
                reader = QImageReader(str(self.item.full_path))
                reader.setAutoTransform(True)
                orig_sz = reader.size()
                if orig_sz.isValid() and (orig_sz.width() > pw * 2 or orig_sz.height() > ph * 2):
                    scaled_sz = orig_sz.scaled(pw * 2, ph * 2, Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(scaled_sz)
                img = reader.read()
                if not img.isNull():
                    pix = QPixmap.fromImage(img)
            except Exception:
                pix = None

        if pix is None and self.thumb_repo:
            blob = self.thumb_repo.get_webp_blob(self.item.media_id)
            if blob:
                qimg = QImage.fromData(blob, "WEBP")
                if not qimg.isNull():
                    pix = QPixmap.fromImage(qimg)
        if pix is None and self.item.full_path.exists() and not self._is_cloud_placeholder():
            pix = QPixmap(str(self.item.full_path))

        self._orig_pixmap = pix
        self._update_preview_pixmap()

    def _update_preview_pixmap(self) -> None:
        if self._orig_pixmap and not self._orig_pixmap.isNull():
            pw = self.lbl_preview.width()
            ph = self.lbl_preview.height()
            scaled = self._orig_pixmap.scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if self.item.is_selected_for_removal and not self.item.is_recommended_keep:
                dimmed = QPixmap(scaled)
                painter = QPainter(dimmed)
                overlay = QColor(0, 0, 0, 55) if self.is_dark else QColor(255, 255, 255, 55)
                painter.fillRect(dimmed.rect(), overlay)
                painter.end()
                scaled = dimmed
            self.lbl_preview.setPixmap(scaled)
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
        sv.setContentsMargins(10, 8, 10, 10)
        sv.setSpacing(8)

        # Slim 30px Cluster Header
        self.hdr_bar = QFrame(self)
        self.hdr_bar.setObjectName("DupGroupHeaderBar")
        self.hdr_bar.setFixedHeight(30)
        hdr = QHBoxLayout(self.hdr_bar)
        hdr.setContentsMargins(4, 2, 4, 2)
        hdr.setSpacing(6)

        self.lbl_match_pill = QLabel(self._match_pill_text(), self.hdr_bar)
        self.lbl_match_pill.setFont(QFont("Segoe UI", 7.5, QFont.Weight.Bold))
        self.lbl_match_pill.setFixedHeight(20)
        self.lbl_match_pill.setAlignment(Qt.AlignCenter)
        hdr.addWidget(self.lbl_match_pill)

        self.lbl_hdr = QLabel(self._summary_text(), self.hdr_bar)
        self.lbl_hdr.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        hdr.addWidget(self.lbl_hdr, 1)

        self.btn_compare = QPushButton("Compare", self.hdr_bar)
        self.btn_compare.setFixedHeight(24)
        self.btn_compare.setFont(QFont("Segoe UI", 8))
        self.btn_compare.setCursor(Qt.PointingHandCursor)
        self.btn_compare.setToolTip("Open this group in Light Table Compare Mode")
        hdr.addWidget(self.btn_compare)

        self.btn_clean_grp = QPushButton(self.hdr_bar)
        self.btn_clean_grp.setObjectName("GroupDeleteBtn")
        self.btn_clean_grp.setFixedHeight(24)
        self.btn_clean_grp.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.btn_clean_grp.setCursor(Qt.PointingHandCursor)
        self.btn_clean_grp.setToolTip("Move photos marked REMOVE in this group to the Recycle Bin")
        hdr.addWidget(self.btn_clean_grp)

        sv.addWidget(self.hdr_bar)

        self.row_container = QWidget(self)
        self.row_container.setStyleSheet("background: transparent;")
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
            return "Exact"
        if mt == "burst":
            return f"Burst {self.group.time_span_sec}s"
        if mt == "similar":
            return f"Similar {int(self.group.similarity * 100)}%"
        return f"Visual {int(self.group.similarity * 100)}%"

    def _summary_text(self) -> str:
        cnt = len(self.group.items)
        word = "photo" if cnt == 1 else "photos"
        return f"{cnt} {word} · {self.group.formatted_reclaimable_size}"

    def refresh_header(self) -> None:
        self.lbl_hdr.setText(self._summary_text())
        mc = sum(1 for it in self.group.items if it.is_selected_for_removal)
        self.btn_clean_grp.setText(f"🗑 Delete ({mc})" if mc > 0 else "🗑 Delete (0)")
        self.btn_clean_grp.setEnabled(mc > 0)

    def _update_cluster_width(self) -> None:
        n = max(1, len(self._cards))
        # Natural width fits up to n cards side by side (capped if parent viewport is narrower)
        natural_w = n * self._card_width + max(0, n - 1) * 8 + 22
        parent_w = self.parentWidget().width() - 24 if self.parentWidget() and self.parentWidget().width() > 240 else natural_w
        target_w = min(natural_w, max(self._card_width + 24, parent_w))
        self.setMinimumWidth(min(natural_w, self._card_width + 24))
        self.setMaximumWidth(target_w)
        self.row_container.updateGeometry()
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        n = max(1, len(self._cards))
        natural_w = n * self._card_width + max(0, n - 1) * 8 + 22
        parent_w = self.parentWidget().width() - 24 if self.parentWidget() and self.parentWidget().width() > 240 else natural_w
        w = min(natural_w, max(self._card_width + 24, parent_w))
        inner_w = max(self._card_width, w - 20)
        flow_h = self._flow_layout.heightForWidth(inner_w)
        return QSize(w, flow_h + 30 + 28)

    def set_zoom(self, card_width: int) -> None:
        self._card_width = card_width
        for card in self._cards:
            card.set_zoom(card_width)
        self._update_cluster_width()

    def apply_theme_mode(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._tok = get_theme_tokens(theme_name)
        tok = self._tok

        self.setStyleSheet(
            f"QFrame#DupGroupCluster {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
        )
        self.hdr_bar.setStyleSheet("QFrame#DupGroupHeaderBar { background: transparent; border: none; }")

        mt = self.group.match_type
        if mt == "exact":
            pill_bg = "#14532D" if tok.is_dark else "#DCFCE7"
            pill_fg = "#86EFAC" if tok.is_dark else "#166534"
        elif mt == "burst":
            pill_bg = "#4C1D95" if tok.is_dark else "#F3E8FF"
            pill_fg = "#DDD6FE" if tok.is_dark else "#6B21A8"
        elif mt == "similar":
            pill_bg = "#134E4A" if tok.is_dark else "#CCFBF1"
            pill_fg = "#99F6E4" if tok.is_dark else "#0F766E"
        else:
            pill_bg = "#1E3A5F" if tok.is_dark else "#E0F2FE"
            pill_fg = "#93C5FD" if tok.is_dark else "#0369A1"

        self.lbl_match_pill.setStyleSheet(
            f"background: {pill_bg}; color: {pill_fg}; border-radius: 9px; padding: 1px 8px; border: none;"
        )
        self.lbl_hdr.setStyleSheet(
            f"color: {tok.text_secondary}; background: transparent; border: none;"
        )
        self.btn_compare.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_primary}; border-radius: 4px; padding: 2px 9px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; color: {tok.accent}; }}"
        )
        # Calm hover-red delete button
        self.btn_clean_grp.setStyleSheet(
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_primary}; border-radius: 4px; padding: 2px 9px; }}"
            f"QPushButton:hover {{ background-color: #DC2626; border-color: #B91C1C; color: #FFFFFF; }}"
            f"QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}"
        )
        for card in self._cards:
            card.apply_theme_mode(theme_name)


class _WLPGSectionHeader(QFrame):
    """Collapsible WLPG-style section header styled with ThemeTokens."""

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
