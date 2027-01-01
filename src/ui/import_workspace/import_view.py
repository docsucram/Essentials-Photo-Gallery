"""
Main full-window Import Workspace coordinator (`src/ui/import_workspace/import_view.py`).

3-pane `QSplitter`:
  ImportSourcesPanel | Center Review Area (filter strip + banners + ImportGridView / empty state) | ImportDestinationPanel
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.core.import_engine import (
    ImportCandidate,
    ImportPlanEntry,
    ImportSourceInfo,
    ImportTransferSummary,
    SUPPORTED_PHOTO_EXTS,
    SUPPORTED_VIDEO_EXTS,
    build_single_file_candidate,
    classify_duplicate_status,
    discover_cloud_roots,
    discover_import_sources,
    execute_import_plan,
    pair_raw_jpeg_candidates,
    plan_import_destinations,
    scan_folder_candidates,
    suggest_group_location_name,
)
from src.core.lan_phone_transfer import LanPhoneTransferServer, detect_local_lan_ips
from src.ui.app_state_helper import get_app_settings
from src.ui.icon_provider import make_wlpg_icon
from src.ui.import_workspace.import_grid import (
    DEFAULT_CARD_SIZE,
    MAX_CARD_SIZE,
    MIN_CARD_SIZE,
    ImportGridView,
    ImportGroupData,
)
from src.ui.import_workspace.import_panels import (
    LAN_WIFI_SOURCE_ID,
    ImportDestinationPanel,
    ImportSourcesPanel,
)
from src.ui.import_workspace.lan_transfer_panel import LanTransferPanel
from src.ui.search_scope_bar import (
    make_scope_pill_icon,
    scope_bar_container_qss,
    scope_pill_qss,
    scope_search_input_qss,
)
from src.ui.theme_tokens import ThemeTokens, button_qss, get_theme_tokens, menu_stylesheet
from src.utils.wpd_mtp import MtpDeviceSession

logger = logging.getLogger(__name__)


class _DiscoverySignals(QObject):
    finished = Signal(int, object, object, bool)  # (gen, list[ImportSourceInfo], list[cloud_roots], auto_select_new)


class _SourceDiscoveryWorker(QRunnable):
    def __init__(
        self,
        gen: int,
        recent_folders: list[str],
        pinned_folders: list[str],
        hidden_source_ids: list[str],
        auto_select_new: bool,
        signals: _DiscoverySignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._recent = recent_folders
        self._pinned = pinned_folders
        self._hidden = hidden_source_ids
        self._auto_select_new = auto_select_new
        self._signals = signals

    def run(self) -> None:
        try:
            sources = discover_import_sources(
                recent_folders=self._recent,
                pinned_folders=self._pinned,
                hidden_source_ids=self._hidden,
                include_hidden=True,
            )
        except Exception as exc:
            logger.debug("Background import source discovery failed: %s", exc)
            sources = []
        try:
            cloud_roots = discover_cloud_roots()
        except Exception as exc:
            logger.debug("Background cloud root discovery failed: %s", exc)
            cloud_roots = []
        try:
            self._signals.finished.emit(self._gen, sources, cloud_roots, self._auto_select_new)
        except RuntimeError:
            pass


class _ScanSignals(QObject):
    progress = Signal(int, int)  # (gen, count)
    finished = Signal(int, object, object, str)  # (gen, list[ImportCandidate], dict[str, str], error_msg)


class _ImportScanWorker(QRunnable):
    def __init__(
        self,
        gen: int,
        source: ImportSourceInfo,
        catalog_repo: Any,
        cancel_ev: threading.Event,
        signals: _ScanSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._gen = gen
        self._source = source
        self._repo = catalog_repo
        self._cancel = cancel_ev
        self._signals = signals

    def run(self) -> None:
        err_msg = ""
        candidates: list[ImportCandidate] = []
        group_locations: dict[str, str] = {}
        engine = getattr(self._repo, "engine", None)
        try:
            dedup = self._repo.load_import_dedup_index() if self._repo is not None else {}
            if self._source.kind == "mtp" and self._source.mtp_device_id:
                dev_id = self._source.mtp_device_id
                source_key = self._source.source_id
                all_exts = set(SUPPORTED_PHOTO_EXTS | SUPPORTED_VIDEO_EXTS)
                vid_exts = set(SUPPORTED_VIDEO_EXTS)
                with MtpDeviceSession(dev_id) as sess:
                    objs = sess.scan_media(
                        all_exts,
                        vid_exts,
                        progress_cb=lambda n: self._safe_emit_progress(n),
                        cancel_check=self._cancel.is_set,
                        fetch_thumbnails=False,
                    )
                for obj in objs:
                    if self._cancel.is_set():
                        break
                    ext = Path(obj.filename).suffix.lower()
                    dup_status = classify_duplicate_status(obj.filename, obj.file_size, obj.date_taken, dedup)
                    candidates.append(
                        ImportCandidate(
                            item_id=f"{source_key}|{obj.object_id}",
                            source_key=source_key,
                            source_path=Path(obj.relative_folder or "") / obj.filename,
                            filename=obj.filename,
                            stem=Path(obj.filename).stem,
                            ext=ext,
                            file_size=int(obj.file_size),
                            date_taken=obj.date_taken,
                            is_video=bool(obj.is_video),
                            is_raw=ext in SUPPORTED_PHOTO_EXTS and ext not in {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".heic", ".heif", ".avif", ".tif", ".tiff", ".bmp", ".gif", ".jxl", ".jxr", ".wdp", ".hdp", ".ico"},
                            is_cloud_only=False,
                            dup_status=dup_status,
                            selected=(dup_status == "new"),
                            mtp_device_id=dev_id,
                            mtp_object_id=obj.object_id,
                            thumbnail_bytes=obj.thumbnail_bytes,
                        )
                    )
            elif self._source.path is not None:
                candidates = scan_folder_candidates(
                    self._source.path,
                    dedup,
                    source_key=self._source.source_id,
                    cancel_check=self._cancel.is_set,
                    progress_cb=lambda n: self._safe_emit_progress(n),
                )
            if not self._cancel.is_set():
                candidates = pair_raw_jpeg_candidates(candidates)
                by_day: dict[str, list[ImportCandidate]] = defaultdict(list)
                for c in candidates:
                    by_day[c.date_taken.strftime("%Y-%m-%d")].append(c)
                for day_key, items in by_day.items():
                    if self._cancel.is_set():
                        break
                    loc = suggest_group_location_name(items)
                    if loc:
                        group_locations[day_key] = loc
        except Exception as exc:
            err_msg = str(exc)
            logger.warning("Import scan failed for %s: %s", self._source.label, exc)
        finally:
            if engine is not None and hasattr(engine, "close_thread_connections"):
                try:
                    engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._signals.finished.emit(self._gen, candidates, group_locations, err_msg)
        except RuntimeError:
            pass

    def _safe_emit_progress(self, count: int) -> None:
        try:
            self._signals.progress.emit(self._gen, int(count))
        except RuntimeError:
            pass


class _LanSignals(QObject):
    file_received = Signal(str)  # saved_path


class _TransferSignals(QObject):
    progress = Signal(int, int, str)  # (done, total, filename)
    finished = Signal(object, object, object)  # (ImportTransferSummary, list[int] media_ids, int|None album_id)


class _ImportTransferWorker(QRunnable):
    def __init__(
        self,
        entries: list[ImportPlanEntry],
        catalog_repo: Any,
        transfer_mode: str,
        delete_source: bool,
        backup_root: Path | None,
        dest_root: Path,
        apply_options: dict[str, Any],
        cancel_ev: threading.Event,
        signals: _TransferSignals,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._entries = entries
        self._repo = catalog_repo
        self._transfer_mode = transfer_mode
        self._delete_source = delete_source
        self._backup_root = backup_root
        self._dest_root = dest_root
        self._apply_options = apply_options
        self._cancel = cancel_ev
        self._signals = signals

    def run(self) -> None:
        from src.ui.import_workspace.import_ingest import ingest_imported_entries

        engine = getattr(self._repo, "engine", None)
        summary = ImportTransferSummary()
        ingested_ids: list[int] = []
        resolved_album_id: int | None = None
        try:
            summary = execute_import_plan(
                self._entries,
                catalog_repo=self._repo,
                transfer_mode="move" if self._transfer_mode == "move" else "copy",
                delete_source=self._delete_source,
                backup_root=self._backup_root,
                dest_root=self._dest_root,
                cancel_check=self._cancel.is_set,
                progress_cb=self._safe_emit_progress,
            )
            if summary.imported_entries and self._repo is not None:
                ingested_ids, resolved_album_id = ingest_imported_entries(
                    self._repo,
                    summary.imported_entries,
                    self._apply_options,
                    batch_id=summary.batch_id,
                )
        except Exception as exc:
            summary.errors.append(str(exc))
            summary.failed += 1
        finally:
            if engine is not None and hasattr(engine, "close_thread_connections"):
                try:
                    engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._signals.finished.emit(summary, ingested_ids, resolved_album_id)
        except RuntimeError:
            pass

    def _safe_emit_progress(self, done: int, total: int, filename: str) -> None:
        try:
            self._signals.progress.emit(done, total, filename)
        except RuntimeError:
            pass


class ImportWorkspaceView(QWidget):
    """Full-window virtualized Import Workspace."""

    MIN_CARD_SIZE = MIN_CARD_SIZE
    MAX_CARD_SIZE = MAX_CARD_SIZE
    DEFAULT_CARD_SIZE = DEFAULT_CARD_SIZE

    import_completed = Signal(object, object)  # (list[Path] created_folders, list[Path] imported_paths)
    view_imported_requested = Signal(object, object)  # (Path|None first_folder, int|None album_id)
    summary_state_changed = Signal(str)
    hide_imported_changed = Signal(bool)
    card_size_changed = Signal(int)
    close_requested = Signal()

    def __init__(self, catalog_repo: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.catalog_repo = catalog_repo
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._applied_theme_name: str | None = None
        self._sources: list[ImportSourceInfo] = []
        self._hidden_sources: list[ImportSourceInfo] = []
        self._active_source: ImportSourceInfo | None = None
        self._all_candidates: list[ImportCandidate] = []
        self._groups: list[ImportGroupData] = []
        self._group_events: dict[str, str] = {}
        self._group_locations: dict[str, str] = {}
        self._filter_mode: str = "all"  # "all" | "photos" | "raw" | "videos"
        self._date_filter: str = "all"  # "all" | "today" | "7d" | "30d" | "90d" | "this_month" | "this_year"
        self._group_by: str = self._load_group_by()  # "date" | "month" | "folder" | "none"
        self._group_descending: bool = self._load_group_descending()
        self._sort_by: str = self._load_sort_by()  # "date" | "name" | "size"
        self._sort_newest_first: bool = self._load_sort_newest_first()
        self._hide_imported: bool = self._load_hide_imported()
        self._raw_jpeg_mode: str = self._load_raw_jpeg_mode()  # "both" | "raw_only" | "jpg_only"
        self._scan_gen: int = 0
        self._discovery_gen: int = 0
        self._scanning: bool = False
        self._transferring: bool = False
        self._scan_cancel = threading.Event()
        self._transfer_cancel = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._active_workers: list[QRunnable] = []
        self._discovery_signals = _DiscoverySignals(self)
        self._discovery_signals.finished.connect(self._on_discovery_finished, Qt.ConnectionType.QueuedConnection)
        self._scan_signals = _ScanSignals(self)
        self._scan_signals.progress.connect(self._on_scan_progress, Qt.ConnectionType.QueuedConnection)
        self._scan_signals.finished.connect(self._on_scan_finished, Qt.ConnectionType.QueuedConnection)
        self._transfer_signals = _TransferSignals(self)
        self._transfer_signals.progress.connect(self._on_transfer_progress, Qt.ConnectionType.QueuedConnection)
        self._transfer_signals.finished.connect(self._on_transfer_finished, Qt.ConnectionType.QueuedConnection)
        self._lan_signals = _LanSignals(self)
        self._lan_signals.file_received.connect(self._on_lan_file_received, Qt.ConnectionType.QueuedConnection)
        self._lan_server: LanPhoneTransferServer | None = None
        self._lan_staging_dirs: list[Path] = []
        self._lan_dedup_index: dict[str, Any] = {}
        self._lan_received_count: int = 0
        self._lan_received_bytes: int = 0
        self._current_plan: list[ImportPlanEntry] = []
        self._last_imported_folder: Path | None = None
        self._last_imported_album_id: int | None = None
        self._last_imported_media_ids: list[int] = []
        self._completion_dialog: QWidget | None = None

        self._build_ui()
        self.dest_panel.refresh_albums_list(self.catalog_repo)
        self.dest_panel.refresh_tags_list(self.catalog_repo)
        self.apply_theme_mode(self._tokens.name)
        self.refresh_sources()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.sources_panel = ImportSourcesPanel(self.splitter)
        self.sources_panel.source_selected.connect(self.select_source)
        self.sources_panel.refresh_requested.connect(self.refresh_sources)
        self.sources_panel.browse_requested.connect(self.browse_source_folder)
        self.sources_panel.add_pinned_requested.connect(self.add_pinned_folder)
        self.sources_panel.browse_cloud_root_requested.connect(self.browse_cloud_root)
        self.sources_panel.pin_requested.connect(self.pin_source)
        self.sources_panel.unpin_requested.connect(self.unpin_source)
        self.sources_panel.hide_requested.connect(self.hide_source)
        self.sources_panel.unhide_requested.connect(self.unhide_source)
        self.sources_panel.unhide_all_requested.connect(self.unhide_all_sources)
        self.sources_panel.remove_recent_requested.connect(self.remove_recent_source)
        self.sources_panel.clear_recent_requested.connect(self.clear_recent_folders)
        self.sources_panel.scan_entire_drive_requested.connect(self.scan_entire_drive)
        self.sources_panel.lan_transfer_requested.connect(self.start_lan_transfer)

        # Center Review Area
        center = QWidget(self.splitter)
        clay = QVBoxLayout(center)
        clay.setContentsMargins(0, 0, 0, 0)
        clay.setSpacing(0)

        # Single-line Filter & Scope Bar (aligned visually with SearchScopeBar Row 1)
        self.filter_strip = QFrame(center)
        self.filter_strip.setObjectName("ImportFilterBar")
        self.filter_strip.setFixedHeight(38)
        flay = QHBoxLayout(self.filter_strip)
        flay.setContentsMargins(10, 4, 10, 4)
        flay.setSpacing(6)

        self.txt_filename_filter = QLineEdit(self.filter_strip)
        self.txt_filename_filter.setObjectName("ImportFilenameFilter")
        self.txt_filename_filter.addAction(
            make_wlpg_icon("text_search", 14), QLineEdit.ActionPosition.LeadingPosition
        )
        self.txt_filename_filter.setPlaceholderText("Filter by filename…")
        self.txt_filename_filter.setClearButtonEnabled(True)
        self.txt_filename_filter.setMinimumWidth(150)
        self.txt_filename_filter.setMaximumWidth(280)
        self.txt_filename_filter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.txt_filename_filter.setFixedHeight(26)
        self.txt_filename_filter.textChanged.connect(lambda _t: self._rebuild_groups_and_refresh())
        self.txt_search = self.txt_filename_filter
        flay.addWidget(self.txt_filename_filter, 1)

        self._filter_buttons: dict[str, QPushButton] = {}
        for mode_key, label in (("all", "All (0)"), ("photos", "Photos (0)"), ("raw", "RAW (0)"), ("videos", "Videos (0)")):
            btn = QPushButton(label, self.filter_strip)
            btn.setCheckable(True)
            btn.setChecked(mode_key == "all")
            btn.setFixedHeight(24)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, mk=mode_key: self.set_filter_mode(mk))
            self._filter_buttons[mode_key] = btn
            flay.addWidget(btn)

        flay.addStretch(1)

        self._date_filter_labels: dict[str, str] = {
            "all": "All dates",
            "7d": "Last 7 days",
            "30d": "Last 30 days",
            "90d": "Last 90 days",
            "today": "Today",
            "this_month": "This month",
            "this_year": "This year",
        }
        self._sort_by_labels: dict[str, str] = {
            "date": "Date taken",
            "name": "Filename",
            "size": "File size",
        }
        self._group_by_menu_labels: list[tuple[str, str]] = [
            ("date", "Date (Day)"),
            ("month", "Month"),
            ("folder", "Source Folder"),
            ("none", "None (Flat)"),
        ]
        self._group_by_button_labels: dict[str, str] = {
            "date": "Date (Day)",
            "month": "Month",
            "folder": "Source Folder",
            "none": "None",
        }

        self.btn_date_filter = self._make_scope_pill("All dates", "date", "Filter items by date taken")
        self._date_filter_menu = QMenu(self.btn_date_filter)
        self._date_filter_actions: dict[str, Any] = {}
        date_grp = QActionGroup(self._date_filter_menu)
        date_grp.setExclusive(True)
        for key in ("all", "7d", "30d", "90d"):
            act = self._date_filter_menu.addAction(self._date_filter_labels[key])
            act.setCheckable(True)
            act.setChecked(self._date_filter == key)
            date_grp.addAction(act)
            act.triggered.connect(lambda _c=False, dk=key: self.set_date_filter(dk))
            self._date_filter_actions[key] = act
        self.btn_date_filter.setMenu(self._date_filter_menu)
        flay.addWidget(self.btn_date_filter)

        self.btn_sort_order = self._make_scope_pill(
            self._sort_by_labels.get(self._sort_by, "Date taken"),
            "sort",
            "Sort items within groups",
        )
        self._sort_menu = QMenu(self.btn_sort_order)
        self._rebuild_sort_menu()
        self.btn_sort_order.setMenu(self._sort_menu)
        flay.addWidget(self.btn_sort_order)

        self.btn_group_by = self._make_scope_pill(
            self._group_by_button_labels.get(self._group_by, "Date (Day)"),
            "group",
            "Choose how items are grouped in the import grid",
        )
        self._group_by_menu = QMenu(self.btn_group_by)
        self._group_by_actions: dict[str, Any] = {}
        self._rebuild_group_menu()
        self.btn_group_by.setMenu(self._group_by_menu)
        flay.addWidget(self.btn_group_by)

        self.btn_import_filter = self._make_scope_pill("Filter", "filter", "Import filter options")
        self._import_filter_menu = QMenu(self.btn_import_filter)
        self._import_scope_group = QActionGroup(self._import_filter_menu)
        self._import_scope_group.setExclusive(True)
        self._act_show_all_items = self._import_filter_menu.addAction("All items (0)")
        self._act_show_all_items.setCheckable(True)
        self._act_show_all_items.setChecked(not self._hide_imported)
        self._import_scope_group.addAction(self._act_show_all_items)
        self._act_show_all_items.triggered.connect(lambda _c=False: self.set_hide_imported(False))

        self._act_hide_imported = self._import_filter_menu.addAction("New items only (0)")
        self._act_hide_imported.setCheckable(True)
        self._act_hide_imported.setChecked(self._hide_imported)
        self._import_scope_group.addAction(self._act_hide_imported)
        self._act_hide_imported.triggered.connect(lambda _c=False: self.set_hide_imported(True))
        self.btn_import_filter.setMenu(self._import_filter_menu)
        flay.addWidget(self.btn_import_filter)
        clay.addWidget(self.filter_strip)

        # Inline completion / disconnect / info banner
        self._banner_tone: str = "info"
        self.banner = QFrame(center)
        self.banner.setVisible(False)
        blay = QHBoxLayout(self.banner)
        blay.setContentsMargins(12, 5, 12, 5)
        blay.setSpacing(8)
        self.lbl_banner = QLabel("", self.banner)
        self.lbl_banner.setWordWrap(True)
        blay.addWidget(self.lbl_banner, 1)
        self.btn_banner_last_30d = QPushButton("Select Last 30 Days Only", self.banner)
        self.btn_banner_last_30d.setVisible(False)
        self.btn_banner_last_30d.clicked.connect(self.select_last_30_days_only)
        blay.addWidget(self.btn_banner_last_30d)
        self.btn_banner_view = QPushButton("View Imported Photos", self.banner)
        self.btn_banner_view.setVisible(False)
        self.btn_banner_view.clicked.connect(
            lambda: self.view_imported_requested.emit(self._last_imported_folder, self._last_imported_album_id)
        )
        blay.addWidget(self.btn_banner_view)
        self.btn_banner_open_folder = QPushButton("Open Folder", self.banner)
        self.btn_banner_open_folder.setVisible(False)
        self.btn_banner_open_folder.setToolTip("Open the destination folder in File Explorer")
        self.btn_banner_open_folder.clicked.connect(self._open_last_imported_folder)
        blay.addWidget(self.btn_banner_open_folder)
        self.btn_banner_resume = QPushButton("Refresh & Resume", self.banner)
        self.btn_banner_resume.setVisible(False)
        self.btn_banner_resume.clicked.connect(lambda: (self.banner.setVisible(False), self.refresh_sources()))
        blay.addWidget(self.btn_banner_resume)
        self.btn_banner_dismiss = QPushButton("Keep Importing", self.banner)
        self.btn_banner_dismiss.clicked.connect(lambda: self.banner.setVisible(False))
        blay.addWidget(self.btn_banner_dismiss)
        self.banner.setVisible(False)
        clay.addWidget(self.banner)

        # Inline Wi-Fi QR phone transfer panel (shown only during active LAN receive session)
        self.lan_panel = LanTransferPanel(center)
        self.lan_panel.setVisible(False)
        self.lan_panel.stop_requested.connect(lambda: self.stop_lan_transfer(cleanup_staging=False))
        clay.addWidget(self.lan_panel)

        # Center stack: Grid vs Empty/No-Device state
        self.center_stack = QStackedWidget(center)
        self.grid_view = ImportGridView(self.center_stack)
        self.grid_view.selection_changed.connect(self._recompute_plan_and_totals)
        self.grid_view.group_event_name_changed.connect(self._on_group_event_name_changed)
        self.grid_view.quick_preview_requested.connect(self.open_quick_preview)
        self.grid_view.card_size_changed.connect(self.card_size_changed.emit)
        self.center_stack.addWidget(self.grid_view)

        self.empty_card = QWidget(self.center_stack)
        elay = QVBoxLayout(self.empty_card)
        elay.addStretch(1)
        self.lbl_empty_title = QLabel("Ready to Import Photos & Videos", self.empty_card)
        self.lbl_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        elay.addWidget(self.lbl_empty_title)
        self.lbl_empty_sub = QLabel(
            "Connect a camera or smartphone (unlock your phone if prompted), insert an SD card, or pick a folder.",
            self.empty_card,
        )
        self.lbl_empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty_sub.setWordWrap(True)
        elay.addWidget(self.lbl_empty_sub)
        ebtns = QHBoxLayout()
        ebtns.addStretch(1)
        self.btn_empty_show_all = QPushButton("Show All Items (0)", self.empty_card)
        self.btn_empty_show_all.setVisible(False)
        self.btn_empty_show_all.clicked.connect(lambda: self.set_hide_imported(False))
        ebtns.addWidget(self.btn_empty_show_all)
        self.btn_empty_browse = QPushButton("Browse for Folder…", self.empty_card)
        self.btn_empty_browse.clicked.connect(self.browse_source_folder)
        ebtns.addWidget(self.btn_empty_browse)
        self.btn_empty_refresh = QPushButton("Refresh Devices", self.empty_card)
        self.btn_empty_refresh.clicked.connect(self.refresh_sources)
        ebtns.addWidget(self.btn_empty_refresh)
        ebtns.addStretch(1)
        elay.addLayout(ebtns)
        elay.addStretch(1)
        self.center_stack.addWidget(self.empty_card)
        clay.addWidget(self.center_stack, 1)

        # Right Destination Inspector
        self.dest_panel = ImportDestinationPanel(self.splitter)
        self.dest_panel.options_changed.connect(self._recompute_plan_and_totals)
        self.dest_panel.import_requested.connect(self.start_import)
        self.dest_panel.cancel_requested.connect(self.cancel_import)
        self.dest_panel.preview_folder_clicked.connect(self.scroll_to_destination_folder)

        self.splitter.addWidget(self.sources_panel)
        self.splitter.addWidget(center)
        self.splitter.addWidget(self.dest_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([224, 660, 328])
        root.addWidget(self.splitter)
        self.center_stack.setCurrentWidget(self.empty_card)

    # ------------------------------------------------------------------
    # Public API & Zoom
    # ------------------------------------------------------------------

    def card_size(self) -> int:
        return self.grid_view.card_size()

    def set_card_size(self, px: int) -> None:
        self.grid_view.set_card_size(px)

    def set_sources_pane_visible(self, visible: bool) -> None:
        self.sources_panel.setVisible(bool(visible))

    def _make_scope_pill(self, label: str, icon_kind: str, tooltip: str) -> QToolButton:
        btn = QToolButton(self.filter_strip)
        btn.setProperty("_pill_icon_kind", icon_kind)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        btn.setText(label)
        btn.setIcon(make_scope_pill_icon(icon_kind, self._tokens.is_dark, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedHeight(24)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        return btn

    def _rebuild_sort_menu(self) -> None:
        self._sort_menu.clear()
        hdr = self._sort_menu.addAction("Sort by")
        hdr.setEnabled(False)
        sort_grp = QActionGroup(self._sort_menu)
        sort_grp.setExclusive(True)
        for key in ("date", "name", "size"):
            act = self._sort_menu.addAction(self._sort_by_labels[key])
            act.setCheckable(True)
            act.setChecked(self._sort_by == key)
            sort_grp.addAction(act)
            act.triggered.connect(lambda _c=False, sk=key: self.set_sort_by(sk))
        self._sort_menu.addSeparator()
        dir_grp = QActionGroup(self._sort_menu)
        dir_grp.setExclusive(True)
        for lbl, newest in (("Newest / Descending", True), ("Oldest / Ascending", False)):
            act = self._sort_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._sort_newest_first is newest)
            dir_grp.addAction(act)
            act.triggered.connect(lambda _c=False, nf=newest: self.set_sort_newest_first(nf))

    def _rebuild_group_menu(self) -> None:
        self._group_by_menu.clear()
        self._group_by_actions = {}
        hdr = self._group_by_menu.addAction("Group by")
        hdr.setEnabled(False)
        grp_group = QActionGroup(self._group_by_menu)
        grp_group.setExclusive(True)
        for key, lbl in self._group_by_menu_labels:
            act = self._group_by_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._group_by == key)
            grp_group.addAction(act)
            act.triggered.connect(lambda _c=False, gk=key: self.set_group_by(gk))
            self._group_by_actions[key] = act
        self._group_by_menu.addSeparator()
        dir_grp = QActionGroup(self._group_by_menu)
        dir_grp.setExclusive(True)
        dir_enabled = self._group_by != "none"
        for lbl, desc in (("Newest / Descending", True), ("Oldest / Ascending", False)):
            act = self._group_by_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._group_descending is desc)
            act.setEnabled(dir_enabled)
            dir_grp.addAction(act)
            act.triggered.connect(lambda _c=False, d=desc: self.set_group_descending(d))

    def _load_sort_by(self) -> str:
        try:
            raw = str(get_app_settings().value("import/sort_by", "date") or "date").strip().lower()
            return raw if raw in ("date", "name", "size") else "date"
        except Exception:
            return "date"

    def _load_sort_newest_first(self) -> bool:
        try:
            raw = get_app_settings().value("import/sort_newest_first", True)
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() not in ("false", "0", "no")
        except Exception:
            return True

    def _load_hide_imported(self) -> bool:
        try:
            raw = get_app_settings().value("import/hide_imported", False)
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() in ("true", "1", "yes")
        except Exception:
            return False

    def _load_raw_jpeg_mode(self) -> str:
        try:
            raw = str(get_app_settings().value("import/raw_jpeg_mode", "both") or "both").strip().lower()
            return raw if raw in ("both", "raw_only", "jpg_only") else "both"
        except Exception:
            return "both"

    def _load_group_by(self) -> str:
        try:
            raw = str(get_app_settings().value("import/group_by", "date") or "date").strip().lower()
            return raw if raw in ("date", "month", "folder", "none") else "date"
        except Exception:
            return "date"

    def _load_group_descending(self) -> bool:
        try:
            raw = get_app_settings().value("import/group_descending", True)
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() not in ("false", "0", "no")
        except Exception:
            return True

    def reload_settings(self) -> None:
        """Reload Import Workspace defaults from app settings (called on Options OK/Apply)."""
        self._group_by = self._load_group_by()
        self._group_descending = self._load_group_descending()
        if hasattr(self, "btn_group_by"):
            self.btn_group_by.setText(self._group_by_button_labels.get(self._group_by, "Date (Day)"))
            self._rebuild_group_menu()
        self._sort_by = self._load_sort_by()
        self._sort_newest_first = self._load_sort_newest_first()
        if hasattr(self, "btn_sort_order"):
            self.btn_sort_order.setText(self._sort_by_labels.get(self._sort_by, "Date taken"))
            self._rebuild_sort_menu()
        self._hide_imported = self._load_hide_imported()
        self._raw_jpeg_mode = self._load_raw_jpeg_mode()
        self._sync_scope_menu_checks()
        if hasattr(self, "dest_panel") and hasattr(self.dest_panel, "reload_settings"):
            self.dest_panel.reload_settings()
        self._rebuild_groups_and_refresh()

    def set_group_by(self, mode: str) -> None:
        self.set_group_order(mode, self._group_descending)

    def set_group_descending(self, descending: bool) -> None:
        self.set_group_order(self._group_by, descending)

    def set_group_order(self, mode: str, descending: bool) -> None:
        valid = ("date", "month", "folder", "none")
        self._group_by = mode if mode in valid else "date"
        self._group_descending = bool(descending)
        self.btn_group_by.setText(self._group_by_button_labels.get(self._group_by, "Date (Day)"))
        self._rebuild_group_menu()
        try:
            settings = get_app_settings()
            settings.setValue("import/group_by", self._group_by)
            settings.setValue("import/group_descending", self._group_descending)
        except Exception:
            pass
        self._rebuild_groups_and_refresh()

    def scan_entire_drive(self, src: ImportSourceInfo) -> None:
        root = src.drive_root or src.path
        if root is None or not root.is_dir():
            return
        if src.kind == "phone_link":
            base_name = src.label.replace(" (Phone Link)", "").strip() or "Phone"
            full_src = ImportSourceInfo(
                source_id=f"{src.source_id}:full",
                label=f"{base_name} (Phone Link)",
                kind="phone_link",
                path=root,
                has_dcim=src.has_dcim,
                drive_root=None,
            )
        else:
            drive_label = str(root).rstrip("\\/")
            full_src = ImportSourceInfo(
                source_id=f"{src.source_id}:full",
                label=f"Removable Drive ({drive_label})",
                kind="sd_card",
                path=root,
                has_dcim=src.has_dcim,
                drive_root=None,
            )
        self.select_source(full_src)

    def scroll_to_destination_folder(self, rel_path: str) -> None:
        target_rel = "" if rel_path == "." else rel_path
        for entry in self._current_plan:
            entry_rel = entry.rel_folder or ""
            if entry_rel == target_rel:
                self.grid_view.scroll_to_item_id(entry.candidate.item_id)
                return

    def set_date_filter(self, mode: str) -> None:
        valid = ("all", "today", "7d", "30d", "90d", "this_month", "this_year")
        self._date_filter = mode if mode in valid else "all"
        self.btn_date_filter.setText(self._date_filter_labels.get(self._date_filter, "All dates"))
        for key, act in getattr(self, "_date_filter_actions", {}).items():
            act.setChecked(key == self._date_filter)
        if self._date_filter != "all" and self.btn_banner_last_30d.isVisible():
            self.banner.setVisible(False)
        self._rebuild_groups_and_refresh()

    def set_sort_by(self, sort_by: str) -> None:
        self.set_sort_order(sort_by, self._sort_newest_first)

    def set_sort_order(self, sort_by: str, newest_first: bool) -> None:
        self._sort_by = sort_by if sort_by in ("date", "name", "size") else "date"
        self._sort_newest_first = bool(newest_first)
        self.btn_sort_order.setText(self._sort_by_labels.get(self._sort_by, "Date taken"))
        self._rebuild_sort_menu()
        try:
            settings = get_app_settings()
            settings.setValue("import/sort_by", self._sort_by)
            settings.setValue("import/sort_newest_first", self._sort_newest_first)
        except Exception:
            pass
        self._rebuild_groups_and_refresh()

    def set_sort_newest_first(self, newest_first: bool) -> None:
        self.set_sort_order(self._sort_by, newest_first)

    def _sort_candidates(self, items: list[ImportCandidate]) -> list[ImportCandidate]:
        if self._sort_by == "name":
            return sorted(items, key=lambda it: it.filename.lower(), reverse=self._sort_newest_first)
        if self._sort_by == "size":
            return sorted(items, key=lambda it: (it.file_size, it.filename.lower()), reverse=self._sort_newest_first)
        return sorted(items, key=lambda it: it.date_taken, reverse=self._sort_newest_first)

    def select_last_30_days_only(self) -> None:
        cutoff = datetime.now() - timedelta(days=30)
        for c in self._all_candidates:
            keep = c.dup_status == "new" and c.date_taken >= cutoff
            c.selected = keep
            if c.companion_item is not None:
                c.companion_item.selected = keep
        self.set_date_filter("30d")
        self.banner.setVisible(False)

    def _matches_date_filter(self, dt: datetime, now: datetime | None = None) -> bool:
        mode = self._date_filter
        if mode == "all":
            return True
        ref = now or datetime.now()
        if mode == "today":
            return dt.date() == ref.date()
        if mode == "7d":
            return dt >= (ref - timedelta(days=7))
        if mode == "30d":
            return dt >= (ref - timedelta(days=30))
        if mode == "90d":
            return dt >= (ref - timedelta(days=90))
        if mode == "this_month":
            return dt.year == ref.year and dt.month == ref.month
        if mode == "this_year":
            return dt.year == ref.year
        return True

    def set_filter_mode(self, mode: str) -> None:
        self._filter_mode = mode if mode in ("all", "photos", "raw", "videos") else "all"
        for k, b in self._filter_buttons.items():
            b.setChecked(k == self._filter_mode)
        self._style_filter_buttons()
        self._rebuild_groups_and_refresh()

    def _sync_scope_menu_checks(self) -> None:
        if hasattr(self, "_act_show_all_items"):
            self._act_show_all_items.blockSignals(True)
            self._act_show_all_items.setChecked(not self._hide_imported)
            self._act_show_all_items.blockSignals(False)
        if hasattr(self, "_act_hide_imported"):
            self._act_hide_imported.blockSignals(True)
            self._act_hide_imported.setChecked(self._hide_imported)
            self._act_hide_imported.blockSignals(False)

    def set_hide_imported(self, hide: bool) -> None:
        new_val = bool(hide)
        changed = new_val != self._hide_imported
        self._hide_imported = new_val
        self._sync_scope_menu_checks()
        if changed:
            self.hide_imported_changed.emit(self._hide_imported)
        self._rebuild_groups_and_refresh()
        self._sync_all_imported_banner()

    def set_raw_jpeg_mode(self, mode: str) -> None:
        if mode in ("both", "raw_only", "jpg_only"):
            self._raw_jpeg_mode = mode
            try:
                get_app_settings().setValue("import/raw_jpeg_mode", self._raw_jpeg_mode)
            except Exception:
                pass
            self._recompute_plan_and_totals()

    def _open_last_imported_folder(self) -> None:
        if self._last_imported_folder is not None and self._last_imported_folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_imported_folder)))

    def select_all_new(self) -> None:
        for c in self._filtered_candidates():
            val = (c.dup_status == "new")
            c.selected = val
            if c.companion_item is not None:
                c.companion_item.selected = val
        self.grid_view.viewport().update()
        self._recompute_plan_and_totals()

    def select_none(self) -> None:
        for c in self._filtered_candidates():
            c.selected = False
            if c.companion_item is not None:
                c.companion_item.selected = False
        self.grid_view.viewport().update()
        self._recompute_plan_and_totals()

    def _load_str_list_setting(self, key: str, *, limit: int | None = None) -> list[str]:
        try:
            raw = get_app_settings().value(key, [])
            if isinstance(raw, list):
                items = [str(x).strip() for x in raw if str(x).strip()]
            elif isinstance(raw, str) and raw.strip():
                items = [raw.strip()]
            else:
                items = []
            return items[:limit] if limit is not None else items
        except Exception:
            return []

    def _save_str_list_setting(self, key: str, items: list[str]) -> None:
        try:
            get_app_settings().setValue(key, items)
        except Exception:
            pass

    def _load_recent_folders(self) -> list[str]:
        return self._load_str_list_setting("import/recent_folders", limit=6)

    def _save_recent_folder(self, folder: Path) -> None:
        norm = str(folder)
        rec = [r for r in self._load_recent_folders() if os.path.normcase(r) != os.path.normcase(norm)]
        rec.insert(0, norm)
        self._save_str_list_setting("import/recent_folders", rec[:6])

    def _load_pinned_folders(self) -> list[str]:
        return self._load_str_list_setting("import/pinned_folders")

    def _load_hidden_source_ids(self) -> list[str]:
        return self._load_str_list_setting("import/hidden_sources")

    def _norm_real_key(self, p: Path | str) -> str:
        try:
            return os.path.normcase(os.path.realpath(str(p)))
        except OSError:
            return os.path.normcase(os.path.normpath(str(p)))

    def add_pinned_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Folder to Pin to Sources")
        if not chosen:
            return
        p = Path(chosen)
        norm = self._norm_real_key(p)
        pinned = self._load_pinned_folders()
        if not any(self._norm_real_key(x) == norm for x in pinned):
            pinned.append(str(p))
            self._save_str_list_setting("import/pinned_folders", pinned)
        self.refresh_sources()

    def browse_cloud_root(self, cloud_root: Path | str, provider_label: str = "Cloud Drive") -> None:
        start = str(cloud_root) if cloud_root else ""
        chosen = QFileDialog.getExistingDirectory(self, f"Browse {provider_label} Folder", start)
        if not chosen:
            return
        self.select_source_path(Path(chosen))

    def pin_source(self, src: ImportSourceInfo) -> None:
        if src.path is None:
            return
        norm = self._norm_real_key(src.path)
        pinned = self._load_pinned_folders()
        if not any(self._norm_real_key(x) == norm for x in pinned):
            pinned.append(str(src.path))
            self._save_str_list_setting("import/pinned_folders", pinned)
        # Ensure it's not hidden if explicitly pinned
        hidden = [sid for sid in self._load_hidden_source_ids() if sid != src.source_id]
        self._save_str_list_setting("import/hidden_sources", hidden)
        self.refresh_sources()

    def unpin_source(self, src: ImportSourceInfo) -> None:
        if src.path is None:
            return
        norm = self._norm_real_key(src.path)
        pinned = [x for x in self._load_pinned_folders() if self._norm_real_key(x) != norm]
        self._save_str_list_setting("import/pinned_folders", pinned)
        self.refresh_sources()

    def hide_source(self, src: ImportSourceInfo) -> None:
        hidden = self._load_hidden_source_ids()
        if src.source_id not in hidden:
            hidden.append(src.source_id)
            self._save_str_list_setting("import/hidden_sources", hidden)
        self.refresh_sources()

    def unhide_source(self, source_id: str) -> None:
        hidden = [sid for sid in self._load_hidden_source_ids() if sid != source_id]
        self._save_str_list_setting("import/hidden_sources", hidden)
        self.refresh_sources()

    def unhide_all_sources(self) -> None:
        self._save_str_list_setting("import/hidden_sources", [])
        self.refresh_sources()

    def remove_recent_source(self, src: ImportSourceInfo) -> None:
        if src.path is None:
            return
        norm = self._norm_real_key(src.path)
        rec = [r for r in self._load_recent_folders() if self._norm_real_key(r) != norm]
        self._save_str_list_setting("import/recent_folders", rec)
        self.refresh_sources()

    def clear_recent_folders(self) -> None:
        self._save_str_list_setting("import/recent_folders", [])
        self.refresh_sources()

    def refresh_sources(self) -> None:
        """Runs import source discovery off-thread so WPD COM enumeration never stalls the UI."""
        self._start_source_discovery(auto_select_new=False)

    def on_usb_device_change(self) -> None:
        """Handles debounced USB hot-plug arrival/removal events while Import Workspace is open."""
        if self._transferring:
            return
        self._start_source_discovery(auto_select_new=True)

    def _start_source_discovery(self, *, auto_select_new: bool) -> None:
        self._discovery_gen += 1
        worker = _SourceDiscoveryWorker(
            self._discovery_gen,
            self._load_recent_folders(),
            self._load_pinned_folders(),
            self._load_hidden_source_ids(),
            auto_select_new,
            self._discovery_signals,
        )
        self._active_workers.append(worker)
        self._pool.start(worker)

    def _on_discovery_finished(
        self, gen: int, sources_obj: object, cloud_roots_obj: object, auto_select_new: bool
    ) -> None:
        if gen != self._discovery_gen:
            return
        sources = list(sources_obj) if isinstance(sources_obj, list) else []
        cloud_roots = list(cloud_roots_obj) if isinstance(cloud_roots_obj, list) else []
        self._apply_discovered_sources(
            sources, cloud_roots=cloud_roots, auto_select_new=auto_select_new
        )

    def _apply_discovered_sources(
        self,
        sources: list[ImportSourceInfo],
        *,
        cloud_roots: list[tuple[str, str, Path]] | None = None,
        auto_select_new: bool = False,
    ) -> None:
        hidden_set = set(self._load_hidden_source_ids())
        visible_sources = [s for s in sources if s.source_id not in hidden_set]
        hidden_sources = [s for s in sources if s.source_id in hidden_set]

        prev_ids = {s.source_id for s in self._sources}
        self._sources = visible_sources
        self._hidden_sources = hidden_sources
        new_ids = {s.source_id for s in self._sources}

        active_id = self._active_source.source_id if self._active_source else None
        if active_id is not None and active_id not in new_ids:
            active_id = None
        self.sources_panel.set_sources(
            self._sources,
            active_id=active_id,
            hidden_sources=self._hidden_sources,
            cloud_roots=cloud_roots,
        )

        if auto_select_new and not self._all_candidates and not self._scanning:
            newly_arrived = [
                s for s in self._sources
                if s.source_id not in prev_ids and s.kind in ("mtp", "sd_card")
            ]
            if newly_arrived:
                self.select_source(newly_arrived[0])
                return

        if not self._sources and not self._all_candidates and not self._scanning:
            self._show_empty("No devices or folders found", "Connect a camera or SD card, or click Browse for Folder…")

    def browse_source_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Folder to Import From")
        if not chosen:
            return
        p = Path(chosen)
        self._save_recent_folder(p)
        src = ImportSourceInfo(
            source_id=f"folder:{os.path.normcase(os.path.normpath(str(p)))}",
            label=f"Folder: {p.name or str(p)}",
            kind="folder",
            path=p,
            has_dcim=(p / "DCIM").is_dir(),
        )
        self.refresh_sources()
        self.sources_panel.set_active_source_id(src.source_id)
        self.select_source(src)

    def select_source_path(self, source_path: Path | str) -> None:
        p = Path(source_path)
        if not p.is_dir():
            return
        self._save_recent_folder(p)
        src = ImportSourceInfo(
            source_id=f"folder:{os.path.normcase(os.path.normpath(str(p)))}",
            label=f"Folder: {p.name or str(p)}",
            kind="folder",
            path=p,
            has_dcim=(p / "DCIM").is_dir(),
        )
        self.refresh_sources()
        self.sources_panel.set_active_source_id(src.source_id)
        self.select_source(src)

    # ------------------------------------------------------------------
    # Zero-Cable Local Wi-Fi Phone Transfer (LAN QR Upload)
    # ------------------------------------------------------------------

    def _emit_lan_file(self, saved_path: Path) -> None:
        try:
            self._lan_signals.file_received.emit(str(saved_path))
        except RuntimeError:
            pass

    def _cleanup_lan_staging_dirs(self) -> None:
        dirs = list(self._lan_staging_dirs)
        self._lan_staging_dirs.clear()
        for d in dirs:
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)

    def start_lan_transfer(self) -> None:
        """Starts an ephemeral local Wi-Fi upload session and displays the QR panel."""
        self._cancel_scan()
        self.grid_view.cancel_thumbnails()
        self.stop_lan_transfer(cleanup_staging=True)
        self.banner.setVisible(False)
        self._active_source = None
        self.sources_panel.set_active_source_id(LAN_WIFI_SOURCE_ID)
        self.dest_panel.set_is_mtp_source(False)
        self.dest_panel.set_is_phone_link_source(False)
        self._all_candidates = []
        self._groups = []
        self._group_events = {}
        self._group_locations = {}
        self._lan_received_count = 0
        self._lan_received_bytes = 0
        self.grid_view.set_groups([], clear_cache=True)

        self._lan_dedup_index = {}
        self._lan_session_gen = int(getattr(self, "_lan_session_gen", 0)) + 1
        req_gen = self._lan_session_gen
        if self.catalog_repo is not None:
            repo = self.catalog_repo
            engine = getattr(repo, "engine", None) or getattr(repo, "_engine", None)

            class _LanDedupSignals(QObject):
                ready = Signal(int, object)

            class _LanDedupRunnable(QRunnable):
                def __init__(self, gen: int, sig: _LanDedupSignals) -> None:
                    super().__init__()
                    self.setAutoDelete(False)
                    self._gen = gen
                    self._sig = sig

                def run(self) -> None:
                    loaded: dict[Any, Any] = {}
                    try:
                        loaded = dict(repo.load_import_dedup_index())
                    except Exception as exc:
                        logger.debug("Could not load dedup index for LAN transfer: %s", exc)
                    finally:
                        if engine is not None and threading.current_thread() is not threading.main_thread():
                            try:
                                engine.close_thread_connections()
                            except Exception:
                                pass
                    try:
                        self._sig.ready.emit(self._gen, loaded)
                    except RuntimeError:
                        pass

            tasks = getattr(self, "_lan_dedup_tasks", None)
            if tasks is None:
                tasks = set()
                self._lan_dedup_tasks = tasks
            sig = _LanDedupSignals(self)
            task = _LanDedupRunnable(req_gen, sig)
            tasks.add(task)

            def _on_dedup_ready(g: int, loaded_idx: object, t: QRunnable = task, s: QObject = sig) -> None:
                tasks.discard(t)
                try:
                    s.deleteLater()
                except RuntimeError:
                    pass
                if g == getattr(self, "_lan_session_gen", 0) and isinstance(loaded_idx, dict):
                    self._lan_dedup_index = loaded_idx

            sig.ready.connect(_on_dedup_ready, Qt.ConnectionType.QueuedConnection)
            QThreadPool.globalInstance().start(task)

        server = LanPhoneTransferServer(on_file_received=self._emit_lan_file)
        server.start()
        self._lan_server = server
        self._lan_staging_dirs.append(server.staging_dir)

        lan_ips = detect_local_lan_ips()
        self.lan_panel.set_session(server.port, server.token, lan_ips)
        self.lan_panel.setVisible(True)
        self._show_empty(
            "Waiting for photos from your phone",
            "Scan the QR code above with your phone camera, then choose photos or videos to send over local Wi-Fi.",
        )
        self._recompute_plan_and_totals()
        self.summary_state_changed.emit("Waiting for phone uploads…")

    def stop_lan_transfer(self, *, cleanup_staging: bool = False) -> None:
        """Stops the active LAN HTTP server; optionally deletes staged files."""
        server = self._lan_server
        self._lan_server = None
        if server is not None:
            server.stop(cleanup_staging=cleanup_staging)
            if cleanup_staging and server.staging_dir in self._lan_staging_dirs:
                self._lan_staging_dirs.remove(server.staging_dir)
        if cleanup_staging:
            self._cleanup_lan_staging_dirs()
        if hasattr(self, "lan_panel"):
            self.lan_panel.setVisible(False)
        if not self._all_candidates and self._active_source is None:
            self.summary_state_changed.emit("Ready")

    def _on_lan_file_received(self, path_str: str) -> None:
        fpath = Path(path_str)
        cand = build_single_file_candidate(
            fpath,
            self._lan_dedup_index,
            source_key="lan_wifi",
        )
        if cand is None:
            return
        self._all_candidates.append(cand)
        self._lan_received_count += 1
        self._lan_received_bytes += max(0, int(cand.file_size))
        self.lan_panel.update_received_stats(self._lan_received_count, self._lan_received_bytes)
        self._rebuild_groups_and_refresh()

    def select_source(self, source: ImportSourceInfo) -> None:
        self._cancel_scan()
        self.grid_view.cancel_thumbnails()
        self.stop_lan_transfer(cleanup_staging=True)
        self.banner.setVisible(False)
        self._active_source = source
        if source.kind == "folder" and source.cloud_root is not None and source.path is not None:
            self._save_recent_folder(source.path)
        self.sources_panel.set_active_source_id(source.source_id)
        self.dest_panel.set_is_mtp_source(source.kind == "mtp")
        is_crossdevice_phone_link = source.kind == "phone_link" and (
            source.drive_root is not None
            or "crossdevice" in str(source.path or "").lower()
        )
        self.dest_panel.set_is_phone_link_source(is_crossdevice_phone_link)
        self._all_candidates = []
        self._groups = []
        self.grid_view.set_groups([], clear_cache=True)
        self._scanning = True
        self._scan_gen += 1
        self._scan_cancel = threading.Event()
        self._show_empty(f"Scanning {source.label}…", "Discovering photos and videos without modifying your device.")
        self.summary_state_changed.emit(f"Scanning {source.label}…")

        worker = _ImportScanWorker(
            self._scan_gen, source, self.catalog_repo, self._scan_cancel, self._scan_signals
        )
        self._active_workers.append(worker)
        self._pool.start(worker)

    def _on_scan_progress(self, gen: int, count: int) -> None:
        if gen != self._scan_gen:
            return
        self.lbl_empty_sub.setText(f"Found {count} media file(s)…")
        self.summary_state_changed.emit(f"Scanning… {count} found")

    def _on_scan_finished(
        self, gen: int, candidates_obj: object, locations_obj: object, err_msg: str
    ) -> None:
        if gen != self._scan_gen:
            return
        self._scanning = False
        if err_msg:
            self._show_banner(f"Could not read source: {err_msg}", tone="warning")
            self._show_empty("Unable to read source", "Make sure your device is unlocked and try Refresh Devices.")
            self.summary_state_changed.emit("Import scan failed")
            return

        self._all_candidates = list(candidates_obj) if isinstance(candidates_obj, list) else []
        self._group_locations = dict(locations_obj) if isinstance(locations_obj, dict) else {}

        self._rebuild_groups_and_refresh()
        if not self._sync_all_imported_banner():
            self._maybe_show_large_source_banner()
        self.summary_state_changed.emit(f"Found {len(self._all_candidates)} items")

    def _sync_all_imported_banner(self) -> bool:
        total = len(self._all_candidates)
        if total <= 0:
            return False
        dup_cnt = sum(1 for c in self._all_candidates if c.dup_status != "new")
        new_cnt = total - dup_cnt
        if new_cnt == 0:
            if not self._hide_imported:
                self._show_banner(
                    f"All {dup_cnt:,} item(s) from this source are already in your library — no new photos found.",
                    tone="info",
                )
            elif "already in your library" in self.lbl_banner.text():
                self.banner.setVisible(False)
            return True
        if "already in your library" in self.lbl_banner.text():
            self.banner.setVisible(False)
        return False

    def _maybe_show_large_source_banner(self) -> None:
        new_items = [c for c in self._all_candidates if c.dup_status == "new"]
        sel_bytes = sum(c.file_size for c in new_items if c.selected)
        ten_gb = 10 * 1024 * 1024 * 1024
        if len(new_items) > 500 or sel_bytes > ten_gb:
            self._show_banner(
                f"{len(new_items):,} new items found — filter by date or select the days you want to import.",
                show_last_30d=True,
            )

    def _filtered_candidates(self) -> list[ImportCandidate]:
        q = self.txt_search.text().strip().lower()
        now = datetime.now()
        out: list[ImportCandidate] = []
        for c in self._all_candidates:
            if self._hide_imported and c.dup_status != "new":
                continue
            if not self._matches_date_filter(c.date_taken, now):
                continue
            if self._filter_mode == "photos" and (c.is_video or c.is_raw):
                continue
            if self._filter_mode == "raw" and not (c.is_raw or (c.companion_item is not None and c.companion_item.is_raw)):
                continue
            if self._filter_mode == "videos" and not c.is_video:
                continue
            if q and q not in c.filename.lower():
                continue
            out.append(c)
        return out

    def _rebuild_groups_and_refresh(self) -> None:
        total = len(self._all_candidates)
        photos_cnt = sum(1 for c in self._all_candidates if not c.is_video and not c.is_raw)
        raw_cnt = sum(1 for c in self._all_candidates if c.is_raw or (c.companion_item is not None and c.companion_item.is_raw))
        vid_cnt = sum(1 for c in self._all_candidates if c.is_video)
        dup_cnt = sum(1 for c in self._all_candidates if c.dup_status != "new")

        self._filter_buttons["all"].setText(f"All ({total})")
        self._filter_buttons["photos"].setText(f"Photos ({photos_cnt})")
        self._filter_buttons["raw"].setText(f"RAW ({raw_cnt})")
        self._filter_buttons["videos"].setText(f"Videos ({vid_cnt})")
        new_cnt = total - dup_cnt
        if hasattr(self, "_act_show_all_items"):
            self._act_show_all_items.setText(
                f"All items ({total:,} · {dup_cnt:,} already imported)" if dup_cnt > 0 else f"All items ({total:,})"
            )
        if hasattr(self, "_act_hide_imported"):
            self._act_hide_imported.setText(f"New items only ({new_cnt:,})")
        if hasattr(self, "btn_import_filter"):
            if dup_cnt > 0:
                self.btn_import_filter.setText("New only" if self._hide_imported else "All items")
            else:
                self.btn_import_filter.setText("Filter")

        filtered = self._filtered_candidates()
        groups: list[ImportGroupData] = []
        mode = self._group_by

        if mode == "none":
            if filtered:
                items = self._sort_candidates(filtered)
                gkey = "all"
                groups.append(
                    ImportGroupData(
                        group_key=gkey,
                        title="All Items",
                        items=items,
                        event_name=self._group_events.get(gkey, ""),
                    )
                )
        elif mode == "month":
            by_month: dict[str, list[ImportCandidate]] = defaultdict(list)
            for c in filtered:
                by_month[c.date_taken.strftime("%Y-%m")].append(c)
            for month_key in sorted(by_month.keys(), reverse=self._group_descending):
                items = self._sort_candidates(by_month[month_key])
                try:
                    title = datetime.strptime(month_key, "%Y-%m").strftime("%B %Y")
                except ValueError:
                    title = month_key
                groups.append(
                    ImportGroupData(
                        group_key=month_key,
                        title=title,
                        items=items,
                        event_name=self._group_events.get(month_key, ""),
                    )
                )
        elif mode == "folder":
            src_root = self._active_source.path if self._active_source is not None else None
            by_folder: dict[str, tuple[str, list[ImportCandidate]]] = {}
            for c in filtered:
                rel_str = ""
                if src_root is not None:
                    try:
                        rel_parent = c.source_path.parent.relative_to(src_root)
                        rel_str = rel_parent.as_posix()
                    except ValueError:
                        rel_str = c.source_path.parent.name
                else:
                    rel_str = c.source_path.parent.as_posix()
                if not rel_str or rel_str == ".":
                    gkey = "folder:."
                    title = "Root folder"
                else:
                    gkey = f"folder:{rel_str}"
                    title = rel_str.replace("/", " / ")
                if gkey not in by_folder:
                    by_folder[gkey] = (title, [])
                by_folder[gkey][1].append(c)
            for gkey in sorted(
                by_folder.keys(),
                key=lambda k: by_folder[k][0].lower(),
                reverse=self._group_descending,
            ):
                title, raw_items = by_folder[gkey]
                items = self._sort_candidates(raw_items)
                groups.append(
                    ImportGroupData(
                        group_key=gkey,
                        title=title,
                        items=items,
                        event_name=self._group_events.get(gkey, ""),
                    )
                )
        else:
            by_day: dict[str, list[ImportCandidate]] = defaultdict(list)
            for c in filtered:
                by_day[c.date_taken.strftime("%Y-%m-%d")].append(c)
            for day_key in sorted(by_day.keys(), reverse=self._group_descending):
                items = self._sort_candidates(by_day[day_key])
                try:
                    title = datetime.strptime(day_key, "%Y-%m-%d").strftime("%d %b %Y")
                except ValueError:
                    title = day_key
                groups.append(
                    ImportGroupData(
                        group_key=day_key,
                        title=title,
                        items=items,
                        event_name=self._group_events.get(day_key, ""),
                        suggested_location=self._group_locations.get(day_key, ""),
                    )
                )

        self._groups = groups
        self.grid_view.set_groups(groups)
        if not groups:
            if self._all_candidates and self._hide_imported and dup_cnt == len(self._all_candidates):
                self._show_empty(
                    f"All {dup_cnt:,} item(s) from this source are already in your library.",
                    "Turn off New Only to review already-imported items or check one manually to re-import.",
                    show_all_count=dup_cnt,
                )
            elif not self._all_candidates:
                self._show_empty("Ready to Import Photos & Videos", "Select a source on the left or click Browse for Folder…")
            else:
                self._show_empty("No matching items", "Try clearing your filename filter or switching filter tabs.")
        else:
            self.center_stack.setCurrentWidget(self.grid_view)

        self._recompute_plan_and_totals(visible_candidates=filtered)

    def _on_group_event_name_changed(self, group_key: str, text: str) -> None:
        self._group_events[group_key] = text
        self._recompute_plan_and_totals()

    def status_summary_text(self) -> str:
        """Returns a concise status-bar summary string for MainWindow._update_status_counts()."""
        if self._scanning:
            return "Scanning…"
        total = len(self._all_candidates)
        if total == 0:
            return "No items"
        shown = len(self._filtered_candidates())
        noun = "item" if total == 1 else "items"
        count_prefix = (
            f"Showing {shown:,} of {total:,} {noun}"
            if shown < total
            else f"{total:,} {noun}"
        )
        sel_entries = self._current_plan
        sel_count = len(sel_entries)
        total_bytes = sum(e.candidate.file_size for e in sel_entries)
        if sel_count <= 0:
            return f"{count_prefix} · 0 selected"
        if total_bytes >= 1024 * 1024 * 1024:
            sz_txt = f"{total_bytes / (1024.0 ** 3):.1f} GB"
        elif total_bytes >= 1024 * 1024:
            sz_txt = f"{total_bytes / (1024.0 ** 2):.1f} MB"
        else:
            sz_txt = f"{max(1, total_bytes // 1024)} KB"
        return f"{count_prefix} · {sel_count:,} selected ({sz_txt})"

    def _recompute_plan_and_totals(
        self, visible_candidates: Sequence[ImportCandidate] | None = None
    ) -> None:
        candidates = (
            list(visible_candidates)
            if visible_candidates is not None
            else self._filtered_candidates()
        )
        effective_events = dict(self._group_events)
        if self._group_by != "date":
            for g in self._groups:
                ev = (g.event_name or "").strip()
                if not ev:
                    continue
                for it in g.items:
                    effective_events[it.item_id] = ev
        entries, folder_summary = plan_import_destinations(
            candidates,
            self.dest_panel.dest_root(),
            folder_template=self.dest_panel.folder_template(),
            filename_template=self.dest_panel.filename_template(),
            group_events=effective_events,
            raw_jpeg_mode=self._raw_jpeg_mode,  # type: ignore[arg-type]
            backup_root=self.dest_panel.backup_root(),
        )
        self._current_plan = entries
        self.dest_panel.update_folder_preview(
            folder_summary,
            newest_first=(self._sort_newest_first if self._group_by == "none" else self._group_descending),
        )
        total_bytes = sum(e.candidate.file_size for e in entries)
        self.dest_panel.update_import_button(len(entries), total_bytes)
        if not self._scanning and not self._transferring:
            self.summary_state_changed.emit(self.status_summary_text())

    def open_quick_preview(self, item_id: str | None = None) -> None:
        displayed = self.grid_view._all_displayed_candidates()
        if not displayed:
            return
        target_id = item_id or (self.grid_view.focused_candidate().item_id if self.grid_view.focused_candidate() else None)
        init_idx = 0
        if target_id is not None:
            for i, c in enumerate(displayed):
                if c.item_id == target_id:
                    init_idx = i
                    break
        from src.ui.import_workspace.import_preview import ImportQuickPreviewDialog

        dlg = ImportQuickPreviewDialog(
            displayed,
            initial_index=init_idx,
            theme_name=self._tokens.name,
            cached_pixmap_fn=self.grid_view.cached_pixmap,
            parent=self,
        )
        dlg.candidate_updated.connect(lambda _iid: (self.grid_view.viewport().update(), self._recompute_plan_and_totals()))
        dlg.exec()

    def start_import(self) -> None:
        if self._transferring or not self._current_plan:
            return
        self.grid_view.cancel_thumbnails()
        self.banner.setVisible(False)
        self._transferring = True
        self._transfer_cancel = threading.Event()
        entries = list(self._current_plan)
        self.dest_panel.set_transfer_progress(True, 0, len(entries), f"Starting import of {len(entries)} item(s)…")
        self.summary_state_changed.emit(f"Importing {len(entries)} items…")

        apply_opts = self.dest_panel.apply_on_import_options()
        apply_opts["add_to_gallery"] = self.dest_panel.add_to_gallery()

        worker = _ImportTransferWorker(
            entries=entries,
            catalog_repo=self.catalog_repo,
            transfer_mode=self.dest_panel.transfer_mode(),
            delete_source=self.dest_panel.delete_source_after(),
            backup_root=self.dest_panel.backup_root(),
            dest_root=self.dest_panel.dest_root(),
            apply_options=apply_opts,
            cancel_ev=self._transfer_cancel,
            signals=self._transfer_signals,
        )
        self._active_workers.append(worker)
        self._pool.start(worker)

    def cancel_import(self) -> None:
        self._transfer_cancel.set()

    def _on_transfer_progress(self, done: int, total: int, filename: str) -> None:
        msg = f"Importing {done} of {total}: {filename}"
        self.dest_panel.set_transfer_progress(True, done, total, msg)
        self.summary_state_changed.emit(msg)

    def _on_transfer_finished(self, summary_obj: object, ingested_ids: object = None, album_id: object = None) -> None:
        self._transferring = False
        self.dest_panel.set_transfer_progress(False)
        if not isinstance(summary_obj, ImportTransferSummary):
            return

        folder_count = len({str(p.parent) for p in summary_obj.imported_media_paths})
        self._last_imported_folder = summary_obj.imported_media_paths[0].parent if summary_obj.imported_media_paths else None
        self._last_imported_album_id = int(album_id) if isinstance(album_id, int) else None
        self._last_imported_media_ids = (
            [int(mid) for mid in ingested_ids if mid is not None]
            if isinstance(ingested_ids, (list, tuple))
            else []
        )
        has_ingested = bool(self._last_imported_media_ids)

        if summary_obj.disconnected:
            self.summary_state_changed.emit(
                f"Disconnected after {summary_obj.imported} imported ({summary_obj.remaining} remaining)"
            )
        elif summary_obj.failed > 0:
            self.summary_state_changed.emit(f"Imported {summary_obj.imported}, {summary_obj.failed} failed")
        else:
            self.summary_state_changed.emit(f"Imported {summary_obj.imported} item(s)")

        # Mark every successfully imported candidate (and its companion) as imported_before
        imported_ids_set = {e.candidate.item_id for _dp, e in getattr(summary_obj, "imported_entries", ())}
        if imported_ids_set:
            for c in self._all_candidates:
                comp = c.companion_item
                if c.item_id in imported_ids_set or (comp is not None and comp.item_id in imported_ids_set):
                    c.dup_status = "imported_before"
                    c.selected = False
                    if comp is not None:
                        comp.dup_status = "imported_before"
                        comp.selected = False

        self.banner.setVisible(False)
        self.dest_panel.refresh_albums_list(self.catalog_repo)
        self.dest_panel.refresh_tags_list(self.catalog_repo)
        self.import_completed.emit(list(summary_obj.created_folders), list(summary_obj.imported_media_paths))
        self._rebuild_groups_and_refresh()
        self._show_import_complete_dialog(
            summary_obj,
            folder_count=folder_count,
            has_ingested=has_ingested,
        )

    def _show_import_complete_dialog(
        self,
        summary_obj: ImportTransferSummary,
        *,
        folder_count: int,
        has_ingested: bool,
    ) -> None:
        if self._completion_dialog is not None:
            try:
                self._completion_dialog.close()
            except RuntimeError:
                pass
            self._completion_dialog = None

        from src.ui.import_workspace.import_complete_dialog import ImportCompleteDialog

        dlg = ImportCompleteDialog(
            summary_obj,
            folder_count=folder_count,
            last_folder=self._last_imported_folder,
            has_ingested=has_ingested,
            theme_name=self._tokens.name,
            parent=self,
        )
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.view_imported_requested.connect(
            lambda: self.view_imported_requested.emit(
                self._last_imported_folder, self._last_imported_album_id
            )
        )
        dlg.open_folder_requested.connect(self._open_last_imported_folder)
        dlg.refresh_resume_requested.connect(self.refresh_sources)
        dlg.destroyed.connect(self._clear_completion_dialog_ref)
        self._completion_dialog = dlg
        dlg.open()

    def _clear_completion_dialog_ref(self, _obj: object = None) -> None:
        self._completion_dialog = None

    def _show_empty(self, title: str, subtitle: str, *, show_all_count: int = 0) -> None:
        self.lbl_empty_title.setText(title)
        self.lbl_empty_sub.setText(subtitle)
        has_show_all = show_all_count > 0
        if hasattr(self, "btn_empty_show_all"):
            self.btn_empty_show_all.setText(f"Show All Items ({show_all_count:,})")
            self.btn_empty_show_all.setVisible(has_show_all)
        if hasattr(self, "btn_empty_browse"):
            self.btn_empty_browse.setVisible(not has_show_all)
        if hasattr(self, "btn_empty_refresh"):
            self.btn_empty_refresh.setVisible(not has_show_all)
        self.center_stack.setCurrentWidget(self.empty_card)

    def _style_banner(self) -> None:
        tok = self._tokens
        tone = getattr(self, "_banner_tone", "info")
        if tone == "warning":
            bg = tok.banner_info_bg or tok.bg_elevated
            bdr = tok.banner_info_border or tok.warning
            fg = tok.banner_info_text or tok.warning
            dismiss_role = "secondary"
        elif tone == "success":
            bg = tok.bg_elevated
            bdr = tok.border_subtle
            fg = tok.success
            dismiss_role = "secondary"
        else:
            bg = tok.bg_elevated
            bdr = tok.border_subtle
            fg = tok.text_secondary
            dismiss_role = "ghost"
        self.banner.setStyleSheet(
            f"QFrame {{ background: {bg}; border-bottom: 1px solid {bdr}; }}"
            f"QLabel {{ color: {fg}; font-size: 8.5pt; font-weight: {'600' if tone != 'info' else '500'}; background: transparent; }}"
        )
        self.btn_banner_last_30d.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_banner_view.setStyleSheet(button_qss("primary", theme_name=tok.name, compact=True))
        self.btn_banner_open_folder.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_banner_resume.setStyleSheet(button_qss("primary", theme_name=tok.name, compact=True))
        self.btn_banner_dismiss.setStyleSheet(button_qss(dismiss_role, theme_name=tok.name, compact=True))

    def _show_banner(
        self,
        text: str,
        *,
        tone: str = "info",
        show_view: bool = False,
        show_open_folder: bool | None = None,
        show_resume: bool = False,
        show_last_30d: bool = False,
    ) -> None:
        self._banner_tone = tone
        self.lbl_banner.setText(text)
        self.btn_banner_last_30d.setVisible(show_last_30d)
        self.btn_banner_view.setVisible(show_view)
        open_vis = (show_view if show_open_folder is None else bool(show_open_folder)) and self._last_imported_folder is not None
        self.btn_banner_open_folder.setVisible(open_vis)
        self.btn_banner_resume.setVisible(show_resume)
        self.btn_banner_dismiss.setText("Keep Importing" if (show_view or open_vis) else "Dismiss")
        self._style_banner()
        self.banner.setVisible(True)

    def _cancel_scan(self) -> None:
        self._scan_gen += 1
        self._scan_cancel.set()
        self._scanning = False

    def cleanup(self) -> None:
        """Stops active workers, LAN upload server, and deletes staged Wi-Fi uploads."""
        self.shutdown_workers()

    def closeEvent(self, event) -> None:
        self.shutdown_workers()
        super().closeEvent(event)

    def shutdown_workers(self) -> None:
        self._cancel_scan()
        self._transfer_cancel.set()
        self.stop_lan_transfer(cleanup_staging=True)
        if self._completion_dialog is not None:
            try:
                self._completion_dialog.close()
            except RuntimeError:
                pass
            self._completion_dialog = None
        self.grid_view.shutdown_workers()
        self._pool.waitForDone(300)

    def _style_filter_buttons(self) -> None:
        tok = self._tokens
        for btn in self._filter_buttons.values():
            if btn.isChecked():
                btn.setStyleSheet(
                    f"QPushButton {{ background: {tok.selection_bg}; color: {tok.text_primary}; "
                    f"border: 1px solid {tok.accent}; border-radius: 6px; padding: 1px 8px; "
                    f"font-family: 'Segoe UI'; font-size: 8.5pt; font-weight: 600; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {tok.text_secondary}; "
                    f"border: 1px solid transparent; border-radius: 6px; padding: 1px 8px; "
                    f"font-family: 'Segoe UI'; font-size: 8.5pt; }}"
                    f"QPushButton:hover {{ background: {tok.bg_hover}; color: {tok.text_primary}; "
                    f"border-color: {tok.border_subtle}; }}"
                )

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        if self._applied_theme_name == tok.name:
            return
        self._applied_theme_name = tok.name
        self._tokens = tok
        self.setStyleSheet(f"ImportWorkspaceView {{ background: {tok.bg_surface}; }}")
        self.filter_strip.setStyleSheet(scope_bar_container_qss(tok.name, object_name="ImportFilterBar"))
        self.txt_filename_filter.setStyleSheet(scope_search_input_qss(tok.name))
        pill_qss = scope_pill_qss(tok.name)
        m_qss = menu_stylesheet(theme_name=tok.name)
        for btn, menu in (
            (self.btn_date_filter, self._date_filter_menu),
            (self.btn_sort_order, self._sort_menu),
            (self.btn_group_by, self._group_by_menu),
            (self.btn_import_filter, self._import_filter_menu),
        ):
            kind = str(btn.property("_pill_icon_kind") or "")
            if kind:
                btn.setIcon(make_scope_pill_icon(kind, tok.is_dark, 14))
            btn.setStyleSheet(pill_qss)
            menu.setStyleSheet(m_qss)
        self._style_banner()
        self.empty_card.setStyleSheet(
            f"QWidget {{ background: {tok.bg_surface}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
        )
        self.lbl_empty_sub.setStyleSheet(f"color: {tok.text_secondary}; font-size: 9.5pt;")
        self.btn_empty_show_all.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.btn_empty_browse.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.btn_empty_refresh.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self._style_filter_buttons()
        self.sources_panel.apply_theme_mode(tok.name)
        self.lan_panel.apply_theme_mode(tok.name)
        self.grid_view.apply_theme_mode(tok.name)
        self.dest_panel.apply_theme_mode(tok.name)
        if self._completion_dialog is not None and hasattr(self._completion_dialog, "apply_theme_mode"):
            try:
                self._completion_dialog.apply_theme_mode(tok.name)
            except RuntimeError:
                self._completion_dialog = None
