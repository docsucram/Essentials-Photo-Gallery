"""Interactive single-row folder breadcrumb widget for the Right Information Pane."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens

if TYPE_CHECKING:
    from PySide6.QtGui import QResizeEvent


def split_folder_segments(folder_path: str) -> list[tuple[str, str]]:
    """Splits a filesystem path into ``(display_label, full_path)`` pairs from root to leaf."""
    clean = (folder_path or "").strip()
    if not clean:
        return []
    norm = os.path.normpath(clean)
    p = Path(norm)
    parts = p.parts
    if not parts:
        return [(norm, norm)]

    segments: list[tuple[str, str]] = []
    acc = Path(parts[0])
    root_label = parts[0].rstrip("\\/") or parts[0]
    segments.append((root_label, str(acc)))
    for part in parts[1:]:
        acc = acc / part
        segments.append((part, str(acc)))
    return segments


class FolderBreadcrumbWidget(QWidget):
    """Single-row clickable folder breadcrumb with overflow ``…`` menu and context menu."""

    folder_gallery_requested = Signal(str)
    folder_explorer_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._folder_path: str = ""
        self._is_multiple: bool = False
        self._is_dark: bool = False
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._segments: list[tuple[str, str]] = []
        self._last_layout_width: int = -1
        self._catalog_paths: set[str] | None = None
        self._catalog_checker: Callable[[str], bool] | None = None

        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumHeight(22)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(1)

        self._plain_lbl = QLabel("-", self)
        self._plain_lbl.setWordWrap(False)
        self._plain_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._overflow_btn = QToolButton(self)
        self._overflow_btn.setText("…")
        self._overflow_btn.setCursor(Qt.PointingHandCursor)
        self._overflow_btn.setAutoRaise(True)
        self._overflow_btn.setToolTip("Show hidden parent folders")
        self._overflow_btn.clicked.connect(self._show_overflow_menu)
        self._overflow_btn.hide()

        self._segment_widgets: list[QWidget] = []
        self._rebuild_widgets()
        self._apply_styles()

    def minimumSizeHint(self) -> QSize:
        return QSize(40, 22)

    @property
    def current_folder_path(self) -> str:
        return self._folder_path

    def set_catalog_paths(self, paths: Iterable[str] | None) -> None:
        """Cache normalized cataloged folder paths for labeling non-catalog ancestors."""
        if paths is None:
            self._catalog_paths = None
        else:
            self._catalog_paths = {
                os.path.normcase(os.path.normpath(str(p).strip()))
                for p in paths
                if str(p or "").strip()
            }

    def set_catalog_folder_checker(self, checker: Callable[[str], bool] | None) -> None:
        """Set a lightweight callback ``checker(path) -> bool`` for catalog membership."""
        self._catalog_checker = checker

    def _is_in_catalog(self, folder_path: str) -> bool | None:
        clean = (folder_path or "").strip()
        if not clean:
            return None
        if self._catalog_checker is not None:
            return bool(self._catalog_checker(clean))
        if self._catalog_paths is not None:
            return os.path.normcase(os.path.normpath(clean)) in self._catalog_paths
        return None

    def set_folder(self, folder_path: str, *, multiple: bool = False) -> None:
        clean = (folder_path or "").strip()
        self._is_multiple = bool(multiple)
        if self._is_multiple:
            self._folder_path = ""
            self._segments = []
        elif clean:
            self._folder_path = os.path.normpath(clean)
            self._segments = split_folder_segments(self._folder_path)
        else:
            self._folder_path = ""
            self._segments = []
        self._last_layout_width = -1
        self._rebuild_widgets()
        self._apply_styles()

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        self._tokens = get_theme_tokens("dark" if self._is_dark else "wlpg_aero")
        self._apply_styles()

    def apply_theme_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._is_dark = bool(tokens.is_dark)
        self._apply_styles()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        w = event.size().width()
        if self._segments and abs(w - self._last_layout_width) >= 6:
            self._last_layout_width = w
            self._rebuild_widgets()
            self._apply_styles()

    def _clear_segment_widgets(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None and w not in (self._plain_lbl, self._overflow_btn):
                w.deleteLater()
        self._segment_widgets.clear()

    def _visible_segment_start_index(self) -> int:
        """Chooses how many trailing segments fit comfortably in the available width."""
        n = len(self._segments)
        if n <= 1:
            return 0
        avail = self.width()
        if avail <= 40:
            avail = 190

        fm = QFontMetrics(self.font())
        bold_font = self.font()
        bold_font.setWeight(QFont.Weight.DemiBold)
        fm_bold = QFontMetrics(bold_font)

        btn_pad = 10  # QToolButton padding + layout spacing
        chev_w = fm.horizontalAdvance("›") + 6
        overflow_w = fm.horizontalAdvance("…") + 10 + chev_w

        # Always keep the leaf segment; try to keep 1–2 immediate parents when space allows.
        leaf_w = fm_bold.horizontalAdvance(self._segments[-1][0]) + btn_pad
        used = leaf_w + 6  # small right safety margin
        start = n - 1
        max_parents_to_try = min(2, n - 1)
        for idx in range(n - 2, max(-1, n - 2 - max_parents_to_try), -1):
            seg_w = fm.horizontalAdvance(self._segments[idx][0]) + btn_pad + chev_w
            reserve_overflow = overflow_w if idx > 0 else 0
            if used + seg_w + reserve_overflow <= avail:
                used += seg_w
                start = idx
            else:
                break
        return start

    def _rebuild_widgets(self) -> None:
        self._clear_segment_widgets()
        self._plain_lbl.hide()
        self._overflow_btn.hide()

        if self._is_multiple:
            self._plain_lbl.setText("Multiple folders")
            self._plain_lbl.setToolTip("Selected items are in multiple folders")
            self._plain_lbl.show()
            self._layout.addWidget(self._plain_lbl, 1)
            return

        if not self._segments:
            self._plain_lbl.setText("-")
            self._plain_lbl.setToolTip("")
            self._plain_lbl.show()
            self._layout.addWidget(self._plain_lbl, 1)
            return

        start_idx = self._visible_segment_start_index()
        if start_idx > 0:
            self._overflow_btn.show()
            self._layout.addWidget(self._overflow_btn)
            self._add_chevron()

        avail = self.width() if self.width() > 40 else 190
        fm = QFontMetrics(self.font())
        bold_font = self.font()
        bold_font.setWeight(QFont.Weight.DemiBold)
        fm_bold = QFontMetrics(bold_font)
        chev_w = fm.horizontalAdvance("›") + 6
        overflow_used = (fm.horizontalAdvance("…") + 10 + chev_w) if start_idx > 0 else 0
        non_leaf_used = overflow_used
        for idx in range(start_idx, len(self._segments) - 1):
            non_leaf_used += fm.horizontalAdvance(self._segments[idx][0]) + 10 + chev_w

        for idx in range(start_idx, len(self._segments)):
            label, seg_path = self._segments[idx]
            is_leaf = idx == len(self._segments) - 1
            btn = QToolButton(self)
            btn.setObjectName("BreadcrumbSegmentButton")
            btn.setProperty("is_leaf", is_leaf)
            btn.setAutoRaise(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"Show folder in Gallery: {seg_path}")
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, w=btn: self._show_context_menu(self.mapFromGlobal(w.mapToGlobal(pos)))
            )
            btn.clicked.connect(lambda _c=False, p=seg_path: self.folder_gallery_requested.emit(p))

            if is_leaf:
                max_leaf_w = max(48, avail - non_leaf_used - 12)
                btn.setText(fm_bold.elidedText(label, Qt.TextElideMode.ElideMiddle, max_leaf_w))
            else:
                btn.setText(label)

            self._layout.addWidget(btn)
            self._segment_widgets.append(btn)
            if not is_leaf:
                self._add_chevron()

        self._layout.addStretch(1)

    def _add_chevron(self) -> None:
        chev = QLabel("›", self)
        chev.setObjectName("BreadcrumbChevron")
        chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._layout.addWidget(chev)
        self._segment_widgets.append(chev)

    def _apply_styles(self) -> None:
        t = self._tokens
        link_col = t.accent
        hover_bg = t.bg_hover
        muted_col = t.text_secondary
        text_col = t.text_primary

        if self._is_multiple:
            self._plain_lbl.setStyleSheet(
                f"color: {muted_col}; font-family: 'Segoe UI'; font-size: 9pt; background: transparent; border: none;"
            )
        else:
            self._plain_lbl.setStyleSheet(
                f"color: {text_col}; font-family: 'Segoe UI'; font-size: 9pt; background: transparent; border: none;"
            )

        self._overflow_btn.setStyleSheet(
            f"""
            QToolButton {{
                color: {muted_col};
                background: transparent;
                border: none;
                border-radius: 3px;
                margin: 0px;
                padding: 0px 3px 0px 0px;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 600;
            }}
            QToolButton:hover {{
                color: {link_col};
                background: {hover_bg};
            }}
            """
        )

        for idx, w in enumerate(self._segment_widgets):
            if isinstance(w, QToolButton):
                is_leaf = bool(w.property("is_leaf"))
                weight = "600" if is_leaf else "400"
                pad_left = "0px" if (idx == 0 and self._overflow_btn.isHidden()) else "2px"
                w.setStyleSheet(
                    f"""
                    QToolButton#BreadcrumbSegmentButton {{
                        color: {link_col};
                        background: transparent;
                        border: none;
                        border-radius: 3px;
                        margin: 0px;
                        padding: 1px 3px 1px {pad_left};
                        font-family: 'Segoe UI';
                        font-size: 9pt;
                        font-weight: {weight};
                    }}
                    QToolButton#BreadcrumbSegmentButton:hover {{
                        text-decoration: underline;
                        background: {hover_bg};
                    }}
                    """
                )
            elif isinstance(w, QLabel):
                w.setStyleSheet(
                    f"color: {muted_col}; font-family: 'Segoe UI'; font-size: 9pt; background: transparent; border: none;"
                )

    def _themed_menu_stylesheet(self) -> str:
        t = self._tokens
        return f"""
            QMenu {{
                background-color: {t.bg_elevated};
                color: {t.text_primary};
                border: 1px solid {t.border_subtle};
                padding: 4px;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }}
            QMenu::item {{
                padding: 5px 18px 5px 10px;
                border-radius: 3px;
            }}
            QMenu::item:selected {{
                background-color: {t.selection_bg};
                color: {t.selection_text};
            }}
            QMenu::separator {{
                height: 1px;
                background: {t.border_subtle};
                margin: 4px 6px;
            }}
        """

    def _build_overflow_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(self._themed_menu_stylesheet())
        start_idx = self._visible_segment_start_index()
        hidden = self._segments[:start_idx]
        folder_ico = make_wlpg_icon("folder", 14)
        for label, anc_path in hidden:
            in_cat = self._is_in_catalog(anc_path)
            if in_cat is False:
                act_text = f"{label} (Explorer)"
                tip = f"Open in File Explorer: {anc_path}"
            else:
                act_text = label
                tip = f"Show folder in Gallery: {anc_path}"
            act = menu.addAction(folder_ico, act_text)
            act.setToolTip(tip)
            act.setData(anc_path)
            act.triggered.connect(lambda _c=False, p=anc_path: self.folder_gallery_requested.emit(p))
        if hidden:
            menu.addSeparator()
        act_exp = menu.addAction(make_wlpg_icon("open_file_location", 14), "Open in File Explorer")
        act_exp.triggered.connect(lambda: self.folder_explorer_requested.emit(self._folder_path))
        return menu

    def _show_overflow_menu(self) -> None:
        if not self._segments:
            return
        menu = self._build_overflow_menu()
        menu.exec(self._overflow_btn.mapToGlobal(self._overflow_btn.rect().bottomLeft()))

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(self._themed_menu_stylesheet())
        act_gal = menu.addAction(make_wlpg_icon("go_to_folder", 14), "Open in Gallery")
        act_gal.triggered.connect(lambda: self.folder_gallery_requested.emit(self._folder_path))
        act_exp = menu.addAction(make_wlpg_icon("open_file_location", 14), "Open in File Explorer")
        act_exp.triggered.connect(lambda: self.folder_explorer_requested.emit(self._folder_path))
        menu.addSeparator()
        act_copy = menu.addAction(make_wlpg_icon("copy", 14), "Copy folder path")
        act_copy.triggered.connect(self._copy_folder_path)
        return menu

    def _copy_folder_path(self) -> None:
        if self._folder_path:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self._folder_path)

    def _show_context_menu(self, pos) -> None:
        if not self._folder_path or self._is_multiple:
            return
        menu = self._build_context_menu()
        menu.exec(self.mapToGlobal(pos))

    def event(self, ev: QEvent) -> bool:
        return super().event(ev)


def navigate_to_catalog_folder(mw, folder_path: str) -> None:
    """Navigates *mw* to Grid View filtered to *folder_path*, or opens Explorer if uncataloged."""
    clean = (folder_path or "").strip()
    if not clean:
        return
    target_norm = os.path.normcase(os.path.normpath(clean))
    matched_id: int | None = None
    for row in mw.catalog_repo.get_folders():
        row_path = str(row.get("path") or "").strip()
        if row_path and os.path.normcase(os.path.normpath(row_path)) == target_norm:
            matched_id = int(row["id"])
            break
    if matched_id is None:
        mw.open_folder_in_explorer(clean)
        return

    if mw.central_stack.currentWidget() != mw.grid_view:
        mw.show_grid_view()
    mw.left_nav_dock.clear_all_filters(emit_signal=False)
    mw._search_text = ""
    if hasattr(mw, "scope_bar"):
        mw.scope_bar.clear_search_input()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "search_input") and mw.ribbon.search_input is not None:
        mw.ribbon.search_input.clear()
    mw._active_map_media_ids = None
    mw._active_bbox = None
    mw._active_map_location_label = None
    mw._active_date_range = None
    mw._active_similar_seed_id = None
    mw._active_similar_order = None
    mw._favourites_only = False
    mw._stacks_only = False
    mw.left_nav_dock.select_folder(matched_id)
