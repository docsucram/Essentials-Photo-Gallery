"""
PhotoGallery 64 — Modern Duplicate & Burst Finder View & Dialog
Provides side-by-side visual comparison, color-coded quality metrics,
smart auto-selection rules, live progress & streaming discovery,
and safe reversible Recycle Bin cleanup.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Sequence

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSettings,
    QSize,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from src.ui.duplicate_finder_focus import DuplicateFocusStage
from src.ui.duplicate_finder_grid import DuplicateGridView, _GridThumbDecodeWorker
from src.ui.duplicate_finder_widgets import (
    DupGroupCluster,
    _FlowLayout,
    _ImageComparisonCard,
    _ScanScopePickerDialog,
    _WLPGSectionHeader,
)
from src.ui.theme_tokens import get_theme_tokens, menu_stylesheet, scrollbar_qss
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.duplicate_finder import (
    DuplicateDetectionEngine,
    DuplicateGroup,
    DuplicateMediaItem,
    auto_recommend_rules,
    merge_duplicate_metadata,
)
from src.db.repository import CatalogRepository, ThumbnailRepository


class _DuplicateScanWorker(QThread):
    """Background worker executing the duplicate detection engine."""

    progress = Signal(int, int, str)
    group_found = Signal(object)
    finished_scan = Signal(list)

    def __init__(
        self,
        engine: DuplicateDetectionEngine,
        media_records: Sequence[dict[str, Any]] | None = None,
        find_exact: bool = True,
        find_visual: bool = True,
        find_bursts: bool = True,
        similarity_threshold: float = 0.92,
        ignore_jpeg_metadata: bool = False,
        seed_media_id: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.media_records = media_records
        self.find_exact = find_exact
        self.find_visual = find_visual
        self.find_bursts = find_bursts
        self.similarity_threshold = similarity_threshold
        self.ignore_jpeg_metadata = bool(ignore_jpeg_metadata)
        self.seed_media_id = seed_media_id

    def cancel(self) -> None:
        """Signals engine to cancel processing cleanly."""
        self.engine.cancel()

    def run(self) -> None:
        def on_progress(cur: int, tot: int, msg: str) -> None:
            try:
                self.progress.emit(cur, tot, msg)
            except RuntimeError:
                pass

        def on_group_found(group: DuplicateGroup) -> None:
            try:
                self.group_found.emit(group)
            except RuntimeError:
                pass

        try:
            if self.seed_media_id is not None:
                grp = self.engine.find_similar_to_photo(
                    seed_media_id=self.seed_media_id,
                    similarity_threshold=self.similarity_threshold,
                    media_records=self.media_records,
                    progress_cb=on_progress,
                )
                groups = [grp] if grp is not None else []
                if grp is not None:
                    on_group_found(grp)
            else:
                groups = self.engine.find_all(
                    media_records=self.media_records,
                    find_exact=self.find_exact,
                    find_visual=self.find_visual,
                    find_bursts=self.find_bursts,
                    similarity_threshold=self.similarity_threshold,
                    ignore_jpeg_metadata=self.ignore_jpeg_metadata,
                    progress_cb=on_progress,
                    group_found_cb=on_group_found,
                )
            try:
                self.finished_scan.emit(groups)
            except RuntimeError:
                pass
        finally:
            try:
                repo = getattr(self.engine, "catalog_repo", None)
                db_eng = getattr(repo, "engine", None)
                if db_eng is not None and hasattr(db_eng, "close_thread_connections"):
                    db_eng.close_thread_connections()
                elif hasattr(self.engine, "close_thread_connections"):
                    self.engine.close_thread_connections()
            except Exception:
                pass


class DuplicateFinderView(QWidget):
    """
    Integrated Duplicate & Burst Finder View (embedded directly in central_stack).
    Features side-by-side visual comparison, real-time streaming results,
    clear progress feedback, and safe Recycle Bin cleanup.
    """

    back_to_gallery_requested = Signal()
    duplicates_cleaned = Signal(int, int)  # count, freed_bytes
    scan_state_changed = Signal(bool)  # is_scanning
    summary_state_changed = Signal(int)  # marked_for_removal_count
    find_similar_requested = Signal(int)  # media_id
    compare_group_requested = Signal(object)  # list[int] media_ids
    zoom_changed = Signal(int)  # card_width
    card_size_changed = Signal(int)  # card_width
    media_selected = Signal(int)  # media_id
    scope_label_changed = Signal(str)  # short active scope label
    view_mode_changed = Signal(str)  # 'focus' | 'all'

    MIN_CARD_SIZE = 180
    MAX_CARD_SIZE = 380
    DEFAULT_CARD_SIZE = 240

    _DEFAULT_BANNER_TEXT = (
        "ℹ Tip: The sharpest/highest-resolution copy in each group is automatically marked Keep. "
        "Click any group's Compare button for 2-Up / 3-Up / Quad light-table inspection."
    )

    def __init__(
        self,
        engine: Any = None,
        parent: QWidget | None = None,
        current_records: Sequence[dict[str, Any]] | None = None,
        is_dark: bool = False,
        theme_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.catalog_repo = CatalogRepository(engine) if engine else None
        self.thumb_repo = ThumbnailRepository(engine) if engine else None
        self.current_records = current_records
        self._theme_name: str = theme_name or ("dark" if is_dark else "wlpg_aero")
        self._applied_theme_name: str | None = None
        self.is_dark = get_theme_tokens(self._theme_name, is_dark=is_dark).is_dark
        self._applied_dark_mode: bool | None = None
        self._scope_signature: Any = None
        self.groups: list[DuplicateGroup] = []
        self.active_group: DuplicateGroup | None = None
        self._group_thumb_cache: dict[int, QPixmap] = {}
        self._scan_worker: _DuplicateScanWorker | None = None
        self._detection_engine: DuplicateDetectionEngine | None = None
        self._scan_generation: int = 0
        self._use_ribbon_mode: bool = False
        self._similarity_threshold: float = 0.96
        self._metadata_mode: str = str(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_metadata_mode", "ask") or "ask"
        )
        if self._metadata_mode not in ("ask", "always", "never"):
            self._metadata_mode = "ask"
        self._merge_metadata_on_clean: bool = (
            self._metadata_mode == "always"
            or (
                self._metadata_mode == "ask"
                and bool(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_merge_metadata", True, type=bool))
            )
        )
        self._banner_dismissed: bool = True
        self._seed_media_id: int | None = None
        self._seed_filename: str = ""
        self._selected_media_id: int | None = None
        self._feed_visible_groups: list[DuplicateGroup] = []
        self._feed_loaded_count: int = 0
        self._flat_flow_container: QWidget | None = None
        self._flat_flow_layout: _FlowLayout | None = None
        self._feed_active_flow_container: QWidget | None = None
        self._feed_active_flow_layout: _FlowLayout | None = None
        saved_mode = str(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_view_mode", "focus") or "focus")
        self._view_mode: str = saved_mode if saved_mode in ("focus", "all") else "focus"
        try:
            saved_sz = int(
                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_card_size", self.DEFAULT_CARD_SIZE, type=int)
            )
        except Exception:
            saved_sz = self.DEFAULT_CARD_SIZE
        self._card_size: int = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, saved_sz))
        self._feed_dirty: bool = True
        self._focus_stream_timer = QTimer(self)
        self._focus_stream_timer.setSingleShot(True)
        self._focus_stream_timer.setInterval(150)
        self._focus_stream_timer.timeout.connect(self._sync_focus_stage_from_groups)
        self._grid_stream_timer = QTimer(self)
        self._grid_stream_timer.setSingleShot(True)
        self._grid_stream_timer.setInterval(350)
        self._grid_stream_timer.timeout.connect(self._refresh_grid_stream)
        self._filter_debounce_timer = QTimer(self)
        self._filter_debounce_timer.setSingleShot(True)
        self._filter_debounce_timer.setInterval(150)
        self._filter_debounce_timer.timeout.connect(self._populate_groups_list)
        self._init_ui()
        self.apply_theme_mode(self._theme_name)

    def ensure_workspace_visible(self) -> None:
        """Ensure the workspace stack shows results immediately upon re-entering Duplicate Finder."""
        if not hasattr(self, "workspace_stack"):
            return
        if self.groups:
            if self._view_mode == "focus" and hasattr(self, "focus_stage"):
                self.workspace_stack.setCurrentWidget(self.focus_stage)
            else:
                self.workspace_stack.setCurrentWidget(self.cards_scroll)
        elif hasattr(self, "empty_state_widget"):
            self.workspace_stack.setCurrentWidget(self.empty_state_widget)

    def set_media_records(
        self,
        records: Sequence[dict[str, Any]] | None,
        selected_records: Sequence[dict[str, Any]] | None = None,
        current_folder: str | None = None,
    ) -> None:
        """Updates available records for current filter scanning."""
        self.current_records = records
        self.selected_records = selected_records
        sig = (
            len(records) if records is not None else -1,
            len(selected_records) if selected_records is not None else 0,
            current_folder or "",
        )
        if sig != self._scope_signature:
            self._scope_signature = sig
            self.cmb_scope.clear()
            self.cmb_scope.addItem("All Photos in Catalog", "all")
            if self.selected_records and len(self.selected_records) > 1:
                self.cmb_scope.addItem(f"Selected Photos ({len(self.selected_records)} photos)", "selected")
            if current_folder:
                folder_name = Path(current_folder).name or current_folder
                self.cmb_scope.addItem(f"Folder: {folder_name}", {"type": "folder", "path": current_folder})
            if self.current_records:
                self.cmb_scope.addItem(f"Current Filter ({len(self.current_records)} photos)", "filtered")
        if hasattr(self, "cmb_scope"):
            self._update_scope_toggle_label()
        if not self.groups:
            self._show_empty_state(post_scan=False)
        else:
            self.ensure_workspace_visible()

    def set_dark_mode(self, is_dark: bool) -> None:
        self.apply_theme_mode("dark" if bool(is_dark) else "wlpg_aero")

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        if self._applied_theme_name == tok.name:
            return
        self._applied_theme_name = tok.name
        self._theme_name = tok.name
        self._applied_dark_mode = tok.is_dark
        self.is_dark = tok.is_dark
        sb_css = scrollbar_qss(theme_name=tok.name)

        self.setStyleSheet(
            f"""
            DuplicateFinderView {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; font-family: 'Segoe UI'; }}
            QLabel {{ color: {tok.text_primary}; }}
            QSplitter::handle {{ background-color: {tok.border_subtle}; width: 1px; }}
            QWidget#DupScopePane {{ background-color: {tok.bg_card}; border-right: 1px solid {tok.border_subtle}; }}
            QListWidget {{ background-color: {tok.bg_card}; border: none; color: {tok.text_primary}; }}
            QListWidget::item:selected {{ background-color: {tok.selection_bg}; border: 1px solid {tok.accent}; color: {tok.selection_text}; }}
            QTreeWidget {{ background-color: transparent; border: none; color: {tok.text_primary}; }}
            QTreeWidget::item {{ padding: 3px 4px; min-height: 20px; }}
            QTreeWidget::item:selected {{ background-color: {tok.selection_bg}; color: {tok.selection_text}; border-radius: {tok.radius_sm}px; }}
            QScrollArea {{ background-color: {tok.bg_surface}; border: none; }}
            QComboBox, QLineEdit {{ background-color: {tok.bg_input}; border: 1px solid {tok.border_subtle}; color: {tok.text_primary}; border-radius: {tok.radius_sm}px; padding: 2px 6px; }}
            QComboBox:focus, QLineEdit:focus {{ border-color: {tok.accent}; }}
            QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; color: {tok.text_primary}; border-radius: {tok.radius_sm}px; padding: 4px 10px; }}
            QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}
            QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}
            QPushButton#BackBtn {{ background-color: {tok.bg_hover}; border: 1px solid {tok.accent}; color: {tok.accent}; font-weight: bold; }}
            QPushButton#BackBtn:hover {{ background-color: {tok.accent}; color: {tok.text_on_accent}; }}
            QPushButton#PrimaryBtn {{ background-color: {tok.accent}; border-color: {tok.accent}; color: {tok.text_on_accent}; font-weight: bold; }}
            QPushButton#PrimaryBtn:hover {{ background-color: {tok.accent_hover}; }}
            QPushButton#PrimaryBtn:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}
            QPushButton#StopBtn {{ background-color: {tok.danger}; border: 1px solid {tok.danger}; color: #FFFFFF; font-weight: bold; }}
            QPushButton#StopBtn:hover {{ background-color: {tok.danger_hover}; }}
            QPushButton#DeleteBtn {{ background-color: {tok.danger}; border-color: {tok.danger}; color: #FFFFFF; font-weight: bold; }}
            QPushButton#DeleteBtn:hover {{ background-color: {tok.danger_hover}; }}
            QPushButton#DeleteBtn:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}
            {sb_css}
            """
        )

        if hasattr(self, "grid_stage"):
            self.grid_stage.apply_theme_mode(self._theme_name)
        if hasattr(self, "empty_state_widget"):
            self.empty_state_widget.setObjectName(self.empty_state_widget.objectName() or 'DuplicateFinderDialog_empty_state_widget')
            self.empty_state_widget.setStyleSheet("QWidget#" + self.empty_state_widget.objectName() + " { " + (f"background-color: {tok.bg_surface}; border: none;") + " }")
        if hasattr(self, "empty_card"):
            self.empty_card.setStyleSheet(
                f"QFrame#DupEmptyCard {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 12px; }}"
            )
        if hasattr(self, "lbl_empty_title"):
            self.lbl_empty_title.setStyleSheet(
                f"color: {tok.text_primary}; font-family: 'Segoe UI', sans-serif; font-size: 13pt; font-weight: 700; border: none; background: transparent;"
            )
        if hasattr(self, "lbl_empty_scope"):
            self.lbl_empty_scope.setStyleSheet(
                f"color: {tok.accent}; font-family: 'Segoe UI', sans-serif; font-size: 9pt; font-weight: 600; border: none; background: transparent;"
            )
        if hasattr(self, "btn_empty_change_scope"):
            self.btn_empty_change_scope.setStyleSheet(
                f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; color: {tok.text_primary}; "
                f"border-radius: {tok.radius_sm}px; padding: 6px 16px; font-weight: 600; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            )
        if hasattr(self, "btn_empty_scan_action"):
            self.btn_empty_scan_action.setStyleSheet(
                f"QPushButton {{ background-color: {tok.accent}; border: 1px solid {tok.accent}; color: {tok.text_on_accent}; "
                f"border-radius: {tok.radius_sm}px; padding: 6px 18px; font-weight: 700; }}"
                f"QPushButton:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
            )
        if hasattr(self, "lbl_empty_subtitle"):
            self.lbl_empty_subtitle.setStyleSheet(
                f"color: {tok.text_secondary}; font-family: 'Segoe UI', sans-serif; font-size: 9.5pt; border: none; background: transparent;"
            )
        if hasattr(self, "lbl_filter_prefix"):
            self.lbl_filter_prefix.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")
        if hasattr(self, "lbl_summary"):
            self.lbl_summary.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")
        if hasattr(self, "scan_progress_bar"):
            self.scan_progress_bar.setStyleSheet(
                f"QProgressBar {{ background-color: {tok.bg_card}; border: none; border-radius: 3px; }}"
                f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
            )
        if hasattr(self, "lbl_scan_status"):
            self.lbl_scan_status.setStyleSheet(f"color: {tok.text_secondary}; background: transparent; border: none;")

        if hasattr(self, "btn_scan"):
            self.btn_scan.setStyleSheet(
                f"QPushButton {{ background-color: {tok.accent}; border: 1px solid {tok.accent}; color: {tok.text_on_accent}; font-weight: bold; border-radius: {tok.radius_sm}px; padding: 4px 12px; }}"
                f"QPushButton:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
                f"QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}"
            )
        if hasattr(self, "btn_stop"):
            self.btn_stop.setStyleSheet(
                f"QPushButton {{ background-color: {tok.danger}; border: 1px solid {tok.danger}; color: #FFFFFF; font-weight: bold; border-radius: {tok.radius_sm}px; padding: 4px 12px; }}"
                f"QPushButton:hover {{ background-color: {tok.danger_hover}; border-color: {tok.danger_hover}; }}"
            )
        if hasattr(self, "btn_delete"):
            self.btn_delete.setStyleSheet(
                f"QPushButton {{ background-color: {tok.danger}; border: 1px solid {tok.danger}; color: #FFFFFF; font-weight: bold; border-radius: {tok.radius_sm}px; padding: 4px 12px; }}"
                f"QPushButton:hover {{ background-color: {tok.danger_hover}; }}"
                f"QPushButton:disabled {{ background-color: {tok.bg_surface}; border-color: {tok.border_subtle}; color: {tok.text_secondary}; }}"
            )

        if hasattr(self, "info_banner"):
            b_bg = tok.banner_info_bg or tok.bg_card
            b_bd = tok.banner_info_border or tok.border_subtle
            b_fg = tok.banner_info_text or tok.text_primary
            self.info_banner.setStyleSheet(
                f"QFrame#DupInfoBanner {{ background-color: {b_bg}; border: 1px solid {b_bd}; border-radius: {tok.radius_md}px; }}"
            )
            self.lbl_banner_text.setStyleSheet(f"color: {b_fg}; background: transparent; border: none;")
            self.btn_dismiss_banner.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {b_fg}; font-weight: bold; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-radius: {tok.radius_sm}px; }}"
            )

        pill_css = (
            f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; color: {tok.text_primary}; "
            f"border-radius: 13px; padding: 3px 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            f"QPushButton:checked {{ background-color: {tok.accent}; border-color: {tok.accent}; color: {tok.text_on_accent}; }}"
        )
        for attr in ("btn_filter_all", "btn_filter_exact", "btn_filter_visual", "btn_filter_burst", "btn_filter_similar"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setStyleSheet(pill_css)
        if hasattr(self, "btn_scope_toggle"):
            self.btn_scope_toggle.setStyleSheet(
                f"QPushButton {{ background-color: {tok.bg_elevated}; border: 1px solid {tok.border_subtle}; color: {tok.text_primary}; "
                f"border-radius: {tok.radius_sm}px; padding: 3px 10px; font-weight: 600; }}"
                f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            )
        if hasattr(self, "mode_switcher_frame"):
            self.mode_switcher_frame.setStyleSheet(
                f"QFrame#DupModeSwitcher {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; "
                f"border-radius: 6px; padding: 1px; }}"
            )
        seg_css = (
            f"QPushButton {{ background: transparent; border: none; color: {tok.text_secondary}; "
            f"border-radius: 4px; padding: 2px 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ color: {tok.text_primary}; }}"
            f"QPushButton:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; }}"
        )
        for btn_m in (getattr(self, "btn_mode_focus", None), getattr(self, "btn_mode_all", None)):
            if btn_m is not None:
                btn_m.setStyleSheet(seg_css)
        if hasattr(self, "focus_stage"):
            self.focus_stage.apply_theme_mode(tok.name)

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 10, 14, 12)
        main_layout.setSpacing(8)

        # ---------------------------------------------------------------------
        # Top Header Bar (Back button, Title, Scan options)
        # ---------------------------------------------------------------------
        self.top_bar = QFrame(self)
        top_bar = self.top_bar
        top_bar.setObjectName(top_bar.objectName() or 'DuplicateFinderDialog_top_bar')
        top_bar.setStyleSheet("QWidget#" + top_bar.objectName() + " { " + ("background: transparent;") + " }")
        top_layout = QVBoxLayout(top_bar)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(10)

        # Back to Gallery Button
        self.btn_back = QPushButton("← Back to Gallery (Esc)", top_bar)
        self.btn_back.setObjectName("BackBtn")
        self.btn_back.setFixedHeight(30)
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.setToolTip("Return to the photo gallery grid view (Esc)")
        self.btn_back.clicked.connect(self.back_to_gallery_requested.emit)
        row1.addWidget(self.btn_back)

        # Title & Subtitle
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        lbl_title = QLabel("Find Duplicates & Burst Sequences", top_bar)
        lbl_title.setFont(QFont("Segoe UI", 12, QFont.Bold))
        lbl_sub = QLabel("Identify exact byte duplicates, visual re-compressions, and rapid burst sequences to safely clean up disk space.", top_bar)
        lbl_sub.setFont(QFont("Segoe UI", 8.5))
        lbl_sub.setStyleSheet("color: #64748B;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        row1.addLayout(title_box, 1)

        # Scope selector
        self.cmb_scope = QComboBox(top_bar)
        self.cmb_scope.addItem("All Photos in Catalog", "all")
        self.cmb_scope.setFixedHeight(28)
        self.cmb_scope.setMinimumWidth(180)
        self.cmb_scope.currentIndexChanged.connect(lambda _idx: self._update_scope_toggle_label())
        row1.addWidget(self.cmb_scope)

        self.btn_browse_folder = QPushButton("📁 Folder...", top_bar)
        self.btn_browse_folder.setFixedHeight(28)
        self.btn_browse_folder.setCursor(Qt.PointingHandCursor)
        self.btn_browse_folder.setToolTip("Constrain duplicate search to a specific folder")
        self.btn_browse_folder.clicked.connect(self._on_choose_folder_clicked)
        row1.addWidget(self.btn_browse_folder)

        # Scan buttons
        self.btn_scan = QPushButton("Scan Now", top_bar)
        self.btn_scan.setObjectName("PrimaryBtn")
        self.btn_scan.setFixedHeight(28)
        self.btn_scan.setCursor(Qt.PointingHandCursor)
        self.btn_scan.clicked.connect(self.start_scan)
        row1.addWidget(self.btn_scan)

        self.btn_stop = QPushButton("Stop Scan", top_bar)
        self.btn_stop.setObjectName("StopBtn")
        self.btn_stop.setFixedHeight(28)
        self.btn_stop.setCursor(Qt.PointingHandCursor)
        self.btn_stop.setVisible(False)
        self.btn_stop.clicked.connect(lambda: self.stop_scan(refresh=True))
        row1.addWidget(self.btn_stop)

        top_layout.addLayout(row1)

        # Scan Filters & Progress strip
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(12)

        self.chk_exact = QCheckBox("Exact byte copies (100%)", top_bar)
        self.chk_exact.setChecked(True)
        self.chk_ignore_jpeg_meta = QCheckBox("Ignore JPEG metadata", top_bar)
        self.chk_ignore_jpeg_meta.setToolTip(
            "Match JPEGs whose image data is identical even when EXIF, XMP, IPTC, or comments differ.\n"
            "Motion Photo and Ultra HDR trailers are still distinguished."
        )
        from src.ui.app_state_helper import get_app_settings as _get_app_settings
        _ignore_meta = bool(_get_app_settings().value("ui/dup_ignore_jpeg_metadata", False, type=bool))
        self.chk_ignore_jpeg_meta.setChecked(_ignore_meta)
        self.chk_ignore_jpeg_meta.toggled.connect(
            lambda c: _get_app_settings().setValue("ui/dup_ignore_jpeg_metadata", bool(c))
        )
        self.chk_exact.toggled.connect(self.chk_ignore_jpeg_meta.setEnabled)
        self.chk_bursts = QCheckBox("Burst sequences (≤3s)", top_bar)
        self.chk_bursts.setChecked(False)
        self.chk_visual = QCheckBox("Visual matches (re-saved / resized)", top_bar)
        self.chk_visual.setChecked(True)
        row2.addWidget(self.chk_exact)
        row2.addWidget(self.chk_ignore_jpeg_meta)
        row2.addWidget(self.chk_bursts)
        row2.addWidget(self.chk_visual)
        row2.addStretch(1)

        top_layout.addLayout(row2)
        main_layout.addWidget(top_bar)

        # Progress Strip (remains visible even when top_bar is hidden in Ribbon mode)
        progress_strip = QHBoxLayout()
        progress_strip.setContentsMargins(0, 0, 0, 0)
        progress_strip.setSpacing(8)
        self.scan_progress_bar = QProgressBar(self)
        self.scan_progress_bar.setFixedHeight(6)
        self.scan_progress_bar.setRange(0, 100)
        self.scan_progress_bar.setValue(0)
        self.scan_progress_bar.setTextVisible(False)
        self.scan_progress_bar.setFixedWidth(220)
        self.scan_progress_bar.setVisible(False)
        progress_strip.addWidget(self.scan_progress_bar)

        self.lbl_scan_status = QLabel(self)
        self.lbl_scan_status.setFont(QFont("Segoe UI", 8.5))
        self.lbl_scan_status.setVisible(False)
        progress_strip.addWidget(self.lbl_scan_status, 1)
        main_layout.addLayout(progress_strip)

        # WLPG Soft-Yellow Workflow / Context Banner (dismissible)
        self.info_banner = QFrame(self)
        self.info_banner.setObjectName("DupInfoBanner")
        banner_row = QHBoxLayout(self.info_banner)
        banner_row.setContentsMargins(10, 6, 8, 6)
        banner_row.setSpacing(8)
        self.lbl_banner_text = QLabel(self._DEFAULT_BANNER_TEXT, self.info_banner)
        self.lbl_banner_text.setFont(QFont("Segoe UI", 8.5))
        self.lbl_banner_text.setWordWrap(True)
        banner_row.addWidget(self.lbl_banner_text, 1)

        self.btn_dismiss_banner = QPushButton("✕", self.info_banner)
        self.btn_dismiss_banner.setFixedSize(20, 20)
        self.btn_dismiss_banner.setCursor(Qt.PointingHandCursor)
        self.btn_dismiss_banner.setToolTip("Dismiss tip")
        self.btn_dismiss_banner.clicked.connect(self._dismiss_info_banner)
        banner_row.addWidget(self.btn_dismiss_banner)
        self.info_banner.setVisible(False)
        main_layout.addWidget(self.info_banner)

        # ---------------------------------------------------------------------
        # --- Workspace (Comparison Stage & Filter Strip) ---
        right_widget = QWidget(self)
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        # Single-line Filter Pills + Scope Dropdown (non-ribbon) + Mode Switcher (non-ribbon) + Search
        pill_row = QHBoxLayout()
        pill_row.setContentsMargins(0, 0, 0, 0)
        pill_row.setSpacing(6)

        self.btn_scope_toggle = QPushButton("Scope: All Photos ▾", right_widget)
        self.btn_scope_toggle.setFixedHeight(26)
        self.btn_scope_toggle.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        self.btn_scope_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_scope_toggle.setToolTip("Choose which photos, folders, or albums to scan")
        self.btn_scope_toggle.clicked.connect(lambda: self._open_scope_dropdown_menu(self.btn_scope_toggle))
        pill_row.addWidget(self.btn_scope_toggle)
        self._update_scope_toggle_label()

        self.lbl_filter_prefix = QLabel("Filter:", right_widget)
        self.lbl_filter_prefix.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
        pill_row.addWidget(self.lbl_filter_prefix)
        self.btn_filter_all = QPushButton("All (0)", right_widget)
        self.btn_filter_all.setToolTip("Show all detected groups (Exact Copies, Visually Similar Pairs, and Burst Sequences)")
        self.btn_filter_exact = QPushButton("Exact (0)", right_widget)
        self.btn_filter_exact.setToolTip("Exact Copies (100%) — bit-identical files with matching file size and SHA-256 hash")
        self.btn_filter_visual = QPushButton("Visual (0)", right_widget)
        self.btn_filter_visual.setToolTip("Visually Similar Pairs — resized, re-compressed, or slightly cropped photos that look alike")
        self.btn_filter_burst = QPushButton("Bursts (0)", right_widget)
        self.btn_filter_burst.setToolTip("Burst Sequences — rapid-fire shots captured within 3 seconds of each other")
        self.btn_filter_similar = QPushButton("Similar to Photo (0)", right_widget)
        self.btn_filter_similar.setToolTip("Photos visually similar to your chosen reference photo")
        self.btn_filter_similar.setVisible(False)
        for b in (
            self.btn_filter_all,
            self.btn_filter_exact,
            self.btn_filter_visual,
            self.btn_filter_burst,
            self.btn_filter_similar,
        ):
            b.setCheckable(True)
            b.setMinimumWidth(78)
            b.setFixedHeight(26)
            b.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(self._on_type_filter_changed)
            pill_row.addWidget(b)
        self.btn_filter_all.setChecked(True)
        pill_row.addStretch(1)

        # Segmented View Mode Switcher (shown only when Ribbon mode is inactive)
        self.mode_switcher_frame = QFrame(right_widget)
        self.mode_switcher_frame.setObjectName("DupModeSwitcher")
        self.mode_switcher_frame.setFixedHeight(26)
        ms_lay = QHBoxLayout(self.mode_switcher_frame)
        ms_lay.setContentsMargins(2, 2, 2, 2)
        ms_lay.setSpacing(2)

        self.btn_mode_focus = QPushButton("Side-by-Side", self.mode_switcher_frame)
        self.btn_mode_focus.setCheckable(True)
        self.btn_mode_focus.setFixedHeight(20)
        self.btn_mode_focus.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.btn_mode_focus.setCursor(Qt.PointingHandCursor)
        self.btn_mode_focus.setChecked(self._view_mode == "focus")
        self.btn_mode_focus.clicked.connect(lambda: self.set_view_mode("focus"))
        ms_lay.addWidget(self.btn_mode_focus)

        self.btn_mode_all = QPushButton("Grid", self.mode_switcher_frame)
        self.btn_mode_all.setCheckable(True)
        self.btn_mode_all.setFixedHeight(20)
        self.btn_mode_all.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.btn_mode_all.setCursor(Qt.PointingHandCursor)
        self.btn_mode_all.setChecked(self._view_mode == "all")
        self.btn_mode_all.clicked.connect(lambda: self.set_view_mode("all"))
        ms_lay.addWidget(self.btn_mode_all)

        pill_row.addWidget(self.mode_switcher_frame)

        self.txt_group_filter = QLineEdit(right_widget)
        self.txt_group_filter.setPlaceholderText("Filter by filename or folder…")
        self.txt_group_filter.setClearButtonEnabled(True)
        self.txt_group_filter.setFixedHeight(26)
        self.txt_group_filter.setFixedWidth(220)
        self.txt_group_filter.setToolTip("Show groups where at least one photo's filename or folder contains this text")
        self.txt_group_filter.textChanged.connect(lambda _t: self._filter_debounce_timer.start())
        pill_row.addWidget(self.txt_group_filter)

        self.lbl_sort_groups = QLabel("Sort:", right_widget)
        self.lbl_sort_groups.setFont(QFont("Segoe UI", 8.5))
        pill_row.addWidget(self.lbl_sort_groups)
        self.cmb_sort_groups = QComboBox(right_widget)
        for s_lbl, s_key in (
            ("Recoverable Space", "reclaimable"),
            ("Similarity %", "similarity"),
            ("Photo Count", "count"),
            ("Newest Date", "date_desc"),
            ("Oldest Date", "date_asc"),
            ("Folder (A–Z)", "folder"),
        ):
            self.cmb_sort_groups.addItem(s_lbl, s_key)
        self.cmb_sort_groups.setFixedHeight(26)
        self.cmb_sort_groups.currentIndexChanged.connect(lambda _idx: self._populate_groups_list())
        pill_row.addWidget(self.cmb_sort_groups)

        self.lbl_group_by = QLabel("Group:", right_widget)
        self.lbl_group_by.setFont(QFont("Segoe UI", 8.5))
        pill_row.addWidget(self.lbl_group_by)
        self.cmb_group_by = QComboBox(right_widget)
        for g_lbl, g_key in (
            ("None", "none"),
            ("Match Type", "match_type"),
            ("Folder", "folder"),
            ("Date (Month)", "month"),
        ):
            self.cmb_group_by.addItem(g_lbl, g_key)
        self.cmb_group_by.setFixedHeight(26)
        self.cmb_group_by.currentIndexChanged.connect(lambda _idx: self._populate_groups_list())
        pill_row.addWidget(self.cmb_group_by)

        right_layout.addLayout(pill_row)

        # Workspace Header Strip
        ws_header = QHBoxLayout()
        self.lbl_group_title = QLabel("Select a duplicate group to compare", right_widget)
        self.lbl_group_title.setFont(QFont("Segoe UI", 11, QFont.Bold))
        ws_header.addWidget(self.lbl_group_title, 1)

        # Controls widget (hidden when Ribbon mode is active)
        self.ws_controls_widget = QWidget(right_widget)
        ws_ctrl_layout = QHBoxLayout(self.ws_controls_widget)
        ws_ctrl_layout.setContentsMargins(0, 0, 0, 0)
        ws_ctrl_layout.setSpacing(6)

        lbl_rule = QLabel("Auto-Select Rule:", self.ws_controls_widget)
        lbl_rule.setFont(QFont("Segoe UI", 9))
        ws_ctrl_layout.addWidget(lbl_rule)

        self.cmb_rule = QComboBox(self.ws_controls_widget)
        self.cmb_rule.addItems([
            "Keep Highest Resolution",
            "Keep Largest File Size",
            "Keep Oldest Date Taken",
            "Keep Most Metadata",
            "Keep Best Sharpness",
            "Keep Original Filename",
            "Keep Preferred Folder Priority",
        ])
        self.cmb_rule.setFixedHeight(26)
        self.cmb_rule.currentIndexChanged.connect(self._on_rule_changed)
        ws_ctrl_layout.addWidget(self.cmb_rule)

        self.txt_preferred_folder = QLineEdit(self.ws_controls_widget)
        self.txt_preferred_folder.setPlaceholderText("Preferred folder(s), ; separated...")
        self.txt_preferred_folder.setFixedWidth(180)
        self.txt_preferred_folder.setFixedHeight(26)
        self.txt_preferred_folder.setVisible(False)
        ws_ctrl_layout.addWidget(self.txt_preferred_folder)

        self.btn_browse_pref_folder = QPushButton("...", self.ws_controls_widget)
        self.btn_browse_pref_folder.setFixedSize(26, 26)
        self.btn_browse_pref_folder.setToolTip("Choose preferred keep folder")
        self.btn_browse_pref_folder.setVisible(False)
        self.btn_browse_pref_folder.clicked.connect(self._browse_preferred_folder)
        ws_ctrl_layout.addWidget(self.btn_browse_pref_folder)

        btn_apply_all = QPushButton("Apply to All Groups", self.ws_controls_widget)
        btn_apply_all.setFixedHeight(26)
        btn_apply_all.setCursor(Qt.PointingHandCursor)
        btn_apply_all.clicked.connect(self._apply_rule_to_all_groups)
        ws_ctrl_layout.addWidget(btn_apply_all)

        ws_ctrl_layout.addSpacing(10)

        lbl_zoom = QLabel("Zoom:", self.ws_controls_widget)
        lbl_zoom.setFont(QFont("Segoe UI", 9))
        ws_ctrl_layout.addWidget(lbl_zoom)

        self.btn_zoom_out = QPushButton("−", self.ws_controls_widget)
        self.btn_zoom_out.setFixedSize(26, 26)
        self.btn_zoom_out.setToolTip("Zoom out preview images (Ctrl -)")
        self.btn_zoom_out.setCursor(Qt.PointingHandCursor)
        self.btn_zoom_out.clicked.connect(self._zoom_out)
        ws_ctrl_layout.addWidget(self.btn_zoom_out)

        self.slider_zoom = QSlider(Qt.Horizontal, self.ws_controls_widget)
        self.slider_zoom.setCursor(Qt.PointingHandCursor)
        self.slider_zoom.setRange(self.MIN_CARD_SIZE, self.MAX_CARD_SIZE)
        self.slider_zoom.setValue(self._card_size)
        self.slider_zoom.setFixedWidth(90)
        self.slider_zoom.setToolTip("Drag to zoom comparison previews")
        self.slider_zoom.valueChanged.connect(self._on_zoom_slider_changed)
        ws_ctrl_layout.addWidget(self.slider_zoom)

        self.btn_zoom_in = QPushButton("+", self.ws_controls_widget)
        self.btn_zoom_in.setFixedSize(26, 26)
        self.btn_zoom_in.setToolTip("Zoom in preview images (Ctrl +)")
        self.btn_zoom_in.setCursor(Qt.PointingHandCursor)
        self.btn_zoom_in.clicked.connect(self._zoom_in)
        ws_ctrl_layout.addWidget(self.btn_zoom_in)

        self.lbl_zoom_val = QLabel(f"{int((self._card_size / self.DEFAULT_CARD_SIZE) * 100)}%", self.ws_controls_widget)
        self.lbl_zoom_val.setFont(QFont("Segoe UI", 8.5))
        self.lbl_zoom_val.setFixedWidth(38)
        ws_ctrl_layout.addWidget(self.lbl_zoom_val)

        ws_header.addWidget(self.ws_controls_widget)
        right_layout.addLayout(ws_header)

        # Workspace Stack: Card Grid vs 2-Up Synchronized Loupe
        self.workspace_stack = QStackedWidget(right_widget)

        # Virtualized Grid View for All Groups
        self.grid_stage = DuplicateGridView(
            thumb_repo=self.thumb_repo,
            theme_name=self._theme_name,
            card_width=self._card_size,
            parent=self.workspace_stack,
        )
        self.cards_scroll = self.grid_stage
        self.grid_stage.toggled_keep.connect(self._on_focus_card_toggled_keep)
        self.grid_stage.recycle_single_requested.connect(self._recycle_single_item)
        self.grid_stage.recycle_group_requested.connect(self._recycle_group_marked)
        self.grid_stage.recycle_section_requested.connect(self._recycle_section_marked)
        self.grid_stage.compare_group_requested.connect(self.compare_group_requested.emit)
        self.grid_stage.find_similar_requested.connect(self.find_similar_requested.emit)
        self.grid_stage.media_selected.connect(self._on_card_selected)
        self.grid_stage.background_context_menu_requested.connect(self._on_workspace_global_context_menu)
        self.grid_stage.zoom_delta_requested.connect(
            lambda d: self._zoom_in() if d > 0 else self._zoom_out()
        )
        self._group_sections: dict[str, QFrame] = {}
        self.workspace_stack.addWidget(self.grid_stage)

        self.focus_stage = DuplicateFocusStage(
            thumb_repo=self.thumb_repo,
            theme_name=self._theme_name,
            card_width=self._card_size,
            parent=self.workspace_stack,
        )
        self.focus_stage.toggled_keep.connect(self._on_focus_card_toggled_keep)
        self.focus_stage.recycle_single_requested.connect(self._recycle_single_item)
        self.focus_stage.recycle_group_requested.connect(self._recycle_group_marked)
        self.focus_stage.recycle_all_requested.connect(lambda: self._move_marked_to_recycle_bin(visible_only=True))
        self.focus_stage.unmark_all_requested.connect(self.unmark_all)
        self.focus_stage.unmark_group_requested.connect(self._on_focus_unmark_group)
        self.focus_stage.compare_group_requested.connect(self.compare_group_requested.emit)
        self.focus_stage.find_similar_requested.connect(self.find_similar_requested.emit)
        self.focus_stage.media_selected.connect(self._on_card_selected)
        self.focus_stage.active_group_changed.connect(self._on_focus_active_group_changed)
        self.workspace_stack.addWidget(self.focus_stage)

        # Clean Welcoming Empty State Card
        self.empty_state_widget = QWidget(self.workspace_stack)
        es_lay = QVBoxLayout(self.empty_state_widget)
        es_lay.setContentsMargins(24, 24, 24, 24)
        es_lay.setAlignment(Qt.AlignCenter)

        self.empty_card = QFrame(self.empty_state_widget)
        self.empty_card.setObjectName("DupEmptyCard")
        self.empty_card.setMaximumWidth(440)
        ec_lay = QVBoxLayout(self.empty_card)
        ec_lay.setContentsMargins(28, 24, 28, 24)
        ec_lay.setSpacing(10)
        ec_lay.setAlignment(Qt.AlignCenter)

        self.lbl_empty_title = QLabel("Find Duplicates & Bursts", self.empty_card)
        self.lbl_empty_title.setAlignment(Qt.AlignCenter)
        ec_lay.addWidget(self.lbl_empty_title)

        self.lbl_empty_scope = QLabel("Scope: All Photos in Catalog", self.empty_card)
        self.lbl_empty_scope.setAlignment(Qt.AlignCenter)
        ec_lay.addWidget(self.lbl_empty_scope)

        self.lbl_empty_subtitle = QLabel(
            "Detect exact copies, visually similar shots, and rapid burst sequences.",
            self.empty_card,
        )
        self.lbl_empty_subtitle.setAlignment(Qt.AlignCenter)
        self.lbl_empty_subtitle.setWordWrap(True)
        ec_lay.addWidget(self.lbl_empty_subtitle)

        ec_btns = QHBoxLayout()
        ec_btns.setSpacing(10)
        ec_btns.setAlignment(Qt.AlignCenter)
        self.btn_empty_change_scope = QPushButton("Change Scope…", self.empty_card)
        self.btn_empty_change_scope.setCursor(Qt.PointingHandCursor)
        self.btn_empty_change_scope.clicked.connect(lambda: self._open_scope_dropdown_menu(self.btn_empty_change_scope))
        self.btn_empty_scan_action = QPushButton("Scan Now", self.empty_card)
        self.btn_empty_scan_action.setCursor(Qt.PointingHandCursor)
        self.btn_empty_scan_action.clicked.connect(self._on_empty_state_action_clicked)
        ec_btns.addWidget(self.btn_empty_change_scope)
        ec_btns.addWidget(self.btn_empty_scan_action)
        ec_lay.addSpacing(4)
        ec_lay.addLayout(ec_btns)

        es_lay.addWidget(self.empty_card, 0, Qt.AlignCenter)
        self._empty_action_mode = "scan_now"
        self.workspace_stack.addWidget(self.empty_state_widget)
        self.workspace_stack.setCurrentWidget(self.empty_state_widget)

        right_layout.addWidget(self.workspace_stack, 1)
        main_layout.addWidget(right_widget, 1)

        # ---------------------------------------------------------------------
        # Bottom Footer Action Bar
        # ---------------------------------------------------------------------
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 6, 0, 0)

        self.lbl_summary = QLabel("0 duplicate files marked for removal (0 B)", self)
        self.lbl_summary.setFont(QFont("Segoe UI", 9.5, QFont.Bold))
        footer.addWidget(self.lbl_summary)
        footer.addStretch(1)

        self.footer_actions_widget = QWidget(self)
        fa_layout = QHBoxLayout(self.footer_actions_widget)
        fa_layout.setContentsMargins(0, 0, 0, 0)
        fa_layout.setSpacing(8)

        btn_backup = QPushButton("Move Duplicates...", self.footer_actions_widget)
        btn_backup.setFixedHeight(30)
        btn_backup.setCursor(Qt.PointingHandCursor)
        btn_backup.setToolTip("Move all duplicate photos (marked REMOVE) to a folder outside your library")
        btn_backup.clicked.connect(self._move_marked_to_backup)
        fa_layout.addWidget(btn_backup)

        self.btn_delete = QPushButton("Delete All Duplicates", self.footer_actions_widget)
        self.btn_delete.setObjectName("DeleteBtn")
        self.btn_delete.setFixedHeight(30)
        self.btn_delete.setCursor(Qt.PointingHandCursor)
        self.btn_delete.setToolTip("Move all duplicate photos (marked REMOVE) to the Windows Recycle Bin")
        self.btn_delete.clicked.connect(self._move_marked_to_recycle_bin)
        fa_layout.addWidget(self.btn_delete)

        footer.addWidget(self.footer_actions_widget)
        main_layout.addLayout(footer)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key_Escape:
            self.back_to_gallery_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key_C and not (hasattr(self, "txt_group_filter") and self.txt_group_filter.hasFocus()):
            self.compare_active_group()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event: Any) -> None:
        if hasattr(self, "grid_stage"):
            self.grid_stage.cancel_pending_decodes()
        if hasattr(self, "_grid_stream_timer"):
            self._grid_stream_timer.stop()
        if hasattr(self, "_focus_stream_timer"):
            self._focus_stream_timer.stop()
        self.stop_scan(refresh=False)
        super().hideEvent(event)

    def open_scope_menu(self, anchor_widget: QWidget | None = None) -> None:
        """Opens the Scope dropdown menu."""
        self._open_scope_dropdown_menu(anchor_widget or getattr(self, "btn_scope_toggle", None))

    def _open_scope_dropdown_menu(self, anchor_widget: QWidget | None = None) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))

        act_all = menu.addAction("All Photos in Catalog")
        act_all.triggered.connect(lambda: self._select_scope_and_scan("all"))

        if self.current_records:
            act_flt = menu.addAction(f"Current Gallery View ({len(self.current_records)})")
            act_flt.triggered.connect(lambda: self._select_scope_and_scan("filtered"))

        if getattr(self, "selected_records", None) and len(self.selected_records) > 1:
            act_sel = menu.addAction(f"Selected Photos ({len(self.selected_records)})")
            act_sel.triggered.connect(lambda: self._select_scope_and_scan("selected"))

        menu.addSeparator()

        act_pick = menu.addAction("Choose Folder or Album…")
        act_pick.triggered.connect(self._open_scope_picker_dialog)

        anchor = anchor_widget or getattr(self, "btn_scope_toggle", None) or self
        pos = anchor.mapToGlobal(QPoint(0, anchor.height()))
        menu.exec(pos)

    def _open_scope_picker_dialog(self) -> None:
        dlg = _ScanScopePickerDialog(self.catalog_repo, theme_name=self._theme_name, parent=self)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.selected_scope_data()
            if data:
                self._sync_scope_from_data(data)
                self._update_scope_toggle_label()
                self.start_scan()

    def _sync_scope_from_data(self, data: dict[str, Any]) -> None:
        t = data.get("type")
        if t in ("all", "filtered", "selected"):
            for i in range(self.cmb_scope.count()):
                if self.cmb_scope.itemData(i) == t:
                    self.cmb_scope.setCurrentIndex(i)
                    break
        elif t == "folder":
            folder_path = data["path"]
            folder_name = data["name"]
            idx = -1
            for i in range(self.cmb_scope.count()):
                d = self.cmb_scope.itemData(i)
                if isinstance(d, dict) and d.get("type") == "folder" and d.get("path") == folder_path:
                    idx = i
                    break
            if idx < 0:
                self.cmb_scope.addItem(f"📁 {folder_name}", {"type": "folder", "path": folder_path})
                idx = self.cmb_scope.count() - 1
            self.cmb_scope.setCurrentIndex(idx)
        elif t == "album":
            album_id = int(data["album_id"])
            album_name = data["name"]
            idx = -1
            for i in range(self.cmb_scope.count()):
                d = self.cmb_scope.itemData(i)
                if isinstance(d, dict) and d.get("type") == "album" and int(d.get("album_id", -1)) == album_id:
                    idx = i
                    break
            if idx < 0:
                self.cmb_scope.addItem(f"Album: {album_name}", {"type": "album", "album_id": album_id})
                idx = self.cmb_scope.count() - 1
            self.cmb_scope.setCurrentIndex(idx)
        elif t == "smart_album":
            sa_id = int(data["smart_album_id"])
            sa_name = data["name"]
            idx = -1
            for i in range(self.cmb_scope.count()):
                d = self.cmb_scope.itemData(i)
                if isinstance(d, dict) and d.get("type") == "smart_album" and int(d.get("smart_album_id", -1)) == sa_id:
                    idx = i
                    break
            if idx < 0:
                self.cmb_scope.addItem(f"Smart Album: {sa_name}", {"type": "smart_album", "smart_album_id": sa_id})
                idx = self.cmb_scope.count() - 1
            self.cmb_scope.setCurrentIndex(idx)

    def _update_scope_toggle_label(self) -> None:
        if not hasattr(self, "cmb_scope"):
            return
        data = self.cmb_scope.currentData()
        raw_text = self.cmb_scope.currentText().strip()
        if data == "all":
            short = "All Photos"
        elif data == "filtered":
            short = "Current View"
        elif data == "selected":
            short = "Selected"
        elif isinstance(data, dict) and data.get("type") == "folder":
            short = Path(str(data.get("path") or "")).name or raw_text
        else:
            short = raw_text.removeprefix("📁 ").removeprefix("Folder: ").removeprefix("Album: ").removeprefix("Smart Album: ") or "All Photos"
        if hasattr(self, "btn_scope_toggle"):
            self.btn_scope_toggle.setText(f"Scope: {short} ▾")
        if hasattr(self, "lbl_empty_scope"):
            self.lbl_empty_scope.setText(f"Scope: {raw_text or short}")
        self.scope_label_changed.emit(short)

    def _show_empty_state(self, *, post_scan: bool = False) -> None:
        if not hasattr(self, "empty_state_widget"):
            return
        if not post_scan:
            self._empty_action_mode = "scan_now"
            if hasattr(self, "lbl_empty_title"):
                self.lbl_empty_title.setText("Find Duplicates & Bursts")
            self.btn_empty_scan_action.setText("Scan Now")
            self.lbl_empty_subtitle.setText(
                "Detect exact copies, visually similar shots, and rapid burst sequences."
            )
        else:
            if self.cmb_scope.currentData() != "all":
                self._empty_action_mode = "scan_all"
                if hasattr(self, "lbl_empty_title"):
                    self.lbl_empty_title.setText("No Duplicates Found")
                self.btn_empty_scan_action.setText("Scan All Photos")
                self.lbl_empty_subtitle.setText("No duplicate or burst photos were found in the selected scope.")
            else:
                self._empty_action_mode = "scan_now"
                if hasattr(self, "lbl_empty_title"):
                    self.lbl_empty_title.setText("No Duplicates Found")
                self.btn_empty_scan_action.setText("Scan Again")
                self.lbl_empty_subtitle.setText("✓ No duplicate or burst photos were found in your catalog.")
        if not self.groups or (hasattr(self, "grid_stage") and self.grid_stage.model().rowCount() == 0):
            self.workspace_stack.setCurrentWidget(self.empty_state_widget)

    def _on_empty_state_action_clicked(self) -> None:
        if getattr(self, "_empty_action_mode", "scan_now") == "scan_all":
            self._select_scope_and_scan("all")
        else:
            self.start_scan()

    def _select_scope_and_scan(self, scope_data: str) -> None:
        for i in range(self.cmb_scope.count()):
            if self.cmb_scope.itemData(i) == scope_data:
                self.cmb_scope.setCurrentIndex(i)
                break
        self._update_scope_toggle_label()
        self.start_scan()

    def _select_folder_scope_and_scan(self, folder_path: str, folder_name: str) -> None:
        idx = -1
        for i in range(self.cmb_scope.count()):
            d = self.cmb_scope.itemData(i)
            if isinstance(d, dict) and d.get("type") == "folder" and d.get("path") == folder_path:
                idx = i
                break
        if idx < 0:
            self.cmb_scope.addItem(f"📁 {folder_name}", {"type": "folder", "path": folder_path})
            idx = self.cmb_scope.count() - 1
        self.cmb_scope.setCurrentIndex(idx)
        self._update_scope_toggle_label()
        self.start_scan()

    def _select_album_scope_and_scan(self, album_id: int, album_name: str) -> None:
        idx = -1
        for i in range(self.cmb_scope.count()):
            d = self.cmb_scope.itemData(i)
            if isinstance(d, dict) and d.get("type") == "album" and int(d.get("album_id", -1)) == int(album_id):
                idx = i
                break
        if idx < 0:
            self.cmb_scope.addItem(f"🗂️ {album_name}", {"type": "album", "album_id": int(album_id)})
            idx = self.cmb_scope.count() - 1
        self.cmb_scope.setCurrentIndex(idx)
        self._update_scope_toggle_label()
        self.start_scan()

    def _select_smart_album_scope_and_scan(self, smart_album_id: int, smart_album_name: str) -> None:
        idx = -1
        for i in range(self.cmb_scope.count()):
            d = self.cmb_scope.itemData(i)
            if isinstance(d, dict) and d.get("type") == "smart_album" and int(d.get("smart_album_id", -1)) == int(smart_album_id):
                idx = i
                break
        if idx < 0:
            self.cmb_scope.addItem(f"Smart Album: {smart_album_name}", {"type": "smart_album", "smart_album_id": int(smart_album_id)})
            idx = self.cmb_scope.count() - 1
        self.cmb_scope.setCurrentIndex(idx)
        self._update_scope_toggle_label()
        self.start_scan()

    def _fetch_album_records(self, album_id: int) -> list[dict[str, Any]]:
        if not self.catalog_repo:
            return []
        conn = self.catalog_repo.engine.catalog_conn()
        cur = conn.cursor()
        cur.row_factory = None
        priv_clause = (
            self.catalog_repo._private_folder_clause("f")
            if hasattr(self.catalog_repo, "_private_folder_clause")
            else "1=1"
        )
        sql = f"""
        SELECT m.id, f.path, m.filename, m.size, m.width, m.height, m.mtime, m.date_taken,
               m.rating, m.flag, m.caption, m.is_video
        FROM media m
        JOIN folders f ON m.folder_id = f.id
        JOIN album_items ai ON ai.media_id = m.id
        WHERE ai.album_id = ? AND COALESCE(m.is_missing, 0) = 0 AND {priv_clause};
        """
        rows = cur.execute(sql, (int(album_id),)).fetchall()
        return [
            {
                "id": r[0],
                "folder_path": r[1],
                "filename": r[2],
                "file_size": r[3],
                "width": r[4],
                "height": r[5],
                "mtime": r[6],
                "date_taken": r[7],
                "rating": r[8],
                "flag": r[9],
                "caption": r[10],
                "is_video": r[11],
            }
            for r in rows
        ]

    def _on_choose_folder_clicked(self) -> None:
        """Opens the Library Scope & Folder menu anchored to the Scope button."""
        self.open_scope_menu(getattr(self, "btn_browse_folder", None))

    def _fetch_folder_records(self, folder_path: str) -> list[dict[str, Any]]:
        """Fetches all catalog records residing in folder_path or any of its subfolders."""
        if not self.catalog_repo:
            return []
        from src.db.smart_album_compiler import _escape_like_term

        conn = self.catalog_repo.engine.catalog_conn()
        cur = conn.cursor()
        cur.row_factory = None
        priv_clause = (
            self.catalog_repo._private_folder_clause("f")
            if hasattr(self.catalog_repo, "_private_folder_clause")
            else "1=1"
        )
        esc_path = _escape_like_term(folder_path.rstrip("\\/"))
        sql = f"""
        SELECT m.id, f.path, m.filename, m.size, m.width, m.height, m.mtime, m.date_taken,
               m.rating, m.flag, m.caption, m.is_video
        FROM media m
        JOIN folders f ON m.folder_id = f.id
        WHERE COALESCE(m.is_missing, 0) = 0 AND {priv_clause}
          AND (f.path = ? OR f.path LIKE ? ESCAPE '\\' OR f.path LIKE ? ESCAPE '\\');
        """
        rows = cur.execute(sql, (folder_path, f"{esc_path}\\\\%", f"{esc_path}/%")).fetchall()
        records = []
        for r in rows:
            records.append({
                "id": r[0],
                "folder_path": r[1],
                "filename": r[2],
                "size": r[3],
                "width": r[4] or 0,
                "height": r[5] or 0,
                "mtime": r[6] or 0.0,
                "date_taken": r[7] or 0.0,
                "rating": r[8] or 0,
                "flag": r[9] or 0,
                "caption": r[10] or "",
                "is_video": bool(r[11]),
            })
        return records

    def _fetch_smart_album_records(self, smart_album_id: int) -> list[dict[str, Any]]:
        if not self.catalog_repo:
            return []
        sa = self.catalog_repo.get_smart_album(int(smart_album_id)) if hasattr(self.catalog_repo, "get_smart_album") else None
        if not sa:
            return []
        from src.db.repository import compile_smart_album_where
        where_sql, params = compile_smart_album_where(sa.get("rules_dict") or {}, alias="m")
        priv_clause = self.catalog_repo._private_folder_clause("f") if hasattr(self.catalog_repo, "_private_folder_clause") else "1=1"
        conn = self.catalog_repo.engine.catalog_conn()
        sql = f"""
        SELECT m.id, f.path AS folder_path, m.filename, m.size, m.width, m.height, m.mtime, m.date_taken,
               m.rating, m.flag, m.caption, m.is_video
        FROM media m
        JOIN folders f ON m.folder_id = f.id
        WHERE COALESCE(m.is_missing, 0) = 0 AND {priv_clause} AND ({where_sql});
        """
        rows = conn.execute(sql, params).fetchall()
        return [
            {
                "id": r[0],
                "folder_path": r[1],
                "filename": r[2],
                "size": r[3],
                "width": r[4] or 0,
                "height": r[5] or 0,
                "mtime": r[6] or 0.0,
                "date_taken": r[7] or 0.0,
                "rating": r[8] or 0,
                "flag": r[9] or 0,
                "caption": r[10] or "",
                "is_video": bool(r[11]),
            }
            for r in rows
        ]

    def _dismiss_info_banner(self) -> None:
        self._banner_dismissed = True
        if hasattr(self, "info_banner"):
            self.info_banner.setVisible(False)

    def _update_workflow_banner(self, seed_media_id: int | None) -> None:
        if not hasattr(self, "info_banner"):
            return
        if seed_media_id is not None:
            seed_name = self._seed_filename or f"Photo #{seed_media_id}"
            self.lbl_banner_text.setText(
                f"ℹ Showing photos visually similar to \"{seed_name}\" — adjust Similarity % in the Ribbon "
                "or click Scan Now to return to duplicate scanning."
            )
            self.info_banner.setVisible(True)
        else:
            self.lbl_banner_text.setText(self._DEFAULT_BANNER_TEXT)
            self.info_banner.setVisible(False)

    def find_similar_to(self, seed_media_id: int, similarity_threshold: float = 0.78) -> None:
        """Scan the catalog for photos visually similar to seed_media_id using LAB Haar + pHash."""
        for b in (
            self.btn_filter_all,
            self.btn_filter_exact,
            self.btn_filter_visual,
            self.btn_filter_burst,
            self.btn_filter_similar,
        ):
            b.setChecked(b is self.btn_filter_all)
        self._similarity_threshold = max(0.55, min(0.99, float(similarity_threshold)))
        self.start_scan(seed_media_id=seed_media_id)

    def start_scan(self, seed_media_id: int | None = None) -> None:
        """Starts duplicate detection (or Find Similar when seed_media_id is set)."""
        self.stop_scan()
        self._seed_media_id = seed_media_id
        self._seed_filename = ""
        if seed_media_id is not None and self.catalog_repo is not None:
            try:
                recs = self.catalog_repo.get_media_by_ids([int(seed_media_id)])
                if recs:
                    self._seed_filename = str(getattr(recs[0], "filename", "") or "")
            except Exception:
                self._seed_filename = ""
        self._update_workflow_banner(seed_media_id)
        if seed_media_id is None and self.window() is not None:
            wtitle = self.window().windowTitle()
            if wtitle.startswith("Find Similar Photos"):
                self.window().setWindowTitle("Find Duplicates & Bursts - Essentials Photo Gallery")
        self._scan_generation += 1
        scan_id = self._scan_generation
        self.groups.clear()
        self._clear_workspace()
        self._update_type_filter_counts()
        self._update_summary_counts()

        scope = self.cmb_scope.currentData()
        if seed_media_id is not None:
            records = None
        elif scope == "filtered":
            records = self.current_records
        elif scope == "selected":
            records = getattr(self, "selected_records", None)
        elif isinstance(scope, dict) and scope.get("type") == "folder":
            records = self._fetch_folder_records(scope.get("path", ""))
        elif isinstance(scope, dict) and scope.get("type") == "album":
            records = self._fetch_album_records(int(scope.get("album_id", 0)))
        elif isinstance(scope, dict) and scope.get("type") == "smart_album":
            records = self._fetch_smart_album_records(int(scope.get("smart_album_id", 0)))
        else:
            records = None

        self._detection_engine = DuplicateDetectionEngine(self.catalog_repo, self.thumb_repo)
        self._scan_worker = _DuplicateScanWorker(
            engine=self._detection_engine,
            media_records=records,
            find_exact=self.chk_exact.isChecked(),
            find_visual=self.chk_visual.isChecked(),
            find_bursts=self.chk_bursts.isChecked(),
            similarity_threshold=self._similarity_threshold,
            ignore_jpeg_metadata=self.chk_ignore_jpeg_meta.isChecked(),
            seed_media_id=seed_media_id,
            parent=self,
        )

        self.btn_scan.setEnabled(False)
        self.btn_stop.setVisible(True)
        self.scan_progress_bar.setVisible(True)
        self.scan_progress_bar.setValue(0)
        self.lbl_scan_status.setVisible(True)
        self.lbl_scan_status.setText(
            "Searching catalog for visually similar photos..." if seed_media_id is not None else "Scanning catalog for duplicates..."
        )
        self.scan_state_changed.emit(True)

        self._active_scan_id = scan_id
        self._scan_worker.progress.connect(self._on_scan_progress_cur, Qt.ConnectionType.QueuedConnection)
        self._scan_worker.group_found.connect(self._on_group_found_cur, Qt.ConnectionType.QueuedConnection)
        self._scan_worker.finished_scan.connect(self._on_scan_finished_cur, Qt.ConnectionType.QueuedConnection)
        self._scan_worker.start()

    def _on_scan_progress_cur(self, c: int, t: int, m: str) -> None:
        self._on_scan_progress(c, t, m, self._active_scan_id)

    def _on_group_found_cur(self, g: Any) -> None:
        self._on_group_found(g, self._active_scan_id)

    def _on_scan_finished_cur(self, grps: Any) -> None:
        self._on_scan_finished(grps, self._active_scan_id)

    def stop_scan(self, *, refresh: bool = False) -> None:
        """Safely and gracefully cancels the scan worker thread without crashing."""
        self._scan_generation += 1
        if hasattr(self, "_focus_stream_timer"):
            self._focus_stream_timer.stop()
        if hasattr(self, "_grid_stream_timer"):
            self._grid_stream_timer.stop()
        was_running = bool(self._scan_worker is not None and self._scan_worker.isRunning())
        if was_running:
            if self._detection_engine is not None:
                self._detection_engine.cancel()
            self._scan_worker.cancel()

            # Disconnect signals to avoid callbacks on dead thread
            try:
                self._scan_worker.progress.disconnect()
            except Exception:
                pass
            try:
                self._scan_worker.group_found.disconnect()
            except Exception:
                pass
            try:
                self._scan_worker.finished_scan.disconnect()
            except Exception:
                pass

            self._scan_worker.quit()
            self._scan_worker.wait(1500)
            self._scan_worker = None

        self.btn_scan.setEnabled(True)
        self.btn_stop.setVisible(False)
        self.scan_progress_bar.setVisible(False)
        self.lbl_scan_status.setVisible(False)
        self.scan_state_changed.emit(False)
        if was_running and refresh and self.isVisible() and self.groups:
            self._populate_groups_list()
            self._update_summary_counts()

    @Slot(int, int, str)
    def _on_scan_progress(self, cur: int, tot: int, msg: str, scan_id: int | None = None) -> None:
        if scan_id is not None and scan_id != self._scan_generation:
            return
        self.scan_progress_bar.setRange(0, tot)
        self.scan_progress_bar.setValue(cur)
        if tot > 0:
            pct = max(0, min(100, int(round((cur / tot) * 100))))
            status_txt = msg if f"{pct}%" in msg else f"{msg} ({pct}%)"
        else:
            status_txt = msg
        self.lbl_scan_status.setText(status_txt)

    @Slot(object)
    def _on_group_found(self, group: DuplicateGroup, scan_id: int | None = None) -> None:
        """Called live as each duplicate group is identified."""
        if scan_id is not None and scan_id != self._scan_generation:
            return
        for it in group.items:
            it.is_selected_for_removal = False
        self.groups.append(group)
        self._add_group_to_list(group)
        self._update_type_filter_counts()
        self._update_summary_counts()

        if self.active_group is None:
            self.active_group = group

    @Slot(list)
    def _on_scan_finished(self, groups: list[DuplicateGroup], scan_id: int | None = None) -> None:
        """Called when scan completes fully."""
        if scan_id is not None and scan_id != self._scan_generation:
            return
        self._focus_stream_timer.stop()
        self._grid_stream_timer.stop()
        for g in groups:
            for it in g.items:
                it.is_selected_for_removal = False
        self.btn_scan.setEnabled(True)
        self.btn_stop.setVisible(False)
        self.scan_progress_bar.setVisible(False)
        self.lbl_scan_status.setVisible(False)
        self.scan_state_changed.emit(False)

        prev_gid = self.active_group.group_id if self.active_group else None
        prev_mid = self.active_group.items[0].media_id if (self.active_group and self.active_group.items) else None
        self.groups = groups
        if prev_gid is not None or prev_mid is not None:
            matched = next((g for g in self.groups if g.group_id == prev_gid), None)
            if matched is None and prev_mid is not None:
                matched = next((g for g in self.groups if any(it.media_id == prev_mid for it in g.items)), None)
            self.active_group = matched
        self._populate_groups_list()
        self._update_summary_counts()

        if hasattr(self, "cmb_scope"):
            self._update_scope_toggle_label()
        if not self.groups:
            self.lbl_group_title.setText("✓ No duplicates found in selected scope.")
            self._show_empty_state(post_scan=True)

    def _on_type_filter_changed(self) -> None:
        sender = self.sender()
        for b in (
            self.btn_filter_all,
            self.btn_filter_exact,
            self.btn_filter_visual,
            self.btn_filter_burst,
            self.btn_filter_similar,
        ):
            if b != sender:
                b.setChecked(False)
        if sender and not sender.isChecked():
            sender.setChecked(True)
        self._populate_groups_list()

    def _update_type_filter_counts(self) -> None:
        cnt_all = len(self.groups)
        cnt_exact = sum(1 for g in self.groups if g.match_type == "exact")
        cnt_visual = sum(1 for g in self.groups if g.match_type == "visual")
        cnt_burst = sum(1 for g in self.groups if g.match_type == "burst")
        cnt_similar = sum(1 for g in self.groups if g.match_type == "similar")

        self.btn_filter_all.setText(f"All ({cnt_all})")
        self.btn_filter_exact.setText(f"Exact ({cnt_exact})")
        self.btn_filter_visual.setText(f"Visual ({cnt_visual})")
        self.btn_filter_burst.setText(f"Bursts ({cnt_burst})")
        if hasattr(self, "btn_filter_similar"):
            self.btn_filter_similar.setText(f"Similar to Photo ({cnt_similar})")
            self.btn_filter_similar.setVisible(cnt_similar > 0)
            if cnt_similar == 0 and self.btn_filter_similar.isChecked():
                self.btn_filter_similar.setChecked(False)
                self.btn_filter_all.setChecked(True)

    def _resolve_group_thumbs_batch(self, groups: Sequence[DuplicateGroup]) -> None:
        if self.thumb_repo is None or not groups:
            return
        missing_ids: list[int] = []
        for g in groups:
            if g.items:
                mid = int(g.items[0].media_id)
                if mid not in self._group_thumb_cache:
                    missing_ids.append(mid)
        if not missing_ids:
            return
        try:
            blobs = self.thumb_repo.get_webp_blobs_batch(missing_ids)
            for mid, blob in blobs.items():
                pm = QPixmap()
                if pm.loadFromData(blob, "WEBP") and not pm.isNull():
                    self._group_thumb_cache[int(mid)] = pm
        except Exception:
            pass

    def _get_group_thumb(self, group: DuplicateGroup) -> QPixmap | None:
        if not group.items:
            return None
        first_item = group.items[0]
        mid = int(first_item.media_id)
        if mid in self._group_thumb_cache:
            return self._group_thumb_cache[mid]
        if self.thumb_repo is not None:
            try:
                blob = self.thumb_repo.get_webp_blob(mid)
                if blob:
                    pm = QPixmap()
                    if pm.loadFromData(blob, "WEBP") and not pm.isNull():
                        self._group_thumb_cache[mid] = pm
                        return pm
            except Exception:
                pass
        fp = getattr(first_item, "full_path", None) or getattr(first_item, "file_path", None)
        if fp and os.path.exists(fp):
            try:
                reader = QImageReader(str(fp))
                reader.setAutoTransform(True)
                reader.setScaledSize(QSize(64, 64))
                img = reader.read()
                if not img.isNull():
                    pm = QPixmap.fromImage(img)
                    self._group_thumb_cache[mid] = pm
                    return pm
            except Exception:
                pass
        return None

    def _active_filter_mode(self) -> str:
        if self.btn_filter_exact.isChecked():
            return "exact"
        if self.btn_filter_visual.isChecked():
            return "visual"
        if self.btn_filter_burst.isChecked():
            return "burst"
        if hasattr(self, "btn_filter_similar") and self.btn_filter_similar.isChecked():
            return "similar"
        return "all"

    def _batch_preload_thumbs(self, groups: Sequence[DuplicateGroup]) -> dict[int, QPixmap]:
        """Batch-fetch WebP thumbnails from SQLite for a batch of groups."""
        result: dict[int, QPixmap] = {}
        if self.thumb_repo is None or not groups:
            return result
        missing_ids: list[int] = []
        for g in groups:
            for it in g.items:
                mid = int(it.media_id)
                if mid in self._group_thumb_cache:
                    result[mid] = self._group_thumb_cache[mid]
                elif mid not in result:
                    missing_ids.append(mid)
        if missing_ids:
            try:
                blobs = self.thumb_repo.get_webp_blobs_batch(list(dict.fromkeys(missing_ids)))
                for mid, blob in blobs.items():
                    qimg = QImage.fromData(blob, "WEBP")
                    if not qimg.isNull():
                        pm = QPixmap.fromImage(qimg)
                        self._group_thumb_cache[int(mid)] = pm
                        result[int(mid)] = pm
            except Exception:
                pass
        return result

    def _ensure_flat_flow_container(self) -> _FlowLayout:
        from shiboken6 import isValid

        if (
            self._flat_flow_container is None
            or self._flat_flow_layout is None
            or not isValid(self._flat_flow_container)
            or not isValid(self._flat_flow_layout)
        ):
            self._flat_flow_container = QWidget(self.cards_container)
            self._flat_flow_container.setObjectName(self._flat_flow_container.objectName() or 'DuplicateFinderDialog_flat_flow_container')
            self._flat_flow_container.setStyleSheet("QWidget#" + self._flat_flow_container.objectName() + " { " + ("background: transparent;") + " }")
            self._flat_flow_layout = _FlowLayout(self._flat_flow_container, margin=2, spacing=10)
            self.cards_layout.addWidget(self._flat_flow_container)
        return self._flat_flow_layout

    def _add_group_to_list(self, g: DuplicateGroup) -> None:
        filter_mode = self._active_filter_mode()
        if filter_mode != "all" and g.match_type != filter_mode:
            return

        self._feed_dirty = True
        if hasattr(self, "workspace_stack"):
            if self._view_mode == "focus" and hasattr(self, "focus_stage"):
                self.workspace_stack.setCurrentWidget(self.focus_stage)
            else:
                self.workspace_stack.setCurrentWidget(self.cards_scroll)

        if self._view_mode == "focus" and hasattr(self, "focus_stage"):
            if self.focus_stage.group_list.count() == 0:
                self._sync_focus_stage_from_groups()
            elif hasattr(self, "_focus_stream_timer") and not self._focus_stream_timer.isActive():
                self._focus_stream_timer.start()
        elif hasattr(self, "grid_stage"):
            if self.grid_stage.model().rowCount() == 0:
                self._refresh_grid_stream()
            elif hasattr(self, "_grid_stream_timer") and not self._grid_stream_timer.isActive():
                self._grid_stream_timer.start()

        self.lbl_group_title.setText(
            f"Found {len(self.groups)} Duplicate / Similar Groups — Scroll to compare all"
        )

    def _refresh_grid_stream(self) -> None:
        if self._view_mode != "all" or not hasattr(self, "grid_stage"):
            return
        visible_groups = self._filtered_visible_groups()
        if visible_groups:
            group_by = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
            self.grid_stage.set_groups(
                visible_groups,
                group_by=group_by,
                card_width=self._card_size,
                preserve_scroll=True,
            )
            self._feed_dirty = False

    def _filtered_visible_groups(self) -> list[DuplicateGroup]:
        filter_mode = self._active_filter_mode()
        q = self.txt_group_filter.text().strip().lower() if hasattr(self, "txt_group_filter") else ""
        return self._sort_visible_groups(
            [
                g for g in self.groups
                if (filter_mode == "all" or g.match_type == filter_mode)
                and (
                    not q
                    or any(q in it.filename.lower() or q in str(it.folder_path).lower() for it in g.items)
                )
            ]
        )

    def _sync_focus_stage_from_groups(self) -> None:
        if not hasattr(self, "focus_stage"):
            return
        visible_groups = self._filtered_visible_groups()
        first_thumbs = self._batch_preload_thumbs(visible_groups[:30])
        self.focus_stage.set_groups(
            visible_groups,
            self.groups,
            first_thumbs,
            active_group=self.active_group,
            card_width=self._card_size,
            filter_mode=self._active_filter_mode(),
        )
        if visible_groups and self.active_group not in visible_groups:
            self.active_group = visible_groups[0]

    def _sort_visible_groups(self, groups_list: list[DuplicateGroup]) -> list[DuplicateGroup]:
        sort_key = self.cmb_sort_groups.currentData() if hasattr(self, "cmb_sort_groups") else "reclaimable"
        group_by = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
        match_priority = {"exact": 0, "visual": 1, "burst": 2, "similar": 3}

        def _potential_reclaimable(g: DuplicateGroup) -> int:
            if any(it.is_selected_for_removal for it in g.items):
                return int(g.reclaimable_bytes)
            non_keep = sum(int(it.file_size) for it in g.items if not it.is_recommended_keep)
            if non_keep > 0:
                return non_keep
            return max(0, sum(int(it.file_size) for it in g.items) - max((int(it.file_size) for it in g.items), default=0))

        def _item_sort_tuple(g: DuplicateGroup) -> Any:
            rec_b = _potential_reclaimable(g)
            if sort_key == "similarity":
                return (-float(g.similarity), -rec_b)
            if sort_key == "count":
                return (-len(g.items), -rec_b)
            if sort_key == "date_desc":
                dmax = max(((it.date_taken if it.date_taken != 0 else it.mtime) for it in g.items), default=0.0)
                return (-float(dmax), -rec_b)
            if sort_key == "date_asc":
                dmin = min(((it.date_taken if it.date_taken != 0 else it.mtime) for it in g.items), default=0.0)
                return (float(dmin), -rec_b)
            if sort_key == "folder":
                f = str(g.items[0].folder_path).lower() if g.items else ""
                return (f, -rec_b)
            return (match_priority.get(g.match_type, 9), -rec_b, -float(g.similarity))

        if group_by == "match_type":
            return sorted(groups_list, key=lambda g: (match_priority.get(g.match_type, 9), _item_sort_tuple(g)))
        if group_by == "folder":
            return sorted(groups_list, key=lambda g: (str(g.items[0].folder_path).lower() if g.items else "", _item_sort_tuple(g)))
        if group_by == "month":
            def _month_sort_key(g: DuplicateGroup) -> tuple[int, int]:
                ts = max(((it.date_taken if (it.date_taken is not None and it.date_taken != 0) else it.mtime) for it in g.items), default=0.0)
                if ts is not None and ts != 0:
                    from src.utils.runtime_helpers import safe_fromtimestamp
                    dt = safe_fromtimestamp(ts)
                    if dt is not None:
                        return (-dt.year, -dt.month)
                return (9999, 99)
            return sorted(groups_list, key=lambda g: (_month_sort_key(g), _item_sort_tuple(g)))
        return sorted(groups_list, key=_item_sort_tuple)

    def _populate_groups_list(self) -> None:
        self._update_type_filter_counts()
        self._feed_dirty = True

        visible_groups = self._filtered_visible_groups()

        if visible_groups:
            if self._view_mode == "focus":
                if hasattr(self, "focus_stage"):
                    first_thumbs = self._batch_preload_thumbs(visible_groups[:30])
                    self.focus_stage.set_groups(
                        visible_groups,
                        self.groups,
                        first_thumbs,
                        active_group=self.active_group,
                        card_width=self._card_size,
                        filter_mode=self._active_filter_mode(),
                    )
                if hasattr(self, "workspace_stack") and hasattr(self, "focus_stage"):
                    self.workspace_stack.setCurrentWidget(self.focus_stage)
            else:
                if hasattr(self, "grid_stage"):
                    group_by = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
                    self.grid_stage.set_groups(
                        visible_groups,
                        group_by=group_by,
                        card_width=self._card_size,
                        preserve_scroll=False,
                    )
                self._feed_dirty = False
                if hasattr(self, "workspace_stack"):
                    self.workspace_stack.setCurrentWidget(self.grid_stage)
            if self.active_group not in visible_groups:
                self.active_group = visible_groups[0]
            self.lbl_group_title.setText(
                f"Showing {len(visible_groups)} Duplicate / Similar Groups — Scroll to compare all"
            )
        else:
            self._clear_workspace()
            self._feed_dirty = False
            if hasattr(self, "focus_stage"):
                self.focus_stage.set_groups([], self.groups, {}, card_width=self._card_size)
            self._show_empty_state(post_scan=bool(self._scan_generation > 0))

    def set_view_mode(self, mode: str) -> None:
        """Switch between 'focus' (Face-to-Face) and 'all' (All-in-One) modes."""
        mode = "all" if mode == "all" else "focus"
        self._view_mode = mode
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/dup_view_mode", mode)
        if hasattr(self, "btn_mode_focus"):
            self.btn_mode_focus.setChecked(mode == "focus")
        if hasattr(self, "btn_mode_all"):
            self.btn_mode_all.setChecked(mode == "all")
        self.view_mode_changed.emit(mode)
        if hasattr(self, "workspace_stack") and self.groups:
            if mode == "focus" and hasattr(self, "focus_stage"):
                if self.focus_stage.group_list.count() != len(self._filtered_visible_groups()):
                    self._sync_focus_stage_from_groups()
                else:
                    self.focus_stage.refresh_active_group()
                self.workspace_stack.setCurrentWidget(self.focus_stage)
            else:
                if self._feed_dirty:
                    self._refresh_grid_stream()
                self.workspace_stack.setCurrentWidget(self.grid_stage)

    def _on_focus_active_group_changed(self, group: DuplicateGroup | None) -> None:
        if group is not None:
            self.active_group = group

    def _on_focus_card_toggled_keep(self, group: DuplicateGroup, media_id: int) -> None:
        self.active_group = group
        for it in group.items:
            if it.media_id == media_id:
                if it.is_selected_for_removal:
                    it.is_selected_for_removal = False
                    it.is_recommended_keep = True
                else:
                    it.is_selected_for_removal = True
                    it.is_recommended_keep = False
                break

        if hasattr(self, "focus_stage"):
            self.focus_stage.refresh_active_group()
        if hasattr(self, "grid_stage"):
            self.grid_stage.refresh_selection_states()
        self._update_summary_counts()

    def _on_focus_unmark_group(self, group: DuplicateGroup) -> None:
        self.active_group = group
        if hasattr(self, "grid_stage"):
            self.grid_stage.refresh_selection_states()
        self._update_summary_counts()

    def unmark_all(self) -> None:
        """Clear removal marks across all duplicate/burst groups and sync both views."""
        for g in self.groups:
            for it in g.items:
                it.is_selected_for_removal = False
                it.is_recommended_keep = True
        if hasattr(self, "focus_stage"):
            self.focus_stage.refresh_active_group()
        if hasattr(self, "grid_stage"):
            self.grid_stage.refresh_selection_states()
        self._update_summary_counts()

    def _format_group_header_text(self, group: DuplicateGroup) -> str:
        type_str = "Exact Duplicate (100%)"
        if group.match_type == "burst":
            type_str = f"Burst Sequence ({group.time_span_sec}s)"
        elif group.match_type == "similar":
            type_str = f"Similar Photos ({int(group.similarity * 100)}%)"
        elif group.match_type == "visual":
            type_str = f"Visual Match ({int(group.similarity * 100)}%)"
        return f"{type_str} — {len(group.items)} Photos ({group.formatted_reclaimable_size} Reclaimable)"

    def _make_group_section(
        self,
        group: DuplicateGroup,
        current_zoom: int,
        *,
        preloaded_thumbs: dict[int, QPixmap] | None = None,
        parent_widget: QWidget | None = None,
        skip_sync_thumb_load: bool = False,
    ) -> DupGroupCluster:
        cluster = DupGroupCluster(
            group=group,
            thumb_repo=self.thumb_repo,
            theme_name=self._theme_name,
            card_width=current_zoom,
            preloaded_thumbs=preloaded_thumbs,
            parent=parent_widget or self.cards_container,
            skip_sync_thumb_load=skip_sync_thumb_load,
        )
        cluster.btn_compare.clicked.connect(
            lambda _chk=False, g=group: self.compare_group_requested.emit([int(it.media_id) for it in g.items])
        )
        cluster.btn_clean_grp.clicked.connect(lambda _chk=False, g=group: self._recycle_group_marked(g))
        for card in cluster._cards:
            card.toggled_keep.connect(
                lambda mid, g=group, cl=cluster: self._on_group_card_toggled_keep(
                    g, mid, cl.lbl_hdr, cl._cards, cl.btn_clean_grp
                )
            )
            card.recycle_single_requested.connect(
                lambda mid, g=group: self._recycle_single_item(g, mid)
            )
            card.find_similar_requested.connect(self.find_similar_requested.emit)
            card.compare_requested.connect(
                lambda _mid, g=group: self.compare_group_requested.emit([int(x.media_id) for x in g.items])
            )
            card.card_selected.connect(self._on_card_selected)
        cluster._lbl_hdr = cluster.lbl_hdr  # type: ignore[attr-defined]
        cluster._btn_clean_grp = cluster.btn_clean_grp  # type: ignore[attr-defined]
        return cluster

    def _render_all_groups_feed(self, visible_groups: list[DuplicateGroup], *, limit: int = 16) -> None:
        self.cards_container.setUpdatesEnabled(False)
        try:
            self._clear_workspace()
            self._group_sections = {}
            self._feed_visible_groups = list(visible_groups)
            self._feed_loaded_count = 0
            self._append_groups_to_feed(self._feed_visible_groups, start_idx=0, limit=limit, current_zoom=self._card_size)
        finally:
            self.cards_container.setUpdatesEnabled(True)

    def _on_feed_scrolled(self, value: int) -> None:
        if not self._feed_visible_groups or self._feed_loaded_count >= len(self._feed_visible_groups):
            return
        sb = self.cards_scroll.verticalScrollBar()
        if sb.maximum() > 0 and value >= sb.maximum() - 600:
            current_zoom = self.slider_zoom.value() if hasattr(self, "slider_zoom") else 310
            self._append_groups_to_feed(
                self._feed_visible_groups,
                start_idx=self._feed_loaded_count,
                limit=16,
                current_zoom=current_zoom,
            )

    def _on_card_selected(self, media_id: int) -> None:
        self._selected_media_id = int(media_id)
        if hasattr(self, "grid_stage"):
            self.grid_stage.set_selected_media_id(self._selected_media_id)
        self.media_selected.emit(self._selected_media_id)

    def selected_media_id(self) -> int | None:
        return self._selected_media_id

    def _on_workspace_global_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._theme_name))
        cur_grp = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
        grp_sub = menu.addMenu("Group by")
        for g_lbl, g_key in (
            ("None (Flat Feed)", "none"),
            ("Match Type", "match_type"),
            ("Folder", "folder"),
            ("Month taken", "month"),
        ):
            act = grp_sub.addAction(g_lbl)
            act.setCheckable(True)
            act.setChecked(cur_grp == g_key)
            act.triggered.connect(lambda _=False, k=g_key: self.set_group_by_key(k))

        cur_sort = self.cmb_sort_groups.currentData() if hasattr(self, "cmb_sort_groups") else "reclaimable"
        sort_sub = menu.addMenu("Sort by")
        for s_lbl, s_key in (
            ("Recoverable Space", "reclaimable"),
            ("Similarity %", "similarity"),
            ("Photo Count", "count"),
            ("Newest Date", "date_desc"),
            ("Oldest Date", "date_asc"),
            ("Folder (A–Z)", "folder"),
        ):
            act = sort_sub.addAction(s_lbl)
            act.setCheckable(True)
            act.setChecked(cur_sort == s_key)
            act.triggered.connect(lambda _=False, k=s_key: self.set_sort_by_key(k))

        menu.addSeparator()
        act_refresh = menu.addAction("Refresh Scan")
        act_refresh.triggered.connect(self.start_scan)
        menu.exec(global_pos)

    def _append_groups_to_feed(
        self,
        visible_groups: list[DuplicateGroup],
        *,
        start_idx: int,
        limit: int,
        current_zoom: int,
    ) -> None:
        self.cards_container.setUpdatesEnabled(False)
        try:
            self._append_groups_to_feed_inner(
                visible_groups, start_idx=start_idx, limit=limit, current_zoom=current_zoom
            )
        finally:
            self.cards_container.setUpdatesEnabled(True)

    def _append_groups_to_feed_inner(
        self,
        visible_groups: list[DuplicateGroup],
        *,
        start_idx: int,
        limit: int,
        current_zoom: int,
    ) -> None:
        # Remove trailing 'Show More' button if present
        count = self.cards_layout.count()
        if count > 0:
            last_w = self.cards_layout.itemAt(count - 1).widget()
            if last_w is not None and last_w.objectName() == "BtnLoadMoreGroups":
                self.cards_layout.takeAt(count - 1)
                last_w.deleteLater()

        end_idx = min(len(visible_groups), start_idx + limit)
        group_by = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
        last_bucket = getattr(self, "_feed_last_bucket", None) if start_idx > 0 else None
        active_wlpg_hdr: _WLPGSectionHeader | None = getattr(self, "_feed_active_wlpg_hdr", None) if start_idx > 0 else None
        active_flow_container: QWidget | None = getattr(self, "_feed_active_flow_container", None) if start_idx > 0 else None
        active_flow_layout: _FlowLayout | None = getattr(self, "_feed_active_flow_layout", None) if start_idx > 0 else None
        from shiboken6 import isValid

        if active_flow_container is not None and not isValid(active_flow_container):
            active_flow_container = None
            active_flow_layout = None
            active_wlpg_hdr = None
            last_bucket = None

        batch_groups = visible_groups[start_idx:end_idx]
        preloaded_thumbs = self._batch_preload_thumbs(batch_groups)

        def _group_bucket(grp: DuplicateGroup) -> tuple[Any, str]:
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

        # Precompute bucket summaries for all visible_groups when grouped
        bucket_stats: dict[Any, tuple[int, str]] = {}
        if group_by in ("match_type", "folder", "month"):
            counts_b: dict[Any, int] = {}
            bytes_b: dict[Any, int] = {}
            for vg in visible_groups:
                bk, _ = _group_bucket(vg)
                counts_b[bk] = counts_b.get(bk, 0) + 1
                bytes_b[bk] = bytes_b.get(bk, 0) + int(vg.reclaimable_bytes)
            for bk, cnt_v in counts_b.items():
                bt = float(bytes_b[bk])
                sz_b = (
                    f"{bt / (1024 ** 3):.2f} GB" if bt >= 1024 ** 3
                    else f"{bt / (1024 ** 2):.1f} MB" if bt >= 1024 ** 2
                    else f"{bt / 1024:.0f} KB" if bt >= 1024
                    else f"{int(bt)} B"
                )
                bucket_stats[bk] = (cnt_v, sz_b)

        for g in batch_groups:
            bucket, bucket_label = _group_bucket(g)
            if bucket is not None and bucket != last_bucket:
                last_bucket = bucket
                cnt_b, sz_b = bucket_stats.get(bucket, (1, ""))
                active_wlpg_hdr = _WLPGSectionHeader(
                    title=bucket_label,
                    group_count=cnt_b,
                    reclaimable_text=sz_b,
                    is_dark=self.is_dark,
                    parent=self.cards_container,
                    theme_name=self._theme_name,
                )
                active_wlpg_hdr.recycle_section_requested.connect(self._recycle_section_marked)
                self.cards_layout.addWidget(active_wlpg_hdr)
                active_flow_container = QWidget(self.cards_container)
                active_flow_container.setObjectName(active_flow_container.objectName() or 'DuplicateFinderDialog_active_flow_container')
                active_flow_container.setStyleSheet("QWidget#" + active_flow_container.objectName() + " { " + ("background: transparent;") + " }")
                active_flow_layout = _FlowLayout(active_flow_container, margin=2, spacing=10)
                self.cards_layout.addWidget(active_flow_container)
                active_wlpg_hdr.child_sections.append(active_flow_container)

            if active_wlpg_hdr is not None and bucket is not None and active_flow_layout is not None:
                sec = self._make_group_section(
                    g,
                    current_zoom,
                    preloaded_thumbs=preloaded_thumbs,
                    parent_widget=active_flow_container,
                    skip_sync_thumb_load=True,
                )
                active_wlpg_hdr.section_groups.append(g)
                active_wlpg_hdr.refresh_recycle_button()
                if active_wlpg_hdr.collapsed and active_flow_container is not None:
                    active_flow_container.setVisible(False)
                active_flow_layout.addWidget(sec)
            else:
                flow = self._ensure_flat_flow_container()
                sec = self._make_group_section(
                    g,
                    current_zoom,
                    preloaded_thumbs=preloaded_thumbs,
                    parent_widget=self._flat_flow_container,
                    skip_sync_thumb_load=True,
                )
                flow.addWidget(sec)
            self._group_sections[g.group_id] = sec
            for card in sec._cards:
                if card._orig_pixmap is None or card._orig_pixmap.isNull():
                    mid = int(card.item.media_id)
                    first_for_mid = mid not in self._grid_card_by_mid
                    self._grid_card_by_mid.setdefault(mid, []).append(card)
                    if first_for_mid:
                        worker = _GridThumbDecodeWorker(
                            self._grid_thumb_gen,
                            mid,
                            card.item.full_path,
                            self._grid_thumb_cancel,
                            self._grid_thumb_signals,
                        )
                        self._grid_thumb_workers.append(worker)
                        self._grid_thumb_pool.start(worker)
        self._feed_last_bucket = last_bucket
        self._feed_active_wlpg_hdr = active_wlpg_hdr
        self._feed_active_flow_container = active_flow_container
        self._feed_active_flow_layout = active_flow_layout
        self._feed_loaded_count = end_idx

        remaining = len(visible_groups) - end_idx
        if remaining > 0:
            btn_more = QPushButton(f"Show Next {min(limit, remaining)} Groups ({remaining} remaining)", self.cards_container)
            btn_more.setObjectName("BtnLoadMoreGroups")
            btn_more.setFixedHeight(32)
            btn_more.setCursor(Qt.PointingHandCursor)
            btn_more.clicked.connect(
                lambda _chk=False, vg=visible_groups, nxt=end_idx, lim=limit: self._append_groups_to_feed(
                    vg, start_idx=nxt, limit=lim, current_zoom=self._card_size
                )
            )
            self.cards_layout.addWidget(btn_more)

    def _on_group_card_toggled_keep(
        self,
        group: DuplicateGroup,
        media_id: int,
        lbl_hdr: QLabel,
        cards: list[_ImageComparisonCard],
        btn_clean_grp: QPushButton | None = None,
    ) -> None:
        self.active_group = group
        for it in group.items:
            if it.media_id == media_id:
                if it.is_selected_for_removal:
                    it.is_selected_for_removal = False
                    it.is_recommended_keep = True
                else:
                    it.is_selected_for_removal = True
                    it.is_recommended_keep = False
                break

        for c in cards:
            c.update_selection_state()
        cluster = self._group_sections.get(group.group_id)
        if isinstance(cluster, DupGroupCluster):
            cluster.refresh_header()
        else:
            lbl_hdr.setText(self._format_group_header_text(group))
            if btn_clean_grp is not None:
                mc = sum(1 for it in group.items if it.is_selected_for_removal)
                btn_clean_grp.setText(f"🗑 Delete ({mc})" if mc > 0 else "🗑 Delete (0)")
                btn_clean_grp.setEnabled(mc > 0)
        for hdr_w in self.cards_container.findChildren(_WLPGSectionHeader):
            hdr_w.refresh_recycle_button()
        if hasattr(self, "focus_stage"):
            self.focus_stage.refresh_active_group()
        self._update_summary_counts()

    def set_use_ribbon_mode(self, enabled: bool) -> None:
        """Hide redundant internal header, mode switcher, scope button, and footer buttons when Ribbon mode is active."""
        self._use_ribbon_mode = bool(enabled)
        if hasattr(self, "top_bar"):
            self.top_bar.setVisible(not self._use_ribbon_mode)
        if hasattr(self, "ws_controls_widget"):
            self.ws_controls_widget.setVisible(not self._use_ribbon_mode)
        if hasattr(self, "lbl_group_title"):
            self.lbl_group_title.setVisible(not self._use_ribbon_mode)
        for attr in (
            "lbl_sort_groups",
            "cmb_sort_groups",
            "lbl_group_by",
            "cmb_group_by",
            "btn_scope_toggle",
            "mode_switcher_frame",
            "lbl_filter_prefix",
        ):
            w = getattr(self, attr, None)
            if w is not None:
                w.setVisible(not self._use_ribbon_mode)
        if hasattr(self, "footer_actions_widget"):
            self.footer_actions_widget.setVisible(not self._use_ribbon_mode)
        if hasattr(self, "lbl_summary"):
            self.lbl_summary.setVisible(not self._use_ribbon_mode)

    def compare_active_group(self) -> None:
        """Open the active duplicate group (or first visible group) in Light Table Compare Mode."""
        grp = self.active_group
        if grp is None and getattr(self, "_feed_visible_groups", None):
            grp = self._feed_visible_groups[0]
        elif grp is None and self.groups:
            grp = self.groups[0]
        if grp is not None and grp.items:
            self.compare_group_requested.emit([int(it.media_id) for it in grp.items])

    def set_similarity_threshold(self, pct: int) -> None:
        self._similarity_threshold = max(0.80, min(0.99, float(pct) / 100.0))

    def set_merge_metadata_enabled(self, enabled: bool) -> None:
        self._merge_metadata_on_clean = bool(enabled)

    def set_metadata_mode(self, mode: str) -> None:
        mode = mode if mode in ("ask", "always", "never") else "ask"
        self._metadata_mode = mode
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/dup_metadata_mode", mode)
        if mode == "always":
            self._merge_metadata_on_clean = True
        elif mode == "never":
            self._merge_metadata_on_clean = False
        else:
            self._merge_metadata_on_clean = bool(
                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/dup_merge_metadata", True, type=bool)
            )

    def set_sort_by_key(self, sort_key: str) -> None:
        if hasattr(self, "cmb_sort_groups"):
            idx = self.cmb_sort_groups.findData(sort_key)
            if idx >= 0:
                if self.cmb_sort_groups.currentIndex() == idx:
                    self._populate_groups_list()
                else:
                    self.cmb_sort_groups.setCurrentIndex(idx)

    def set_group_by_key(self, group_key: str) -> None:
        if hasattr(self, "cmb_group_by"):
            idx = self.cmb_group_by.findData(group_key)
            if idx >= 0:
                if self.cmb_group_by.currentIndex() == idx:
                    self._populate_groups_list()
                else:
                    self.cmb_group_by.setCurrentIndex(idx)

    def set_rule_by_name(self, rule_label: str) -> None:
        mapping = {
            "Highest Resolution": 0,
            "Largest File": 1,
            "Oldest Date": 2,
            "Most Metadata": 3,
            "Best Sharpness": 4,
            "Original Filename": 5,
        }
        idx = mapping.get(rule_label)
        if idx is not None and hasattr(self, "cmb_rule"):
            self.cmb_rule.setCurrentIndex(idx)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        return super().eventFilter(watched, event)

    def card_size(self) -> int:
        return int(self._card_size)

    def set_card_size(self, size_px: int) -> None:
        sz = max(self.MIN_CARD_SIZE, min(self.MAX_CARD_SIZE, int(size_px)))
        if sz == self._card_size and hasattr(self, "slider_zoom") and self.slider_zoom.value() == sz:
            return
        self._card_size = sz
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/dup_card_size", sz)
        if hasattr(self, "slider_zoom"):
            self.slider_zoom.blockSignals(True)
            self.slider_zoom.setValue(sz)
            self.slider_zoom.blockSignals(False)
        pct = int((sz / self.DEFAULT_CARD_SIZE) * 100)
        if hasattr(self, "lbl_zoom_val"):
            self.lbl_zoom_val.setText(f"{pct}%")
        if hasattr(self, "grid_stage"):
            self.grid_stage.set_card_size(sz)
        if hasattr(self, "focus_stage"):
            self.focus_stage.set_zoom(sz)
        self.zoom_changed.emit(sz)
        self.card_size_changed.emit(sz)

    def _on_zoom_slider_changed(self, val: int) -> None:
        self.set_card_size(val)

    def _zoom_in(self) -> None:
        self.set_card_size(self._card_size + 25)

    def _zoom_out(self) -> None:
        self.set_card_size(self._card_size - 25)

    def _on_card_toggled_keep(self, media_id: int) -> None:
        if not self.active_group:
            return
        for it in self.active_group.items:
            if it.media_id == media_id:
                it.is_recommended_keep = True
                it.is_selected_for_removal = False
            else:
                it.is_recommended_keep = False
                it.is_selected_for_removal = True

        if hasattr(self, "grid_stage"):
            self.grid_stage.refresh_selection_states()

        self._update_summary_counts()

    def _current_rule_and_prefs(self) -> tuple[str, list[str]]:
        rule_map = {
            0: "highest_resolution",
            1: "largest_file_size",
            2: "oldest_date",
            3: "most_metadata",
            4: "best_sharpness",
            5: "original_filename",
            6: "preferred_folder",
        }
        rule = rule_map.get(self.cmb_rule.currentIndex(), "highest_resolution")
        raw_prefs = self.txt_preferred_folder.text() if hasattr(self, "txt_preferred_folder") else ""
        prefs = [p.strip() for p in raw_prefs.split(";") if p.strip()]
        return rule, prefs

    def _browse_preferred_folder(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        chosen = QFileDialog.getExistingDirectory(self, "Choose Preferred Keep Folder")
        if chosen:
            cur = self.txt_preferred_folder.text().strip()
            self.txt_preferred_folder.setText(f"{cur}; {chosen}" if cur else chosen)
            self._on_rule_changed()

    def _hydrate_tag_people_metadata(self, groups: Sequence[DuplicateGroup]) -> None:
        """Lazily populate tag_names and people_names for items missing them so most_metadata scores accurately."""
        if not self.catalog_repo or not hasattr(self.catalog_repo, "engine"):
            return
        targets: dict[int, list[DuplicateMediaItem]] = {}
        for g in groups:
            for it in g.items:
                if not it.tag_names and not it.people_names:
                    targets.setdefault(int(it.media_id), []).append(it)
        if not targets:
            return
        conn = self.catalog_repo.engine.catalog_conn()
        mids = list(targets.keys())
        for i in range(0, len(mids), 500):
            chunk = mids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            try:
                for mid, tname in conn.execute(
                    f"SELECT mt.media_id, t.name FROM media_tags mt JOIN tags t ON mt.tag_id = t.id WHERE mt.media_id IN ({ph});",
                    chunk,
                ).fetchall():
                    if tname:
                        for it in targets.get(int(mid), ()):
                            if tname not in it.tag_names:
                                it.tag_names.append(str(tname))
            except Exception:
                pass
            try:
                for mid, pname in conn.execute(
                    f"SELECT mp.media_id, p.name FROM media_people mp JOIN people p ON mp.person_id = p.id WHERE mp.media_id IN ({ph}) AND mp.state = 1;",
                    chunk,
                ).fetchall():
                    if pname:
                        for it in targets.get(int(mid), ()):
                            if pname not in it.people_names:
                                it.people_names.append(str(pname))
            except Exception:
                pass

    def _on_rule_changed(self) -> None:
        rule, prefs = self._current_rule_and_prefs()
        is_pref = rule == "preferred_folder"
        if hasattr(self, "txt_preferred_folder"):
            self.txt_preferred_folder.setVisible(is_pref)
        if hasattr(self, "btn_browse_pref_folder"):
            self.btn_browse_pref_folder.setVisible(is_pref)
        if self.active_group:
            if rule == "most_metadata":
                self._hydrate_tag_people_metadata([self.active_group])
            auto_recommend_rules([self.active_group], rule=rule, preferred_folders=prefs)
            if hasattr(self, "focus_stage"):
                self.focus_stage.refresh_active_group()
            if hasattr(self, "grid_stage"):
                self.grid_stage.refresh_selection_states()
            self._update_summary_counts()

    def _apply_rule_to_all_groups(self) -> None:
        rule, prefs = self._current_rule_and_prefs()
        target_groups = self._filtered_visible_groups()
        if rule == "most_metadata":
            self._hydrate_tag_people_metadata(target_groups)
        auto_recommend_rules(target_groups, rule=rule, preferred_folders=prefs)
        if hasattr(self, "focus_stage"):
            self.focus_stage.refresh_active_group()
        if hasattr(self, "grid_stage"):
            self.grid_stage.refresh_selection_states()
        self._update_summary_counts()

    def _update_summary_counts(self) -> None:
        tot_removal = sum(1 for g in self.groups for it in g.items if it.is_selected_for_removal)
        tot_bytes = sum(it.file_size for g in self.groups for it in g.items if it.is_selected_for_removal)
        tot_possible = sum(int(getattr(g, "reclaimable_bytes", 0) or 0) for g in self.groups)

        def _fmt_bytes(val: float) -> str:
            if val >= 1024 ** 3:
                return f"{val / (1024 ** 3):.2f} GB"
            if val >= 1024 ** 2:
                return f"{val / (1024 ** 2):.1f} MB"
            if val >= 1024:
                return f"{val / 1024:.0f} KB"
            return f"{int(val)} B"

        sz_str = _fmt_bytes(float(tot_bytes))
        pos_str = _fmt_bytes(float(tot_possible))
        self.lbl_summary.setText(
            f"{tot_removal} duplicate files marked for removal ({sz_str} reclaimable / {pos_str} total)"
        )
        self.btn_delete.setEnabled(tot_removal > 0)
        self.btn_delete.setText(
            f"🗑 Delete All Duplicates ({tot_removal})" if tot_removal > 0 else "Delete All Duplicates"
        )
        self.summary_state_changed.emit(tot_removal)

    def _clear_workspace(self) -> None:
        self._group_sections = {}
        if hasattr(self, "grid_stage"):
            self.grid_stage.set_groups([])
        self.lbl_group_title.setText("Select a duplicate group to compare")

    def _merge_group_metadata_before_delete(self, deleted_mids: set[int]) -> None:
        if not self._merge_metadata_on_clean or not self.catalog_repo or not deleted_mids:
            return
        for grp in self.groups:
            rem_ids = [it.media_id for it in grp.items if it.media_id in deleted_mids]
            if not rem_ids:
                continue
            keep_item = next((it for it in grp.items if it.media_id not in deleted_mids), None)
            if keep_item is not None:
                try:
                    merge_duplicate_metadata(self.catalog_repo, keep_item.media_id, rem_ids)
                except Exception:
                    pass

    def _recycle_items_in_place(
        self,
        group: DuplicateGroup,
        items_to_remove: Sequence[DuplicateMediaItem],
    ) -> list[int]:
        """Move specified items in a group to Recycle Bin, merge metadata, and remove from catalog."""
        if not items_to_remove:
            return []
        from src.core.originals_vault import resolve_db_dir_from_repo
        from src.ui.trash_helpers import (
            load_send2trash,
            show_trash_failures_warning,
            trash_file_safe,
            trash_sidecars_and_backup,
        )

        send2trash = load_send2trash()
        db_dir = resolve_db_dir_from_repo(self.catalog_repo) if self.catalog_repo else None
        rem_set = {it.media_id for it in items_to_remove}
        keep_item = next((it for it in group.items if it.media_id not in rem_set and not it.is_selected_for_removal), None)
        if keep_item is None:
            keep_item = next((it for it in group.items if it.media_id not in rem_set), None)

        deleted_mids: list[int] = []
        trash_failures: list[tuple[Path, str]] = []
        freed = 0
        for it in items_to_remove:
            p = it.full_path
            ok, err = trash_file_safe(p, send2trash_fn=send2trash)
            if not ok:
                trash_failures.append((p, err or "Failed to move file to Recycle Bin."))
                continue
            backup_path = getattr(it, "original_backup_path", None)
            if backup_path is None and self.catalog_repo:
                try:
                    backup_path = self.catalog_repo.get_media_detail(it.media_id).get("original_backup_path")
                except Exception:
                    backup_path = None
            trash_sidecars_and_backup(
                p,
                original_backup_path=backup_path,
                db_dir=db_dir,
                send2trash_fn=send2trash,
            )
            deleted_mids.append(it.media_id)
            freed += int(it.file_size)

        if trash_failures:
            show_trash_failures_warning(self, trash_failures)

        if deleted_mids and self.catalog_repo:
            if self._merge_metadata_on_clean and keep_item is not None:
                try:
                    merge_duplicate_metadata(self.catalog_repo, keep_item.media_id, deleted_mids)
                except Exception:
                    pass
            self.catalog_repo.delete_media(deleted_mids)

        if deleted_mids:
            del_set = set(deleted_mids)
            group.items = [it for it in group.items if it.media_id not in del_set]
            if len(group.items) < 2:
                self.groups = [g for g in self.groups if g.group_id != group.group_id]
                if not self.groups:
                    self._clear_workspace()
                    self._show_empty_state(post_scan=True)
            else:
                if not any(it.is_recommended_keep for it in group.items):
                    group.items[0].is_recommended_keep = True
                    group.items[0].is_selected_for_removal = False
            if hasattr(self, "grid_stage"):
                visible_groups = self._filtered_visible_groups()
                group_by = self.cmb_group_by.currentData() if hasattr(self, "cmb_group_by") else "none"
                self.grid_stage.set_groups(
                    visible_groups,
                    group_by=group_by,
                    card_width=self._card_size,
                    preserve_scroll=True,
                )
            if hasattr(self, "focus_stage"):
                visible_groups = self._filtered_visible_groups()
                if not visible_groups:
                    self.focus_stage.set_groups([], self.groups, {}, card_width=self._card_size)
                    self.active_group = None
                else:
                    nxt = group if group in visible_groups else visible_groups[0]
                    self.active_group = nxt
                    self.focus_stage.set_groups(
                        visible_groups,
                        self.groups,
                        {},
                        active_group=nxt,
                        card_width=self._card_size,
                    )
            self._update_type_filter_counts()
            self._update_summary_counts()
            self.duplicates_cleaned.emit(len(deleted_mids), freed)
        return deleted_mids

    def _recycle_single_item(self, group: DuplicateGroup, media_id: int, *, confirm: bool | None = None) -> None:
        item = next((it for it in group.items if it.media_id == media_id), None)
        if item is None:
            return
        should_confirm = confirm if confirm is not None else (self._metadata_mode == "ask")
        if should_confirm:
            s = float(item.file_size)
            sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"
            if not self._confirm_cleanup_dialog(1, sz_str, title=f"Delete '{item.filename}'"):
                return
        self._recycle_items_in_place(group, [item])

    def _recycle_group_marked(self, group: DuplicateGroup, *, confirm: bool | None = None) -> None:
        marked = [it for it in group.items if it.is_selected_for_removal]
        if not marked:
            return
        should_confirm = confirm if confirm is not None else (self._metadata_mode == "ask")
        if should_confirm:
            tot_bytes = sum(int(it.file_size) for it in marked)
            s = float(tot_bytes)
            sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"
            if not self._confirm_cleanup_dialog(len(marked), sz_str, title="Delete Group Duplicates"):
                return
        self._recycle_items_in_place(group, marked)

    @staticmethod
    def _format_cleanup_breakdown(groups: Sequence[DuplicateGroup]) -> str:
        counts = {"exact": 0, "visual": 0, "burst": 0, "similar": 0}
        for g in groups:
            mc = sum(1 for it in g.items if it.is_selected_for_removal)
            if mc > 0:
                counts[g.match_type] = counts.get(g.match_type, 0) + mc
        parts: list[str] = []
        if counts["exact"]:
            parts.append(f"{counts['exact']:,} Exact {'copy' if counts['exact'] == 1 else 'copies'}")
        if counts["visual"]:
            parts.append(f"{counts['visual']:,} Visual {'match' if counts['visual'] == 1 else 'matches'}")
        if counts["burst"]:
            parts.append(f"{counts['burst']:,} Burst {'shot' if counts['burst'] == 1 else 'shots'}")
        if counts["similar"]:
            parts.append(f"{counts['similar']:,} Similar {'match' if counts['similar'] == 1 else 'matches'}")
        return " \u00b7 ".join(parts)

    def _confirm_cleanup_dialog(
        self,
        count: int,
        sz_str: str,
        *,
        is_backup: bool = False,
        title: str | None = None,
        breakdown: str = "",
    ) -> bool:
        """WLPG cleanup confirmation with Option 1 metadata-merge checkbox persisted in QSettings."""
        dlg = QDialog(self)
        dlg.setWindowTitle(title or ("Move Duplicate Photos to Folder" if is_backup else "Delete Duplicate Photos"))
        dlg.setMinimumWidth(440)
        tok = get_theme_tokens(self._theme_name)
        from src.ui.win32_frame import apply_windows_dark_titlebar
        apply_windows_dark_titlebar(dlg, tok.is_dark)
        dlg.setStyleSheet(
            f"QDialog {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
            f"QCheckBox {{ color: {tok.text_primary}; background: transparent; }}"
            f"QPushButton {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; "
            f"color: {tok.text_primary}; border-radius: {tok.radius_sm}px; padding: 5px 12px; }}"
            f"QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
        )
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        if is_backup:
            msg_html = (
                f"Move <b>{count}</b> duplicate photo(s) marked <b>REMOVE</b> (<b>{sz_str}</b>) "
                "to a folder outside your library and remove them from the catalog?<br><br>"
                "Your kept originals (marked <b>KEEP</b>) will stay untouched in place."
            )
        else:
            msg_html = (
                f"Move <b>{count}</b> duplicate photo(s) marked <b>REMOVE</b> (<b>{sz_str}</b>) "
                "to the Windows Recycle Bin?<br><br>"
                "Your kept originals (marked <b>KEEP</b>) will stay untouched in your library. "
                "You can restore deleted files from the Recycle Bin if needed."
            )
        lbl_msg = QLabel(msg_html, dlg)
        lbl_msg.setWordWrap(True)
        lay.addWidget(lbl_msg)

        if breakdown:
            lbl_bd = QLabel(breakdown, dlg)
            lbl_bd.setWordWrap(True)
            lbl_bd.setStyleSheet(f"color: {tok.text_secondary}; font-weight: 600; font-size: 11px;")
            lay.addWidget(lbl_bd)

        chk_merge: QCheckBox | None = None
        if self._metadata_mode == "ask":
            chk_merge = QCheckBox(
                "Copy unique tags, people, captions, and higher star ratings onto kept copies",
                dlg,
            )
            chk_merge.setChecked(bool(self._merge_metadata_on_clean))
            lay.addWidget(chk_merge)
        else:
            note_txt = (
                "✓ Metadata policy: unique tags, people, captions, and higher ratings will be auto-merged onto kept copies."
                if self._metadata_mode == "always"
                else "ℹ Metadata policy: Do Not Merge (duplicate metadata will not be copied onto kept copies)."
            )
            lbl_meta_note = QLabel(note_txt, dlg)
            lbl_meta_note.setWordWrap(True)
            lbl_meta_note.setStyleSheet(f"color: {tok.text_secondary}; font-size: 11px;")
            lay.addWidget(lbl_meta_note)

        btns = QDialogButtonBox(QDialogButtonBox.Yes | QDialogButtonBox.No, dlg)
        btns.button(QDialogButtonBox.Yes).setText("Choose Folder & Move..." if is_backup else "Move to Recycle Bin")
        btns.button(QDialogButtonBox.No).setDefault(True)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)

        if dlg.exec() != QDialog.Accepted:
            return False

        if chk_merge is not None:
            self._merge_metadata_on_clean = bool(chk_merge.isChecked())
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/dup_merge_metadata", self._merge_metadata_on_clean)
        elif self._metadata_mode == "always":
            self._merge_metadata_on_clean = True
        else:
            self._merge_metadata_on_clean = False
        return True

    def _recycle_section_marked(
        self,
        section_groups: list[DuplicateGroup],
        *,
        confirm: bool = True,
    ) -> list[int]:
        """Move all marked photos in the given section groups to the Recycle Bin in-place."""
        self.stop_scan()
        pairs: list[tuple[DuplicateGroup, list[DuplicateMediaItem]]] = []
        tot_bytes = 0
        tot_count = 0
        for g in section_groups:
            marked = [it for it in g.items if it.is_selected_for_removal]
            if marked:
                pairs.append((g, marked))
                tot_count += len(marked)
                tot_bytes += sum(int(it.file_size) for it in marked)
        if tot_count == 0:
            return []

        s = float(tot_bytes)
        sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"
        if confirm and not self._confirm_cleanup_dialog(tot_count, sz_str, title="Recycle Section Duplicates"):
            return []

        from src.core.originals_vault import resolve_db_dir_from_repo
        from src.ui.trash_helpers import (
            load_send2trash,
            show_trash_failures_warning,
            trash_file_safe,
            trash_sidecars_and_backup,
        )

        send2trash = load_send2trash()
        db_dir = resolve_db_dir_from_repo(self.catalog_repo) if self.catalog_repo else None
        all_deleted: list[int] = []
        trash_failures: list[tuple[Path, str]] = []
        freed_bytes = 0
        for g, marked in pairs:
            rem_set = {it.media_id for it in marked}
            keep_item = next((it for it in g.items if it.media_id not in rem_set and not it.is_selected_for_removal), None)
            if keep_item is None:
                keep_item = next((it for it in g.items if it.media_id not in rem_set), None)
            grp_deleted: list[int] = []
            for it in marked:
                p = it.full_path
                ok, err = trash_file_safe(p, send2trash_fn=send2trash)
                if not ok:
                    trash_failures.append((p, err or "Failed to move file to Recycle Bin."))
                    continue
                backup_path = getattr(it, "original_backup_path", None)
                if backup_path is None and self.catalog_repo:
                    try:
                        backup_path = self.catalog_repo.get_media_detail(it.media_id).get("original_backup_path")
                    except Exception:
                        backup_path = None
                trash_sidecars_and_backup(
                    p,
                    original_backup_path=backup_path,
                    db_dir=db_dir,
                    send2trash_fn=send2trash,
                )
                grp_deleted.append(it.media_id)
                freed_bytes += int(it.file_size)
            if grp_deleted and self.catalog_repo:
                if self._merge_metadata_on_clean and keep_item is not None:
                    try:
                        merge_duplicate_metadata(self.catalog_repo, keep_item.media_id, grp_deleted)
                    except Exception:
                        pass
                self.catalog_repo.delete_media(grp_deleted)
            if grp_deleted:
                del_set = set(grp_deleted)
                g.items = [it for it in g.items if it.media_id not in del_set]
                if len(g.items) < 2:
                    self.groups = [existing for existing in self.groups if existing.group_id != g.group_id]
                elif not any(it.is_recommended_keep for it in g.items):
                    g.items[0].is_recommended_keep = True
                    g.items[0].is_selected_for_removal = False
                all_deleted.extend(grp_deleted)

        if all_deleted:
            self._populate_groups_list()
            self._update_summary_counts()
            self.duplicates_cleaned.emit(len(all_deleted), freed_bytes)
        if trash_failures:
            show_trash_failures_warning(self, trash_failures)
        return all_deleted

    def _move_marked_to_recycle_bin(self, *, visible_only: bool = False) -> None:
        self.stop_scan()
        target_groups = self._filtered_visible_groups() if visible_only else list(self.groups)
        items_to_remove = [it for g in target_groups for it in g.items if it.is_selected_for_removal]
        if not items_to_remove:
            return

        tot_bytes = sum(it.file_size for it in items_to_remove)
        s = float(tot_bytes)
        sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"
        breakdown = self._format_cleanup_breakdown(target_groups)

        if not self._confirm_cleanup_dialog(len(items_to_remove), sz_str, is_backup=False, breakdown=breakdown):
            return

        from src.core.originals_vault import resolve_db_dir_from_repo
        from src.ui.trash_helpers import (
            load_send2trash,
            show_trash_failures_warning,
            trash_file_safe,
            trash_sidecars_and_backup,
        )

        send2trash = load_send2trash()
        db_dir = resolve_db_dir_from_repo(self.catalog_repo) if self.catalog_repo else None
        deleted_mids: list[int] = []
        freed_bytes = 0
        trash_failures: list[tuple[Path, str]] = []
        for it in items_to_remove:
            p = it.full_path
            ok, err = trash_file_safe(p, send2trash_fn=send2trash)
            if not ok:
                trash_failures.append((p, err or "Failed to move file to Recycle Bin."))
                continue
            backup_path = getattr(it, "original_backup_path", None)
            if backup_path is None and self.catalog_repo:
                try:
                    backup_path = self.catalog_repo.get_media_detail(it.media_id).get("original_backup_path")
                except Exception:
                    backup_path = None
            trash_sidecars_and_backup(
                p,
                original_backup_path=backup_path,
                db_dir=db_dir,
                send2trash_fn=send2trash,
            )
            deleted_mids.append(it.media_id)
            freed_bytes += int(it.file_size or 0)

        if trash_failures:
            show_trash_failures_warning(self, trash_failures)

        if not deleted_mids:
            return

        if self.catalog_repo:
            self._merge_group_metadata_before_delete(set(deleted_mids))
            self.catalog_repo.delete_media(deleted_mids)

        del_set = set(deleted_mids)
        remaining_groups: list[DuplicateGroup] = []
        for g in self.groups:
            g.items = [it for it in g.items if it.media_id not in del_set]
            if len(g.items) >= 2:
                if not any(it.is_recommended_keep for it in g.items):
                    g.items[0].is_recommended_keep = True
                    g.items[0].is_selected_for_removal = False
                remaining_groups.append(g)
        self.groups = remaining_groups

        fs = float(freed_bytes)
        freed_str = f"{fs / (1024 ** 2):.1f} MB" if fs >= 1024 ** 2 else f"{fs / 1024:.0f} KB"
        self.duplicates_cleaned.emit(len(deleted_mids), freed_bytes)
        if self.groups:
            self._populate_groups_list()
            self._update_summary_counts()
            QMessageBox.information(
                self,
                "Duplicates Cleaned",
                f"Moved {len(deleted_mids)} duplicate files to the Recycle Bin, recovering {freed_str}.",
            )
        else:
            self._clear_workspace()
            if hasattr(self, "focus_stage"):
                self.focus_stage.set_groups([], self.groups, {}, card_width=self._card_size)
            self._update_type_filter_counts()
            self._update_summary_counts()
            QMessageBox.information(
                self,
                "Duplicates Cleaned",
                f"Successfully moved {len(deleted_mids)} duplicate files to the Recycle Bin, recovering {freed_str}.",
            )
            self.back_to_gallery_requested.emit()

    def _move_marked_to_backup(self) -> None:
        self.stop_scan()
        items_to_remove = [it for g in self.groups for it in g.items if it.is_selected_for_removal]
        if not items_to_remove:
            return

        tot_bytes = sum(it.file_size for it in items_to_remove)
        s = float(tot_bytes)
        sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"

        if not self._confirm_cleanup_dialog(len(items_to_remove), sz_str, is_backup=True):
            return

        dest_folder = QFileDialog.getExistingDirectory(self, "Select Folder to Move Marked Photos Into")
        if not dest_folder:
            return

        dest_path = Path(dest_folder)
        moved_count = 0
        moved_bytes = 0
        deleted_mids: list[int] = []

        import shutil
        for it in items_to_remove:
            src = it.full_path
            if src.exists():
                dst = dest_path / src.name
                if dst.exists():
                    dst = dest_path / f"{src.stem}_dup_{int(it.mtime)}{src.suffix}"
                try:
                    shutil.move(str(src), str(dst))
                    moved_count += 1
                    moved_bytes += int(it.file_size or 0)
                    deleted_mids.append(it.media_id)
                    # Move matching external developer sidecars (.xmp, .dop, .pp3, .arp, .gcd).
                    from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

                    for sc_src, kind in find_sidecar_companions(src):
                        sc_dst = sidecar_target_path(dst, kind)
                        if not sc_dst.exists():
                            try:
                                shutil.move(str(sc_src), str(sc_dst))
                            except Exception:
                                pass
                except Exception:
                    pass

        if not deleted_mids:
            return

        if self.catalog_repo:
            self._merge_group_metadata_before_delete(set(deleted_mids))
            self.catalog_repo.delete_media(deleted_mids)

        del_set = set(deleted_mids)
        remaining_groups: list[DuplicateGroup] = []
        for g in self.groups:
            g.items = [it for it in g.items if it.media_id not in del_set]
            if len(g.items) >= 2:
                if not any(it.is_recommended_keep for it in g.items):
                    g.items[0].is_recommended_keep = True
                    g.items[0].is_selected_for_removal = False
                remaining_groups.append(g)
        self.groups = remaining_groups

        self.duplicates_cleaned.emit(moved_count, moved_bytes)
        if self.groups:
            self._populate_groups_list()
            self._update_summary_counts()
            QMessageBox.information(
                self,
                "Duplicates Moved",
                f"Moved {moved_count} duplicate files into:\n{dest_folder}",
            )
        else:
            self._clear_workspace()
            if hasattr(self, "focus_stage"):
                self.focus_stage.set_groups([], self.groups, {}, card_width=self._card_size)
            self._update_type_filter_counts()
            self._update_summary_counts()
            QMessageBox.information(
                self,
                "Duplicates Moved",
                f"Moved {moved_count} duplicate files into:\n{dest_folder}",
            )
            self.back_to_gallery_requested.emit()


class DuplicateFinderDialog(QDialog):
    """
    State-of-the-art Duplicate & Burst Finder dialog wrapper around DuplicateFinderView.
    Ensures 100% crash-free teardown and thread termination on close.
    """

    duplicates_cleaned = Signal(int, int)

    def __init__(
        self,
        parent: QWidget | None = None,
        engine: Any = None,
        current_records: Sequence[dict[str, Any]] | None = None,
        is_dark: bool = False,
        theme_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find Duplicates & Bursts — Essentials Photo Gallery")
        self.resize(1260, 820)
        self.setMinimumSize(1050, 680)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = DuplicateFinderView(
            engine=engine,
            parent=self,
            current_records=current_records,
            is_dark=is_dark,
            theme_name=theme_name,
        )
        layout.addWidget(self.view)

        self.view.back_to_gallery_requested.connect(self.accept)
        self.view.duplicates_cleaned.connect(self.duplicates_cleaned.emit)

        # Trigger initial scan
        self.view.start_scan()

    @property
    def is_dark(self) -> bool:
        return self.view.is_dark

    def set_dark_mode(self, is_dark: bool) -> None:
        self.view.set_dark_mode(is_dark)

    def apply_theme_mode(self, theme_name: str) -> None:
        self.view.apply_theme_mode(theme_name)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(self, bool(self.view.is_dark))

    def __getattr__(self, name: str) -> Any:
        return getattr(self.view, name)

    def closeEvent(self, event: Any) -> None:
        """Crash prevention: safely cancel scan worker before destroying dialog."""
        self.view.stop_scan()
        super().closeEvent(event)

    def reject(self) -> None:
        """Crash prevention: safely cancel scan worker when dialog is dismissed."""
        self.view.stop_scan()
        super().reject()
