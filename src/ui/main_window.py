"""
PhotoGalleryMainWindow (QMainWindow) — Central Coordinator for Essentials Photo Gallery.
Connects DualDatabaseEngine, CatalogRepository, ThumbnailRepository, FolderSyncWorker,
ThumbnailDecodeWorker, MetadataSyncDaemon, CatalogListModel, ThumbnailGridView,
LeftNavigationDock, RibbonToolbar, TagAndCaptionDock, SingleMediaViewer, WorldMapView,
and the WLPG bottom status bar.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

logger = logging.getLogger(__name__)

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QLoggingCategory,
    QMetaObject,
    QObject,
    QRunnable,
    QPoint,
    QSettings,
    QSize,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)

QLoggingCategory.setFilterRules(
    "qt.gui.imageio.jpeg.warning=false\n"
    "qt.gui.imageio.warning=false\n"
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPalette,
    QPixmap,
    QShowEvent,
    QTransform,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from src.utils.runtime_helpers import CancellationFlag, LruCache
from src.core.originals_vault import (ORIGINALS_STORAGE_MODE_KEY, STORAGE_MODE_CENTRAL, get_originals_vault_dir, prune_expired_originals, resolve_db_dir_from_repo, stash_original_before_edit, sync_backup_after_move_or_rename)
from src.db.connection import DualDatabaseEngine
from src.db.repository import (
    ArrangeMode,
    CatalogRepository,
    FilterQuerySpec,
    MediaItemRecord,
    ThumbnailRepository,
)
from src.ui.grid_model import CatalogListModel
from src.ui.grid_view import MediaCardDelegate, ThumbnailGridView
from src.ui.left_nav_dock import LeftNavigationDock
from src.ui.win32_frame import (
    apply_win32_frameless_styles,
    handle_win32_native_event,
    is_win32_frameless_supported,
)
from src.ui.video_playback_helper import (
    log_video_window_anomaly,
    release_window_media_handles,
    release_window_media_handles_for_ids,
    safe_filesystem_op_with_retry,
)
from src.ui.bottom_filmstrip_dock import BottomFilmstripDock
if TYPE_CHECKING:
    from src.ui.albums_view import AlbumsView
    from src.ui.batch_people_view import BatchPeopleView
    from src.ui.compare_view import CompareMediaView
    from src.ui.dialogs import AppSettingsDialog, ChangeTimeTakenDialog, ResizePhotoDialog
    from src.ui.duplicate_finder_dialog import DuplicateFinderView
    from src.ui.media_viewer import SingleMediaViewer
    from src.ui.people_directory_view import PeopleDirectoryView
    from src.ui.smart_album_dialog import SmartAlbumDialog
    from src.ui.tag_someone_dialog import TagSomeoneDialog
from src.utils.paths import get_icons_dir, get_themes_dir
from src.ui.person_header_bar import PersonHeaderBar, wire_person_header_signals
from src.ui.ribbon_toolbar import RibbonToolbar, make_wlpg_icon
from src.ui import main_window_map_controller as _mw_map
from src.ui import main_window_wiring as _mw_wiring
from src.ui import main_window_people as _mw_people
from src.ui import main_window_stacks as _mw_stacks
from src.ui.theme_tokens import is_dark_theme as _is_dark_theme
from src.ui.right_tag_dock import TagAndCaptionDock
from src.ui.search_scope_bar import SearchScopeBar
import src.ui.icon_provider as icon_provider
from src.workers.scanner_thumb_worker import FolderSyncWorker, ThumbnailDecodeWorker, extract_media_metadata
if TYPE_CHECKING:
    from src.workers.face_worker import FaceDetectionWorker
from src.workers.xmp_sync_worker import MetadataSyncDaemon
from src.workers.folder_watcher import FolderWatcherDaemon
from src.core.geotag_resolver import resolve_location_query, save_place_to_db


from src.ui.main_window_commands import (
    _AvatarBackfillSignals,
    _AvatarBackfillWorker,
    _BatchGpsMatchUndoCommand,
    _CaptionUndoCommand,
    _FavouriteUndoCommand,
    _FlagUndoCommand,
    _FramelessResizeFilter,
    _GeotagUndoCommand,
    _MotionPhotoBackfillSignals,
    _MotionPhotoBackfillWorker,
    _MoveFilesUndoCommand,
    _RatingUndoCommand,
    _RotateUndoCommand,
    _SubjectsCountWorker,
)



class PhotoGalleryMainWindow(QMainWindow):
    """
    Main application window for Essentials Photo Gallery.
    Enforces strict thread-pool boundaries: QPixmap is instantiated exclusively on the GUI thread.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        start_xmp_daemon: bool = True,
        parent: QWidget | None = None,
        *,
        defer_initial_load: bool = False,
    ) -> None:
        super().__init__(parent)
        self._defer_initial_load: bool = bool(defer_initial_load)
        self._deferred_startup_done: bool = not self._defer_initial_load
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setWindowTitle("Essentials Photo Gallery")
        ico_path = Path(__file__).resolve().parent.parent.parent / "resources" / "icons" / "essentials_photo_gallery.ico"
        if not ico_path.exists():
            ico_path = Path(__file__).resolve().parent.parent.parent / "resources" / "icons" / "photogallery_live.ico"
        if ico_path.exists():
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(str(ico_path)))
        self.resize(1360, 840)
        self.setMinimumSize(500, 400)

        self._resize_filter = None
        if not is_win32_frameless_supported():
            self._resize_filter = _FramelessResizeFilter(self)

        self.engine = engine
        self.catalog_repo = CatalogRepository(engine)
        self.repo = self.catalog_repo
        self.thumb_repo = ThumbnailRepository(engine)
        self.pixmap_cache = LruCache(2500)

        self.retention_days: int = 180
        self.find_people_enabled: bool = True
        self.current_theme: Literal["wlpg_aero", "modern", "dark"] = "wlpg_aero"
        self._arrange_by: ArrangeMode = "date"
        self._reverse_sort: bool = False
        self._group_by: str = "month"
        self._group_reverse: bool = False
        self._sort_by: str = "date"
        self._sort_reverse: bool = False
        self._search_text: str = ""
        self._active_bbox: tuple[float, float, float, float] | None = None
        self._active_map_media_ids: list[int] | None = None
        self._active_similar_order: list[int] | None = None
        self._active_similar_scored: list[tuple[int, float]] | None = None
        self._active_similar_label: str | None = None
        self._active_similar_seed_id: int | None = None
        self._active_similar_seed_name: str = ""
        self._active_similar_pct: int = 81
        self._preserving_similar_on_nav_change: bool = False
        self._active_map_location_label: str | None = None
        self._active_special_people_filter: str | None = None
        self._active_special_people_label: str | None = None
        self._active_date_range: tuple[int, int] | None = None
        self._active_date_label: str | None = None
        self._active_date_audit_filter: str | None = None
        self._setting_date_preset: bool = False
        self._search_scope_bar_explicitly_opened: bool = False
        self._selected_ids: list[int] = []
        self._lead_selected_id: int | None = None
        self._mru_descriptive_tags: list[str] = self._load_saved_mru_tags()
        self._is_shutting_down: bool = False
        self.write_back_paused: bool = True
        self._workers_paused: bool = False
        self.current_icon_theme: str = "wlpg_aero"
        self._scanner_status_text: str = "Scanning: Idle"
        self._face_status_text: str = "Faces: Idle"
        self._face_phase: str = "idle"
        self._face_crop_status_text: str = ""
        self._ocr_status_text: str = "OCR: Idle"
        self._status_msg_seq: int = 0
        self._face_crop_cancel = CancellationFlag()

        # Undo / Redo Command Stack
        self.undo_stack = QUndoStack(self)

        # Navigation History Stack
        self._nav_history: list[dict[str, Any]] = []
        self._nav_index: int = -1
        self._is_navigating_history: bool = False

        # Dedicated Thread Pools & Cancellation Flags
        self.scanner_pool = QThreadPool(self)
        self.scanner_pool.setMaxThreadCount(1)
        self._scanner_cancel = CancellationFlag()

        self.thumbnail_pool = QThreadPool(self)
        self.thumbnail_pool.setMaxThreadCount(min(4, max(2, (os.cpu_count() or 4) // 2)))
        self.thumb_cache_pool = QThreadPool(self)
        self.thumb_cache_pool.setMaxThreadCount(1)
        from src.workers.thumb_scheduler import ThumbnailWriteCoalescer
        self.thumb_write_coalescer = ThumbnailWriteCoalescer(
            self.engine, batch_size=16, flush_ms=150, parent=self
        )
        self._active_thumb_flags: dict[int, CancellationFlag] = {}
        self._inflight_workers: set[QRunnable] = set()
        self._media_meta_lookup: dict[int, tuple[str, int, bool, int]] = {}
        self._failed_thumb_ids: set[int] = set()
        self._pending_visible_media_ids: list[int] = []
        self._pending_disk_decode_ids: list[int] = []
        self._thumb_cache_token: int = 0
        self._face_crop_token: int = 0

        self.face_pool = QThreadPool(self)
        self.face_pool.setMaxThreadCount(1)
        self.priority_face_pool = QThreadPool(self)
        self.priority_face_pool.setMaxThreadCount(1)
        self._face_cancel = CancellationFlag()
        self._face_worker: FaceDetectionWorker | None = None

        # Background XMP / EXIF Write-Back Daemon
        self.xmp_daemon = MetadataSyncDaemon(engine, poll_interval_ms=1500, parent=self)
        self.xmp_daemon.set_paused(self.write_back_paused)
        self.xmp_daemon.batch_synced.connect(self.on_metadata_batch_synced)
        self.xmp_daemon.sync_error.connect(
            lambda mid, err: self.on_worker_error(f"XMP sync error ({mid}): {err}")
        )
        if start_xmp_daemon:
            self.xmp_daemon.start()
        self.metadata_sync_daemon = self.xmp_daemon

        # Real-Time Continuous Directory Watcher
        self._pending_watcher_delta: dict[str, Any] = {
            "added": 0,
            "modified": 0,
            "deleted": 0,
            "folders_changed": 0,
            "folders": [],
        }
        self._watcher_delta_timer = QTimer(self)
        self._watcher_delta_timer.setSingleShot(True)
        self._watcher_delta_timer.setInterval(750)
        self._watcher_delta_timer.timeout.connect(self._flush_folder_watcher_delta)
        self.folder_watcher = FolderWatcherDaemon(engine, debounce_interval_ms=750, parent=self)
        self.folder_watcher.delta_completed.connect(self._on_folder_watcher_delta)
        self.folder_watcher.reconciliation_completed.connect(self._on_startup_reconciliation_completed)
        self.folder_watcher.missing_roots_detected.connect(self._on_missing_root_folders_detected)
        self.folder_watcher.volumes_reconnected.connect(self._on_volumes_reconnected)
        self.folder_watcher.mass_missing_detected.connect(self._on_mass_missing_detected)
        self._missing_roots_prompted: set[int] = set()
        self._library_alert_banner: Any = None
        self._library_alert_toolbar: Any = None
        self._watcher_burst_start_ts: float = 0.0
        from src.utils.scan_logger import record_startup_timing

        if "PYTEST_CURRENT_TEST" in os.environ or not self._defer_initial_load:
            self.folder_watcher.update_watched_paths()
            record_startup_timing("folder_watcher_init")
        try:
            QApplication.clipboard().dataChanged.connect(self._on_clipboard_data_changed)
        except Exception:
            pass

        # ---------------------------------------------------------------------
        # Build UI Hierarchy
        # ---------------------------------------------------------------------
        # Pre-initialize Qt Quick RHI backing surface before window is shown so
        # creating QWebEngineView later in WorldMapView never recreates the native HWND
        if "PYTEST_CURRENT_TEST" not in os.environ and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            try:
                from PySide6.QtQuickWidgets import QQuickWidget
                self._rhi_surface_anchor = QQuickWidget(self)
                self._rhi_surface_anchor.setClearColor(Qt.transparent)
                self._rhi_surface_anchor.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                self._rhi_surface_anchor.setFixedSize(1, 1)
                self._rhi_surface_anchor.move(-1000, -1000)
                self._rhi_surface_anchor.lower()
                self._schedule_single_shot(250, self._rhi_surface_anchor.hide)
            except Exception:
                pass
        record_startup_timing("rhi_anchor_done")

        # 1. Top Ribbon Toolbar spanning the full top width of the window
        self.ribbon = RibbonToolbar(self, defer_stylesheet=True, embed_scope_bar=False)
        self.setMenuWidget(self.ribbon)
        self.undo_stack.canUndoChanged.connect(self.ribbon.set_undo_enabled)
        self.undo_stack.canRedoChanged.connect(self.ribbon.set_redo_enabled)
        record_startup_timing("ribbon_built")

        # 2. Central QStackedWidget (0: Grid, 1: Single Viewer, 2: World Map)
        class _CentralStackedWidget(QStackedWidget):
            def minimumSizeHint(self) -> QSize:
                return QSize(200, 150)

        self.central_stack = _CentralStackedWidget(self)
        self.central_stack.setFrameShape(QFrame.NoFrame)

        self.catalog_model = CatalogListModel(self.pixmap_cache, self)
        self.card_delegate = MediaCardDelegate(self.pixmap_cache, self)
        self.card_delegate.thumb_repo = self.thumb_repo
        self.grid_view = ThumbnailGridView(
            self.catalog_model, self.card_delegate, self.central_stack
        )
        self.grid_view.main_window = self
        self.grid_view.catalog_repo = self.catalog_repo
        self.grid_view.thumb_repo = self.thumb_repo

        # Person Header Bar (compact Google Photos / Immich style header with view toggle & suggestions banner)
        self.person_header_bar = PersonHeaderBar(self.engine, self.grid_view)
        self.person_header_bar.hide()
        self.grid_view.set_person_header_bar(self.person_header_bar)
        self.person_header_bar.back_to_directory_requested.connect(self.open_people_directory_view)
        self.person_header_bar.review_suggestions_requested.connect(lambda pid: self.open_batch_people_view(person_id=pid))
        self.person_header_bar.open_media_requested.connect(self.open_single_viewer)
        wire_person_header_signals(self, self.person_header_bar)
        self.person_header_bar.person_renamed.connect(
            lambda pid, name: (self.refresh_navigation_and_autocomplete(), self.left_nav_dock.select_person(pid))
        )

        self.scope_bar = SearchScopeBar(self.grid_view)
        self.scope_bar.hide()
        self.grid_view.set_search_scope_bar(self.scope_bar)
        from src.ui.best_shots_helper import BestShotsController
        self._best_shots_ctrl = BestShotsController(self)
        from src.ui.query_interpretation_bar import HybridSearchController, QueryInterpretationBar
        self.query_interp_bar = QueryInterpretationBar(self.scope_bar)
        self.scope_bar.embed_query_interpretation_bar(self.query_interp_bar)
        self._hybrid_search = HybridSearchController(
            catalog_repo=self.catalog_repo,
            interp_bar=self.query_interp_bar,
            get_semantic_engine=lambda: getattr(self, "semantic_engine", None),
            get_semantic_repo=lambda: getattr(self, "semantic_repo", None),
            get_scope_ids=self._visible_non_private_media_ids,
            get_group_by=lambda: getattr(self, "_group_by", "month"),
            get_thumb_repo=lambda: getattr(self, "thumb_repo", None),
            smart_enabled=self.scope_bar.is_smart_search_enabled(),
            parent=self,
        )
        self._hybrid_search.query_updated.connect(lambda: self.rebuild_and_run_query())
        self._hybrid_search.stage1_results_ready.connect(self._on_hybrid_stage1_ready)
        self._hybrid_search.best_match_changed.connect(self._on_hybrid_best_match_changed)
        self._hybrid_search.ai_visual_active_changed.connect(self.scope_bar.set_ai_relevance_available)
        self._hybrid_search.search_progress_changed.connect(
            lambda active, msg: self.grid_view.set_searching_state(active, msg) if hasattr(self, "grid_view") else None
        )
        self.scope_bar.search_typing.connect(self._hybrid_search.on_typing)
        self.scope_bar.smart_search_toggled.connect(self._hybrid_search.set_smart_enabled)
        self.grid_view.try_search_all_requested.connect(self._on_try_search_all_photos_requested)
        self.ribbon.remove_embedded_scope_bar()
        self.ribbon.scope_bar = self.scope_bar
        self.ribbon.txt_search = self.scope_bar.txt_search
        self.central_stack.addWidget(self.grid_view)

        from src.ui.welcome_overlay import WelcomeEmptyOverlay

        self.welcome_overlay = WelcomeEmptyOverlay(self.central_stack)
        self.welcome_overlay.add_folder_requested.connect(lambda: self.dispatch_ribbon_action("add_folder"))
        self.welcome_overlay.open_settings_requested.connect(lambda: self.dispatch_ribbon_action("open_settings"))
        self.central_stack.addWidget(self.welcome_overlay)

        # Heavy secondary views (SingleMediaViewer, BatchPeopleView, PeopleDirectoryView,
        # AlbumsView, DuplicateFinderView, CompareMediaView, WorldMapView) instantiate lazily
        # on first open via src/ui/secondary_view_factory.py so cold boot skips cv2/opencv_engine.
        self._media_viewer: SingleMediaViewer | None = None
        self._map_view: WorldMapView | None = None
        self._batch_people_view: BatchPeopleView | None = None
        self._people_directory_view: PeopleDirectoryView | None = None
        self._albums_view: AlbumsView | None = None
        self._duplicate_finder_view: DuplicateFinderView | None = None
        self._compare_view: CompareMediaView | None = None
        self.person_header_bar.unnamed_person_named.connect(self._on_unnamed_person_named)
        self._expanded_stack_ids: set[int] = set()
        self._stacks_only: bool = False
        self._favourites_only: bool = False
        self._active_last_import: bool = False
        self._hide_docs_screenshots: bool = (
            bool(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/hide_docs_screenshots", False, type=bool))
            if "PYTEST_CURRENT_TEST" not in os.environ
            else False
        )
        self.scope_bar.set_hide_docs_screenshots(self._hide_docs_screenshots)
        self.ribbon.set_hide_docs_checked(self._hide_docs_screenshots)
        self.favourites_enabled: bool = True
        self.grid_view.compare_requested.connect(self.open_compare_view)
        self.grid_view.stack_toggle_requested.connect(self.toggle_stack_expanded)
        self.grid_view.favourite_toggled.connect(self._on_card_favourite_toggled)
        self.grid_view.doc_override_requested.connect(self._on_set_media_doc_override)
        self.ribbon.favourite_filter_selected.connect(self._on_favourite_filter_selected)
        self.grid_view.find_similar_requested.connect(self.open_find_similar_for_media)

        # Instant-shell "Loading..." page shown during deferred startup hydration
        self.startup_loading_page = QWidget(self.central_stack)
        self.startup_loading_page.setObjectName("StartupLoadingPage")
        _load_lay = QVBoxLayout(self.startup_loading_page)
        _load_lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_startup_loading = QLabel("Loading...", self.startup_loading_page)
        self.lbl_startup_loading.setObjectName("StartupLoadingLabel")
        self.lbl_startup_loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _load_lay.addWidget(self.lbl_startup_loading, 1)
        self.central_stack.addWidget(self.startup_loading_page)

        self.setCentralWidget(self.central_stack)
        record_startup_timing("grid_and_scope_built")

        # 3. Left Navigation Dock & Right Tag/Caption Dock
        self.left_nav_dock = LeftNavigationDock(self)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.left_nav_dock)
        self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)

        self.right_tag_dock = TagAndCaptionDock(self, defer_stylesheet=True)
        self.addDockWidget(Qt.RightDockWidgetArea, self.right_tag_dock)

        self.bottom_dock = BottomFilmstripDock(self)
        self.bottom_dock.bind_sources(self.catalog_model, self.pixmap_cache, self.thumb_repo)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.bottom_dock)
        self.bottom_dock.hide()
        record_startup_timing("docks_built")
        self._filmstrip_viewer_enabled: bool = False
        self._image_basket_ctrl: Any = None
        self._active_create_workspace: Any = None
        self._create_ws_snapshot: dict[str, Any] | None = None
        self._active_subject_ids: list[int] | None = None
        self._active_subject_label: str = ""
        self._active_semantic_worker: Any = None
        self._semantic_cancel: Any = None
        self._semantic_status_text: str = "Semantic AI: Idle"
        self._active_sig_backfill_worker: Any = None
        self._sig_backfill_cancel: Any = None
        self._sig_backfill_status_text: str = "Visual Signatures: Idle"
        self._focal35_status_text: str = "Focal 35mm: Idle"
        self.nav_show_cameras: bool = False
        self.nav_show_subjects: bool = False
        self.auto_group_bursts: bool = False
        self.auto_group_raw_jpeg: bool = True
        self._badge_show_flags: bool = True
        self._badge_show_favourites: bool = True
        self._badge_show_groups: bool = True
        self._badge_show_motion: bool = True
        self._badge_show_hdr: bool = False
        self._badge_show_geotagged: bool = False
        self._badge_show_desc_tags: bool = False
        self._badge_show_people_tags: bool = False
        self._saved_badge_prefs: tuple[bool, ...] = (True, True, True, True, False, False, False, False)
        try:
            from src.core.semantic_engine import SemanticEngine, SemanticVectorRepository

            self.semantic_repo: Any = SemanticVectorRepository(
                self.engine.catalog_path.parent / "semantic_vectors.db"
            )
            self.semantic_engine: Any = SemanticEngine()
            from src.db.repository import set_smart_album_semantic_provider

            set_smart_album_semantic_provider(self.semantic_repo, self.semantic_engine)
        except Exception:
            self.semantic_repo = None
            self.semantic_engine = None

        # 4. WLPG Bottom Status Bar
        self._build_status_bar()

        # 5. Wire Qt Signals & Slots
        self._connect_signals()

        # 6. Apply saved (or default WLPG Aero) Theme ONCE & Initial Nav Refresh
        initial_theme = "wlpg_aero"
        if "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                from src.ui.theme_tokens import get_theme_tokens

                _s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
                _t = _s.value("theme", type=str)
                if _t:
                    initial_theme = get_theme_tokens(_t).name
                _it = _s.value("icon_theme", type=str)
                if _it in ("wlpg_aero", "fluent", "minimal"):
                    self.current_icon_theme = _it
                    icon_provider.set_icon_theme(_it)
            except Exception:
                _it = None
        else:
            _it = None
        self.apply_theme(initial_theme)
        record_startup_timing("theme_applied")
        if _it in ("wlpg_aero", "fluent", "minimal") and getattr(self, "current_icon_theme", None) != _it:
            self.current_icon_theme = _it
            icon_provider.set_icon_theme(_it)
            if hasattr(self, "ribbon"):
                self.ribbon.refresh_icons()

        self._nav_history = []
        self._nav_index = 0
        self._did_initial_query = False
        self._geometry_state_restored = False

        if self._defer_initial_load:
            # Restore window geometry & dock layout BEFORE show() so the window opens at its
            # exact final size/maximized state with zero resize jump or floating-dock flash.
            if "PYTEST_CURRENT_TEST" not in os.environ:
                try:
                    _gs = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
                    _geom = _gs.value("geometry")
                    if _geom is not None:
                        self.restoreGeometry(_geom)
                    _ws = _gs.value("windowState")
                    if _ws is not None:
                        self.restoreState(_ws)
                    self._geometry_state_restored = True
                except Exception:
                    pass
            # Instant shell: show Ribbon + "Loading..." + Status Bar immediately,
            # then hydrate docks, library trees, and grid right after the first frame paints.
            self.left_nav_dock.hide()
            self.right_tag_dock.hide()
            self.bottom_dock.hide()
            self.central_stack.setCurrentWidget(self.startup_loading_page)
            self._schedule_single_shot(40, self._complete_deferred_startup)
        else:
            self._finish_initial_hydration()

        # 8. Stagger background startup tasks so initial UI, thumbnails, and scrolling stay responsive
        self._schedule_single_shot(400, self._check_stale_scan_crash_trace)
        self._schedule_single_shot(1000, self._start_async_avatar_backfill)
        self._schedule_single_shot(1200, self.folder_watcher.start_startup_reconciliation)
        if "PYTEST_CURRENT_TEST" not in os.environ:
            self._schedule_single_shot(3000, self._run_startup_db_housekeeping)
        self._schedule_single_shot(8500, self._schedule_startup_integrity_check)
        self._schedule_single_shot(5400, self._schedule_startup_update_check)

        from src.utils.scan_logger import mark_startup_stage
        mark_startup_stage("main-window-ready")

        # 9. Start live status bar worker monitor timer (production safeguard 2)
        self._monitor_timer = QTimer(self)
        self._monitor_timer.setInterval(1200)
        self._monitor_timer.timeout.connect(self._update_worker_monitor)
        self._monitor_timer.start()

        # 10. Install global event filter for frameless resize + mouse Back / Forward
        app = QApplication.instance()
        if app:
            if getattr(self, "_resize_filter", None) is not None:
                app.installEventFilter(self._resize_filter)
            app.installEventFilter(self)

    def _init_folder_watcher_paths(self) -> None:
        from src.ui.main_window_workers_controller import _init_folder_watcher_paths
        return _init_folder_watcher_paths(self)

    def _run_startup_db_housekeeping(self) -> None:
        from src.ui.main_window_workers_controller import _run_startup_db_housekeeping
        return _run_startup_db_housekeeping(self)

    def _hydrate_pending_nav_sections(self, sections: set[str]) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        pending = getattr(self.left_nav_dock, "_pending_sections", None)
        if not pending:
            return
        to_load = pending & sections
        if not to_load:
            return
        pending -= to_load
        self.refresh_navigation_and_autocomplete(sections=to_load)

    def _finish_initial_hydration(self) -> None:
        """Populates navigation trees, restores persisted UI state, and runs the initial catalog query."""
        from src.utils.scan_logger import record_startup_timing

        record_startup_timing("hydration_nav_start")
        if self._defer_initial_load and "PYTEST_CURRENT_TEST" not in os.environ:
            self.left_nav_dock.mark_sections_pending(
                {"dates", "people", "ratings", "places", "cameras", "subjects"}
            )
            self.refresh_navigation_and_autocomplete(sections={"folders", "albums", "tags"})
            self._schedule_single_shot(300, lambda: self._hydrate_pending_nav_sections({"dates", "people", "ratings"}))
            self._schedule_single_shot(700, lambda: self._hydrate_pending_nav_sections({"places", "cameras", "subjects"}))
        else:
            self.refresh_navigation_and_autocomplete()
        record_startup_timing("hydration_nav_done")
        self._nav_history = [self.left_nav_dock.current_filter_state()]
        self._nav_index = 0
        self._update_nav_buttons()

        self._restore_app_state()
        record_startup_timing("hydration_restore_done")
        if not self._did_initial_query:
            self.rebuild_and_run_query()
            self._did_initial_query = True
        record_startup_timing("hydration_query_done")
        self._deferred_startup_done = True

    def _complete_deferred_startup(self) -> None:
        """Runs right after the instant WLPG shell paints its first 'Loading...' frame."""
        if self._deferred_startup_done:
            return
        self.setUpdatesEnabled(False)
        try:
            self.left_nav_dock.show()
            self._finish_initial_hydration()
            if self.central_stack.currentWidget() is self.startup_loading_page:
                self.central_stack.setCurrentWidget(self.grid_view)
        finally:
            self.setUpdatesEnabled(True)
            self.update()
        if self.central_stack.currentWidget() is self.grid_view:
            self.grid_view.setFocus()
        from src.utils.scan_logger import flush_startup_timings_log, record_startup_timing

        record_startup_timing("deferred_hydration_done")
        if self._defer_initial_load and "PYTEST_CURRENT_TEST" not in os.environ:
            self._schedule_single_shot(600, self._init_folder_watcher_paths)
            self._schedule_single_shot(4000, self._schedule_picasa_library_banner_check)
        flush_startup_timings_log(
            theme=getattr(self, "current_theme", ""),
            icon_pack=getattr(self, "current_icon_theme", ""),
            catalog_db_path=getattr(getattr(self, "engine", None), "catalog_path", None),
        )

    def _build_status_bar(self) -> None:
        return _mw_wiring.build_status_bar(self)


    def _connect_signals(self) -> None:
        return _mw_wiring.connect_signals(self)


        # WorldMapView signals connected lazily when view is created in show_map_view()

    # -------------------------------------------------------------------------
    # Folder Scanning & Progressive Sync
    # -------------------------------------------------------------------------
    def _default_pictures_dir(self) -> str:
        from src.utils.paths import get_user_pictures_dir

        return str(get_user_pictures_dir())

    def _prompt_and_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Add Folder to Gallery", self._default_pictures_dir()
        )
        if folder:
            self.scan_folder(folder, include_subfolders=True)

    def open_import_wizard(self, source_path: Path | None = None) -> None:
        """Opens the full-window Import Workspace lazily inside central_stack."""
        from src.ui.secondary_view_factory import open_import_workspace
        open_import_workspace(self, initial_source=source_path)

    def _on_remove_folder_from_library(
        self, folder_id: int, folder_path: str, folder_name: str
    ) -> None:
        from src.ui.main_window_workers_controller import _on_remove_folder_from_library
        return _on_remove_folder_from_library(self, folder_id, folder_path, folder_name)

    def _on_folder_about_to_rename(self, old_path: str) -> None:
        from src.ui.main_window_workers_controller import _on_folder_about_to_rename
        return _on_folder_about_to_rename(self, old_path)

    def _on_folder_renamed(self, old_path: str, new_path: str, new_name: str) -> None:
        from src.ui.main_window_workers_controller import _on_folder_renamed
        return _on_folder_renamed(self, old_path, new_path, new_name)

    def _on_folder_created(self, new_dir_str: str) -> None:
        from src.ui.main_window_workers_controller import _on_folder_created
        return _on_folder_created(self, new_dir_str)

    def _on_folder_deleted(self, folder_id: int, folder_path: str) -> None:
        from src.ui.main_window_workers_controller import _on_folder_deleted
        return _on_folder_deleted(self, folder_id, folder_path)

    def _on_folder_dropped_on_folder(
        self,
        source_folder_id: int,
        source_folder_path: str,
        target_folder_id: int,
        target_folder_path: str,
        is_copy: bool = False,
    ) -> bool:
        from src.ui.main_window_workers_controller import _on_folder_dropped_on_folder
        return _on_folder_dropped_on_folder(self, source_folder_id, source_folder_path, target_folder_id, target_folder_path, is_copy)

    def _on_files_dropped_on_folder(
        self,
        target_folder_id: int,
        target_folder_path: str,
        file_paths: list[str],
        is_copy: bool = False,
    ) -> None:
        from src.ui.main_window_workers_controller import _on_files_dropped_on_folder
        return _on_files_dropped_on_folder(self, target_folder_id, target_folder_path, file_paths, is_copy)

    def scan_folder(
        self,
        folder_path: str | Path,
        include_subfolders: bool = True,
        blocking: bool = False,
    ) -> None:
        from src.ui.main_window_workers_controller import scan_folder
        return scan_folder(self, folder_path, include_subfolders, blocking)

    def _on_sync_stage1_completed(self, discovered_count: int) -> None:
        from src.ui.main_window_workers_controller import _on_sync_stage1_completed
        return _on_sync_stage1_completed(self, discovered_count)

    def open_folder_manager(self, folder_id: int | None = None) -> None:
        from src.ui.main_window_settings_controller import open_folder_manager
        return open_folder_manager(self, folder_id)

    def _update_private_menu_visibility(self) -> None:
        from src.ui.main_window_settings_controller import _update_private_menu_visibility
        return _update_private_menu_visibility(self)

    def set_show_private_folders(self, enabled: bool) -> None:
        from src.ui.main_window_settings_controller import set_show_private_folders
        return set_show_private_folders(self, enabled)

    def scan_ocr_for_selection(self, media_ids: Sequence[int] | None = None) -> None:
        from src.ui.main_window_workers_controller import scan_ocr_for_selection
        return scan_ocr_for_selection(self, media_ids)

    def _start_ocr_worker(
        self,
        folder_id: int | None = None,
        media_ids: Sequence[int] | None = None,
    ) -> None:
        from src.ui.main_window_workers_controller import _start_ocr_worker
        return _start_ocr_worker(self, folder_id, media_ids)

    def _visible_non_private_media_ids(self) -> set[int] | None:
        from src.ui.main_window_workers_controller import _visible_non_private_media_ids
        return _visible_non_private_media_ids(self)

    def start_background_semantic_download(self, *, upgrading: bool = False) -> Any:
        from src.ui.main_window_workers_controller import start_background_semantic_download
        return start_background_semantic_download(self, upgrading=upgrading)

    def get_active_addon_download(self, addon_id: str) -> Any | None:
        from src.ui.main_window_workers_controller import get_active_addon_download
        return get_active_addon_download(self, addon_id)

    def start_background_addon_download(self, addon_id: str, *, force_reinstall: bool = False) -> Any:
        from src.ui.main_window_workers_controller import start_background_addon_download
        return start_background_addon_download(self, addon_id, force_reinstall=force_reinstall)

    def _on_semantic_addon_updated(self) -> None:
        from src.ui.main_window_workers_controller import _on_semantic_addon_updated
        return _on_semantic_addon_updated(self)

    def _start_semantic_worker(self, *, force: bool = False) -> None:
        from src.ui.main_window_workers_controller import _start_semantic_worker
        return _start_semantic_worker(self, force=force)

    def _start_signature_backfill_worker(self) -> None:
        from src.ui.main_window_workers_controller import _start_signature_backfill_worker
        return _start_signature_backfill_worker(self)

    def _start_focal35_backfill_worker(self) -> None:
        from src.ui.main_window_workers_controller import _start_focal35_backfill_worker
        return _start_focal35_backfill_worker(self)

    def on_sync_progress(self, count: int, folder_name: str) -> None:
        from src.ui.main_window_workers_controller import on_sync_progress
        return on_sync_progress(self, count, folder_name)

    def on_sync_finished(self, upserted_count: int, was_completed: bool) -> None:
        from src.ui.main_window_workers_controller import on_sync_finished
        return on_sync_finished(self, upserted_count, was_completed)

    def _on_folder_watcher_delta(
        self, folder_path: str, added: int, modified: int, deleted: int, folders_changed: int = 0
    ) -> None:
        from src.ui.main_window_workers_controller import _on_folder_watcher_delta
        return _on_folder_watcher_delta(self, folder_path, added, modified, deleted, folders_changed)

    def _watcher_delta_affects_current_scope(self, folders: list[str], *, modify_only: bool = False) -> bool:
        from src.ui.main_window_workers_controller import _watcher_delta_affects_current_scope
        return _watcher_delta_affects_current_scope(self, folders, modify_only=modify_only)

    def _flush_folder_watcher_delta(self) -> None:
        from src.ui.main_window_workers_controller import _flush_folder_watcher_delta
        return _flush_folder_watcher_delta(self)

    def _on_startup_reconciliation_completed(
        self, added: int, modified: int, deleted: int, folders_changed: int
    ) -> None:
        from src.ui.portable_drive_controller import _on_startup_reconciliation_completed
        return _on_startup_reconciliation_completed(self, added, modified, deleted, folders_changed)

    def _ensure_library_alert_banner(self) -> Any:
        from src.ui.portable_drive_controller import _ensure_library_alert_banner
        return _ensure_library_alert_banner(self)

    def _on_alert_locate_folder(self, folder_id: int, folder_path: str) -> None:
        from src.ui.portable_drive_controller import _on_alert_locate_folder
        return _on_alert_locate_folder(self, folder_id, folder_path)

    def _on_alert_review_offline_missing(self) -> None:
        from src.ui.portable_drive_controller import _on_alert_review_offline_missing
        return _on_alert_review_offline_missing(self)

    def _on_missing_root_folders_detected(self, missing_roots: list[dict[str, object]]) -> None:
        from src.ui.portable_drive_controller import _on_missing_root_folders_detected
        return _on_missing_root_folders_detected(self, missing_roots)

    def _on_mass_missing_detected(self, items: list[dict[str, object]]) -> None:
        from src.ui.portable_drive_controller import _on_mass_missing_detected
        return _on_mass_missing_detected(self, items)

    def _on_volumes_reconnected(self, events: list[dict[str, object]]) -> None:
        from src.ui.portable_drive_controller import _on_volumes_reconnected
        return _on_volumes_reconnected(self, events)

    def _on_win32_volume_event(self, event_kind: str, drives: list[str]) -> None:
        from src.ui.portable_drive_controller import _on_win32_volume_event
        return _on_win32_volume_event(self, event_kind, drives)

    def on_worker_error(self, err_msg: str) -> None:
        self.show_status_message(f"⚠ {err_msg}", 4500)

    def on_metadata_batch_synced(self, media_ids: list[int]) -> None:
        self._update_worker_monitor()

    # -------------------------------------------------------------------------
    # Background Face Detection & Recognition
    # -------------------------------------------------------------------------
    def _are_face_models_installed(self) -> bool:
        return _mw_people._are_face_models_installed(self)

    def _maybe_start_startup_face_scan(self) -> None:
        return _mw_people._maybe_start_startup_face_scan(self)

    def start_face_detection(
        self, force_rescan: bool = False, prompt_if_missing: bool = False
    ) -> None:
        return _mw_people.start_face_detection(self, force_rescan, prompt_if_missing)

    def stop_face_detection(self) -> None:
        return _mw_people.stop_face_detection(self)

    def on_face_status_message(self, message: str) -> None:
        return _mw_people.on_face_status_message(self, message)

    def on_face_batch_progressed(self, current: int, total: int) -> None:
        return _mw_people.on_face_batch_progressed(self, current, total)

    def on_face_suggestions_updated(self) -> None:
        return _mw_people.on_face_suggestions_updated(self)

    def _flush_face_suggestions_updated(self) -> None:
        return _mw_people._flush_face_suggestions_updated(self)

    def on_face_worker_finished(self, total_faces: int) -> None:
        return _mw_people.on_face_worker_finished(self, total_faces)

    # -------------------------------------------------------------------------
    # Sub-10ms Query Execution & Viewport Thumbnail Prefetching
    # -------------------------------------------------------------------------
    def _load_saved_mru_tags(self) -> list[str]:
        from src.ui.app_state_helper import _load_saved_mru_tags
        return _load_saved_mru_tags(self)

    def _record_mru_descriptive_tag(self, tag_path: str) -> None:
        from src.ui.app_state_helper import _record_mru_descriptive_tag
        return _record_mru_descriptive_tag(self, tag_path)

    def refresh_navigation_and_autocomplete(
        self,
        sections: set[str] | frozenset[str] | Sequence[str] | None = None,
    ) -> None:
        sec_set: set[str] | None = (
            {str(s).strip().lower() for s in sections if str(s).strip()}
            if sections is not None
            else None
        )
        if hasattr(self, "_hybrid_search"):
            self._hybrid_search.invalidate_entity_index()
        if sec_set is None or bool(sec_set & {"places", "folders"}):
            if getattr(self, "_map_view", None) is not None and hasattr(self._map_view, "mark_data_dirty"):
                self._map_view.mark_data_dirty()
        if sec_set is None or "folders" in sec_set:
            self._update_private_menu_visibility()

        need_people = sec_set is None or "people" in sec_set
        need_tags = sec_set is None or "tags" in sec_set
        people = self.catalog_repo.get_people_list() if need_people else None
        tags = self.catalog_repo.get_tag_tree() if need_tags else None
        self.left_nav_dock.refresh_trees(
            self.catalog_repo,
            preloaded_people=people,
            preloaded_tags=tags,
            sections=sec_set,
        )

        if need_people and people is not None:
            self.ribbon.populate_face_carousel(people)
            pdv = getattr(self, "_people_directory_view", None)
            if pdv is not None:
                pdv.mark_dirty()
            if hasattr(self, "person_header_bar"):
                self.person_header_bar.set_cached_people_names([str(p["name"]) for p in people])
            if hasattr(self.right_tag_dock, "set_people_suggestions"):
                self.right_tag_dock.set_people_suggestions(
                    [(str(p["name"]), int(p.get("media_count") or p.get("confirmed_count") or 0)) for p in people]
                )
            elif hasattr(self.right_tag_dock, "_people_model"):
                self.right_tag_dock._people_model.setStringList([str(p["name"]) for p in people])

        if need_tags and tags is not None:
            all_tag_paths = [str(t["full_path"]) for t in tags]
            canon_by_lower = {p.lower(): p for p in all_tag_paths}
            mru_valid: list[str] = []
            seen_low: set[str] = set()
            for t in getattr(self, "_mru_descriptive_tags", []):
                low = t.lower()
                if low in canon_by_lower and low not in seen_low:
                    mru_valid.append(canon_by_lower[low])
                    seen_low.add(low)
            db_recent = self.catalog_repo.get_recent_tags(12)
            for t in db_recent:
                low = t.lower()
                if low not in seen_low:
                    mru_valid.append(t)
                    seen_low.add(low)
                if len(mru_valid) >= 12:
                    break
            self.ribbon.populate_tags_menu(tags)
            if hasattr(self.right_tag_dock, "txt_add_tag"):
                self.right_tag_dock.txt_add_tag.set_tag_lists(all_tag_paths, mru_valid[:12])

        if sec_set is None or "subjects" in sec_set:
            self._refresh_subjects_nav_counts()

    def refresh_people_navigation_and_autocomplete(self) -> None:
        """Fast people-only navigation and autocomplete refresh (avoids full tree rebuild)."""
        if hasattr(self.left_nav_dock, "refresh_people_only"):
            people = self.left_nav_dock.refresh_people_only(self.catalog_repo)
        else:
            people = self.catalog_repo.get_people_list()
            self.left_nav_dock.refresh_trees(self.catalog_repo, preloaded_people=people)
        self.ribbon.populate_face_carousel(people)
        pdv = getattr(self, "_people_directory_view", None)
        if pdv is not None:
            pdv.mark_dirty()
        if hasattr(self, "person_header_bar"):
            self.person_header_bar.set_cached_people_names([str(p["name"]) for p in people])
        if hasattr(self.right_tag_dock, "set_people_suggestions"):
            self.right_tag_dock.set_people_suggestions(
                [(str(p["name"]), int(p.get("media_count") or p.get("confirmed_count") or 0)) for p in people]
            )
        elif hasattr(self.right_tag_dock, "_people_model"):
            self.right_tag_dock._people_model.setStringList([str(p["name"]) for p in people])
        if hasattr(self, "_hybrid_search"):
            self._hybrid_search.invalidate_entity_index()

    def _on_ribbon_tag_filter(self, tag_id: int | None, mode: str) -> None:
        if tag_id is None:
            if mode in ("AND", "OR"):
                self.left_nav_dock.set_tag_boolean_mode(mode)  # type: ignore[arg-type]
            else:
                self.left_nav_dock.clear_tag_filters()
        else:
            self.left_nav_dock.set_tag_filter_state(tag_id, "include")

    def _on_right_dock_tag_filter_requested(self, tag_id: int) -> None:
        if self.central_stack.currentWidget() != self.grid_view:
            self.show_grid_view()
        self.left_nav_dock.clear_tag_filters()
        self.left_nav_dock.set_tag_filter_state(tag_id, "include")

    def _on_right_dock_folder_gallery_requested(self, folder_path: str) -> None:
        from src.ui.folder_breadcrumb import navigate_to_catalog_folder

        navigate_to_catalog_folder(self, folder_path)

    def _has_active_filter_facets(self) -> bool:
        from src.ui.main_window_nav_helpers import _has_active_filter_facets
        return _has_active_filter_facets(self)

    def _mark_nav_dirty(self, sections: set[str] | None = None) -> None:
        from src.ui.main_window_nav_helpers import mark_nav_dirty
        mark_nav_dirty(self, sections)

    def _flush_nav_dirty_if_needed(self) -> bool:
        from src.ui.main_window_nav_helpers import flush_nav_dirty_if_needed
        return flush_nav_dirty_if_needed(self)

    def _schedule_deferred_nav_refresh(self, delay_ms: int = 350) -> None:
        self._mark_nav_dirty(None)
        t = getattr(self, "_deferred_nav_refresh_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._flush_deferred_nav_refresh)
            self._deferred_nav_refresh_timer = t
        t.start(max(0, int(delay_ms)))

    def _flush_deferred_nav_refresh(self) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        if hasattr(self, "left_nav_dock") and self.left_nav_dock.isHidden():
            return
        self._flush_nav_dirty_if_needed()

    def _active_scope_label(self, state: dict[str, Any]) -> str | None:
        from src.ui.main_window_nav_helpers import _active_scope_label
        return _active_scope_label(self, state)

    def _active_place_chip_label(self, state: dict[str, Any]) -> str | None:
        from src.ui.main_window_nav_helpers import _active_place_chip_label
        return _active_place_chip_label(self, state)

    def _on_clear_subject_filter(self) -> None:
        from src.ui.main_window_nav_helpers import _on_clear_subject_filter
        return _on_clear_subject_filter(self)

    def _update_scope_bar_visibility(self) -> None:
        from src.ui.main_window_nav_helpers import _update_scope_bar_visibility
        return _update_scope_bar_visibility(self)

    def _on_search_all_requested(self) -> None:
        from src.ui.main_window_nav_helpers import _on_search_all_requested
        return _on_search_all_requested(self)

    def _on_try_search_all_photos_requested(self) -> None:
        from src.ui.main_window_nav_helpers import _on_try_search_all_photos_requested
        return _on_try_search_all_photos_requested(self)

    def _on_clear_location_filter(self) -> None:
        from src.ui.main_window_nav_helpers import _on_clear_location_filter
        return _on_clear_location_filter(self)

    def toggle_search_scope_bar(self, force_visible: bool | None = None) -> None:
        from src.ui.main_window_nav_helpers import toggle_search_scope_bar
        return toggle_search_scope_bar(self, force_visible)

    def hide_search_scope_bar(self) -> None:
        from src.ui.main_window_nav_helpers import hide_search_scope_bar
        return hide_search_scope_bar(self)

    def _on_scope_bar_pin_toggled(self, pinned: bool) -> None:
        if not pinned and not self._has_active_filter_facets():
            self.hide_search_scope_bar()

    def _on_ctrl_f(self) -> None:
        if self._is_active_lazy_view("_media_viewer"):
            self.toggle_right_pane("fine_tune")
        else:
            self.toggle_search_scope_bar(force_visible=True)

    def focus_descriptive_tag_box(self) -> None:
        """Opens the Tag & Caption pane, focuses Add descriptive tags, and brings up suggestions (Ctrl+T)."""
        self.right_tag_dock.focus_descriptive_tag_input()
        if hasattr(self.ribbon, "btn_toggle_tag_pane"):
            self.ribbon.btn_toggle_tag_pane.setChecked(True)

    def _on_undo(self) -> None:
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            ws.undo()
            self._update_undo_redo_enabled()
            self._sync_create_ws_ribbon_states()
            return
        if self._is_active_lazy_view("_media_viewer"):
            if getattr(self.media_viewer, "is_markup_mode", False):
                self.media_viewer._undo_markup()
            elif self.media_viewer.undo_stack.canUndo():
                self.media_viewer.undo_stack.undo()
            elif self.undo_stack.canUndo():
                self.undo_stack.undo()
        else:
            self.undo_stack.undo()

    def _on_redo(self) -> None:
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            ws.redo()
            self._update_undo_redo_enabled()
            self._sync_create_ws_ribbon_states()
            return
        if self._is_active_lazy_view("_media_viewer"):
            if self.media_viewer.undo_stack.canRedo():
                self.media_viewer.undo_stack.redo()
            elif self.undo_stack.canRedo():
                self.undo_stack.redo()
        else:
            self.undo_stack.redo()

    def _update_undo_redo_enabled(self) -> None:
        try:
            ws = getattr(self, "_active_create_workspace", None)
            if ws is not None:
                self.ribbon.set_undo_enabled(bool(ws.can_undo()))
                self.ribbon.set_redo_enabled(bool(ws.can_redo()))
                return
            mv = getattr(self, "_media_viewer", None)
            if mv is not None and self.central_stack.currentWidget() == mv:
                can_u = mv.undo_stack.canUndo() or self.undo_stack.canUndo()
                can_r = mv.undo_stack.canRedo() or self.undo_stack.canRedo()
                self.ribbon.set_undo_enabled(can_u)
                self.ribbon.set_redo_enabled(can_r)
            else:
                self.ribbon.set_undo_enabled(self.undo_stack.canUndo())
                self.ribbon.set_redo_enabled(self.undo_stack.canRedo())
        except (RuntimeError, AttributeError):
            pass

    def _update_nav_buttons(self) -> None:
        from src.ui.main_window_nav_helpers import _update_nav_buttons
        return _update_nav_buttons(self)

    def _push_nav_state(self, state: dict[str, Any]) -> None:
        from src.ui.main_window_nav_helpers import _push_nav_state
        return _push_nav_state(self, state)

    def navigate_history_back(self) -> None:
        from src.ui.main_window_nav_helpers import navigate_history_back
        return navigate_history_back(self)

    def navigate_history_forward(self) -> None:
        from src.ui.main_window_nav_helpers import navigate_history_forward
        return navigate_history_forward(self)

    def _apply_nav_state(self, state: dict[str, Any]) -> None:
        from src.ui.secondary_view_factory import _apply_nav_state
        return _apply_nav_state(self, state)

    def _on_dates_section_requested(self) -> None:
        """Shows the main grid arranged by Date taken when 'Date taken' is clicked in the Nav bar."""
        self.show_grid_view()
        if self._group_by not in ("year", "month", "day", "date"):
            self.set_group_by("month")
        elif self._sort_by != "date":
            self.set_sort_by("date")

    def _on_nav_filter_changed(self) -> None:
        self._active_bbox = None
        if not getattr(self, "_preserving_subject_on_nav_change", False):
            self._active_subject_ids = None
            self._active_subject_label = ""
        if not getattr(self, "_preserving_favourites_on_nav_change", False):
            self._favourites_only = False
        if not getattr(self, "_preserving_last_import_on_nav_change", False):
            self._active_last_import = False
        if not getattr(self, "_preserving_best_shots_on_nav_change", False) and hasattr(self, "_best_shots_ctrl"):
            self._best_shots_ctrl.deactivate(refresh=False)
        if not self._is_navigating_history:
            if not getattr(self, "_preserving_similar_on_nav_change", False):
                self._active_map_media_ids = None
                self._active_similar_order = None
                self._active_similar_scored = None
                self._active_similar_label = None
                self._active_similar_seed_id = None
                self._active_similar_seed_name = ""
                if hasattr(self, "scope_bar"):
                    self.scope_bar.set_similarity_controls(False)
            self._active_map_location_label = None
            self._active_special_people_filter = None
            self._active_special_people_label = None
            if not getattr(self, "_setting_date_preset", False):
                self._active_date_range = None
                self._active_date_label = None
                self._active_date_audit_filter = None
        state = self.left_nav_dock.current_filter_state()
        _sa_id = state.get("smart_album_id")
        _sa_ids = state.get("smart_album_ids") or ()
        if _sa_id is not None and len(_sa_ids) <= 1:
            from src.ui.main_window_albums import apply_smart_album_view_defaults
            apply_smart_album_view_defaults(self, int(_sa_id))
        else:
            self._last_applied_smart_album_defaults_id = None
        cur_folder_key = (state.get("folder_id"), tuple(state.get("folder_ids") or ()))
        prev_folder_key = getattr(self, "_last_nav_folder_key", None)
        self._last_nav_folder_key = cur_folder_key
        folder_changed = (
            not self._is_navigating_history
            and prev_folder_key is not None
            and cur_folder_key != prev_folder_key
        )
        scope_desc = self._active_scope_label(state) or ""
        self.scope_bar.set_scope_label(scope_desc)
        self.ribbon.set_scope_label(scope_desc or "All photos and videos")
        self._update_scope_bar_visibility()
        if hasattr(self.ribbon, "btn_find_edited"):
            e_filt = self.left_nav_dock.current_filter_state().get("edited_filter", None)
            self.ribbon.btn_find_edited.blockSignals(True)
            self.ribbon.btn_find_edited.setChecked(e_filt is not None)
            self.ribbon._current_edited_filter = e_filt
            if e_filt == 1:
                self.ribbon.btn_find_edited.setToolTip("Filtering: Edited items (click to clear)")
            elif e_filt == 0:
                self.ribbon.btn_find_edited.setToolTip("Filtering: Not edited items (click to clear)")
            else:
                self.ribbon.btn_find_edited.setToolTip("Filter by edited items")
            self.ribbon.btn_find_edited.blockSignals(False)
        if hasattr(self.ribbon, "set_orientation_filter_ui"):
            o_filt = self.left_nav_dock.current_filter_state().get("orientation_filter", "all")
            self.ribbon.set_orientation_filter_ui(o_filt)
        if not self._is_navigating_history:
            filt = self.left_nav_dock.current_filter_state()
            state = dict(filt)
            state["view"] = "grid"
            state["filter"] = filt
            self._push_nav_state(state)

        # If navigating away while in media viewer, people directory, or batch view, return central stack to grid view.
        # When in WorldMapView, keep the map open and scope its pins to the selected nav filter.
        in_map_view = (
            hasattr(self, "_map_view")
            and self._map_view is not None
            and self.central_stack.currentWidget() is self._map_view
        )
        if not in_map_view:
            if self._is_active_lazy_view("_media_viewer"):
                self.show_grid_view()
            elif self.central_stack.currentWidget() in (getattr(self, "_people_directory_view", None), getattr(self, "_albums_view", None), getattr(self, "_timeline_view", None), getattr(self, "_category_grid_view", None)):
                self.show_grid_view()
            elif self._is_active_lazy_view("_batch_people_view"):
                self.close_batch_people_view()

        # Check if single person filter is active -> show PersonHeaderBar
        selected_pids = self.left_nav_dock.current_filter_state().get("person_ids", ())
        if len(selected_pids) == 1:
            self.grid_view.set_person_header(selected_pids[0])
        else:
            self.grid_view.set_person_header(None)
            self.card_delegate.set_face_crop_person_id(None)
        fid_sel = state.get("folder_id")
        if fid_sel is not None and getattr(self, "folder_watcher", None) is not None:
            self.folder_watcher.prioritize_unenriched_folder(int(fid_sel), bool(state.get("include_subfolders", True)))

        self._scroll_to_top_pending = bool(folder_changed)
        if hasattr(self, "scope_bar") and self.scope_bar is not None:
            pending_txt = self.scope_bar.search_text().strip()
            deb = getattr(self.scope_bar, "_debounce_timer", None)
            if deb is not None and deb.isActive():
                deb.stop()
            if pending_txt != self._search_text.strip():
                self._search_text = pending_txt
                if hasattr(self, "_hybrid_search"):
                    self._hybrid_search.on_search_text_changed(pending_txt)
        self.rebuild_and_run_query()
        if in_map_view:
            from src.ui.main_window_nav_helpers import sync_map_scope_from_nav

            sync_map_scope_from_nav(self)
        if getattr(self, "_scroll_to_top_pending", False):
            self._scroll_to_top_pending = False
            self.grid_view.scrollToTop()

    def _restore_docks_after_batch_people(self) -> None:
        return _mw_people._restore_docks_after_batch_people(self)

    def copy_edit_adjustments(self) -> bool:
        from src.ui.grid_quick_edit_helper import copy_edit_adjustments
        return copy_edit_adjustments(self)

    def paste_edit_adjustments(self, interactive: bool = True) -> bool:
        from src.ui.grid_quick_edit_helper import paste_edit_adjustments
        return paste_edit_adjustments(self, interactive)

    def _on_find_exif_filter_changed(self, kind: str, value: object) -> None:
        if kind == "camera":
            self.left_nav_dock.set_camera_filter(str(value) if value else None)
        elif kind == "iso":
            self.left_nav_dock.set_iso_bucket(str(value) if value else None)
        elif kind == "aperture":
            self.left_nav_dock.set_aperture_bucket(str(value) if value else None)
        elif kind == "focal":
            self.left_nav_dock.set_focal_bucket(str(value) if value else None)
        elif kind == "clear":
            self.left_nav_dock.clear_camera_filter(emit_signal=False)
            self.left_nav_dock.clear_exif_filters()

    def _on_find_color_filter_toggled(self, color_id: str) -> None:
        if color_id == "__clear__":
            self.left_nav_dock.clear_color_filters()
        else:
            self.left_nav_dock.toggle_color_filter(color_id)

    def _on_find_favourites_toggled(self, enabled: bool) -> None:
        self._favourites_only = bool(enabled)
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()

    def _sync_ribbon_exif_color_state(self) -> None:
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "sync_find_exif_and_color_state"):
            st = self.left_nav_dock.current_filter_state()
            cams = list(st.get("camera_models") or ())
            cam = cams[0] if cams else st.get("camera_model")
            self.ribbon.sync_find_exif_and_color_state(
                iso_bucket=st.get("iso_bucket"),
                focal_bucket=st.get("focal_bucket"),
                aperture_bucket=st.get("aperture_bucket"),
                color_ids=st.get("color_ids") or (),
                camera_model=cam,
                lens_filter=st.get("lens_filter"),
                film_mode_filter=st.get("film_mode_filter"),
            )

    def open_people_directory_view(self) -> None:
        return _mw_people.open_people_directory_view(self)

    def open_albums_view(self, section: str = "all") -> None:
        from src.ui.secondary_view_factory import open_albums_view
        return open_albums_view(self, section)

    def _on_albums_view_album_selected(self, album_id: int, album_name: str) -> None:
        self._active_map_media_ids = None
        self.left_nav_dock._select_album_scope(album_id=int(album_id), album_name=album_name)
        if self.central_stack.currentWidget() is not self.grid_view:
            self.show_grid_view()
            self.rebuild_and_run_query()

    def _on_albums_view_smart_album_selected(self, smart_album_id: int, smart_album_name: str) -> None:
        self._active_map_media_ids = None
        self.left_nav_dock._select_smart_album_scope(
            smart_album_id=int(smart_album_id), smart_album_name=smart_album_name
        )
        if self.central_stack.currentWidget() is not self.grid_view:
            self.show_grid_view()
            self.rebuild_and_run_query()

    def _on_albums_view_builtin_smart_album_selected(self, key: str) -> None:
        from src.ui.main_window_albums import activate_builtin_smart_album
        activate_builtin_smart_album(self, key)

    def open_compare_view(self, media_ids: list[int] | None = None) -> None:
        from src.ui.secondary_view_factory import open_compare_view
        return open_compare_view(self, media_ids)

    def _on_compare_closed(self, winner_id: Any = None) -> None:
        from src.ui.secondary_view_factory import _on_compare_closed
        return _on_compare_closed(self, winner_id)

    def _on_duplicates_zoom_changed(self, card_width: int) -> None:
        from src.ui.batch_people_zoom_helpers import sync_duplicates_zoom_slider
        sync_duplicates_zoom_slider(self, card_width)

    def _on_duplicates_media_selected(self, media_id: int) -> None:
        if not hasattr(self, "right_tag_dock") or not self._is_active_lazy_view("_duplicate_finder_view"):
            return
        try:
            mid = int(media_id)
            summary = self.catalog_repo.get_selection_summary([mid])
            self.right_tag_dock.bind_selection([mid], summary)
        except Exception:
            pass

    def _on_compare_focused_media_changed(self, media_id: Any) -> None:
        if media_id is None or not hasattr(self, "right_tag_dock"):
            return
        if not self._is_active_lazy_view("_compare_view"):
            return
        try:
            mid = int(media_id)
            summary = self.catalog_repo.get_selection_summary([mid])
            self.right_tag_dock.bind_selection([mid], summary)
        except Exception:
            pass

    def _on_duplicates_compare_group_requested(self, media_ids: list[int]) -> None:
        if not media_ids:
            return
        self._compare_return_to_duplicates = True
        self.open_compare_view(list(media_ids))

    def _on_compare_open_editor(self, media_id: int) -> None:
        self.left_nav_dock.setVisible(True)
        self.right_tag_dock.setVisible(True)
        self.open_single_viewer(int(media_id))

    def _on_nav_section_order_changed(self, order: list[str]) -> None:
        try:
            settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
            settings.setValue("nav_section_order", json.dumps(order))
        except Exception:
            pass

    def _on_directory_person_selected(self, person_id: int) -> None:
        return _mw_people._on_directory_person_selected(self, person_id)

    def _on_directory_unnamed_selected(self, face_ids: list[int], thumb_blob: bytes | None) -> None:
        return _mw_people._on_directory_unnamed_selected(self, face_ids, thumb_blob)

    def _on_unnamed_person_named(self, name: str, face_ids: list[int]) -> None:
        return _mw_people._on_unnamed_person_named(self, name, face_ids)

    def _prefetch_visible_thumbnails(self) -> None: self.enqueue_visible_thumbnails(self.grid_view.visible_media_ids(buffer_rows=4))

    def _on_person_view_mode_changed(self, mode: str) -> None:
        return _mw_people._on_person_view_mode_changed(self, mode)

    def _on_face_crop_ready(self, media_id: int, person_id: int, webp_blob: bytes) -> None:
        return _mw_people._on_face_crop_ready(self, media_id, person_id, webp_blob)

    def _on_face_crop_progress(self, current: int, total: int) -> None:
        return _mw_people._on_face_crop_progress(self, current, total)

    def _on_face_crop_finished(self) -> None:
        return _mw_people._on_face_crop_finished(self)

    def invalidate_face_crop_ui(
        self, media_id: int | None = None, person_ids: Sequence[int] = ()
    ) -> None:
        return _mw_people.invalidate_face_crop_ui(self, media_id, person_ids)

    def _on_people_special_filter(self, filter_kind: str) -> None:
        return _mw_people._on_people_special_filter(self, filter_kind)

    def _on_clear_special_people_filter(self) -> None:
        return _mw_people._on_clear_special_people_filter(self)

    def _on_date_filter_selected(
        self, y: int | None, m: int | None, d: int | None, *, label: str | None = None
    ) -> None:
        """Filters media by date taken, ensuring grid view is shown and clearing special filters."""
        if self.central_stack.currentWidget() != self.grid_view:
            self.show_grid_view()
        self._active_special_people_filter = None
        self._active_special_people_label = None
        self._active_map_media_ids = None
        self._active_date_range = None
        self._active_date_label = label
        self._active_date_audit_filter = None
        self.left_nav_dock.select_date(y, m, d)

    def _clear_date_filter(self) -> None:
        self._active_date_range = None
        self._active_date_label = None
        self._active_date_audit_filter = None
        self.left_nav_dock.select_date(None, None, None)
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()

    def _apply_date_range_filter(self, start_ts: int, end_ts: int, label: str) -> None:
        if self.central_stack.currentWidget() != self.grid_view:
            self.show_grid_view()
        self._active_special_people_filter = None
        self._active_special_people_label = None
        self._active_map_media_ids = None
        self._setting_date_preset = True
        try:
            self.left_nav_dock.select_date(None, None, None)
            self._active_date_range = (start_ts, end_ts)
            self._active_date_label = label
            self._active_date_audit_filter = None
        finally:
            self._setting_date_preset = False
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()

    def _on_date_range_selected(self, start_iso: str, end_iso: str, label: str) -> None:
        from src.db.timeline_queries import iso_range_bounds_utc
        s_ts, e_ts = iso_range_bounds_utc(start_iso, end_iso)
        self._apply_date_range_filter(s_ts, e_ts, label)

    def _on_date_preset_selected(self, code: str) -> None:
        import calendar
        import datetime
        from src.ui.date_heatmap_popover import compute_preset_date_range

        if code in ("missing_date_taken", "suspect_dates"):
            if self.central_stack.currentWidget() != self.grid_view:
                self.show_grid_view()
            self._active_special_people_filter = None
            self._active_special_people_label = None
            self._active_map_media_ids = None
            self._setting_date_preset = True
            try:
                self.left_nav_dock.select_date(None, None, None)
                self._active_date_range = None
                self._active_date_audit_filter = code
                self._active_date_label = "Missing capture date" if code == "missing_date_taken" else "Suspect dates"
            finally:
                self._setting_date_preset = False
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
            return
        if code == "on_this_day":
            today = datetime.date.today()
            self._on_date_filter_selected(None, today.month, today.day, label=f"On This Day ({today.day} {calendar.month_abbr[today.month]})")
            return
        res = compute_preset_date_range(code)
        if res is not None:
            self._apply_date_range_filter(*res)

    def _open_date_heatmap_popover(self) -> None:
        import calendar
        from src.ui.date_heatmap_popover import DateHeatmapPopover

        theme_name = getattr(QApplication.instance(), "_active_theme_name", "wlpg_aero")
        anchor = getattr(self.ribbon, "btn_find_date_taken", None)
        pop = getattr(self, "_date_heatmap_popover", None)
        if pop is not None:
            if pop.isVisible():
                pop.hide()
                return
            if pop.should_suppress_reopen(anchor):
                return
            pop.apply_theme(theme_name)
        else:
            pop = DateHeatmapPopover(self, repo=self.catalog_repo, theme_name=theme_name)
            pop.preset_selected.connect(self._on_date_preset_selected)
            pop.date_range_selected.connect(self._on_date_range_selected)
            pop.any_year_month_selected.connect(lambda m: self._on_date_filter_selected(None, m, None, label=f"{calendar.month_name[m]} (any year)"))
            pop.year_month_selected.connect(lambda y, m: self._on_date_filter_selected(y, m, None))
            pop.year_selected.connect(lambda y: self._on_date_filter_selected(y, None, None))
            pop.clear_date_requested.connect(self._clear_date_filter)
            pop.open_timeline_requested.connect(self._on_open_visual_timeline_requested)
            self._date_heatmap_popover = pop
        pop.refresh_and_show(anchor_widget=anchor)

    def _on_open_visual_timeline_requested(self) -> None:
        from src.ui.main_window_nav_helpers import open_timeline_view_with_history; from src.ui.secondary_view_factory import open_timeline_view
        open_timeline_view_with_history(self, open_timeline_view)

    def _on_rating_filter_selected(self, ratings: Sequence[int]) -> None:
        """Filters media by star rating, ensuring grid view is shown and clearing special filters."""
        if self.central_stack.currentWidget() != self.grid_view:
            self.show_grid_view()
        self._active_special_people_filter = None
        self._active_special_people_label = None
        self._active_map_media_ids = None
        self.left_nav_dock.select_ratings(ratings)

    def on_arrange_changed(self, mode: str, reverse: bool) -> None:
        self._arrange_by = mode  # type: ignore[assignment]
        self._reverse_sort = bool(reverse)
        self._group_by = mode
        self._group_reverse = bool(reverse)
        self.rebuild_and_run_query()

    def set_group_by(self, mode: str, reverse: bool | None = None) -> None:
        self._group_by = str(mode).lower()
        self._arrange_by = "date" if self._group_by in ("month", "auto") else self._group_by  # type: ignore[assignment]
        if reverse is not None:
            self._group_reverse = bool(reverse)
        if hasattr(self, "ribbon"):
            self.ribbon._arrange_by = self._group_by
            if reverse is not None:
                self.ribbon._reverse_sort = self._group_reverse
                if hasattr(self.ribbon, "btn_reverse_sort"):
                    self.ribbon.btn_reverse_sort.setChecked(self._group_reverse)
            if hasattr(self.ribbon, "sync_group_sort_state"):
                self.ribbon.sync_group_sort_state(
                    self._group_by, self._group_reverse, self._sort_by, self._sort_reverse
                )
        if hasattr(self, "scope_bar"):
            self.scope_bar.sync_quick_group_state(self._group_by, self._group_reverse)
        self.rebuild_and_run_query()

    def set_sort_by(self, mode: str, reverse: bool | None = None) -> None:
        m_low = str(mode).lower()
        if m_low == "relevance":
            if not hasattr(self, "_saved_pre_best_match_mode"):
                self._saved_pre_best_match_mode = (getattr(self, "_sort_by", "date"), getattr(self, "_group_by", "month"))
            if hasattr(self, "_hybrid_search"):
                self._hybrid_search.set_relevance_sort(True)
            self._update_scope_bar_visibility()
            self.rebuild_and_run_query()
            return
        if hasattr(self, "_hybrid_search"):
            self._hybrid_search.mark_user_picked_sort()
            if self._hybrid_search.is_best_match():
                self._hybrid_search.set_relevance_sort(False)
        self._sort_by = m_low
        if reverse is not None:
            self._sort_reverse = bool(reverse)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "sync_group_sort_state"):
            self.ribbon.sync_group_sort_state(
                self._group_by, self._group_reverse, self._sort_by, self._sort_reverse
            )
        if hasattr(self, "scope_bar"):
            self.scope_bar.sync_quick_sort_state(self._sort_by, self._sort_reverse)
        self.rebuild_and_run_query()

    def _on_hide_docs_toggled(self, checked: bool) -> None:
        self._hide_docs_screenshots = bool(checked)
        if "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/hide_docs_screenshots", self._hide_docs_screenshots)
            except Exception:
                pass
        if hasattr(self, "scope_bar"):
            self.scope_bar.set_hide_docs_screenshots(self._hide_docs_screenshots)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_hide_docs_checked"):
            self.ribbon.set_hide_docs_checked(self._hide_docs_screenshots)
        self.rebuild_and_run_query()

    def _on_ribbon_media_type_selected(self, media_type: str) -> None:
        key = str(media_type or "all").lower()
        if key == "hide_screenshots":
            self._on_hide_docs_toggled(not bool(getattr(self, "_hide_docs_screenshots", False)))
            return
        self.left_nav_dock.set_media_type(key)

    def _on_set_media_doc_override(self, media_ids: list[int], override: int | None) -> None:
        if not media_ids or getattr(self, "catalog_repo", None) is None:
            return
        updated = self.catalog_repo.set_media_doc_override(media_ids, override)
        labels = {0: "Not a Document / Screenshot", 1: "Document", 2: "Screenshot", None: "Automatic"}
        self.show_status_message(f"Updated {updated} item(s): {labels.get(override, 'Updated')}", 3500)
        self.rebuild_and_run_query()

    def _on_scope_bar_quick_filter_selected(self, filter_key: str) -> None:
        key = str(filter_key or "all").lower()
        if key == "hide_screenshots":
            self._on_hide_docs_toggled(True)
            return
        if key == "best_shots":
            self._best_shots_ctrl.activate()
            return
        if hasattr(self, "_best_shots_ctrl"):
            self._best_shots_ctrl.deactivate(refresh=False)
        # Swap cleanly between quick filters without leaving stale previous quick filter active
        self._favourites_only = (key == "favourites")
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "btn_find_favourites"):
            self.ribbon.btn_find_favourites.blockSignals(True)
            self.ribbon.btn_find_favourites.setChecked(self._favourites_only)
            self.ribbon.btn_find_favourites.blockSignals(False)
        flag_val = 1 if key == "flag_picked" else (-1 if key == "flag_rejected" else None)
        media_val = key if key in ("image", "video", "raw", "motion", "hdr", "docs_screenshots", "documents", "screenshots") else "all"
        self.left_nav_dock.blockSignals(True)
        try:
            self.left_nav_dock.set_flag_filter(flag_val)
            self.left_nav_dock.set_media_type(media_val)
        finally:
            self.left_nav_dock.blockSignals(False)
        if hasattr(self, "scope_bar"):
            self.scope_bar.sync_quick_filter_state(key, hide_docs=bool(getattr(self, "_hide_docs_screenshots", False)))
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()

    def _on_details_overlay_changed(self, details: set[str]) -> None:
        self.card_delegate.set_visible_details(details)
        if hasattr(self, "grid_view"):
            self.grid_view._sync_metrics_and_scrollbar()
            self.grid_view.viewport().update()
        self._update_status_grid_button()

    def on_quick_find_person(self, person_id: int) -> None:
        if hasattr(self, "_map_view") and self._map_view is not None and self.central_stack.currentWidget() == self._map_view:
            self.show_grid_view()
        elif getattr(self, "_batch_people_view", None) is not None and self.central_stack.currentWidget() == self._batch_people_view:
            self.close_batch_people_view()
        elif getattr(self, "_media_viewer", None) is not None and self.central_stack.currentWidget() == self._media_viewer:
            self.show_grid_view()
        self._active_bbox = None
        self._active_map_media_ids = None
        self._active_map_location_label = None
        self._active_special_people_filter = None
        self._active_special_people_label = None
        toggle = self.ribbon.is_people_and_mode()
        self.left_nav_dock.select_person(person_id, toggle=toggle)

    def _on_hybrid_best_match_changed(self, active: bool) -> None:
        if active:
            if not hasattr(self, "_saved_pre_best_match_mode"):
                self._saved_pre_best_match_mode = (getattr(self, "_sort_by", "date"), getattr(self, "_group_by", "month"))
        elif hasattr(self, "_saved_pre_best_match_mode"):
            s_by, g_by = self._saved_pre_best_match_mode
            self._sort_by, self._group_by = s_by, g_by
            delattr(self, "_saved_pre_best_match_mode")
            if hasattr(self, "ribbon") and hasattr(self.ribbon, "sync_group_sort_state"):
                self.ribbon.sync_group_sort_state(self._group_by, self._group_reverse, self._sort_by, self._sort_reverse)
        if hasattr(self, "scope_bar"):
            self._update_scope_bar_visibility()

    def _on_search_text_changed(self, text: str) -> None:
        self._search_text = text
        if hasattr(self, "scope_bar"):
            self.scope_bar.set_search_text(text)
        if hasattr(self, "_hybrid_search"):
            self._hybrid_search.on_search_text_changed(text)
        self.rebuild_and_run_query()

    def rebuild_and_run_query(self, preserve_selection: bool = True) -> list[MediaItemRecord]:
        """Builds FilterQuerySpec, queries catalog.db in <10ms, and updates CatalogListModel."""
        prev_ids = list(self._selected_ids)
        spec: FilterQuerySpec = self.left_nav_dock.build_filter_spec(
            arrange_by="date",
            reverse_sort=False,
            search_text=self._search_text,
            bbox=self._active_bbox,
            media_ids=tuple(self._active_map_media_ids) if self._active_map_media_ids else None,
            group_by=self._group_by,
            sort_by=self._sort_by,
            sort_reverse=self._sort_reverse,
            group_reverse=self._group_reverse,
        )
        audit_filt = getattr(self, "_active_date_audit_filter", None)
        if self._active_date_range is not None or audit_filt is not None:
            from dataclasses import replace as _dc_replace

            spec = _dc_replace(
                spec,
                date_from=self._active_date_range[0] if self._active_date_range is not None else spec.date_from,
                date_to=self._active_date_range[1] if self._active_date_range is not None else spec.date_to,
                date_audit_filter=audit_filt,
            )
        sim_order = getattr(self, "_active_similar_order", None)
        subj_order = getattr(self, "_active_subject_ids", None)
        if sim_order:
            # Find Similar searches catalog-wide; don't intersect with the current folder filter
            spec = FilterQuerySpec(
                media_ids=tuple(sim_order),
                search_text=spec.search_text,
            )
        elif subj_order is not None:
            spec = FilterQuerySpec(
                media_ids=tuple(subj_order) if subj_order else (-1,),
                arrange_by=spec.arrange_by,
                reverse_sort=spec.reverse_sort,
                group_by="none",
            )
        exp_stack = tuple(sorted(getattr(self, "_expanded_stack_ids", set())))
        fav_only = bool(getattr(self, "_favourites_only", False))
        li_only = bool(getattr(self, "_active_last_import", False))
        hide_pref = bool(getattr(self, "_hide_docs_screenshots", False))
        if exp_stack or fav_only or li_only or hide_pref:
            from dataclasses import replace as _dc_replace
            from src.core.screenshot_detector import should_bypass_hide_docs

            nav_st = self.left_nav_dock.current_filter_state()
            folder_names: list[str] = []
            for fid in (nav_st.get("folder_ids") or ()) or ((nav_st.get("folder_id"),) if nav_st.get("folder_id") is not None else ()):
                f_rec = self.catalog_repo.get_folder_by_id(int(fid))
                if f_rec:
                    folder_names.append(str(f_rec.get("name") or f_rec.get("path") or ""))
            parsed_q = getattr(getattr(self, "_hybrid_search", None), "_parsed", None)
            bypass_hide = should_bypass_hide_docs(
                spec,
                active_folder_names=folder_names,
                parsed_query=parsed_q,
                active_smart_album_rules=nav_st.get("smart_album_rules"),
                active_subject_keys=nav_st.get("active_subject_keys") or (),
            )
            spec = _dc_replace(
                spec,
                expanded_stack_ids=exp_stack,
                favourites_only=fav_only,
                last_import_only=li_only,
                hide_docs_screenshots=(hide_pref and not bypass_hide),
            )

        from src.core.screenshot_detector import attach_doc_screenshot_boost

        spec = attach_doc_screenshot_boost(
            spec,
            thumb_repo=getattr(self, "thumb_repo", None),
            sem_engine=getattr(self, "semantic_engine", None),
            sem_repo=getattr(self, "semantic_repo", None),
        )
        visual_ranked = False
        if not sim_order and subj_order is None and self._search_text.strip() and hasattr(self, "_hybrid_search"):
            if getattr(self._hybrid_search, "_raw_text", "").strip() != self._search_text.strip():
                self._hybrid_search.on_search_text_changed(self._search_text)
            if self._hybrid_search.can_run_async_stage1(spec):
                self._hybrid_search.start_async_stage1(
                    spec, preserve_selection=preserve_selection, prev_ids=prev_ids
                )
                return []
            self._hybrid_search.cancel_pending_stage1()
            records, visual_ranked = self._hybrid_search.execute_hybrid_query(spec)
        else:
            if hasattr(self, "_hybrid_search"):
                self._hybrid_search.cancel_pending_stage1()
            records = self.catalog_repo.query_media_records(spec)
        return self._apply_query_records(
            spec,
            records,
            visual_ranked=visual_ranked,
            preserve_selection=preserve_selection,
            prev_ids=prev_ids,
            sim_order=sim_order,
            subj_order=subj_order,
        )

    def _on_hybrid_stage1_ready(
        self,
        spec: FilterQuerySpec,
        records: list[MediaItemRecord],
        visual_ranked: bool,
        preserve_selection: bool,
        prev_ids: list[int] | None,
    ) -> None:
        self._apply_query_records(
            spec,
            records,
            visual_ranked=visual_ranked,
            preserve_selection=preserve_selection,
            prev_ids=prev_ids,
        )

    def _apply_query_records(
        self,
        spec: FilterQuerySpec,
        records: list[MediaItemRecord],
        *,
        visual_ranked: bool = False,
        preserve_selection: bool = True,
        prev_ids: list[int] | None = None,
        sim_order: Any = None,
        subj_order: Any = None,
    ) -> list[MediaItemRecord]:
        headers_enabled = (self._group_by != "none")
        if hasattr(self, "_best_shots_ctrl") and self._best_shots_ctrl.intercept_records(spec, records, preserve_selection=preserve_selection, prev_ids=prev_ids):
            return []
        if spec.media_type == "motion" and "PYTEST_CURRENT_TEST" not in os.environ:
            self._maybe_start_motion_photo_backfill(folder_ids=spec.folder_ids)

        if sim_order:
            rank_map = {int(mid): idx for idx, mid in enumerate(sim_order)}
            records.sort(key=lambda r: rank_map.get(int(r.id), len(rank_map)))
            headers_enabled = False
        elif subj_order:
            rank_map = {int(mid): idx for idx, mid in enumerate(subj_order)}
            records.sort(key=lambda r: rank_map.get(int(r.id), len(rank_map)))
            headers_enabled = False
        elif visual_ranked:
            headers_enabled = False
        if getattr(self, "_stacks_only", False):
            records = [r for r in records if int(getattr(r, "stack_count", 1) or 1) > 1]
        from src.ui.view_scroll_memory import get_view_scroll_memory
        _vsm = get_view_scroll_memory(self)
        _vsm_ctx = _vsm.before_set_records(self, spec, want_top=bool(getattr(self, "_scroll_to_top_pending", False)), is_ranked=bool(sim_order or subj_order or visual_ranked))
        self.catalog_model.set_records(records, group_headers_enabled=headers_enabled)
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
            if self.bottom_dock.isVisible():
                self.bottom_dock.refresh_items()
                mv_ref = getattr(self, "_media_viewer", None)
                if mv_ref is not None and getattr(mv_ref, "current_media_id", None) is not None:
                    self.bottom_dock.set_active_media_id(int(mv_ref.current_media_id))
                self._bottom_dock_dirty = False
            else:
                self._bottom_dock_dirty = True

        if hasattr(self, "scope_bar") and self.scope_bar is not None:
            self._update_scope_bar_visibility()

        # Update empty state overlay
        is_empty = (len(records) == 0)
        is_search = bool(self._search_text and self._search_text.strip())
        is_scoped = bool(
            spec.album_id
            or spec.album_ids
            or spec.smart_album_id
            or spec.smart_album_ids
            or spec.smart_album_rules
            or spec.folder_id
            or spec.folder_ids
            or (hasattr(self, "left_nav_dock") and self.left_nav_dock.selected_folder_name() is not None)
            or spec.include_tag_ids
            or spec.exclude_tag_ids
            or spec.untagged_only
            or spec.person_ids
            or spec.date_year
            or spec.dates
            or spec.date_from is not None
            or spec.date_to is not None
            or spec.ratings
            or spec.flagged_only
            or (spec.flag_filter is not None)
            or spec.edited_only
            or (spec.edited_filter is not None)
            or spec.favourites_only
            or (spec.media_type != "all")
            or (spec.orientation_filter != "all")
            or spec.bbox
            or spec.location_country
            or spec.location_state
            or spec.location_city
            or spec.locations
            or spec.camera_model
            or spec.camera_models
            or spec.iso_bucket
            or spec.focal_bucket
            or spec.aperture_bucket
            or spec.lens_model
            or spec.color_ids
            or getattr(self, "_active_special_people_filter", None) is not None
            or getattr(self, "_active_map_media_ids", None) is not None
            or (subj_order is not None)
        )
        is_library_empty = False
        if is_empty and not is_search and not is_scoped:
            try:
                is_library_empty = self.catalog_repo.get_total_media_count() == 0
            except Exception:
                is_library_empty = False
        has_welcome = hasattr(self, "welcome_overlay") and self.welcome_overlay is not None
        hs = getattr(self, "_hybrid_search", None)
        searching_now = bool(is_empty and is_search and hs is not None and hs.is_search_in_progress())
        self.grid_view.set_searching_state(searching_now, hs.searching_status_message() if searching_now else "Searching…")
        if is_library_empty and has_welcome and self.central_stack.currentWidget() in (self.grid_view, self.welcome_overlay):
            self.grid_view.set_empty_state(
                is_empty=False,
                is_search=False,
                is_scoped=False,
                is_library_empty=False,
            )
            self.central_stack.setCurrentWidget(self.welcome_overlay)
        else:
            self.grid_view.set_empty_state(
                is_empty=is_empty,
                is_search=is_search,
                is_scoped=is_scoped,
                is_library_empty=is_library_empty,
            )
            if has_welcome and not is_library_empty and self.central_stack.currentWidget() == self.welcome_overlay:
                self.central_stack.setCurrentWidget(self.grid_view)

        _vsm.after_set_records(self, _vsm_ctx, preserve_selection=preserve_selection, prev_ids=prev_ids)
        self.enqueue_visible_thumbnails(self.grid_view.visible_media_ids(buffer_rows=2))
        return records

    def _ensure_media_path_lookup(self, media_ids: list[int]) -> None:
        missing = [mid for mid in media_ids if mid not in self._media_meta_lookup]
        if not missing:
            return

        # Fast O(1) in-memory resolution using CatalogListModel records + cached folder paths
        folder_cache: dict[int, str] | None = getattr(self, "_folder_path_cache", None)
        if not folder_cache or not self._media_meta_lookup:
            try:
                folder_cache = {
                    int(f["id"]): str(f["path"]).replace("\\", "/")
                    for f in self.catalog_repo.get_folders()
                }
                self._folder_path_cache = folder_cache
            except Exception:
                folder_cache = {}

        still_missing: list[int] = []
        records = self.catalog_model._records
        for mid in missing:
            rec_idx = self.catalog_model.record_index_for_id(mid)
            if rec_idx is not None and 0 <= rec_idx < len(records):
                rec = records[rec_idx]
                fdir = folder_cache.get(rec.folder_id)
                if fdir is not None:
                    self._media_meta_lookup[mid] = (
                        f"{fdir}/{rec.filename}",
                        int(rec.mtime),
                        bool(rec.is_video),
                        int(rec.orientation or 1),
                        int(getattr(rec, "metadata_dirty", 0) or 0),
                    )
                    continue
            still_missing.append(mid)

        if not still_missing:
            return

        conn = self.engine.catalog_conn()
        placeholders = ",".join("?" for _ in still_missing)
        rows = conn.execute(
            f"""
            SELECT m.id, f.path || '/' || m.filename AS full_path, m.mtime, m.is_video, m.orientation, m.metadata_dirty
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.id IN ({placeholders});
            """,
            still_missing,
        ).fetchall()
        for r in rows:
            self._media_meta_lookup[int(r["id"])] = (
                str(r["full_path"]),
                int(r["mtime"]),
                bool(r["is_video"]),
                int(r["orientation"] or 1),
                int(r["metadata_dirty"] or 0),
            )

    def enqueue_visible_thumbnails(self, media_ids: list[int]) -> None:
        """
        Two-tier viewport thumbnail scheduler:
        1. Cancels out-of-view pending disk-decode workers.
        2. Prefetches visible cached WebP blobs in ONE batched SQLite query on `thumb_cache_pool`
           (zero head-of-line blocking behind slow RAW/video decodes).
        3. Prefetches visible face-crop thumbnails off-thread when in Person Face-Crop mode.
        4. Dispatches only confirmed cache misses into `thumbnail_pool` ordered from viewport center.
        """
        if self._is_shutting_down or not media_ids:
            return

        from src.workers.thumb_scheduler import (
            BatchFaceCropWorker,
            BatchThumbCacheWorker,
            order_ids_by_viewport_center,
        )

        ordered = order_ids_by_viewport_center(media_ids)
        self._pending_visible_media_ids = ordered
        visible_set = set(ordered)
        for mid, flag in list(self._active_thumb_flags.items()):
            if mid not in visible_set:
                flag.set()
                self._active_thumb_flags.pop(mid, None)

        # Async batched face-crop prefetch (full-res local crop when zoomed, cached fallback otherwise)
        if hasattr(self, "card_delegate") and self.card_delegate.face_crop_person_id is not None:
            pid = int(self.card_delegate.face_crop_person_id)
            target_px = max(192, min(420, int(self.card_delegate._cell_size.width())))
            hires_done = getattr(self, "_face_crop_hires_done", None)
            if hires_done is None:
                hires_done = set()
                self._face_crop_hires_done = hires_done
            missing_crops = [
                mid for mid in ordered
                if (int(mid), pid) not in self.card_delegate._face_crop_cache
                or (
                    (int(mid), pid, target_px) not in hires_done
                    and self.card_delegate._face_crop_cache[(int(mid), pid)].width() < min(target_px, 180)
                )
            ]
            if missing_crops:
                for mid in missing_crops[:256]:
                    hires_done.add((int(mid), pid, target_px))
                self._face_crop_token += 1
                fc_worker = BatchFaceCropWorker(
                    self.engine, self._face_crop_token, pid, missing_crops[:256], target_size=target_px
                )
                self._retain_pool_worker(fc_worker)
                fc_worker.signals.crops_ready.connect(
                    self._on_face_crop_batch_ready, Qt.ConnectionType.QueuedConnection
                )
                fc_worker.signals.crops_ready.connect(
                    lambda *_args, w=fc_worker: self._release_pool_worker(w),
                    Qt.ConnectionType.QueuedConnection,
                )
                self._active_face_crop_worker = fc_worker
                self.thumb_cache_pool.start(fc_worker)

        failed = getattr(self, "_failed_thumb_ids", set())
        uncached = [
            mid for mid in ordered
            if mid not in self.pixmap_cache and mid not in self._active_thumb_flags and mid not in failed
        ]
        if not uncached:
            self._pending_disk_decode_ids = []
            return

        check_batch = uncached[:256]
        self._ensure_media_path_lookup(check_batch)
        expected_mtimes: dict[int, int] = {}
        for mid in check_batch:
            meta = self._media_meta_lookup.get(mid)
            if meta is not None:
                expected_mtimes[mid] = int(meta[1])

        self._thumb_cache_token += 1
        cache_worker = BatchThumbCacheWorker(
            self.engine,
            self._thumb_cache_token,
            check_batch,
            expected_mtimes=expected_mtimes,
        )
        self._retain_pool_worker(cache_worker)
        cache_worker.signals.batch_ready.connect(
            self._on_thumb_cache_batch_ready, Qt.ConnectionType.QueuedConnection
        )
        cache_worker.signals.batch_ready.connect(
            lambda *_args, w=cache_worker: self._release_pool_worker(w),
            Qt.ConnectionType.QueuedConnection,
        )
        self._active_thumb_cache_worker = cache_worker
        self.thumb_cache_pool.start(cache_worker)

    @Slot(int, int, list)
    def _on_face_crop_batch_ready(
        self, token: int, person_id: int, decoded_items: list[tuple[int, QImage]]
    ) -> None:
        return _mw_people._on_face_crop_batch_ready(self, token, person_id, decoded_items)

    @Slot(int, list, list)
    def _on_thumb_cache_batch_ready(
        self,
        token: int,
        decoded_items: list[tuple[int, QImage]],
        missing_ids: list[int],
    ) -> None:
        if self._is_shutting_down:
            return
        for mid, qimg in decoded_items:
            if not qimg.isNull():
                self.pixmap_cache.put(int(mid), QPixmap.fromImage(qimg))
                self.catalog_model.notify_pixmap_ready(int(mid))
        if token != self._thumb_cache_token:
            return
        failed = getattr(self, "_failed_thumb_ids", set())
        self._pending_disk_decode_ids = [
            int(mid) for mid in missing_ids
            if mid not in self.pixmap_cache and mid not in failed
        ]
        self._pump_visible_thumbnail_queue()

    def _pump_visible_thumbnail_queue(self) -> None:
        """
        Dispatches confirmed cache-miss visible thumbnails into `thumbnail_pool` using a
        compact viewport-center priority window (max 12 in-flight decodes) so scrolling
        re-prioritizes instantly without flooding QThreadPool with hundreds of queued runnables.
        """
        if self._is_shutting_down:
            return
        source_queue = (
            self._pending_disk_decode_ids
            if getattr(self, "_pending_disk_decode_ids", None)
            else getattr(self, "_pending_visible_media_ids", [])
        )
        if not source_queue:
            return

        failed = getattr(self, "_failed_thumb_ids", set())
        uncached = [
            mid for mid in source_queue
            if mid not in self.pixmap_cache and mid not in self._active_thumb_flags and mid not in failed
        ]
        if not uncached:
            return

        max_in_flight = 12
        available_slots = max(0, max_in_flight - len(self._active_thumb_flags))
        if available_slots <= 0:
            return

        batch_ids = uncached[:available_slots]
        self._ensure_media_path_lookup(batch_ids)
        coalescer = getattr(self, "thumb_write_coalescer", None)
        using_miss_queue = bool(getattr(self, "_pending_disk_decode_ids", None))
        for mid in batch_ids:
            if mid in self._active_thumb_flags:
                continue
            meta = self._media_meta_lookup.get(mid)
            if meta is None:
                self._failed_thumb_ids.add(mid)
                continue
            fpath, mtime, is_video, orientation, meta_dirty = meta
            cflag = CancellationFlag()
            self._active_thumb_flags[mid] = cflag
            worker = ThumbnailDecodeWorker(
                self.engine,
                media_id=mid,
                file_path=fpath,
                mtime=mtime,
                is_video=is_video,
                orientation=orientation,
                cancel_flag=cflag,
                metadata_dirty=meta_dirty,
                write_coalescer=coalescer,
                skip_cache_lookup=using_miss_queue,
            )
            self._retain_pool_worker(worker)
            worker.signals.thumbnail_ready.connect(
                self.on_thumbnail_decoded, Qt.ConnectionType.QueuedConnection
            )
            worker.signals.error.connect(
                self.on_thumbnail_decode_error, Qt.ConnectionType.QueuedConnection
            )
            worker.signals.file_missing.connect(
                self._on_thumbnail_file_missing, Qt.ConnectionType.QueuedConnection
            )
            worker.signals.finished.connect(
                lambda mid_done, w=worker: self._on_thumb_decode_finished(mid_done, w),
                Qt.ConnectionType.QueuedConnection,
            )
            self.thumbnail_pool.start(worker)

    def _retain_pool_worker(self, worker: QRunnable, signals: QObject | None = None) -> None:
        """Prevents QThreadPool from deleting a worker/signals on a worker thread before slot delivery."""
        worker.setAutoDelete(False)
        sig = signals if signals is not None else getattr(worker, "signals", None)
        if sig is not None and sig.parent() is None:
            sig.setParent(self)
        self._inflight_workers.add(worker)

    def _release_pool_worker(self, worker: QRunnable, signals: QObject | None = None) -> None:
        """Drops the main-thread worker reference and schedules signal QObject deletion."""
        if hasattr(self, "_inflight_workers"):
            self._inflight_workers.discard(worker)
        sig = signals if signals is not None else getattr(worker, "signals", None)
        if sig is not None:
            try:
                sig.deleteLater()
            except RuntimeError:
                pass

    def _on_thumb_decode_finished(self, media_id: int, worker: QRunnable) -> None:
        """Retires a finished ThumbnailDecodeWorker safely on the GUI thread."""
        if self._active_thumb_flags.get(media_id) is getattr(worker, "cancel_flag", None):
            self._active_thumb_flags.pop(media_id, None)
        self._release_pool_worker(worker)

    def on_thumbnail_decode_error(self, media_id: int, error_msg: str) -> None:
        """Handles thumbnail decode failures cleanly without wedging active flags or stalling the queue."""
        self._active_thumb_flags.pop(media_id, None)
        self._failed_thumb_ids.add(media_id)
        self._pump_visible_thumbnail_queue()

    def _on_thumbnail_file_missing(self, media_id: int, folder_path: str) -> None:
        """Requests debounced folder delta reconciliation when an uncached file is missing on disk."""
        self._active_thumb_flags.pop(media_id, None)
        self._failed_thumb_ids.add(media_id)
        if getattr(self, "folder_watcher", None) is not None and folder_path:
            self.folder_watcher.request_folder_sync(folder_path)
        self._pump_visible_thumbnail_queue()

    def on_thumbnail_decoded(self, media_id: int, qimage: QImage) -> None:
        """
        Slot executed strictly on the GUI thread: converts QImage -> QPixmap,
        stores in LruCache, notifies CatalogListModel to repaint the cell,
        and pumps the next batch of uncached visible items.
        """
        self._active_thumb_flags.pop(media_id, None)
        if qimage.isNull():
            self._failed_thumb_ids.add(media_id)
        else:
            pixmap = QPixmap.fromImage(qimage)
            self.pixmap_cache.put(media_id, pixmap)
            self.catalog_model.notify_pixmap_ready(media_id)

        # Continually pump next batch so no visible thumbnails at the bottom stay blank
        self._pump_visible_thumbnail_queue()

    def _check_stale_scan_crash_trace(self) -> None:
        from src.ui.main_window_workers_controller import _check_stale_scan_crash_trace
        return _check_stale_scan_crash_trace(self)

    def _maybe_start_motion_photo_backfill(
        self, folder_ids: Sequence[int] | None = None
    ) -> None:
        from src.ui.main_window_workers_controller import _maybe_start_motion_photo_backfill
        return _maybe_start_motion_photo_backfill(self, folder_ids)

    def _start_async_avatar_backfill(self) -> None:
        """Launches background QRunnable to generate avatar crops for people without blocking startup."""
        if self._is_shutting_down:
            return
        signals = _AvatarBackfillSignals(self)
        signals.finished.connect(self._on_avatar_backfill_completed, Qt.ConnectionType.QueuedConnection)
        worker = _AvatarBackfillWorker(self.engine, signals)
        self._retain_pool_worker(worker, signals)
        signals.finished.connect(
            lambda *_args, w=worker, s=signals: self._release_pool_worker(w, s),
            Qt.ConnectionType.QueuedConnection,
        )
        self.scanner_pool.start(worker)

    def _on_avatar_backfill_completed(self, updated_count: int) -> None:
        """Called on GUI thread when avatar backfill produces new thumbnails."""
        if updated_count > 0:
            try:
                self.refresh_people_navigation_and_autocomplete()
                pdv = getattr(self, "_people_directory_view", None)
                if pdv is not None:
                    pdv.mark_dirty()
                    if self.central_stack.currentWidget() == pdv:
                        pdv.refresh_directory()
                if hasattr(self, "person_header_bar") and self.person_header_bar.isVisible():
                    cur_pid = getattr(self.person_header_bar, "current_person_id", None)
                    if cur_pid is not None and int(cur_pid) > 0:
                        self.person_header_bar.load_person(int(cur_pid), preserve_view_mode=True)
            except Exception:
                pass

    # -------------------------------------------------------------------------
    # Selection & Instant Metadata Edits
    # -------------------------------------------------------------------------
    def on_grid_selection_changed(
        self, selected_ids: list[int], lead_id: int
    ) -> None:
        self._selected_ids = list(selected_ids)
        self._lead_selected_id = lead_id if lead_id > 0 else (selected_ids[0] if selected_ids else None)
        if getattr(self, "_quick_preview_navigating", False):
            self._quick_preview_selection_dirty = True
            return
        self._update_status_counts()
        self._update_revert_button_state()

        has_sel = len(self._selected_ids) > 0
        for btn in (
            getattr(self.ribbon, "btn_edit_crop", None),
            getattr(self.ribbon, "btn_edit_red_eye", None),
            getattr(self.ribbon, "btn_edit_retouch", None),
            getattr(self.ribbon, "btn_edit_straighten", None),
            getattr(self.ribbon, "btn_edit_fine_tune", None),
        ):
            if btn is not None:
                btn.setEnabled(has_sel)

        from src.ui.async_ui_workers import bind_selection_summary_async

        bind_selection_summary_async(self, self._selected_ids)
        from src.ui.exiftool_enrichment_helper import (
            cancel_exiftool_enrichment,
            schedule_exiftool_enrichment,
        )
        if len(self._selected_ids) == 1:
            schedule_exiftool_enrichment(self, self._selected_ids[0])
        else:
            cancel_exiftool_enrichment(self)

        # Debounced Effects ribbon preview update when resting on a photo in Thumbnail View
        if getattr(self, "_grid_effects_preview_timer", None) is None:
            self._grid_effects_preview_timer = QTimer(self)
            self._grid_effects_preview_timer.setSingleShot(True)
            self._grid_effects_preview_timer.setInterval(350)
            self._grid_effects_preview_timer.timeout.connect(
                self._refresh_effects_gallery_from_grid_selection
            )
        if self._lead_selected_id is not None and self.central_stack.currentWidget() == self.grid_view:
            self._grid_effects_preview_timer.start()
        else:
            self._grid_effects_preview_timer.stop()

    def _refresh_effects_gallery_from_grid_selection(self) -> None:
        if self.central_stack.currentWidget() != self.grid_view or self.ribbon.tab_widget.currentWidget() != self.ribbon.tab_edit:
            return
        from src.ui.grid_quick_edit_helper import refresh_grid_edit_swatch_thumbnails

        refresh_grid_edit_swatch_thumbnails(self)

    def _update_status_counts(self) -> None:
        current = self.central_stack.currentWidget() if hasattr(self, "central_stack") else None
        av = getattr(self, "_albums_view", None)
        if av is not None and current == av:
            sec = av.section_filter()
            if sec == "my":
                cnt = len(getattr(av, "_static_albums", []))
                word = "album" if cnt == 1 else "albums"
            elif sec == "smart":
                cnt = len(getattr(av, "_smart_albums", []))
                word = "smart album" if cnt == 1 else "smart albums"
            else:
                cnt = len(getattr(av, "_static_albums", [])) + len(
                    getattr(av, "_smart_albums", [])
                )
                word = "album" if cnt == 1 else "albums"
            self.lbl_status_counts.setText(f"{cnt:,} {word}")
            self.right_tag_dock.set_total_view_count(cnt)
            return
        pdv = getattr(self, "_people_directory_view", None)
        if pdv is not None and current == pdv:
            cnt = pdv.visible_named_people_count() if hasattr(pdv, "visible_named_people_count") else len(getattr(pdv, "_all_named_people", []))
            word = "person" if cnt == 1 else "people"
            self.lbl_status_counts.setText(f"{cnt:,} {word}")
            self.right_tag_dock.set_total_view_count(cnt)
            return
        tv = getattr(self, "_timeline_view", None)
        if tv is not None and current == tv:
            if tv.current_level() == "months":
                cnt, total = len(getattr(tv, "_month_counts", {})), sum(getattr(tv, "_month_counts", {}).values())
                word = "month" if cnt == 1 else "months"
            else:
                yc = getattr(tv, "_year_counts", [])
                cnt, total = len(yc), sum(c for _, c in yc)
                word = "year" if cnt == 1 else "years"
            self.lbl_status_counts.setText(f"{cnt:,} {word} · {total:,} {'item' if total == 1 else 'items'}")
            self.right_tag_dock.set_total_view_count(total)
            return
        cgv = getattr(self, "_category_grid_view", None)
        if cgv is not None and current == cgv:
            cnt, total = cgv.bucket_count(), cgv.total_item_count()
            self.lbl_status_counts.setText(f"{cnt:,} {'group' if cnt == 1 else 'groups'} · {total:,} {'item' if total == 1 else 'items'}")
            self.right_tag_dock.set_total_view_count(total)
            return
        dfv = getattr(self, "_duplicate_finder_view", None)
        if dfv is not None and current == dfv:
            cnt = len(getattr(dfv, "groups", []))
            marked = sum(1 for g in getattr(dfv, "groups", []) for it in g.items if it.is_selected_for_removal)
            self.lbl_status_counts.setText(f"{cnt:,} {'group' if cnt == 1 else 'groups'} · {marked:,} marked")
            return
        iw = getattr(self, "_import_workspace", None)
        if iw is not None and current == iw:
            self.lbl_status_counts.setText(iw.status_summary_text())
            return

        total = self.catalog_model.total_media_count
        self.right_tag_dock.set_total_view_count(total)
        sel = self.catalog_model.selected_photo_count(self._selected_ids)
        item_word = "item" if total == 1 else "items"
        if sel > 0:
            self.lbl_status_counts.setText(f"{total} {item_word}, {sel} selected")
        else:
            self.lbl_status_counts.setText(f"{total} {item_word}")

    def on_inline_rating_changed(self, media_id: int, rating: int) -> None:
        cmd = _RatingUndoCommand(self, [media_id], rating)
        self.undo_stack.push(cmd)
        lbl = f"{rating} star{'s' if rating != 1 else ''}" if rating > 0 else "Unrated"
        self.show_status_message(f"✓ Rated item: {lbl}", 3000)

    def on_inline_flag_changed(self, media_id: int, new_flag: int) -> None:
        cmd = _FlagUndoCommand(self, [media_id], new_flag)
        self.undo_stack.push(cmd)
        self.show_status_message("✓ Flagged item" if new_flag else "✓ Unflagged item", 3000)

    def on_inline_caption_changed(self, media_id: int, new_caption: str) -> None:
        cmd = _CaptionUndoCommand(self, [media_id], new_caption)
        self.undo_stack.push(cmd)
        self.show_status_message("✓ Updated caption", 3000)

    def _on_rating_shortcut(self, rating: int) -> None:
        if getattr(self, "_active_create_workspace", None) is not None:
            return
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        if self._is_active_lazy_view("_compare_view"):
            self.compare_view.rate_focused_pane(rating)
            return
        self.apply_rating_to_selection(rating)

    def _on_zoom_in_shortcut(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        self.dispatch_ribbon_action("zoom_in")

    def _on_zoom_out_shortcut(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        self.dispatch_ribbon_action("zoom_out")

    def get_active_target_ids(self) -> list[int]:
        if (
            self._is_active_lazy_view("_media_viewer")
            and self.media_viewer.current_media_id is not None
        ):
            return [self.media_viewer.current_media_id]
        if self._is_active_lazy_view("_compare_view"):
            mid = self.compare_view.focused_media_id()
            if mid is not None:
                return [int(mid)]
        if self._is_active_lazy_view("_duplicate_finder_view"):
            mid = self.duplicate_finder_view.selected_media_id()
            if mid is not None:
                return [int(mid)]
        return list(self._selected_ids)

    def apply_rating_to_selection(self, rating: int, *, advance: bool = False) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        cmd = _RatingUndoCommand(self, target_ids, rating)
        self.undo_stack.push(cmd)
        lbl = f"{rating} star{'s' if rating != 1 else ''}" if rating > 0 else "Unrated"
        self.show_status_message(f"✓ Rated {len(target_ids)} item(s): {lbl}", 3000)
        mv = getattr(self, "_media_viewer", None)
        if advance and mv is not None and self.central_stack.currentWidget() == mv and hasattr(mv, "flash_cull_hud"):
            mv.flash_cull_hud("rating", int(rating))
        if advance:
            self._advance_after_cull()

    def apply_flag_to_selection(self, flag: int, *, advance: bool = False) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        cmd = _FlagUndoCommand(self, target_ids, flag)
        self.undo_stack.push(cmd)
        mv = getattr(self, "_media_viewer", None)
        if mv is not None and getattr(mv, "_update_cull_hud", None):
            mv._update_cull_hud()
        if hasattr(self, "left_nav_dock") and hasattr(self, "catalog_repo"):
            try:
                self.left_nav_dock.refresh_albums_only(self.catalog_repo)
            except Exception:
                pass
        if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
            try:
                self.right_tag_dock._update_flag_button(int(flag))
            except Exception:
                pass
        if flag == 1:
            lbl = "Picked"
        elif flag == -1:
            lbl = "Rejected"
        else:
            lbl = "Unflagged"
        self.show_status_message(f"✓ {lbl} {len(target_ids)} item(s)", 3000)
        if advance and mv is not None and self.central_stack.currentWidget() == mv and hasattr(mv, "flash_cull_hud"):
            mv.flash_cull_hud("flag", int(flag))
        if advance:
            self._advance_after_cull()

    def apply_favourite_to_selection(
        self, is_fav: bool, *, target_ids: Sequence[int] | None = None, advance: bool = False
    ) -> None:
        ids = list(target_ids) if target_ids is not None else self.get_active_target_ids()
        if not ids:
            return
        cmd = _FavouriteUndoCommand(self, ids, 1 if is_fav else 0)
        self.undo_stack.push(cmd)
        if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
            try:
                self.right_tag_dock._update_flag_button(
                    self.right_tag_dock._current_flag, bool(is_fav)
                )
            except Exception:
                pass
        self.show_status_message(
            f"{'♥ Added' if is_fav else '♡ Removed'} {len(ids)} item(s) {'to' if is_fav else 'from'} Favourites",
            3000,
        )
        mv = getattr(self, "_media_viewer", None)
        if advance and mv is not None and self.central_stack.currentWidget() == mv and hasattr(mv, "flash_cull_hud"):
            mv.flash_cull_hud("favourite", bool(is_fav))
        if advance:
            self._advance_after_cull()

    def toggle_favourite_selection(self, *, advance: bool = False) -> None:
        ids = self.get_active_target_ids()
        if not ids:
            return
        fav_map = self.catalog_repo.get_field_map_for_ids(ids, "is_favourite")
        any_unfav = any(int(fav_map.get(mid) or 0) == 0 for mid in ids)
        self.apply_favourite_to_selection(any_unfav, target_ids=ids, advance=advance)

    def _on_card_favourite_toggled(self, media_id: int, is_fav: bool) -> None:
        self.apply_favourite_to_selection(is_fav, target_ids=[int(media_id)])

    def _clear_scope_for_builtin_smart_album(self) -> None:
        """Clears folder, album, flag, and transient overlay filters for built-in Smart Albums."""
        dock = self.left_nav_dock
        dock._folder_id = None
        dock._folder_ids = []
        dock._folder_name = "All folders"
        dock._folder_names = []
        dock._clear_album_fields()
        dock._flag_filter = None
        dock._flagged_only = False
        self._active_last_import = False
        self._active_subject_ids = None
        self._active_subject_label = ""
        self._active_map_media_ids = None
        self._active_bbox = None
        self._active_map_location_label = None
        self._active_special_people_filter = None
        self._active_special_people_label = None
        self._active_similar_order = None
        if hasattr(self, "_active_similar_scores"):
            self._active_similar_scores = {}
        if hasattr(self, "_active_similar_source_id"):
            self._active_similar_source_id = None

    def _on_favourite_filter_selected(self, enabled: bool) -> None:
        self._favourites_only = bool(enabled)
        if self._favourites_only:
            # Clear folder/album/flag/overlay scope so the permanent Favourites smart album shows all favourites
            self._clear_scope_for_builtin_smart_album()
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()

    def _on_nav_smart_flag_selected(self, flag_val: object) -> None:
        if flag_val is not None:
            self._favourites_only = False
            self._clear_scope_for_builtin_smart_album()
        self.left_nav_dock.set_flag_filter(flag_val)

    def _save_builtin_smart_albums_prefs(self) -> None:
        from src.ui.smart_album_visibility import save_builtin_smart_visibility_prefs

        save_builtin_smart_visibility_prefs(
            builtins={
                "favourites": getattr(self.left_nav_dock, "_show_smart_favourites", True),
                "picked": getattr(self.left_nav_dock, "_show_smart_picked", True),
                "rejected": getattr(self.left_nav_dock, "_show_smart_rejected", True),
                "unflagged": getattr(self.left_nav_dock, "_show_smart_unflagged", False),
                "recently_added": getattr(self.left_nav_dock, "_show_smart_recently_added", True),
                "last_import": getattr(self.left_nav_dock, "_show_smart_last_import", True),
            },
            maintenance=dict(getattr(self.left_nav_dock, "_show_smart_maint", {}) or {}),
        )
        av = getattr(self, "_albums_view", None)
        if av is not None and hasattr(av, "_rebuild_grids"):
            av._rebuild_grids()

    def _on_albums_view_builtin_smart_albums_changed(self) -> None:
        from src.ui.smart_album_visibility import load_builtin_smart_visibility_prefs

        prefs = load_builtin_smart_visibility_prefs()
        b = prefs["builtins"]
        self.left_nav_dock.set_builtin_smart_albums_visibility(
            favourites=b["favourites"],
            picked=b["picked"],
            rejected=b["rejected"],
            unflagged=b["unflagged"],
            recently_added=b["recently_added"],
            last_import=b["last_import"],
            maintenance=prefs["maintenance"],
            emit_signal=False,
        )

    def select_all_rejected(self) -> list[int]:
        rejected = self.catalog_repo.get_rejected_media_ids()
        if not rejected:
            self.show_status_message("No rejected items in catalog.", 2500)
            return []
        self.grid_view.set_selected_media_ids(rejected)
        self.show_status_message(f"Selected {len(rejected)} rejected item(s).", 3000)
        return rejected

    def delete_all_rejected(self) -> int:
        from src.ui.main_window_file_ops import delete_all_rejected
        return delete_all_rejected(self)

    def _maybe_prompt_picasa_import(
        self, root_path: str | Path, *, discovered_dirs: list[Path] | None = None
    ) -> None:
        """Auto-detect .picasa.ini files in newly scanned/added folders and offer 1-click import."""
        if "PYTEST_CURRENT_TEST" in os.environ or getattr(self, "_is_shutting_down", False):
            return
        ctrl = getattr(self, "_picasa_auto_prompt_ctrl", None)
        if ctrl is None:
            from src.ui.picasa_auto_prompt import PicasaAutoPromptController

            ctrl = PicasaAutoPromptController(self)
            self._picasa_auto_prompt_ctrl = ctrl
        ctrl.maybe_prompt(root_path, discovered_dirs=discovered_dirs)

    def _schedule_picasa_library_banner_check(self) -> None:
        if "PYTEST_CURRENT_TEST" in os.environ or getattr(self, "_is_shutting_down", False):
            return
        from src.ui.picasa_auto_prompt import PicasaLibraryBannerController

        ctrl = getattr(self, "_picasa_library_banner_ctrl", None)
        if ctrl is None:
            ctrl = PicasaLibraryBannerController(self)
            self._picasa_library_banner_ctrl = ctrl
        ctrl.schedule_check()

    def open_picasa_import_dialog(self, initial_dir: str = "", *, pending_only: bool = False) -> bool:
        from src.ui.picasa_import_dialog import PicasaImportDialog

        scope = PicasaImportDialog.SCOPE_FOLDER if str(initial_dir or "").strip() else PicasaImportDialog.SCOPE_LIBRARY
        dlg = PicasaImportDialog(
            self.catalog_repo,
            initial_dir=str(initial_dir or ""),
            parent=self,
            initial_scope=scope,
            pending_only=pending_only,
        )
        dlg.exec()
        if dlg.any_imported:
            st = dlg.import_stats or {}
            if int(st.get("faces", 0) or 0) > 0:
                self._start_async_avatar_backfill()
            self.refresh_navigation_and_autocomplete()
            self.rebuild_and_run_query()
            if st and "matched" in st:
                self.show_status_message(
                    f"✓ Picasa import: {st['matched']} matched ({st.get('stars', 0)} ♥, {st.get('tags', 0)} tags, {st.get('faces', 0)} faces, {st.get('albums', 0)} albums)",
                    5000,
                )
            else:
                self.show_status_message("✓ Picasa metadata imported", 4000)
        return bool(dlg.any_imported)

    def open_picasa_folders_dialog(self, *, pending_only: bool = False) -> bool:
        return self.open_picasa_import_dialog(initial_dir="", pending_only=pending_only)

    def _advance_after_cull(self) -> None:
        """Advance to the next photo after a Shift+Rating/Flag culling action."""
        if self._is_active_lazy_view("_media_viewer"):
            self.navigate_single_viewer(1)
        elif self.central_stack.currentWidget() == self.grid_view and hasattr(self.grid_view, "advance_selection"):
            self.grid_view.advance_selection(1)

    def show_quick_preview(self, media_id: int | None = None) -> None:
        return _mw_stacks.show_quick_preview(self, media_id)

    def _on_quick_preview_open_full(self, media_id: int) -> None:
        return _mw_stacks._on_quick_preview_open_full(self, media_id)

    def _on_quick_preview_rate(self, media_id: int, rating: int) -> None:
        return _mw_stacks._on_quick_preview_rate(self, media_id, rating)

    def _on_quick_preview_flag(self, media_id: int) -> None:
        return _mw_stacks._on_quick_preview_flag(self, media_id)

    def _on_quick_preview_flag_set(self, media_id: int, new_flag: int) -> None:
        return _mw_stacks._on_quick_preview_flag_set(self, media_id, new_flag)

    def _on_quick_preview_favourite(self, media_id: int) -> None:
        return _mw_stacks._on_quick_preview_favourite(self, media_id)

    def _on_quick_preview_navigate(self, delta: int) -> None:
        return _mw_stacks._on_quick_preview_navigate(self, delta)

    def _on_quick_preview_delete(self, media_id: int) -> None:
        return _mw_stacks._on_quick_preview_delete(self, media_id)

    # -------------------------------------------------------------------------
    # Image Stacking & RAW+JPEG Pairs
    # -------------------------------------------------------------------------
    def toggle_stack_expanded(self, head_id: int) -> None:
        return _mw_stacks.toggle_stack_expanded(self, head_id)

    def toggle_selected_stack_expanded(self) -> None:
        return _mw_stacks.toggle_selected_stack_expanded(self)

    def expand_all_stacks(self) -> None:
        return _mw_stacks.expand_all_stacks(self)

    def collapse_all_stacks(self) -> None:
        return _mw_stacks.collapse_all_stacks(self)

    def set_auto_group_bursts(self, enabled: bool) -> None:
        return _mw_stacks.set_auto_group_bursts(self, enabled)

    def set_auto_group_raw_jpeg(self, enabled: bool) -> None:
        return _mw_stacks.set_auto_group_raw_jpeg(self, enabled)

    def toggle_photo_stacks_master(self) -> None:
        return _mw_stacks.toggle_photo_stacks_master(self)

    def set_stacks_only_filter(self, enabled: bool) -> None:
        return _mw_stacks.set_stacks_only_filter(self, enabled)

    def toggle_all_badges(self) -> None:
        return _mw_stacks.toggle_all_badges(self)

    def set_badge_visibility(
        self,
        *,
        flags: bool | None = None,
        favourites: bool | None = None,
        groups: bool | None = None,
        motion: bool | None = None,
        hdr: bool | None = None,
        geotagged: bool | None = None,
        desc_tags: bool | None = None,
        people_tags: bool | None = None,
        save: bool = True,
    ) -> None:
        return _mw_stacks.set_badge_visibility(self, flags=flags, favourites=favourites, groups=groups, motion=motion, hdr=hdr, geotagged=geotagged, desc_tags=desc_tags, people_tags=people_tags, save=save)

    def _current_stack_scope_folder_ids(self) -> list[int] | None:
        return _mw_stacks._current_stack_scope_folder_ids(self)

    def auto_stack_raw_jpeg_pairs(self, *, entire_library: bool = False) -> None:
        return _mw_stacks.auto_stack_raw_jpeg_pairs(self, entire_library=entire_library)

    def auto_stack_bursts(self, *, entire_library: bool = False) -> None:
        return _mw_stacks.auto_stack_bursts(self, entire_library=entire_library)

    def expand_stack_targets_if_collapsed(
        self, target_ids: Sequence[int], *, action_label: str = "modify"
    ) -> list[int] | None:
        return _mw_stacks.expand_stack_targets_if_collapsed(self, target_ids, action_label=action_label)

    def apply_caption_to_selection(self, caption: str) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        cmd = _CaptionUndoCommand(self, target_ids, caption)
        self.undo_stack.push(cmd)
        self.show_status_message(f"✓ Updated caption on {len(target_ids)} item(s)", 3000)

    def apply_custom_geotag_label(self, custom_label: str) -> None:
        from src.ui.geotag_refine_helper import apply_custom_geotag_label
        return apply_custom_geotag_label(self, custom_label)

    def apply_geotag_to_selection(self, location_name: str) -> None:
        from src.ui.geotag_refine_helper import apply_geotag_to_selection
        return apply_geotag_to_selection(self, location_name)

    @Slot()
    def _finish_async_geotag(self) -> None:
        from src.ui.geotag_refine_helper import _finish_async_geotag
        return _finish_async_geotag(self)

    def open_gps_match_dialog(self) -> None:
        from src.ui.geotag_refine_helper import open_gps_match_dialog
        return open_gps_match_dialog(self)

    def open_adjust_location_dialog(self, *, initial_search: str = "") -> None:
        from src.ui.geotag_refine_helper import open_adjust_location_dialog
        return open_adjust_location_dialog(self, initial_search=initial_search)

    def apply_adjusted_geotag(
        self,
        target_ids: Sequence[int],
        lat: float,
        lon: float,
        location_name: str,
    ) -> None:
        from src.ui.geotag_refine_helper import apply_adjusted_geotag
        return apply_adjusted_geotag(self, target_ids, lat, lon, location_name)

    def refine_selected_locations_online(self, target_ids: Sequence[int] | None = None) -> None:
        from src.ui.geotag_refine_helper import refine_selected_locations_online
        return refine_selected_locations_online(self, target_ids)

    def _schedule_tag_nav_refresh(self, sections: set[str] | None = None) -> None:
        """Debounces left-nav tree & grid rebuilds after rapid tag/geotag edits."""
        pending: set[str] | None = getattr(self, "_pending_nav_refresh_sections", set())
        if sections is None:
            self._pending_nav_refresh_sections = None
        elif pending is not None:
            pending.update(sections)
            self._pending_nav_refresh_sections = pending

        timer = getattr(self, "_tag_nav_refresh_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)

            def _flush() -> None:
                sec = getattr(self, "_pending_nav_refresh_sections", None)
                self._pending_nav_refresh_sections = set()
                self.refresh_navigation_and_autocomplete(
                    sections=sec if sec else None
                )
                if self.central_stack.currentWidget() == self.grid_view:
                    self.rebuild_and_run_query(preserve_selection=True)

            timer.timeout.connect(_flush)
            self._tag_nav_refresh_timer = timer
        timer.start()

    def on_selection_tag_added(self, tag_path: str) -> None:
        target_ids = self.get_active_target_ids()
        clean_path = tag_path.strip()
        if not target_ids or not clean_path:
            return
        tid: int | None = None
        if "/" not in clean_path and "|" not in clean_path:
            existing = self.catalog_repo.find_tag_by_leaf_name(clean_path)
            if existing is not None:
                tid = int(existing["id"])
        if tid is None:
            tid = self.catalog_repo.create_tag(clean_path)
        self.catalog_repo.assign_tag(target_ids, tid)
        canon_path = self.catalog_repo.get_tag_full_path(tid) or clean_path
        self._record_mru_descriptive_tag(canon_path)
        for mid in target_ids:
            self._media_meta_lookup.pop(mid, None)
        if getattr(self, "metadata_sync_daemon", None) is not None:
            self.metadata_sync_daemon.notify_dirty()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self._schedule_tag_nav_refresh({"tags", "albums"})
        self.show_status_message(f"✓ Added tag '{canon_path}' to {len(target_ids)} item(s)", 3000)

    def on_selection_tag_removed(self, tag_id: int) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        self.catalog_repo.remove_tag(target_ids, tag_id)
        for mid in target_ids:
            self._media_meta_lookup.pop(mid, None)
        if getattr(self, "metadata_sync_daemon", None) is not None:
            self.metadata_sync_daemon.notify_dirty()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self._schedule_tag_nav_refresh({"tags", "albums"})
        self.show_status_message(f"✓ Removed tag from {len(target_ids)} item(s)", 3000)

    def on_selection_tag_assign_to_all(self, tag_id: int) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        self.catalog_repo.assign_tag(target_ids, tag_id)
        canon_path = self.catalog_repo.get_tag_full_path(tag_id)
        if canon_path:
            self._record_mru_descriptive_tag(canon_path)
        for mid in target_ids:
            self._media_meta_lookup.pop(mid, None)
        if getattr(self, "metadata_sync_daemon", None) is not None:
            self.metadata_sync_daemon.notify_dirty()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self._schedule_tag_nav_refresh({"tags", "albums"})
        tag_lbl = f"'{canon_path}'" if canon_path else "tag"
        self.show_status_message(f"✓ Applied {tag_lbl} to {len(target_ids)} item(s)", 3000)

    def _on_ocr_text_edited(self, new_text: str) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        mid = int(target_ids[0])
        clean = str(new_text or "").strip()
        self.catalog_repo.update_media_ocr(mid, clean)
        self._media_meta_lookup.pop(mid, None)
        summary = self.catalog_repo.get_selection_summary([mid])
        self.right_tag_dock.bind_selection([mid], summary)
        if clean:
            self.show_status_message("✓ Updated OCR text", 3000)
        else:
            self.show_status_message("✓ Removed OCR text", 3000)

    def _on_ocr_rescan_requested(self, backend: str) -> None:
        target_ids = self.get_active_target_ids()
        if not target_ids:
            return
        mid = int(target_ids[0])
        detail = self.catalog_repo.get_media_detail(mid)
        if not detail:
            return
        fpath = detail.get("file_path") or (
            str(Path(detail["folder_path"]) / detail["filename"])
            if detail.get("folder_path") and detail.get("filename")
            else None
        )
        from src.utils.paths import is_cloud_only_file

        if not fpath or not Path(fpath).exists():
            return
        if is_cloud_only_file(fpath):
            self.show_status_message("Cannot rescan OCR on cloud-only file — download locally first.", 4000)
            return
        self.show_status_message(f"Rescanning OCR ({backend})...", 4000)

        import threading

        def _bg_ocr() -> None:
            if getattr(self, "_is_shutting_down", False):
                return
            text = ""
            err_msg = ""
            actual_backend = backend
            try:
                import numpy as np
                from PIL import Image, ImageOps
                from src.core.ocr_engine import OcrEngine

                engine = OcrEngine(backend=backend)
                actual_backend = engine.backend_name
                if backend != "auto" and actual_backend == "stub":
                    err_msg = f"OCR backend '{backend}' is not available on this system"
                else:
                    with Image.open(fpath) as im:
                        im_fixed = ImageOps.exif_transpose(im).convert("RGB")
                        rgb = np.ascontiguousarray(np.array(im_fixed, dtype=np.uint8))
                    text = str(engine.extract_text(rgb) or "").strip()
            except Exception as exc:
                err_msg = str(exc)

            if getattr(self, "_is_shutting_down", False):
                return
            self._pending_async_ocr_rescan = (mid, actual_backend, text, err_msg)
            try:
                QMetaObject.invokeMethod(self, "_finish_async_ocr_rescan", Qt.QueuedConnection)
            except RuntimeError:
                pass

        threading.Thread(target=_bg_ocr, daemon=True).start()

    @Slot()
    def _finish_async_ocr_rescan(self) -> None:
        res = getattr(self, "_pending_async_ocr_rescan", None)
        if not res:
            return
        self._pending_async_ocr_rescan = None
        mid, backend, text, err_msg = res
        if err_msg:
            self.show_status_message(f"OCR rescan failed: {err_msg}", 4500)
            return
        if not text:
            existing = str((self.catalog_repo.get_media_detail(mid) or {}).get("ocr_text") or "").strip()
            if existing:
                self.show_status_message(
                    f"OCR rescan ({backend}): no text found — kept existing text",
                    4000,
                )
                return
        self.catalog_repo.update_media_ocr(mid, text)
        self._media_meta_lookup.pop(mid, None)
        active_ids = self.get_active_target_ids()
        if active_ids and int(active_ids[0]) == mid:
            summary = self.catalog_repo.get_selection_summary([mid])
            self.right_tag_dock.bind_selection([mid], summary)
        self.show_status_message(
            f"✓ OCR rescanned ({backend})" if text else f"OCR rescan ({backend}): no text found",
            3500,
        )

    def on_selection_person_added(self, person_name: str) -> None:
        return _mw_people.on_selection_person_added(self, person_name)

    def on_selection_person_removed(self, person_id: int) -> None:
        return _mw_people.on_selection_person_removed(self, person_id)

    def on_locate_person_face_requested(self, person_id: int, person_name: str) -> None:
        return _mw_people.on_locate_person_face_requested(self, person_id, person_name)

    def on_link_person_face_requested(self, person_id: int, face_id: int) -> None:
        return _mw_people.on_link_person_face_requested(self, person_id, face_id)

    def _on_dock_person_hovered(self, person_id: int, is_hovered: bool) -> None:
        return _mw_people._on_dock_person_hovered(self, person_id, is_hovered)

    def _on_dock_person_search_requested(self, person_id: int, person_name: str = "") -> None:
        return _mw_people._on_dock_person_search_requested(self, person_id, person_name)

    def _on_dock_person_view_suggestions_requested(self, person_id: int, *args: Any) -> None:
        return _mw_people._on_dock_person_view_suggestions_requested(self, person_id, *args)

    def _on_dock_person_tag_as_other_requested(self, person_id: int, old_name: str = "") -> None:
        return _mw_people._on_dock_person_tag_as_other_requested(self, person_id, old_name)

    def _on_dock_person_confirm_requested(self, person_id: int, face_id: int) -> None:
        return _mw_people._on_dock_person_confirm_requested(self, person_id, face_id)

    def _on_dock_person_reject_suggestion_requested(self, person_id: int, face_id: int) -> None:
        return _mw_people._on_dock_person_reject_suggestion_requested(self, person_id, face_id)

    def _on_dock_face_region_hovered(self, region_id: int | None) -> None:
        return _mw_people._on_dock_face_region_hovered(self, region_id)

    def _on_assign_face_requested(self, face_id: int, person_name: str) -> None:
        return _mw_people._on_assign_face_requested(self, face_id, person_name)

    def _on_dismiss_face_requested(self, face_id: int) -> None:
        return _mw_people._on_dismiss_face_requested(self, face_id)

    def _on_remove_face_requested(self, face_id: int) -> None:
        return _mw_people._on_remove_face_requested(self, face_id)

    def _on_face_crop_set_display_pic(
        self, media_id: int, person_id: int, face_id: int | None = None
    ) -> None:
        return _mw_people._on_face_crop_set_display_pic(self, media_id, person_id, face_id)

    def _on_face_crop_not_this_person(self, media_ids: list[int], person_id: int) -> None:
        return _mw_people._on_face_crop_not_this_person(self, media_ids, person_id)

    def _on_face_crop_not_a_face(
        self,
        media_ids: list[int],
        person_id: int | None = None,
        face_ids: list[int] | None = None,
    ) -> None:
        return _mw_people._on_face_crop_not_a_face(self, media_ids, person_id, face_ids)

    def _on_face_crop_tag_as_someone_else(self, media_ids: list[int], person_id: int) -> None:
        return _mw_people._on_face_crop_tag_as_someone_else(self, media_ids, person_id)

    def _on_dock_person_set_display_pic_requested(self, person_id: int) -> None:
        return _mw_people._on_dock_person_set_display_pic_requested(self, person_id)

    def _on_dock_person_merge_requested(self, source_person_id: int, source_name: str) -> None:
        return _mw_people._on_dock_person_merge_requested(self, source_person_id, source_name)

    def _on_dock_person_rename_requested(self, person_id: int, old_name: str) -> None:
        return _mw_people._on_dock_person_rename_requested(self, person_id, old_name)

    def _on_dock_person_tag_mode_requested(self) -> None:
        return _mw_people._on_dock_person_tag_mode_requested(self)

    def _rename_single_media_with_companions(self, mid: int, new_fname: str) -> tuple[bool, str]:
        from src.ui.main_window_file_ops import _rename_single_media_with_companions
        return _rename_single_media_with_companions(self, mid, new_fname)

    def on_selection_filename_committed(self, new_fname: str) -> None:
        from src.ui.main_window_file_ops import on_selection_filename_committed
        return on_selection_filename_committed(self, new_fname)

    def on_selection_date_taken_edited(self, new_ts: int) -> None:
        target_ids = (
            [self.media_viewer.current_media_id]
            if self._is_active_lazy_view("_media_viewer")
            and self.media_viewer.current_media_id is not None
            else list(self._selected_ids)
        )
        if not target_ids:
            return
        if len(target_ids) == 1:
            self.catalog_repo.set_date_taken(target_ids, new_ts)
        else:
            lead_id = self._lead_selected_id or target_ids[0]
            self.catalog_repo.apply_relative_time_shift(target_ids, lead_id, new_ts)
        self.refresh_navigation_and_autocomplete({"dates", "albums"})
        self.rebuild_and_run_query()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self.show_status_message(f"✓ Updated Date taken for {len(target_ids)} file(s)", 3500)

    def on_selection_author_committed(self, new_author: str) -> None:
        target_ids = (
            [self.media_viewer.current_media_id]
            if self._is_active_lazy_view("_media_viewer")
            and self.media_viewer.current_media_id is not None
            else list(self._selected_ids)
        )
        if not target_ids:
            return
        self.catalog_repo.set_author(target_ids, new_author.strip())
        self.rebuild_and_run_query()
        summary = self.catalog_repo.get_selection_summary(target_ids)
        self.right_tag_dock.bind_selection(target_ids, summary)
        self.show_status_message(f"✓ Updated Author for {len(target_ids)} file(s)", 3500)

    def _update_region_histogram_mask(
        self, scope: str | None = None, *, from_image_changed: bool = False
    ) -> None:
        if not hasattr(self, "right_tag_dock") or not hasattr(self.right_tag_dock, "histogram_widget"):
            return
        hist = self.right_tag_dock.histogram_widget
        reg = scope if scope is not None else getattr(self.right_tag_dock, "_active_region_scope", "whole")
        if reg == "whole":
            if from_image_changed:
                hist._hist_mask = None
            else:
                hist.set_histogram_mask(None)
            return
        mv = getattr(self, "_media_viewer", None)
        if mv is None:
            return
        proxy = getattr(mv, "display_proxy_rgb", None)
        if proxy is None:
            proxy = getattr(mv, "master_np_rgb", None)
        mask = None
        if proxy is not None:
            try:
                from src.imaging.creative_effects import get_depth_and_matte_engine

                engine = get_depth_and_matte_engine()
                mid = getattr(mv, "current_media_id", None)
                mask = engine.get_region_mask(proxy, reg, media_id=mid)
            except Exception:
                mask = None
        if from_image_changed:
            hist._hist_mask = mask
        else:
            hist.set_histogram_mask(mask)

    def _on_viewer_face_region_tagged(
        self,
        media_id: int,
        person_name: str,
        rx: float,
        ry: float,
        rw: float,
        rh: float,
    ) -> None:
        return _mw_people._on_viewer_face_region_tagged(self, media_id, person_name, rx, ry, rw, rh)

    # -------------------------------------------------------------------------
    # Relative 'Change Time Taken' Dialog Integration
    # -------------------------------------------------------------------------
    def open_change_time_taken_dialog(
        self, auto_accept_timestamp: int | None = None
    ) -> ChangeTimeTakenDialog | None:
        from src.ui.change_time_dialog import execute_change_time_taken_dialog

        return execute_change_time_taken_dialog(self, auto_accept_timestamp=auto_accept_timestamp)

    # -------------------------------------------------------------------------
    # View Switching (Grid <-> Single Media Viewer <-> World Map)
    # -------------------------------------------------------------------------
    def open_single_viewer(self, media_id: int, nav_media_ids: Sequence[int] | None = None) -> bool:
        try:
            detail = self.catalog_repo.get_media_detail(media_id)
        except KeyError:
            return False
        if nav_media_ids is not None:
            self.viewer_nav_media_ids: list[int] | None = [int(m) for m in nav_media_ids]
        elif not self._is_active_lazy_view("_media_viewer"):
            self.viewer_nav_media_ids = None
        full_path = Path(detail["folder_path"]) / str(detail["filename"])
        _eff_orient = int(detail.get("orientation") or 1)
        _eff_dirty = 0 if (detail.get("width") is None and _eff_orient == 1) else int(detail.get("metadata_dirty") or 0)
        is_offline_item = (not full_path.exists()) or int(detail.get("volume_offline") or 0) == 1
        if is_offline_item:
            cached_pm = None
            if hasattr(self, "pixmap_cache") and self.pixmap_cache is not None:
                cached_pm = self.pixmap_cache.get(media_id)
            if (cached_pm is None or cached_pm.isNull()) and hasattr(self, "thumb_repo"):
                blob = self.thumb_repo.get_webp_blob(media_id)
                if blob:
                    pm_tmp = QPixmap()
                    if pm_tmp.loadFromData(blob):
                        cached_pm = pm_tmp
            drv_lbl = str(detail.get("volume_label") or os.path.splitdrive(str(full_path))[0].upper() or "")
            if cached_pm is not None and not cached_pm.isNull():
                ok = self.media_viewer.load_offline_preview(
                    media_id=media_id,
                    file_path=full_path,
                    pixmap=cached_pm,
                    is_video=bool(detail["is_video"]),
                    people_regions=detail.get("people", []),
                    drive_label=drv_lbl,
                )
            else:
                ok = False
        else:
            ok = self.media_viewer.load_media(
                media_id=media_id,
                file_path=full_path,
                is_video=bool(detail["is_video"]),
                people_regions=detail.get("people", []),
                orientation=_eff_orient,
                metadata_dirty=_eff_dirty,
            )
        if ok:
            if not self._is_active_lazy_view("_media_viewer"):
                self._prev_central_widget = self.central_stack.currentWidget()
                curr_tab = self.ribbon.tab_widget.currentIndex()
                batch_tab_idx = getattr(self.ribbon, "tab_batch_people_index", 5)
                self._prev_ribbon_tab = 0 if curr_tab == batch_tab_idx else curr_tab
                self._viewer_faces_dirty = False
                if self.isVisible() and self.central_stack.currentWidget() == self.grid_view:
                    self._nav_dock_was_visible = not self.left_nav_dock.isHidden()
                else:
                    self._nav_dock_was_visible = True
                self.left_nav_dock.hide()
            self.central_stack.setCurrentWidget(self.media_viewer)
            if hasattr(self.media_viewer, "_update_filmstrip_toggle"):
                self.media_viewer._update_filmstrip_toggle()
            self.media_viewer.setFocus()
            if self.centralWidget() is not None and self.centralWidget().layout() is not None:
                self.centralWidget().layout().activate()
            if not bool(detail["is_video"]) and not self.media_viewer.is_zoom_locked():
                self.media_viewer.set_zoom_mode("fit")
            from src.ui.viewer_prefetch_cache import schedule_viewer_neighbor_prefetch
            schedule_viewer_neighbor_prefetch(self)
            want_dark = _is_dark_theme(getattr(self, "current_theme", ""))
            if getattr(self.media_viewer, "_applied_theme_state", None) != (want_dark, getattr(self.media_viewer, "_theme_name", None)):
                self.media_viewer.set_dark_mode(want_dark)
            is_vid_item = bool(detail["is_video"])
            self.ribbon.set_active_mode("viewer")
            self.ribbon.set_video_viewer_mode(is_vid_item)
            if hasattr(self.ribbon, "set_offline_viewer_mode"):
                self.ribbon.set_offline_viewer_mode(is_offline_item)
            self.ribbon.tab_widget.setCurrentWidget(self.ribbon.tab_edit)
            self.right_tag_dock.show()
            self.right_tag_dock.setVisible(True)
            self.right_tag_dock.set_view_mode("viewer")
            self.right_tag_dock.set_video_mode(is_vid_item)
            self._update_undo_redo_enabled()
            if hasattr(self, "scope_bar"):
                self.scope_bar.hide()
            self.btn_status_prev.setVisible(True)
            self.btn_status_next.setVisible(True)
            self.btn_status_fit.setVisible(True)
            self._update_status_zoom_toggle_button()
            self._update_status_grid_button()

            fname = str(detail["filename"])
            self.setWindowTitle(f"{fname} - Essentials Photo Gallery")
            if hasattr(self.ribbon, "lbl_app_title"):
                self.ribbon.lbl_app_title.setText(f"{fname} - Essentials Photo Gallery")

            self._selected_ids = [media_id]
            self._lead_selected_id = media_id
            summary = self.catalog_repo.get_selection_summary([media_id])
            self.right_tag_dock.bind_selection([media_id], summary)
            if not self.right_tag_dock.isHidden() and self.right_tag_dock.current_mode() in ("fine_tune", "depth_light"):
                self.media_viewer.hydrate_saved_recipe_if_needed()
            from src.ui.exiftool_enrichment_helper import schedule_exiftool_enrichment
            schedule_exiftool_enrichment(self, media_id, summary)

            if hasattr(self.ribbon, "set_flag_state"):
                self.ribbon.set_flag_state(bool(detail.get("flag", 0)))

            if hasattr(self.ribbon, "btn_toggle_tag_pane"):
                self.ribbon.btn_toggle_tag_pane.setChecked(self.right_tag_dock.isVisible())

            if hasattr(self, "bottom_dock") and self.bottom_dock is not None and getattr(self, "_active_create_workspace", None) is None:
                if hasattr(self.bottom_dock, "set_override_media_ids"):
                    self.bottom_dock.set_override_media_ids(getattr(self, "viewer_nav_media_ids", None))
                show_fs = bool(getattr(self, "_filmstrip_viewer_enabled", False))
                if show_fs:
                    self.bottom_dock.refresh_items()
                    self.bottom_dock.set_filmstrip_mode()
                    self.bottom_dock.setVisible(True)
                    self.bottom_dock.set_active_media_id(media_id)
                    self._bottom_dock_dirty = False
                else:
                    self.bottom_dock.setVisible(False)
                    self._bottom_dock_dirty = True
                if hasattr(self.ribbon, "btn_toggle_filmstrip"):
                    self.ribbon.btn_toggle_filmstrip.blockSignals(True)
                    self.ribbon.btn_toggle_filmstrip.setChecked(show_fs)
                    self.ribbon.btn_toggle_filmstrip.blockSignals(False)
                if hasattr(self, "btn_status_filmstrip"):
                    self.btn_status_filmstrip.blockSignals(True)
                    self.btn_status_filmstrip.setChecked(show_fs)
                    self.btn_status_filmstrip.blockSignals(False)

            nav_ids = getattr(self, "viewer_nav_media_ids", None)
            if nav_ids:
                if int(media_id) in nav_ids:
                    self.lbl_status_counts.setText(f"{nav_ids.index(int(media_id)) + 1} of {len(nav_ids)}")
            else:
                records = self.catalog_model._records
                pos = self.catalog_model.record_index_for_id(media_id)
                if pos is not None and records:
                    self.lbl_status_counts.setText(f"{pos + 1} of {len(records)}")

            if (
                self.right_tag_dock.isVisible()
                and self.right_tag_dock.current_mode() == "fine_tune"
                and hasattr(self.right_tag_dock, "histogram_widget")
            ):
                self.right_tag_dock.sync_recipe(self.media_viewer.current_recipe)
                self.right_tag_dock.histogram_widget.set_histogram_data(
                    self.media_viewer.current_pil_image
                )

            self._refresh_effects_gallery_thumbnails()
            self._update_revert_button_state()
            focus_target = self.media_viewer.video_widget if is_vid_item else self.media_viewer.graphics_view
            focus_target.setFocus()
            if not self._is_navigating_history:
                if 0 <= self._nav_index < len(self._nav_history) and self._nav_history[self._nav_index].get("view") == "viewer":
                    self._nav_history[self._nav_index]["media_id"] = media_id
                else:
                    self._push_nav_state({"view": "viewer", "media_id": media_id})
        return ok

    def _refresh_effects_gallery_thumbnails(self) -> None:
        if getattr(self, "_viewer_effects_preview_timer", None) is None:
            self._viewer_effects_preview_timer = QTimer(self)
            self._viewer_effects_preview_timer.setSingleShot(True)
            self._viewer_effects_preview_timer.setInterval(150)
            self._viewer_effects_preview_timer.timeout.connect(
                self._do_refresh_effects_gallery_thumbnails
            )
        if hasattr(self.ribbon, "effects_gallery") and self.central_stack.currentWidget() == getattr(self, "_media_viewer", None):
            self._viewer_effects_preview_timer.start()
        else:
            self._viewer_effects_preview_timer.stop()

    def _do_refresh_effects_gallery_thumbnails(self) -> None:
        mv = getattr(self, "_media_viewer", None)
        if mv is not None and hasattr(self.ribbon, "effects_gallery") and self.central_stack.currentWidget() == mv:
            pixmaps = mv.get_effect_preview_pixmaps(53, 64)
            if pixmaps:
                self.ribbon.effects_gallery.update_live_thumbnails(pixmaps)

    def open_file_on_startup(self, file_path: Path | str) -> bool:
        from src.ui.external_open_helper import open_file_on_startup_safe
        return open_file_on_startup_safe(self, file_path)

    def handle_external_instance_request(self, file_path: str | None) -> bool:
        from src.ui.single_instance import route_external_instance_request
        return route_external_instance_request(self, file_path)

    def show_grid_view(self, *, preserve_view_tab: bool = False) -> None:
        if getattr(self, "_external_standalone_files", None):
            from src.ui.external_open_helper import exit_external_standalone_mode

            exit_external_standalone_mode(self)
        if getattr(self, "_active_create_workspace", None) is not None:
            if not self.close_create_workspace():
                return
        dfv = getattr(self, "_duplicate_finder_view", None)
        if dfv is not None and self.central_stack.currentWidget() == dfv:
            dfv.stop_scan()

        returning_viewer_mid: int | None = None
        mv = getattr(self, "_media_viewer", None)
        if mv is not None:
            if self.central_stack.currentWidget() == mv:
                returning_viewer_mid = getattr(mv, "current_media_id", None)
                if mv.has_unsaved_adjustments():
                    if not mv.prompt_save_changes_if_needed("close"):
                        return
                    cur_after = getattr(mv, "current_media_id", None)
                    if (
                        self._sort_by in ("date_modified", "mtime")
                        or (cur_after is not None and self.catalog_model.record_index_for_id(cur_after) is None)
                    ):
                        self.rebuild_and_run_query()
            from src.ui.viewer_prefetch_cache import cancel_viewer_glide_settle
            cancel_viewer_glide_settle(self)
            mv.release_video_source()
            mv._stop_animated_image()
            mv.set_markup_mode(False)
            mv.set_retouch_mode(False)
            mv.set_red_eye_mode(False)
            mv.set_crop_mode(False)
            mv.set_zoom_locked(False)
            if hasattr(self.ribbon, "btn_lock_zoom"): self.ribbon.btn_lock_zoom.setChecked(False)
            if hasattr(mv, "set_split_compare_enabled"):
                mv.set_split_compare_enabled(False)
        if hasattr(self.ribbon, "set_video_viewer_mode"):
            self.ribbon.set_video_viewer_mode(False)
        if hasattr(self, "right_tag_dock") and hasattr(self.right_tag_dock, "set_video_mode"):
            self.right_tag_dock.set_video_mode(False)
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None and getattr(self, "_active_create_workspace", None) is None:
            self.bottom_dock.hide()
        if getattr(self, "_image_basket_ctrl", None) is not None:
            self._image_basket_ctrl.sync_visibility_for_current_view()
        if hasattr(self, "right_tag_dock") and hasattr(self.right_tag_dock, "clear_mask_editing_session"):
            self.right_tag_dock.clear_mask_editing_session()

        self.viewer_nav_media_ids = None
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None and hasattr(self.bottom_dock, "set_override_media_ids"):
            self.bottom_dock.set_override_media_ids(None)
        prev_widget = getattr(self, "_prev_central_widget", None)
        self._prev_central_widget = None
        bpv = getattr(self, "_batch_people_view", None)
        if bpv is not None and prev_widget == bpv:
            self.central_stack.setCurrentWidget(bpv)
            self.ribbon.set_active_mode("batch_people")
            if getattr(bpv, "_needs_external_refresh", False):
                bpv._needs_external_refresh = False
                bpv.refresh_suggestions()
            self._update_undo_redo_enabled()
            self.left_nav_dock.hide()
            self.right_tag_dock.hide()
            self.btn_status_prev.setVisible(False)
            self.btn_status_next.setVisible(False)
            self.btn_status_fit.setVisible(False)
            self.btn_status_actual.setVisible(False)
            self.setWindowTitle("Batch People Tagging - Essentials Photo Gallery")
            if hasattr(self.ribbon, "lbl_app_title"):
                self.ribbon.lbl_app_title.setText("Essentials Photo Gallery")
            if not self._is_navigating_history:
                pid = getattr(bpv, "_filter_person_id", None)
                self._push_nav_state({"view": "batch_people", "person_id": pid})
            return

        if hasattr(self, "_map_view") and self._map_view is not None and prev_widget == self._map_view:
            self.show_map_view()
            return

        if bpv is not None and self.central_stack.currentWidget() == bpv:
            self._batch_people_return_target = "grid"
            self.close_batch_people_view()
            return

        self.central_stack.setCurrentWidget(self.grid_view)
        if getattr(self, "_grid_query_dirty", False):
            self._grid_query_dirty = False
            self.rebuild_and_run_query()
        if getattr(self, "_gallery_zoom_val_backup", None) is not None:
            from src.ui.batch_people_zoom_helpers import restore_gallery_zoom_slider; restore_gallery_zoom_slider(self)
        if bpv is not None:
            bpv.set_use_ribbon_mode(False)
        keep_view_tab = bool(
            preserve_view_tab
            or (
                hasattr(self, "ribbon")
                and hasattr(self.ribbon, "tab_widget")
                and hasattr(self.ribbon, "tab_view")
                and self.ribbon.tab_widget.currentWidget() == self.ribbon.tab_view
            )
        )
        self.ribbon.set_active_mode("grid")
        self.right_tag_dock.set_view_mode("grid")
        self._update_status_counts()
        self._update_undo_redo_enabled()
        if hasattr(self, "_prev_ribbon_tab"):
            delattr(self, "_prev_ribbon_tab")
        if keep_view_tab and hasattr(self.ribbon, "tab_view"):
            self.ribbon.tab_widget.setCurrentWidget(self.ribbon.tab_view)
        else:
            self.ribbon.tab_widget.setCurrentWidget(self.ribbon.tab_home)
        is_nav_vis = getattr(self, "_nav_dock_was_visible", True)
        self.left_nav_dock.setVisible(is_nav_vis)
        if is_nav_vis:
            self.left_nav_dock.show()
            self.left_nav_dock.setMinimumWidth(190)
            self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)
            self._flush_nav_dirty_if_needed()
        if hasattr(self.ribbon, "btn_toggle_nav_pane"):
            self.ribbon.btn_toggle_nav_pane.setChecked(is_nav_vis)
        self.right_tag_dock.show()
        self.right_tag_dock.setVisible(True)
        self.btn_status_prev.setVisible(False)
        self.btn_status_next.setVisible(False)
        self.btn_status_filmstrip.setVisible(False)
        self.btn_status_fit.setVisible(False)
        self.btn_status_actual.setVisible(False)
        self._update_status_grid_button()

        if getattr(self, "_viewer_faces_dirty", False):
            self._viewer_faces_dirty = False
            self.rebuild_and_run_query()
            if hasattr(self, "person_header_bar") and self.person_header_bar.isVisible():
                cur_pid = getattr(self.person_header_bar, "current_person_id", None)
                if cur_pid is not None and int(cur_pid) > 0:
                    self.person_header_bar.load_person(int(cur_pid), preserve_view_mode=True)
            active_crop_pid = getattr(self.card_delegate, "face_crop_person_id", None)
            if active_crop_pid is not None:
                self.card_delegate.invalidate_face_crops(person_id=int(active_crop_pid))
                self._on_person_view_mode_changed("crops")

        self.setWindowTitle("Essentials Photo Gallery")
        if hasattr(self.ribbon, "lbl_app_title"):
            self.ribbon.lbl_app_title.setText("Essentials Photo Gallery")

        if self.right_tag_dock.current_mode() in ("fine_tune", "depth_light"):
            self.right_tag_dock.set_mode("info")

        if hasattr(self.ribbon, "btn_toggle_tag_pane"):
            self.ribbon.btn_toggle_tag_pane.setChecked(self.right_tag_dock.isVisible())

        self._update_status_counts()
        self._update_scope_bar_visibility()
        self._update_revert_button_state()

        # Sync viewer's current photo back to gallery selection & focus
        if returning_viewer_mid is not None and self.catalog_model.record_by_id(int(returning_viewer_mid)) is not None:
            self.grid_view.select_media_id(int(returning_viewer_mid))
            self._selected_ids = [int(returning_viewer_mid)]
            self._lead_selected_id = int(returning_viewer_mid)

        # Rebind selection from grid to right dock
        sel = self.grid_view.selected_media_ids() or list(self._selected_ids)
        if sel and self._lead_selected_id not in sel:
            self._lead_selected_id = int(sel[-1])
        summary = self.catalog_repo.get_selection_summary(sel)
        self.right_tag_dock.bind_selection(sel, summary)
        self.grid_view.setFocus()

        # Sync status zoom slider back to current grid thumbnail size
        thumb_sz = getattr(self.grid_view, "_thumb_size", 150)
        self.slider_status_zoom.blockSignals(True)
        self.slider_status_zoom.setValue(thumb_sz)
        self.slider_status_zoom.blockSignals(False)

    @property
    def media_viewer(self) -> SingleMediaViewer:
        from src.ui.secondary_view_factory import ensure_media_viewer

        return ensure_media_viewer(self)

    @property
    def batch_people_view(self) -> BatchPeopleView:
        from src.ui.secondary_view_factory import ensure_batch_people_view

        return ensure_batch_people_view(self)

    @property
    def people_directory_view(self) -> PeopleDirectoryView:
        from src.ui.secondary_view_factory import ensure_people_directory_view

        return ensure_people_directory_view(self)

    @property
    def albums_view(self) -> AlbumsView:
        from src.ui.secondary_view_factory import ensure_albums_view

        return ensure_albums_view(self)

    @property
    def duplicate_finder_view(self) -> DuplicateFinderView:
        from src.ui.secondary_view_factory import ensure_duplicate_finder_view

        return ensure_duplicate_finder_view(self)

    @property
    def compare_view(self) -> CompareMediaView:
        from src.ui.secondary_view_factory import ensure_compare_view

        return ensure_compare_view(self)

    @property
    def map_view(self) -> WorldMapView | None:
        return self._map_view

    def _is_active_lazy_view(self, backing_attr: str) -> bool:
        """Return True iff the lazy secondary view exists and is currently shown."""
        view = getattr(self, backing_attr, None)
        return view is not None and self.central_stack.currentWidget() is view

    def _on_actual_size_shortcut(self) -> None:
        mv = getattr(self, "_media_viewer", None)
        if mv is not None and self.central_stack.currentWidget() is mv:
            mv.set_zoom_mode("100")

    def _ensure_map_view(self) -> WorldMapView:
        return _mw_map._ensure_map_view(self)


    def _sync_nav_pane_buttons(self, visible: bool) -> None:
        if hasattr(self.ribbon, "btn_toggle_nav_pane"):
            self.ribbon.btn_toggle_nav_pane.setChecked(bool(visible))
        if hasattr(self.ribbon, "btn_map_nav_pane"):
            self.ribbon.btn_map_nav_pane.setChecked(bool(visible))

    def _sync_tag_pane_buttons(self, visible: bool) -> None:
        if hasattr(self.ribbon, "btn_toggle_tag_pane"):
            self.ribbon.btn_toggle_tag_pane.setChecked(bool(visible))
        if hasattr(self.ribbon, "btn_map_tag_pane"):
            self.ribbon.btn_map_tag_pane.setChecked(bool(visible))

    def _on_map_stats_changed(self, geotagged_count: int, cluster_count: int, _total_items: int) -> None:
        return _mw_map._on_map_stats_changed(self, geotagged_count, cluster_count, _total_items)


    def _on_ribbon_map_filters_changed(self, year: int | None, person_id: int | None, min_rating: int | None) -> None:
        return _mw_map._on_ribbon_map_filters_changed(self, year, person_id, min_rating)


    def _on_ribbon_map_location_chosen(self, lat: float, lon: float, _label: str) -> None:
        return _mw_map._on_ribbon_map_location_chosen(self, lat, lon, _label)


    def _on_ribbon_map_location_search(self, query: str) -> None:
        return _mw_map._on_ribbon_map_location_search(self, query)


    def _prewarm_map_view_idle(self) -> None:
        return _mw_map._prewarm_map_view_idle(self)


    def _has_active_grid_scope_filter(self) -> bool:
        from src.ui.main_window_nav_helpers import _has_active_grid_scope_filter
        return _has_active_grid_scope_filter(self)

    def _get_current_view_scope_ids(self) -> list[int]:
        return [int(r.id) for r in getattr(self.catalog_model, "_records", [])]

    def _on_ribbon_map_scope_changed(self, use_current_view: bool) -> None:
        return _mw_map._on_ribbon_map_scope_changed(self, use_current_view)


    def show_map_view(self) -> None:
        return _mw_map.show_map_view(self)


    def open_batch_people_view(self, person_id: int | None = None) -> None:
        return _mw_people.open_batch_people_view(self, person_id)

    def close_batch_people_view(self) -> None:
        return _mw_people.close_batch_people_view(self)

    def _notify_batch_people_face_changed(self, face_ids: list[int] | None = None) -> None:
        return _mw_people._notify_batch_people_face_changed(self, face_ids)

    def _on_batch_faces_confirmed(self, face_ids: list[int], person_id: int) -> None:
        return _mw_people._on_batch_faces_confirmed(self, face_ids, person_id)

    def _on_batch_faces_rejected(self, face_ids: list[int]) -> None:
        return _mw_people._on_batch_faces_rejected(self, face_ids)

    def _on_batch_faces_ignored(self, face_ids: list[int]) -> None:
        return _mw_people._on_batch_faces_ignored(self, face_ids)

    def _on_batch_person_renamed(self, person_id: int, new_name: str) -> None:
        return _mw_people._on_batch_person_renamed(self, person_id, new_name)

    def _on_batch_person_filter_changed(self, person_id: int | None) -> None:
        return _mw_people._on_batch_person_filter_changed(self, person_id)

    def _on_batch_view_person_photos(self, person_id: int) -> None:
        return _mw_people._on_batch_view_person_photos(self, person_id)

    def _on_batch_card_selection_changed(self, mode: str, swap_name: str | None, person_name: str | None) -> None:
        return _mw_people._on_batch_card_selection_changed(self, mode, swap_name, person_name)

    def navigate_single_viewer(self, delta: int, *, is_repeat: bool = False) -> bool:
        if getattr(self, "_external_standalone_files", None):
            from src.ui.external_open_helper import navigate_external_standalone
            return navigate_external_standalone(self, delta)
        from src.ui.viewer_prefetch_cache import navigate_single_viewer_fast
        return navigate_single_viewer_fast(self, delta, is_repeat=is_repeat)

    def _apply_active_map_filters_to_grid(self) -> bool:
        return _mw_map._apply_active_map_filters_to_grid(self)


    def on_map_bbox_filter_requested(self, min_lat: float, max_lat: float, min_lon: float, max_lon: float) -> None:
        return _mw_map.on_map_bbox_filter_requested(self, min_lat, max_lat, min_lon, max_lon)


    def _on_map_cluster_selected(self, media_ids: list[int], label: str='') -> None:
        return _mw_map._on_map_cluster_selected(self, media_ids, label)


    def _on_map_bg_clicked(self) -> None:
        return _mw_map._on_map_bg_clicked(self)


    def _on_map_bbox_changed(self, min_lat: float, max_lat: float, min_lon: float, max_lon: float) -> None:
        return _mw_map._on_map_bbox_changed(self, min_lat, max_lat, min_lon, max_lon)


    def _on_dock_map_location_selected(self, media_ids: list[int], label: str, lat: float, lon: float) -> None:
        return _mw_map._on_dock_map_location_selected(self, media_ids, label, lat, lon)


    def _on_map_cluster_clicked(self, media_ids: list[int]) -> None:
        return _mw_map._on_map_cluster_clicked(self, media_ids)


    def _on_map_cluster_clicked_data(self, media_ids: list[int], label: str='') -> None:
        return _mw_map._on_map_cluster_clicked_data(self, media_ids, label)


    def _on_place_selected(self, country: str, state: str, city: str) -> None:
        """Flies to place on map or filters gallery to location."""
        target_name = city or state or country
        if not target_name:
            return
        if (
            self._map_view is not None
            and self.central_stack.currentWidget() == self._map_view
        ):
            from src.core.geotag_resolver import search_places_offline

            places = search_places_offline(target_name, limit=3)
            if places:
                p = places[0]
                self._map_view.fly_to(
                    float(p["lat"]), float(p["lon"]), zoom=13 if city else 7
                )
            else:
                if hasattr(self.ribbon, "map_search_box"):
                    self.ribbon.map_search_box.setText(target_name)
        else:
            if self.central_stack.currentWidget() != self.grid_view:
                self.show_grid_view()
            self._active_map_media_ids = None
            self._active_bbox = None
            self._active_map_location_label = None
            cur_locs = getattr(self.left_nav_dock, "_locations", [])
            req_tup = ((country or "").strip(), (state or "").strip(), (city or "").strip())
            if cur_locs == [req_tup] and self.left_nav_dock._folder_id is None and self.left_nav_dock._album_id is None:
                return
            self.left_nav_dock.select_place(country, state, city, clear_scope=True)

    def filter_gallery_to_map_selection(self, media_ids: list[int], location_label: str='') -> None:
        return _mw_map.filter_gallery_to_map_selection(self, media_ids, location_label)


    def _on_analyze_noise_requested(self) -> None:
        """Runs the MAD noise profile analysis on the active photo and updates the denoise slider."""
        mv = getattr(self, "_media_viewer", None)
        if mv is not None and mv.master_np_rgb is not None:
            from src.imaging.opencv_engine import analyze_noise_profile
            rec_denoise = analyze_noise_profile(mv.master_np_rgb)
            self.right_tag_dock.set_denoise_analyzed_value(rec_denoise)
            mv.set_detail(
                int(mv.current_recipe.sharpen),
                int(round(rec_denoise)),
            )

    def _refresh_media_after_pixel_change(self, media_id: int) -> None:
        """Invalidate stale thumbnail caches and sync catalog_model with updated disk/DB orientation & dimensions."""
        mid = int(media_id)
        flag = self._active_thumb_flags.pop(mid, None)
        if flag is not None:
            flag.set()
        self.thumb_repo.invalidate([mid])
        if mid in self.pixmap_cache:
            del self.pixmap_cache[mid]
        self._media_meta_lookup.pop(mid, None)
        if hasattr(self, "_failed_thumb_ids"):
            self._failed_thumb_ids.discard(mid)
        if hasattr(self, "catalog_model") and self.catalog_model is not None:
            try:
                detail = self.catalog_repo.get_media_detail(mid)
                if detail:
                    self.catalog_model.update_items_metadata(
                        [mid],
                        orientation=int(detail.get("orientation") or 1),
                        width=int(detail.get("width") or 0),
                        height=int(detail.get("height") or 0),
                        mtime=int(detail.get("mtime") or 0),
                        size=int(detail.get("size") or 0),
                    )
            except Exception:
                pass
        if hasattr(self, "grid_view") and self.grid_view is not None:
            self.grid_view.viewport().update()
        self.enqueue_visible_thumbnails([mid])
        self._update_revert_button_state()

    def _on_pixel_edit_saved(self, media_id: int, backup_path: str) -> None:
        if not backup_path:
            # In-memory stroke (not yet saved to disk): avoid costly DB/thumbnail invalidation
            self._update_revert_button_state()
            return
        self.catalog_repo.record_pixel_edit_backup(media_id, backup_path)
        self._refresh_media_after_pixel_change(media_id)
        fname = Path(backup_path).name if backup_path else "file"
        self.show_status_message(f"✓ Saved changes to '{fname}'", 4000)

    def _on_pixel_edit_saved_as_copy(self, original_media_id: int, new_path: str) -> None:
        p = Path(new_path)
        if p.exists() and self._is_path_in_library(p.parent):
            try:
                self.scan_folder(p.parent, include_subfolders=False)
            except Exception as e:
                logger.debug("Failed scanning newly saved copy: %s", e)

        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        switch_view = settings.value("save_copy_switch_view", True, type=bool)

        # Seamlessly switch viewer state to the new copy file ONLY if switch_view is True
        if self._is_active_lazy_view("_media_viewer"):
            if switch_view:
                self.setWindowTitle(f"{p.name} - Essentials Photo Gallery")
                if hasattr(self.ribbon, "lbl_app_title"):
                    self.ribbon.lbl_app_title.setText(f"{p.name} - Essentials Photo Gallery")
                new_id = self.catalog_repo.get_media_id_by_file_path(p) or getattr(self.media_viewer, "current_media_id", None)
                if new_id:
                    self.media_viewer.current_media_id = new_id
                    self._selected_ids = [new_id]
                    self._lead_selected_id = new_id
                    if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
                        try:
                            summary = self.catalog_repo.get_selection_summary([new_id])
                            if not summary.get("filename"):
                                summary["filename"] = p.name
                            self.right_tag_dock.bind_selection([new_id], summary)
                            if self.right_tag_dock.current_mode() == "fine_tune":
                                self.right_tag_dock.sync_recipe(self.media_viewer.current_recipe)
                        except Exception as ex:
                            logger.debug("Failed binding selection to dock: %s", ex)
                    # Immediately refresh catalog & filmstrip anchored on the newly created copy
                    try:
                        self.rebuild_and_run_query()
                        self.grid_view.set_selected_media_ids([new_id], scroll_lead=True)
                    except Exception:
                        pass
                    if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
                        self.bottom_dock.refresh_items()
                        self.bottom_dock.set_active_media_id(new_id)
                    records = getattr(self.catalog_model, "_records", [])
                    pos = self.catalog_model.record_index_for_id(new_id) if hasattr(self, "catalog_model") else None
                    if pos is not None and records and hasattr(self, "lbl_status_counts"):
                        self.lbl_status_counts.setText(f"{pos + 1} of {len(records)}")
            else:
                # Kept on original photo: preserve anchor on original_media_id
                self._selected_ids = [int(original_media_id)]
                self._lead_selected_id = int(original_media_id)
                try:
                    self.rebuild_and_run_query()
                except Exception:
                    pass
                if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
                    self.bottom_dock.refresh_items()
                    self.bottom_dock.set_active_media_id(int(original_media_id))
                if self.media_viewer.current_file_path:
                    self.setWindowTitle(f"{self.media_viewer.current_file_path.name} - Essentials Photo Gallery")

        self._update_revert_button_state()
        self.show_status_message(f"✓ Saved copy '{p.name}'", 4000)

    def _on_pixel_edit_reverted(self, media_id: int) -> None:
        self.catalog_repo.clear_pixel_edit_backup(media_id)
        self._refresh_media_after_pixel_change(media_id)

        # Restore original face boxes from the restored original file
        reverted_name = "file"
        try:
            detail = self.catalog_repo.get_media_detail(media_id)
            if detail and detail.get("filename"):
                reverted_name = str(detail["filename"])
            fpath = Path(detail.get("file_path", ""))
            if fpath.exists():
                reverted_name = fpath.name
                meta = extract_media_metadata(fpath, is_video=bool(detail.get("is_video")))
                self.catalog_repo.restore_original_faces(media_id, meta.get("people", []))
        except Exception:
            pass

        if (
            self._is_active_lazy_view("_media_viewer")
            and self.media_viewer.current_media_id == media_id
        ):
            try:
                updated_detail = self.catalog_repo.get_media_detail(media_id)
                self.media_viewer.render_face_regions(updated_detail.get("people", []))
            except Exception:
                pass
        self.show_status_message(f"✓ Reverted '{reverted_name}' to original", 4000)

    # -------------------------------------------------------------------------
    # Ribbon & Status Bar Actions (Rotate, Delete, Fix, Options, Face Rescan)
    # -------------------------------------------------------------------------
    def reload_metadata_for_selection(self, media_ids: Sequence[int] | None = None) -> None:
        from src.ui.main_window_commands import reload_metadata_for_selection as _reload_meta
        _reload_meta(self, media_ids)

    def rescan_faces_for_selection(self, media_ids: Sequence[int] | None = None) -> None:
        return _mw_people.rescan_faces_for_selection(self, media_ids)

    def _on_targeted_face_scan_ready(self, mid: int) -> None:
        return _mw_people._on_targeted_face_scan_ready(self, mid)

    def _on_targeted_face_scan_finished(self, count: int, total_faces: int) -> None:
        return _mw_people._on_targeted_face_scan_finished(self, count, total_faces)

    def rotate_selection(self, clockwise: bool = True) -> None:
        from src.ui.main_window_file_ops import rotate_selection
        return rotate_selection(self, clockwise)

    def _rotate_internal(self, target_ids: list[int], clockwise: bool) -> None:
        from src.ui.main_window_file_ops import _rotate_internal
        return _rotate_internal(self, target_ids, clockwise)

    def select_all_items(self) -> None:
        """Selects all items currently displayed in the thumbnail grid."""
        if self.central_stack.currentWidget() == self.grid_view:
            self.grid_view.selectAll()

    def _on_clipboard_data_changed(self) -> None:
        from src.ui.folder_clipboard_ops import handle_clipboard_data_changed

        handle_clipboard_data_changed(self)

    def cut_selection_to_clipboard(self) -> None:
        """Cuts selected text if a text input has focus, or media files to the clipboard."""
        self._copy_or_cut_selection(is_cut=True)

    def copy_selection_to_clipboard(self) -> None:
        """Copies selected text if a text widget has focus, selected markup item in Markup mode, or media files."""
        self._copy_or_cut_selection(is_cut=False)

    def _copy_or_cut_selection(self, is_cut: bool = False) -> None:
        from src.ui.folder_clipboard_ops import copy_or_cut_selection_to_clipboard

        copy_or_cut_selection_to_clipboard(self, is_cut=is_cut)

    def _on_folder_paste_requested(self, target_folder_id: int, target_folder_path: str) -> None:
        self.paste_from_clipboard(
            target_folder_id=target_folder_id,
            target_folder_path=target_folder_path,
        )

    def paste_from_clipboard(
        self,
        target_folder_id: int | None = None,
        target_folder_path: str | None = None,
    ) -> None:
        from src.ui.folder_clipboard_ops import handle_paste_from_clipboard

        handle_paste_from_clipboard(
            self,
            target_folder_id=target_folder_id,
            target_folder_path=target_folder_path,
        )

    def delete_selection_to_recycle_bin(self) -> int:
        from src.ui.main_window_file_ops import delete_selection_to_recycle_bin
        return delete_selection_to_recycle_bin(self)

    def set_desktop_background_for_media(self, media_id: int) -> bool:
        from src.ui.external_open_helper import set_desktop_background_for_media
        return set_desktop_background_for_media(self, media_id)

    def can_go_to_folder_in_gallery(self, media_id: int | None) -> bool:
        from src.ui.gallery_navigation_helper import can_go_to_folder_in_gallery
        return can_go_to_folder_in_gallery(self, media_id)

    def go_to_folder_in_gallery(self, media_id: int) -> bool:
        from src.ui.gallery_navigation_helper import go_to_folder_in_gallery
        return go_to_folder_in_gallery(self, media_id)

    def open_file_location_for_media(self, media_id: int) -> bool:
        from src.ui.external_open_helper import open_file_location_for_media
        return open_file_location_for_media(self, media_id)

    def open_folder_in_explorer(self, folder_path: str) -> bool:
        from src.ui.external_open_helper import open_folder_in_explorer
        return open_folder_in_explorer(self, folder_path)

    def open_file_properties(self, media_id: int | None = None) -> bool:
        from src.ui.external_open_helper import open_file_properties
        return open_file_properties(self, media_id)

    def open_with_app_for_media(self, media_id: int, app_choice: str = "default") -> bool:
        from src.ui.external_open_helper import open_with_app_for_media
        return open_with_app_for_media(self, media_id, app_choice)

    def rename_selection(self, media_ids: Sequence[int] | None = None) -> None:
        from src.ui.main_window_file_ops import rename_selection
        return rename_selection(self, media_ids)

    def open_resize_dialog(self, media_ids: Sequence[int] | None = None, *, zip_output: bool = False) -> ResizePhotoDialog | None:
        from src.ui.main_window_file_ops import open_resize_dialog
        return open_resize_dialog(self, media_ids, zip_output=zip_output)

    def copy_resized_to_clipboard(self, media_ids: Sequence[int] | None = None, *, in_memory_image: Any = None) -> tuple[int, int] | None:
        """Copy a resized, metadata-stripped copy of a single photo to the clipboard."""
        from src.ui.export_dialog import copy_selection_resized_to_clipboard
        return copy_selection_resized_to_clipboard(self, media_ids, in_memory_image=in_memory_image)

    def run_export_preset(self, preset: Any, file_paths: list[Path] | None = None, *, media_ids: Sequence[int] | None = None) -> None:
        from src.ui.main_window_file_ops import run_export_preset
        return run_export_preset(self, preset, file_paths, media_ids=media_ids)

    def make_copy_of_selection(self, prompt_dialog: bool = True) -> list[Path]:
        from src.ui.main_window_file_ops import make_copy_of_selection
        return make_copy_of_selection(self, prompt_dialog)

    def toggle_right_pane(
        self, mode: Literal["info", "fine_tune"] = "info"
    ) -> None:
        """
        Mutually exclusive toggle for the Right Inspector:
        - mode 'info' (Ctrl+I): Tag & caption / metadata information
        - mode 'fine_tune' (Ctrl+F): Exposure, color, straighten, and detail adjustments
        """
        is_open = not self.right_tag_dock.isHidden()
        if is_open and self.right_tag_dock.current_mode() == mode:
            self.right_tag_dock.hide()
        else:
            self.right_tag_dock.set_mode(mode)
            if mode in ("fine_tune", "depth_light") and self._is_active_lazy_view("_media_viewer"):
                self.media_viewer.hydrate_saved_recipe_if_needed()
            self.right_tag_dock.show()
            self.right_tag_dock.raise_()
            try:
                target_w = 310 if mode in ("fine_tune", "depth_light") else 280
                self.resizeDocks([self.right_tag_dock], [target_w], Qt.Horizontal)
            except Exception:
                pass
            if not getattr(self.right_tag_dock, "_is_video_mode", False):
                if mode == "fine_tune" and hasattr(self.right_tag_dock, "histogram_widget"):
                    self.right_tag_dock.histogram_widget.set_histogram_data(
                        self.media_viewer.current_pil_image
                    )
                elif mode == "depth_light":
                    proxy = getattr(self.media_viewer, "display_proxy_rgb", None)
                    mid = getattr(self.media_viewer, "current_media_id", None)
                    if proxy is not None and mid is not None:
                        from src.imaging.creative_effects import get_depth_and_matte_engine
                        QTimer.singleShot(
                            0,
                            lambda: get_depth_and_matte_engine().get_depth_and_matte(proxy, media_id=mid),
                        )
        is_open = not self.right_tag_dock.isHidden()
        self._sync_tag_pane_buttons(is_open)
        if hasattr(self.ribbon, "btn_edit_tag_caption"):
            self.ribbon.btn_edit_tag_caption.setChecked(is_open)

    def toggle_navigation_pane(self) -> None:
        """Toggles the left navigation pane visibility (Ctrl+N)."""
        self.dispatch_ribbon_action("toggle_nav_pane")

    def toggle_immersive_viewer_mode(self) -> None:
        """Toggles Immersive Viewer Mode (F4): hides/restores all side panes, status bar, QAT and collapses ribbon."""
        if not getattr(self, "_is_immersive_mode", False):
            # Immersive mode (F4) has no markup controls; exit Markup Mode first if active
            mv = getattr(self, "_media_viewer", None)
            if mv is not None and getattr(mv, "is_markup_mode", False):
                mv.set_markup_mode(False)
            # Enter immersive mode: save current visibility states
            self._immersive_saved_state = {
                "left_nav": self.left_nav_dock.isVisible() if hasattr(self, "left_nav_dock") else False,
                "right_tag": self.right_tag_dock.isVisible() if hasattr(self, "right_tag_dock") else False,
                "bottom_dock": self.bottom_dock.isVisible() if hasattr(self, "bottom_dock") else False,
                "status_bar": self.statusBar().isVisible() if self.statusBar() else True,
                "qat": self.ribbon.qat_container.isVisible() if hasattr(self.ribbon, "qat_container") else True,
                "scope_bar": self.scope_bar.isVisible() if hasattr(self, "scope_bar") else False,
                "ribbon_collapsed": (
                    self.ribbon._ribbon_collapsed if hasattr(self.ribbon, "_ribbon_collapsed") else False
                ),
            }
            if hasattr(self, "left_nav_dock"):
                self.left_nav_dock.hide()
            if hasattr(self, "right_tag_dock"):
                self.right_tag_dock.hide()
            if hasattr(self, "bottom_dock"):
                self.bottom_dock.hide()
            if self.statusBar():
                self.statusBar().hide()
            if hasattr(self.ribbon, "set_immersive_mode"):
                self.ribbon.set_immersive_mode(True)
            else:
                if hasattr(self.ribbon, "qat_container"):
                    self.ribbon.qat_container.hide()
                if hasattr(self.ribbon, "set_ribbon_collapsed"):
                    self.ribbon.set_ribbon_collapsed(True)
                if hasattr(self.ribbon, "btn_exit_immersive"):
                    self.ribbon.btn_exit_immersive.show()
            self._is_immersive_mode = True
        else:
            # Restore previous visibility states
            saved = getattr(self, "_immersive_saved_state", {})
            if saved.get("left_nav") and hasattr(self, "left_nav_dock"):
                self.left_nav_dock.show()
                try:
                    self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)
                except Exception:
                    pass
            if saved.get("right_tag") and hasattr(self, "right_tag_dock"):
                self.right_tag_dock.show()
            if saved.get("bottom_dock") and hasattr(self, "bottom_dock"):
                self.bottom_dock.show()
            if saved.get("status_bar", True) and self.statusBar():
                self.statusBar().show()
            if hasattr(self.ribbon, "set_immersive_mode"):
                self.ribbon.set_immersive_mode(False)
                if not saved.get("qat", True) and hasattr(self.ribbon, "qat_container"):
                    self.ribbon.qat_container.hide()
                if hasattr(self.ribbon, "set_ribbon_collapsed"):
                    self.ribbon.set_ribbon_collapsed(bool(saved.get("ribbon_collapsed", False)))
            else:
                if saved.get("qat", True) and hasattr(self.ribbon, "qat_container"):
                    self.ribbon.qat_container.show()
                if not saved.get("ribbon_collapsed", False) and hasattr(self.ribbon, "set_ribbon_collapsed"):
                    self.ribbon.set_ribbon_collapsed(False)
                if hasattr(self.ribbon, "btn_exit_immersive"):
                    self.ribbon.btn_exit_immersive.hide()
            if saved.get("scope_bar") and hasattr(self, "scope_bar"):
                self.scope_bar.show()
            self._is_immersive_mode = False

    def toggle_filmstrip_dock(self) -> None:
        """Toggle visibility of the bottom filmstrip dock in Single Image View."""
        self.dispatch_ribbon_action("toggle_filmstrip_pane")

    def dispatch_ribbon_action(self, action_id: str) -> None:
        from src.ui.ribbon_action_dispatcher import dispatch_ribbon_action

        dispatch_ribbon_action(self, action_id)

    def open_keyboard_shortcuts_dialog(self, initial_tab: int = 0) -> None:
        from src.ui.shortcuts_dialog import KeyboardShortcutsDialog

        try:
            tags = [str(t["full_path"]) for t in self.catalog_repo.get_tag_tree()]
        except Exception:
            tags = []
        dlg = KeyboardShortcutsDialog(
            available_tags=tags,
            is_dark=_is_dark_theme(getattr(self, "current_theme", "wlpg_aero")),
            initial_tab=initial_tab,
            parent=self,
        )
        dlg.exec()

    def _on_quick_tag_hotkey(self, slot: int) -> None:
        if getattr(self, "_active_create_workspace", None) is not None:
            return
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return
        from src.ui.shortcuts_dialog import load_quick_tag_hotkeys

        tag_name = load_quick_tag_hotkeys().get(int(slot))
        if not tag_name:
            self.show_status_message(
                f"Alt+{slot} is not assigned — press F1 to configure Quick-Tag hotkeys.",
                3500,
            )
            return
        qp = getattr(self, "_quick_preview_dialog", None)
        if qp is not None and qp.isVisible() and getattr(qp, "_current_media_id", None) is not None:
            mid = int(qp._current_media_id)
            tid = None
            existing = self.catalog_repo.find_tag_by_leaf_name(tag_name)
            if existing is not None:
                tid = int(existing["id"])
            if tid is None:
                tid = self.catalog_repo.create_tag(tag_name)
            self.catalog_repo.assign_tag([mid], tid)
            self.show_status_message(f"✓ Tagged photo with '{tag_name}' (Alt+{slot})", 3000)
            self._schedule_tag_nav_refresh({"tags", "albums"})
            return
        target_ids = self.get_active_target_ids()
        if target_ids:
            self.on_selection_tag_added(tag_name)

    def _prewarm_semantic_matrix_async(self) -> None:
        from src.ui.main_window_settings_controller import _prewarm_semantic_matrix_async
        return _prewarm_semantic_matrix_async(self)

    def _refresh_subjects_nav_counts(self) -> None:
        from src.ui.main_window_settings_controller import _refresh_subjects_nav_counts
        return _refresh_subjects_nav_counts(self)

    def _ensure_semantic_addon_with_prompt(self) -> bool:
        from src.ui.main_window_settings_controller import _ensure_semantic_addon_with_prompt
        return _ensure_semantic_addon_with_prompt(self)

    def _on_subjects_section_clicked(self) -> None:
        if getattr(self, "semantic_engine", None) is not None and not self.semantic_engine.is_available():
            self._ensure_semantic_addon_with_prompt()
        else:
            self._refresh_subjects_nav_counts()

    def _on_subjects_selected(self, subjects: Sequence[tuple[str, str]]) -> None:
        from src.ui.main_window_settings_controller import _on_subjects_selected
        return _on_subjects_selected(self, subjects)

    def _on_subject_selected(self, subject_key: str, label: str) -> None:
        """Filters gallery by a single AI Subject preset."""
        self._on_subjects_selected([(subject_key, label)])

    def _sync_subjects_menus(self, counts: dict[str, int] | None = None) -> None:
        """Keeps Find -> Subjects and SearchScopeBar Quick Filter Subjects in sync with pinned/custom presets."""
        from src.core.subject_catalog import get_visible_subject_presets
        presets = get_visible_subject_presets()
        if counts is None:
            counts = getattr(self.left_nav_dock, "_subject_counts", {}) or {}
        is_installed = getattr(self, "semantic_engine", None) is not None and self.semantic_engine.is_available()
        active_key = getattr(self.left_nav_dock, "_active_subject_key", None)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "rebuild_find_subjects"):
            self.ribbon.rebuild_find_subjects(presets, counts=counts, active_key=active_key, is_installed=is_installed)
        if hasattr(self, "scope_bar") and hasattr(self.scope_bar, "set_quick_subjects"):
            has_data = is_installed or (getattr(self, "semantic_repo", None) is not None and self.semantic_repo.count_indexed() > 0)
            self.scope_bar.set_quick_subjects(presets if has_data else [], counts=counts)

    def open_customize_subjects_dialog(self) -> None:
        from src.ui.main_window_settings_controller import open_customize_subjects_dialog
        return open_customize_subjects_dialog(self)

    def open_print_dialog(self) -> None:
        from src.ui.main_window_file_ops import open_print_dialog
        return open_print_dialog(self)

    def _get_selected_photo_paths_and_details(self, media_ids: Sequence[int] | None = None) -> tuple[list[Path], list[dict[str, Any]]]:
        from src.ui.main_window_file_ops import _get_selected_photo_paths_and_details
        return _get_selected_photo_paths_and_details(self, media_ids)

    def _is_path_in_library(self, folder_path: Path) -> bool:
        """Checks whether folder_path is an existing library folder or within one (pure string check, zero disk I/O)."""
        try:
            target_norm = os.path.normcase(os.path.normpath(str(folder_path))).rstrip("\\/")
            sep = os.sep
            for f in self.catalog_repo.get_folders():
                f_norm = os.path.normcase(os.path.normpath(str(f["path"]))).rstrip("\\/")
                if target_norm == f_norm or target_norm.startswith(f_norm + sep):
                    return True
        except Exception:
            pass
        return False

    def _on_creation_saved(self, out_file: Path, tool_name: str) -> None:
        """
        Processes a newly created media file.
        If saved within a gallery library folder, scans it so it appears in the gallery and selects it.
        If saved to an external location (e.g. Desktop, Downloads), does NOT add the external folder to library.
        """
        if self._is_path_in_library(out_file.parent):
            self.scan_folder(out_file.parent, include_subfolders=False)
            self.rebuild_and_run_query()
            self._select_file_in_grid(out_file)
            self.show_status_message(f"✓ Created {tool_name}: {out_file.name}", 4000)
        else:
            self.show_status_message(f"✓ Saved {tool_name} to: {out_file.name}", 4000)

    def _on_filmstrip_media_selected(self, media_id: int) -> None:
        if getattr(self, "_active_create_workspace", None) is not None:
            return
        if self._is_active_lazy_view("_media_viewer"):
            cur_id = getattr(self.media_viewer, "current_media_id", None)
            if cur_id is not None and int(cur_id) == int(media_id):
                return
            if self.media_viewer.has_unsaved_adjustments():
                if not self.media_viewer.prompt_save_changes_if_needed("navigate"):
                    self.bottom_dock.set_active_media_id(cur_id)
                    return
            self.open_single_viewer(int(media_id))

    def _on_bottom_dock_close_requested(self) -> None:
        if getattr(self, "_active_create_workspace", None) is not None:
            self.bottom_dock.hide()
            return
        self._filmstrip_viewer_enabled = False
        self.bottom_dock.hide()
        if hasattr(self.ribbon, "btn_toggle_filmstrip"):
            self.ribbon.btn_toggle_filmstrip.blockSignals(True)
            self.ribbon.btn_toggle_filmstrip.setChecked(False)
            self.ribbon.btn_toggle_filmstrip.blockSignals(False)
        if hasattr(self, "btn_status_filmstrip"):
            self.btn_status_filmstrip.blockSignals(True)
            self.btn_status_filmstrip.setChecked(False)
            self.btn_status_filmstrip.blockSignals(False)

    def _sync_create_ws_ribbon_states(self) -> None:
        ws = getattr(self, "_active_create_workspace", None)
        if ws is None:
            return
        if hasattr(self.ribbon, "sync_create_studio_action_states"):
            self.ribbon.sync_create_studio_action_states(ws.ribbon_action_states())

    def open_create_workspace(self, workspace: Any) -> None:
        """Mount a Create Studio workspace inside MainWindow with contextual ribbon and panes."""
        if getattr(self, "_active_create_workspace", None) is not None:
            if not self.close_create_workspace():
                workspace.deleteLater()
                return

        cur_widget = self.central_stack.currentWidget()
        self._create_ws_snapshot = {
            "central_widget": cur_widget,
            "ribbon_tab": self.ribbon.tab_widget.currentWidget(),
            "nav_visible": not self.left_nav_dock.isHidden(),
            "tag_visible": not self.right_tag_dock.isHidden(),
            "tag_mode": self.right_tag_dock.current_mode(),
            "bottom_visible": not self.bottom_dock.isHidden() if hasattr(self, "bottom_dock") else False,
            "window_title": self.windowTitle(),
            "was_viewer": self._is_active_lazy_view("_media_viewer"),
            "zoom_slider_val": self.slider_status_zoom.value() if hasattr(self, "slider_status_zoom") else 150,
        }

        self._active_create_workspace = workspace
        workspace.apply_theme_mode(getattr(self, "current_theme", "wlpg_aero"))

        canvas_w = workspace.canvas_widget()
        if self.central_stack.indexOf(canvas_w) < 0:
            self.central_stack.addWidget(canvas_w)
        self.central_stack.setCurrentWidget(canvas_w)

        self.left_nav_dock.hide()
        if hasattr(self, "scope_bar") and self.scope_bar is not None:
            self.scope_bar.hide()
        for btn in (
            getattr(self, "btn_status_prev", None),
            getattr(self, "btn_status_next", None),
            getattr(self, "btn_status_filmstrip", None),
        ):
            if btn is not None:
                btn.setVisible(False)
        has_canvas_zoom = getattr(workspace, "workspace_id", "") not in ("photo_movie", "cinematic", "year_in_review", "web_gallery")
        if hasattr(self, "btn_status_fit") and self.btn_status_fit is not None:
            self.btn_status_fit.setVisible(has_canvas_zoom)
        if has_canvas_zoom and hasattr(workspace, "zoom_state_changed"):
            workspace.zoom_state_changed.connect(self._sync_status_zoom_from_create_workspace)
            self._sync_status_zoom_from_create_workspace(1.0, getattr(workspace, "_is_fit_mode", True))

        inspector_w = workspace.inspector_widget()
        if inspector_w is not None:
            self.right_tag_dock.set_custom_inspector(inspector_w, workspace.display_title)
            self.right_tag_dock.show()
            try:
                self.resizeDocks([self.right_tag_dock], [310], Qt.Horizontal)
            except Exception:
                pass
        else:
            self.right_tag_dock.clear_custom_inspector()
            self.right_tag_dock.hide()

        tray_w = workspace.bottom_tray_widget()
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
            if tray_w is not None:
                self.bottom_dock.set_tray_widget(tray_w, workspace.tray_title())
                self.bottom_dock.show()
            else:
                self.bottom_dock.clear_tray_widget()
                self.bottom_dock.hide()

        self.ribbon.configure_create_studio_tab(
            workspace.display_title,
            workspace.ribbon_actions(),
            include_save=bool(getattr(workspace, "include_default_save_button", True)),
            cancel_label=str(getattr(workspace, "close_button_label", "Cancel")),
        )
        self.ribbon.set_active_mode("create_studio")
        self._sync_create_ws_ribbon_states()

        workspace.saved.connect(lambda p: self.close_create_workspace(force=True, saved_path=p))
        workspace.cancelled.connect(self.close_create_workspace)
        workspace.status_message.connect(self.show_status_message)
        workspace.ribbon_state_changed.connect(self._sync_create_ws_ribbon_states)
        workspace.undo_redo_state_changed.connect(lambda _u, _r: self._update_undo_redo_enabled())

        title = f"{workspace.display_title} - Essentials Photo Gallery"
        self.setWindowTitle(title)
        self._update_undo_redo_enabled()
        canvas_w.setFocus()

    def close_create_workspace(self, *, force: bool = False, saved_path: Path | None = None) -> bool:
        """Close the active Create Studio workspace, prompting if unsaved and restoring prior state."""
        ws = getattr(self, "_active_create_workspace", None)
        if ws is None:
            return True

        effective_saved = saved_path if saved_path is not None else getattr(ws, "saved_file_path", None)
        if not force and effective_saved is None and ws.has_unsaved_changes():
            res = QMessageBox.question(
                self,
                ws.display_title,
                f"Save changes before leaving {ws.display_title}?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if res == QMessageBox.StandardButton.Cancel:
                return False
            if res == QMessageBox.StandardButton.Save:
                out = ws.save_result()
                if self._active_create_workspace is not ws:
                    return True
                if out is None:
                    return False
                effective_saved = out

        tool_label = getattr(ws, "tool_save_label", "creation")
        snap = self._create_ws_snapshot or {}

        try:
            ws.cleanup()
        except Exception:
            pass

        self._active_create_workspace = None
        self._create_ws_snapshot = None

        self.right_tag_dock.clear_custom_inspector()
        if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
            self.bottom_dock.clear_tray_widget()
            self.bottom_dock.hide()

        canvas_w = ws.canvas_widget()
        if self.central_stack.indexOf(canvas_w) >= 0:
            self.central_stack.removeWidget(canvas_w)
        ws.deleteLater()

        was_viewer = bool(snap.get("was_viewer", False))
        target_central = snap.get("central_widget")
        if target_central is not None and self.central_stack.indexOf(target_central) >= 0:
            self.central_stack.setCurrentWidget(target_central)
        else:
            self.central_stack.setCurrentWidget(self.grid_view)
            was_viewer = False

        if was_viewer:
            self.ribbon.set_active_mode("viewer")
            self.right_tag_dock.set_view_mode("viewer")
            for btn in (
                getattr(self, "btn_status_prev", None),
                getattr(self, "btn_status_next", None),
                getattr(self, "btn_status_filmstrip", None),
                getattr(self, "btn_status_fit", None),
            ):
                if btn is not None:
                    btn.setVisible(True)
            self._update_status_zoom_toggle_button()
            if hasattr(self, "bottom_dock") and self.bottom_dock is not None:
                self.bottom_dock.refresh_items()
                self.bottom_dock.set_filmstrip_mode()
                self.bottom_dock.set_active_media_id(getattr(self.media_viewer, "current_media_id", None))
                show_fs = bool(getattr(self, "_filmstrip_viewer_enabled", False) and snap.get("bottom_visible", False))
                self.bottom_dock.setVisible(show_fs)
                if hasattr(self.ribbon, "btn_toggle_filmstrip"):
                    self.ribbon.btn_toggle_filmstrip.blockSignals(True)
                    self.ribbon.btn_toggle_filmstrip.setChecked(show_fs)
                    self.ribbon.btn_toggle_filmstrip.blockSignals(False)
                if hasattr(self, "btn_status_filmstrip"):
                    self.btn_status_filmstrip.blockSignals(True)
                    self.btn_status_filmstrip.setChecked(show_fs)
                    self.btn_status_filmstrip.blockSignals(False)
        else:
            self.ribbon.set_active_mode("grid")
            self.right_tag_dock.set_view_mode("grid")
            if hasattr(self, "btn_status_fit") and self.btn_status_fit is not None:
                self.btn_status_fit.setVisible(False)
            if getattr(self, "_image_basket_ctrl", None) is not None:
                self._image_basket_ctrl.sync_visibility_for_current_view()
            prev_z = snap.get("zoom_slider_val")
            if prev_z is not None and hasattr(self, "slider_status_zoom"):
                self.slider_status_zoom.blockSignals(True)
                self.slider_status_zoom.setValue(int(prev_z))
                self.slider_status_zoom.blockSignals(False)
            try:
                self._update_scope_bar_visibility()
            except Exception:
                pass

        prev_tab = snap.get("ribbon_tab")
        if prev_tab is not None and prev_tab is not getattr(self.ribbon, "tab_create_studio", None):
            idx = self.ribbon.tab_widget.indexOf(prev_tab)
            if idx >= 0 and self.ribbon.tab_widget.tabBar().isTabVisible(idx):
                self.ribbon.tab_widget.setCurrentWidget(prev_tab)
        if self.ribbon.tab_widget.currentWidget() is getattr(self.ribbon, "tab_create_studio", None):
            fallback_tab = self.ribbon.tab_edit if was_viewer else self.ribbon.tab_home
            self.ribbon.tab_widget.setCurrentWidget(fallback_tab)
        self.ribbon.tab_widget.tabBar().updateGeometry()
        self.ribbon.tab_widget.updateGeometry()
        self.ribbon.tab_widget.tabBar().update()

        nav_vis = bool(snap.get("nav_visible", not was_viewer))
        self.left_nav_dock.setVisible(nav_vis)
        if nav_vis:
            self.left_nav_dock.show()
            try:
                self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)
            except Exception:
                pass
        if hasattr(self.ribbon, "btn_toggle_nav_pane"):
            self.ribbon.btn_toggle_nav_pane.blockSignals(True)
            self.ribbon.btn_toggle_nav_pane.setChecked(nav_vis)
            self.ribbon.btn_toggle_nav_pane.blockSignals(False)

        prev_mode = str(snap.get("tag_mode", "info") or "info")
        if prev_mode not in ("info", "fine_tune", "depth_light"):
            prev_mode = "info"
        self.right_tag_dock.set_mode(prev_mode)
        tag_vis = bool(snap.get("tag_visible", True))
        self.right_tag_dock.setVisible(tag_vis)
        if tag_vis:
            self.right_tag_dock.show()
            try:
                self.resizeDocks([self.right_tag_dock], [310], Qt.Horizontal)
            except Exception:
                pass
        if hasattr(self.ribbon, "btn_toggle_tag_pane"):
            self.ribbon.btn_toggle_tag_pane.blockSignals(True)
            self.ribbon.btn_toggle_tag_pane.setChecked(tag_vis)
            self.ribbon.btn_toggle_tag_pane.blockSignals(False)

        restored_title = str(snap.get("window_title") or "Essentials Photo Gallery")
        self.setWindowTitle(restored_title)
        self._update_undo_redo_enabled()
        self._update_status_grid_button()

        if effective_saved is not None:
            self._on_creation_saved(Path(effective_saved), tool_label)
        return True

    def open_panorama_dialog(self, media_ids: Sequence[int] | None = None) -> None:
        """Launches the integrated Microsoft ICE-Style Panorama Stitcher Workspace."""
        from src.ui.create_studio.panorama_workspace import PanoramaWorkspace

        paths, _ = self._get_selected_photo_paths_and_details(media_ids=media_ids)
        if len(paths) < 2:
            QMessageBox.information(
                self,
                "Panorama",
                "Please select 2 or more overlapping photos to stitch a panorama.",
            )
            return

        ws = PanoramaWorkspace(paths, self)
        self.open_create_workspace(ws)

    def open_collage_dialog(self, media_ids: Sequence[int] | None = None) -> None:
        """Launches the integrated Interactive Collage & 'Then & Now' Workspace."""
        from src.ui.create_studio.collage_workspace import CollageWorkspace

        _, details = self._get_selected_photo_paths_and_details(media_ids=media_ids)
        if not details:
            QMessageBox.information(
                self,
                "Collage",
                "Please select 1 to 30 photos to generate a collage.",
            )
            return

        if len(details) > 30:
            total_sel = len(details)
            details = details[:30]
            self.show_status_message(
                f"Collage capped at 30 photos (using first 30 of {total_sel} selected).",
                4500,
            )

        ws = CollageWorkspace(details, self)
        self.open_create_workspace(ws)

    def open_photo_fuse_dialog(self, media_ids: Sequence[int] | None = None) -> None:
        """Launches the integrated Photo Fuse Best-Face Group Shot Workspace."""
        from src.ui.create_studio.photo_fuse_workspace import PhotoFuseWorkspace

        paths, _ = self._get_selected_photo_paths_and_details(media_ids=media_ids)
        if len(paths) < 2:
            QMessageBox.information(
                self,
                "Photo Fuse",
                "Please select 2 to 6 burst group photos to fuse faces.",
            )
            return

        ws = PhotoFuseWorkspace(paths, self)
        self.open_create_workspace(ws)

    def _on_viewer_can_undo_changed(self, can: bool) -> None:
        try:
            import shiboken6
            if hasattr(self, "ribbon") and shiboken6.isValid(self.ribbon) and hasattr(self.ribbon, "btn_mk_undo"):
                btn = self.ribbon.btn_mk_undo
                if shiboken6.isValid(btn):
                    btn.setEnabled(bool(can))
        except Exception:
            pass

    def _run_markup_ribbon_action(self, fn: Any) -> None:
        if getattr(self, "_syncing_markup_ribbon", False):
            return
        self._syncing_markup_ribbon = True
        try:
            fn()
        finally:
            self._syncing_markup_ribbon = False

    def _sync_ribbon_markup_from_viewer(self) -> None:
        if getattr(self, "_syncing_markup_ribbon", False):
            return
        if getattr(self, "_media_viewer", None) is None or not hasattr(self, "ribbon"):
            return
        mk_tb = getattr(self.media_viewer, "markup_toolbar", None)
        if mk_tb is None or not hasattr(self.ribbon, "sync_markup_state"):
            return
        self._syncing_markup_ribbon = True
        try:
            self.ribbon.sync_markup_state(
                active_tool=getattr(mk_tb, "active_tool", "pen"),
                active_shape=getattr(mk_tb, "active_shape", "rect"),
                active_sticker=getattr(mk_tb, "active_sticker", "smiley"),
                stroke_width=getattr(mk_tb, "stroke_width", 16),
                primary_color=getattr(mk_tb, "current_color", None),
                secondary_color=getattr(mk_tb, "secondary_color", None),
                font_family=getattr(mk_tb, "font_family", "Segoe UI"),
                is_bold=getattr(mk_tb, "is_text_bold", True),
                is_italic=getattr(mk_tb, "is_text_italic", False),
                text_style=getattr(mk_tb, "text_style", "pill"),
                text_align=getattr(mk_tb, "text_align", "left"),
                opacity=getattr(mk_tb, "opacity", 1.0),
                bg_opacity=getattr(mk_tb, "bg_opacity", 0.85),
                shape_filled=getattr(mk_tb, "shape_filled", False),
                line_style=getattr(mk_tb, "line_style", "arrow"),
                obscure_mode=getattr(mk_tb, "obscure_mode", "brush"),
                obscure_strength=getattr(mk_tb, "obscure_strength", 55),
                magnifier_zoom=getattr(mk_tb, "magnifier_zoom", 2.5),
                can_undo=self.media_viewer.undo_stack.canUndo() if hasattr(self.media_viewer, "undo_stack") else False,
            )
        finally:
            self._syncing_markup_ribbon = False

    def _on_ribbon_crop_ai_expand_toggled(self, checked: bool) -> None:
        mv = getattr(self, "_media_viewer", None)
        if mv is None:
            return
        if hasattr(mv, "btn_crop_ai_expand"):
            mv.btn_crop_ai_expand.blockSignals(True)
            mv.btn_crop_ai_expand.setChecked(bool(checked))
            mv.btn_crop_ai_expand.blockSignals(False)
        mv._on_crop_ai_expand_toggled(bool(checked))
        self._sync_ribbon_crop_from_viewer()

    def _sync_ribbon_crop_from_viewer(self) -> None:
        if getattr(self, "_media_viewer", None) is None or not hasattr(self, "ribbon"):
            return
        if not hasattr(self.ribbon, "sync_crop_state"):
            return
        state = self.media_viewer.get_crop_ribbon_state()
        self.ribbon.sync_crop_state(**state)

    def _on_viewer_crop_mode_changed(self, enabled: bool) -> None:
        if enabled:
            if getattr(self, "_is_immersive_mode", False):
                self.media_viewer.set_crop_mode(False)
                return
            self._sync_ribbon_crop_from_viewer()
            self.ribbon.set_active_mode("crop")
        else:
            tab_crop = getattr(self.ribbon, "tab_crop", None) if hasattr(self, "ribbon") else None
            idx_c = self.ribbon.tab_widget.indexOf(tab_crop) if tab_crop is not None else -1
            if idx_c >= 0 and self.ribbon.tab_widget.tabBar().isTabVisible(idx_c):
                if self._is_active_lazy_view("_media_viewer"):
                    self.ribbon.set_active_mode("viewer")

    def _on_viewer_markup_mode_changed(self, enabled: bool) -> None:
        if enabled:
            if getattr(self, "_is_immersive_mode", False):
                self.media_viewer.set_markup_mode(False)
                return
            self._sync_ribbon_markup_from_viewer()
            self.ribbon.set_active_mode("markup")
        else:
            tab_markup = getattr(self.ribbon, "tab_markup", None) if hasattr(self, "ribbon") else None
            idx_mk = self.ribbon.tab_widget.indexOf(tab_markup) if tab_markup is not None else -1
            if (
                hasattr(self, "central_stack")
                and getattr(self, "_media_viewer", None) is not None
                and self.central_stack.currentWidget() == self._media_viewer
                and idx_mk >= 0
                and self.ribbon.tab_widget.tabBar().isTabVisible(idx_mk)
            ):
                self.ribbon.set_active_mode("viewer")

    def toggle_markup_mode(self) -> None:
        """Toggles the Quick Markup, Callouts & Privacy Redaction tool in the viewer."""
        if getattr(self, "_is_immersive_mode", False):
            return
        if self._is_active_lazy_view("_media_viewer") and getattr(self.media_viewer, "current_is_video", False):
            return
        if not self._is_active_lazy_view("_media_viewer"):
            sel = self.grid_view.selected_media_ids() or list(self._selected_ids)
            if sel:
                self.open_single_viewer(sel[0])
            else:
                return

        new_state = not getattr(self.media_viewer, "is_markup_mode", False)
        self.media_viewer.set_markup_mode(new_state)

    def _get_single_selected_photo_and_bgr(self) -> tuple[Path | None, Any | None]:
        """Helper returning (file_path, image_bgr) for the active photo."""
        import cv2
        paths, details = self._get_selected_photo_paths_and_details()
        if not paths and not details:
            return None, None

        p = paths[0] if paths else None
        bgr = None
        if details and "image_bgr" in details[0] and details[0]["image_bgr"] is not None:
            bgr = details[0]["image_bgr"]
        elif p and p.is_file():
            bgr = cv2.imread(str(p))

        return p, bgr

    def open_color_pop_dialog(self) -> None:
        """Launches the integrated Colour Pop Workspace."""
        from src.ui.create_studio.colour_pop_workspace import ColourPopWorkspace

        p, bgr = self._get_single_selected_photo_and_bgr()
        if bgr is None:
            has_video = False
            if self._is_active_lazy_view("_media_viewer") and getattr(self.media_viewer, "current_is_video", False):
                has_video = True
            else:
                sel_ids = list(self.grid_view.selected_media_ids() or self._selected_ids or [])
                if not sel_ids and getattr(self.grid_view, "_last_selected_id", None):
                    sel_ids = [int(self.grid_view._last_selected_id)]
                for mid in sel_ids:
                    try:
                        det = self.catalog_repo.get_media_detail(int(mid))
                        if det and bool(det.get("is_video")):
                            has_video = True
                            break
                    except Exception:
                        pass
            if has_video:
                QMessageBox.information(
                    self,
                    "Colour Pop",
                    "Colour Pop is only available for photos and cannot be applied to video files.\n\nPlease select a photo.",
                )
            else:
                QMessageBox.information(self, "Colour Pop", "Please select a photo to apply Colour Pop.")
            return

        ws = ColourPopWorkspace(bgr, p, self)
        self.open_create_workspace(ws)

    def open_portrait_bokeh_dialog(self) -> None:
        """Opens photo in single image viewer with Depth & light panel active."""
        if not self._is_active_lazy_view("_media_viewer"):
            sel = self.grid_view.selected_media_ids() or list(self._selected_ids)
            if sel:
                self.open_single_viewer(sel[0])
            else:
                QMessageBox.information(self, "Depth & light", "Please select a photo to adjust Depth & light.")
                return
        self.toggle_right_pane("depth_light")

    def open_photo_movie_dialog(self, media_ids: Sequence[int] | None = None) -> None:
        """Launches the integrated Photo Movie / Motion Reel Workspace."""
        from src.ui.create_studio.photo_movie_workspace import PhotoMovieWorkspace

        paths, details = self._get_selected_photo_paths_and_details(media_ids=media_ids)
        clip_items: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        for idx, d in enumerate(details):
            if bool(d.get("is_video")):
                continue
            fp_raw = d.get("file_path") or (paths[idx] if idx < len(paths) else None)
            fp_str = str(fp_raw) if fp_raw else ""
            if fp_str and fp_str in seen_paths:
                continue
            if fp_str:
                seen_paths.add(fp_str)
            clip_items.append(
                {
                    "file_path": fp_str or None,
                    "image_bgr": d.get("image_bgr"),
                    "date_taken": d.get("date_taken") or "",
                    "location_name": d.get("location_name") or "",
                    "caption": d.get("caption") or "",
                }
            )
        if not clip_items:
            for p in paths:
                if p is not None and p.is_file():
                    clip_items.append({"file_path": str(p)})

        if not clip_items:
            QMessageBox.information(
                self,
                "Photo Movie",
                "Please select one or more photos to create a Photo Movie.",
            )
            return

        ws = PhotoMovieWorkspace(clip_items, parent=self)
        self.open_create_workspace(ws)

    def _select_file_in_grid(self, file_path: Path) -> None:
        try:
            mid = self.catalog_repo.get_media_id_by_file_path(file_path)
            if mid is not None:
                self.grid_view.select_media_id(mid)
        except Exception:
            pass


    def _open_settings_dialog(self, initial_tab: str | None = None) -> None:
        from src.ui.main_window_settings_controller import _open_settings_dialog
        return _open_settings_dialog(self, initial_tab)

    def _handle_rescan_ocr_request(self) -> None:
        """Guard Options Re-scan All OCR so scan flags are only reset when an OCR engine is ready."""
        from src.core.ocr_engine import has_configured_ocr_engine
        from src.ui.dialogs import prompt_and_download_rapidocr_addon

        if not has_configured_ocr_engine():
            if not prompt_and_download_rapidocr_addon(self, engine=self.engine):
                return
        queued = self.catalog_repo.reset_ocr_scan_flags()
        self._media_meta_lookup.clear()
        self.statusBar().showMessage(
            f"Queued {queued:,} photo(s) for background OCR re-scan.", 5000
        )
        self._start_ocr_worker()

    def _get_included_root_folder_paths(self) -> list[str]:
        """Returns top-level included watched folder paths from the catalog."""
        try:
            rows = self.catalog_repo.get_all_folders_with_policies()
            return [
                str(r.get("path") or "")
                for r in rows
                if r.get("path") and r.get("parent_id") is None and not bool(r.get("is_excluded", False))
            ]
        except Exception:
            return []

    def _maybe_show_first_run_setup_wizard(self) -> None:
        """Shows the 3-step setup wizard automatically on genuine first launch."""
        if self._is_shutting_down or "PYTEST_CURRENT_TEST" in os.environ:
            return
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        if bool(settings.value("first_run_setup_completed", False, type=bool)):
            return
        # Don't nag upgrading users who already have folders in their catalog
        if self._get_included_root_folder_paths():
            settings.setValue("first_run_setup_completed", True)
            return
        self.open_first_run_setup_wizard(force=False)

    def open_first_run_setup_wizard(self, force: bool = True, *, is_rerun: bool = False) -> bool:
        from src.ui.main_window_settings_controller import open_first_run_setup_wizard
        return open_first_run_setup_wizard(self, force, is_rerun=is_rerun)

    def _download_face_models_in_background(self) -> None:
        """Downloads InsightFace buffalo_l models asynchronously and starts face scanning when ready."""
        self.start_background_addon_download("face", force_reinstall=False)

    def perform_fresh_start_reset(self) -> None:
        from src.ui.main_window_settings_controller import perform_fresh_start_reset
        return perform_fresh_start_reset(self)

    def _open_about_dialog(self) -> None:
        from src.ui.dialogs import AboutDialog
        dlg = AboutDialog(self)
        dlg.exec()

    def toggle_pause_write_back(self, paused: bool | None = None) -> None:
        from src.ui.main_window_settings_controller import toggle_pause_write_back
        return toggle_pause_write_back(self, paused)

    def copy_subject_for_media(self, media_id: int) -> None:
        """Open single viewer if needed and copy the foreground subject cutout to clipboard."""
        if getattr(self.media_viewer, "current_media_id", None) != int(media_id):
            self.open_single_viewer(int(media_id))
        self.media_viewer.copy_subject_to_clipboard()

    def remove_background_for_media(self, media_id: int) -> None:
        """Open single viewer if needed and save a background-removed cutout copy."""
        if getattr(self.media_viewer, "current_media_id", None) != int(media_id):
            self.open_single_viewer(int(media_id))
        self.media_viewer.remove_background_cutout()

    def open_tag_hierarchy_dialog(self) -> None:
        """Opens the 'All of your tags' dialog with drag-and-drop hierarchy organization."""
        from src.ui.tag_hierarchy_dialog import TagHierarchyDialog
        dlg = TagHierarchyDialog(self, repo=self.catalog_repo)
        tags = self.catalog_repo.get_tag_tree()
        dlg.populate(tags)
        dlg.tag_hierarchy_changed.connect(self.refresh_navigation_and_autocomplete)
        dlg.tags_added.connect(self._on_hierarchy_tags_selected)
        dlg.exec()

    def _on_right_pane_interacted(self) -> None:
        """Closes any open face-tag popup/box on the viewer when the user clicks in the right pane."""
        mv = getattr(self, "_media_viewer", None)
        if mv is None:
            return
        if getattr(mv, "is_face_tag_mode", False) or (
            hasattr(mv, "_tag_someone_popup") and mv._tag_someone_popup.isVisible()
        ):
            mv.stop_face_tagging_mode()
        if hasattr(mv, "_inline_name_popup") and mv._inline_name_popup.isVisible():
            mv._inline_name_popup.hide()

    def open_duplicate_finder(self) -> None:
        """Opens the modern integrated duplicate & burst finder view."""
        self.show_duplicate_finder_view()

    def _stop_similar_search(self) -> None:
        """Cancel any active background Find Similar indexing while preserving matches already found."""
        eng = getattr(self, "_similar_search_engine", None)
        if eng is not None:
            try:
                eng.cancel()
            except Exception:
                pass
        if hasattr(self, "scope_bar") and hasattr(self.scope_bar, "set_similar_scan_progress"):
            self.scope_bar.set_similar_scan_progress(False)

    def open_find_similar_for_media(self, media_id: int, similarity_threshold: float = 0.81) -> None:
        from src.ui.main_window_settings_controller import open_find_similar_for_media
        return open_find_similar_for_media(self, media_id, similarity_threshold)

    def _on_similar_threshold_changed(self, pct: int) -> None:
        from src.ui.main_window_settings_controller import _on_similar_threshold_changed
        return _on_similar_threshold_changed(self, pct)

    def show_duplicate_finder_view(self) -> None:
        from src.ui.secondary_view_factory import show_duplicate_finder_view
        return show_duplicate_finder_view(self)

    def _on_duplicates_scan_state_changed(self, scanning: bool) -> None:
        self._dup_scanning = bool(scanning)
        marked = getattr(self, "_dup_marked_count", 0)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "update_duplicates_state"):
            self.ribbon.update_duplicates_state(scanning=self._dup_scanning, marked_count=marked)
        self._update_status_counts()

    def _on_duplicates_summary_state_changed(self, marked_count: int) -> None:
        self._dup_marked_count = int(marked_count)
        scanning = getattr(self, "_dup_scanning", False)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "update_duplicates_state"):
            self.ribbon.update_duplicates_state(scanning=scanning, marked_count=self._dup_marked_count)
        self._update_status_counts()

    def _on_duplicates_cleaned(self, count: int, freed_bytes: int) -> None:
        self.rebuild_and_run_query()
        self.refresh_navigation_and_autocomplete()
        s = float(freed_bytes)
        sz_str = f"{s / (1024 ** 2):.1f} MB" if s >= 1024 ** 2 else f"{s / 1024:.0f} KB"
        self.statusBar().showMessage(f"Cleaned {count} duplicate photos (freed {sz_str})", 6000)

    def clean_up_orphan_tags(self) -> None:
        from src.ui.main_window_settings_controller import clean_up_orphan_tags
        return clean_up_orphan_tags(self)

    def restore_last_tag_cleanup(self) -> None:
        from src.ui.main_window_settings_controller import restore_last_tag_cleanup
        return restore_last_tag_cleanup(self)

    def _on_hierarchy_tags_selected(self, tag_ids: list[int]) -> None:
        if hasattr(self, "left_nav_dock") and self.left_nav_dock is not None:
            for tid in tag_ids:
                self.left_nav_dock.set_tag_filter_state(tid, "include")
        else:
            self._active_tag_ids = list(set(getattr(self, "_active_tag_ids", [])) | set(tag_ids))
            self.rebuild_and_run_query()

    def backup_catalog_dialog(self) -> None:
        """Prompts the user to save an online backup snapshot of catalog.db."""
        import datetime
        default_name = f"catalog_backup_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        dest_path, _ = QFileDialog.getSaveFileName(
            self,
            "Backup Catalog Database",
            str(Path.home() / "Documents" / default_name),
            "SQLite Database (*.db);;All Files (*)",
        )
        if not dest_path:
            return
        try:
            self.engine.backup_catalog(dest_path)
            self.statusBar().showMessage(f"✓ Catalog backed up successfully to {Path(dest_path).name}", 5000)
        except Exception as e:
            QMessageBox.critical(self, "Backup Error", f"Failed to create database backup:\n{e}")

    def _maybe_run_scheduled_catalog_backup(self) -> None:
        from src.ui.main_window_workers_controller import _maybe_run_scheduled_catalog_backup
        return _maybe_run_scheduled_catalog_backup(self)

    def toggle_pause_all_workers(self) -> None:
        from src.ui.main_window_workers_controller import toggle_pause_all_workers
        return toggle_pause_all_workers(self)

    def _apply_worker_pause_btn_style(self, *, paused: bool) -> None:
        from src.ui.main_window_workers_controller import _apply_worker_pause_btn_style
        return _apply_worker_pause_btn_style(self, paused=paused)

    def _update_worker_monitor(self, *, refresh_dirty: bool = False) -> None:
        from src.ui.main_window_workers_controller import _update_worker_monitor
        return _update_worker_monitor(self, refresh_dirty=refresh_dirty)

    def _build_worker_details_menu(self) -> tuple[QMenu, dict[str, QAction]]:
        from src.ui.main_window_workers_controller import _build_worker_details_menu
        return _build_worker_details_menu(self)

    def _show_worker_details_menu(self, event: Any = None) -> None:
        """Presents a clean detailed popup menu of background queues and worker statuses."""
        menu, _ = self._build_worker_details_menu()
        pos = self.lbl_worker_monitor.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4))
        menu.exec(pos)

    def show_status_message(self, message: str = "", timeout_ms: int = 4000) -> None:
        """Displays transient notifications in lbl_sync_status without hiding item counts or worker controls."""
        if hasattr(self, "lbl_sync_status"):
            seq = getattr(self, "_status_msg_seq", 0) + 1
            self._status_msg_seq = seq
            self.lbl_sync_status.setText(message)
            if hasattr(self, "sep_status_msg"):
                self.sep_status_msg.setVisible(bool(message and message.strip()))
            if timeout_ms > 0 and message:
                QTimer.singleShot(
                    timeout_ms,
                    lambda s=seq: self.show_status_message("", 0) if getattr(self, "_status_msg_seq", 0) == s else None,
                )

    def _update_revert_button_state(self) -> None:
        """Enables or disables 'Revert to original' ribbon button based on active viewer or selected grid items."""
        if not hasattr(self, "ribbon"):
            return
        mv = getattr(self, "_media_viewer", None)
        if mv is not None and self.central_stack.currentWidget() == mv:
            if not getattr(self.media_viewer, "current_is_video", False):
                for attr in ("btn_edit_copy", "btn_edit_paste", "btn_edit_rot_l", "btn_edit_rot_r", "btn_edit_del"):
                    b = getattr(self.ribbon, attr, None)
                    if b is not None:
                        b.setEnabled(True)
                for grp_attr in ("grp_edit_properties", "grp_edit_adjust", "grp_edit_effects"):
                    g = getattr(self.ribbon, grp_attr, None)
                    if g is not None:
                        g.setEnabled(True)
                for tw_attr in ("grp_edit_adjust", "effects_gallery"):
                    tw = getattr(self.ribbon, tw_attr, None)
                    if tw is not None:
                        tw.setGraphicsEffect(None)
            if getattr(self.media_viewer, "current_is_video", False):
                self.ribbon.set_revert_enabled(False)
                self.ribbon.set_save_enabled(False)
                self.ribbon.set_save_copy_enabled(False)
                if hasattr(self.ribbon, "set_copy_edits_enabled"):
                    self.ribbon.set_copy_edits_enabled(False)
                return
            can_revert = False
            if self.media_viewer.current_file_path is not None:
                from src.ui.viewer_save_helper import _resolve_viewer_backup
                bpath, _ = _resolve_viewer_backup(self.media_viewer)
                if bpath is not None and bpath.exists():
                    can_revert = True
            rec = getattr(self.media_viewer, "current_recipe", None)
            has_recipe_edits = (rec is not None and not rec.is_default())
            has_unsaved = self.media_viewer.has_unsaved_adjustments()
            if not can_revert:
                can_revert = has_unsaved
            self.ribbon.set_revert_enabled(can_revert)
            self.ribbon.set_save_enabled(has_unsaved)
            if hasattr(self.ribbon, "set_copy_edits_enabled"):
                from src.imaging.opencv_engine import describe_recipe_changed_groups

                has_copyable = bool(
                    (rec is not None and any(describe_recipe_changed_groups(rec).values()))
                    or getattr(self.media_viewer, "_saved_recipe_available", False)
                )
                self.ribbon.set_copy_edits_enabled(has_copyable)
            self.ribbon.set_save_copy_enabled(self.media_viewer.current_file_path is not None)
        else:
            self.ribbon.set_save_enabled(False)
            self.ribbon.set_save_copy_enabled(False)
            sel = self.grid_view.selected_media_ids() if hasattr(self, "grid_view") else []
            from src.ui.grid_quick_edit_helper import selection_can_copy_and_revert

            can_copy, can_revert = selection_can_copy_and_revert(self, sel)
            if hasattr(self.ribbon, "set_edit_grid_selection_enabled"):
                model = getattr(self, "catalog_model", None)
                recs = [model.record_by_id(int(m)) for m in sel] if model is not None and hasattr(model, "record_by_id") else []
                recs = [r for r in recs if r is not None]
                vid_only = bool(recs) and len(recs) == len(sel) and all(bool(getattr(r, "is_video", False)) for r in recs)
                self.ribbon.set_edit_grid_selection_enabled(
                    bool(sel),
                    has_copied_edits=getattr(self, "_copied_edit_recipe", None) is not None,
                    can_copy_edits=can_copy,
                    can_revert=can_revert,
                    video_only_selection=vid_only,
                    single_video_selected=vid_only and len(sel) == 1,
                )
            else:
                self.ribbon.set_revert_enabled(can_revert)

    def _on_status_viewer_clicked(self) -> None:
        target = self._lead_selected_id or (self._selected_ids[0] if self._selected_ids else None)
        if target is not None:
            self.open_single_viewer(target)

    def _on_ribbon_tab_changed(self, index: int) -> None:
        if not hasattr(self.ribbon, "tab_widget") or not hasattr(self, "right_tag_dock"):
            return
        cur_tab = self.ribbon.tab_widget.widget(index)
        if cur_tab == getattr(self.ribbon, "tab_edit", None):
            self._update_revert_button_state()
            from src.ui.edit_presets_ui import refresh_user_presets_in_ui

            refresh_user_presets_in_ui(self)
            if (
                self.central_stack.currentWidget() == self.grid_view
                and getattr(self, "_lead_selected_id", None) is not None
                and getattr(self, "_grid_effects_preview_timer", None) is not None
            ):
                self._grid_effects_preview_timer.start()
        else:
            if self.right_tag_dock.current_mode() in ("depth_light", "fine_tune"):
                self.right_tag_dock.set_mode("info")

    def _on_layout_mode_changed(self, mode: str) -> None:
        if self.central_stack.currentWidget() != self.grid_view:
            return
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "current_visible_details") and self.card_delegate is not None:
            self.card_delegate.set_visible_details(self.ribbon.current_visible_details())
        self.grid_view.set_layout_mode(mode)

    def _on_grid_thumbnail_size_changed(self, size_px: int) -> None:
        if hasattr(self, "slider_status_zoom"):
            self.slider_status_zoom.blockSignals(True)
            self.slider_status_zoom.setValue(size_px)
            self.slider_status_zoom.blockSignals(False)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "slider_zoom"):
            self.ribbon.slider_zoom.blockSignals(True)
            self.ribbon.slider_zoom.setValue(size_px)
            self.ribbon.slider_zoom.blockSignals(False)

    def _on_ribbon_zoom_changed(self, size_px: int) -> None:
        from src.ui.batch_people_zoom_helpers import handle_ribbon_zoom_changed, handle_status_zoom_changed
        if handle_ribbon_zoom_changed(self, size_px):
            return
        self.slider_status_zoom.blockSignals(True)
        self.slider_status_zoom.setValue(size_px)
        self.slider_status_zoom.blockSignals(False)
        self.grid_view.set_thumbnail_size(size_px)

    def _on_status_zoom_changed(self, size_px: int) -> None:
        if __import__("src.ui.batch_people_zoom_helpers", fromlist=["handle_status_zoom_changed"]).handle_status_zoom_changed(self, size_px):
            return
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            factor = (size_px / 150.0) ** 2.0
            pct = int(round(max(20.0, min(400.0, factor * 100.0))))
            ws.set_zoom_percent(pct)
            return

        mv = getattr(self, "_media_viewer", None)
        if mv is not None and self.central_stack.currentWidget() == mv:
            from src.ui.batch_people_zoom_helpers import slider_value_to_viewer_zoom
            s_min = self.slider_status_zoom.minimum()
            s_max = self.slider_status_zoom.maximum()
            fit_scale = mv.compute_fit_scale() if hasattr(mv, "compute_fit_scale") else 0.2
            if size_px <= s_min:
                mv.fit_to_window() if hasattr(mv, "fit_to_window") else mv.set_zoom_mode("fit")
                return
            zoom_lvl = slider_value_to_viewer_zoom(size_px, fit_scale, s_min, s_max)
            if zoom_lvl <= fit_scale * 1.005:
                mv.fit_to_window() if hasattr(mv, "fit_to_window") else mv.set_zoom_mode("fit")
                return
            mv.current_zoom_mode = "custom"
            mv.graphics_view.set_zoom(zoom_lvl)
            return

        self.ribbon.slider_zoom.blockSignals(True)
        self.ribbon.slider_zoom.setValue(size_px)
        self.ribbon.slider_zoom.blockSignals(False)
        self.grid_view.set_thumbnail_size(size_px)

    def _sync_status_slider_from_viewer(self, percent: int) -> None:
        mv = getattr(self, "_media_viewer", None)
        if mv is None or self.central_stack.currentWidget() != mv:
            return
        from src.ui.batch_people_zoom_helpers import viewer_zoom_to_slider_value
        s_min = self.slider_status_zoom.minimum()
        s_max = self.slider_status_zoom.maximum()
        if getattr(mv, "current_zoom_mode", "fit") == "fit":
            clamped = s_min
        else:
            fit_scale = mv.compute_fit_scale() if hasattr(mv, "compute_fit_scale") else 0.2
            actual_zoom = float(getattr(mv.graphics_view, "zoom_level", percent / 100.0) or (percent / 100.0))
            clamped = viewer_zoom_to_slider_value(actual_zoom, fit_scale, s_min, s_max)
        self.slider_status_zoom.blockSignals(True)
        self.slider_status_zoom.setValue(clamped)
        self.slider_status_zoom.blockSignals(False)

    def _is_viewer_image_bigger_than_window(self) -> bool:
        mv = getattr(self, "_media_viewer", None)
        if mv is None or self.central_stack.currentWidget() != mv:
            return False
        if mv.master_np_rgb is None:
            return False
        gv = self.media_viewer.graphics_view
        vp = gv.viewport().size()
        sr = self.media_viewer.scene.sceneRect()
        if sr.isEmpty() or vp.isEmpty():
            return False
        cur_w = sr.width() * gv.transform().m11()
        cur_h = sr.height() * gv.transform().m22()
        return (cur_w > vp.width() + 2) or (cur_h > vp.height() + 2)

    def _sync_status_zoom_from_create_workspace(self, scale_val: float, is_fit: bool) -> None:
        if getattr(self, "_active_create_workspace", None) is None:
            return
        import math

        zoom_lvl = max(0.2, min(float(scale_val), 4.0))
        size_px = int(round(150.0 * math.sqrt(zoom_lvl)))
        clamped = max(72, min(size_px, 420))
        if hasattr(self, "slider_status_zoom"):
            self.slider_status_zoom.blockSignals(True)
            self.slider_status_zoom.setValue(clamped)
            self.slider_status_zoom.blockSignals(False)
        if hasattr(self, "btn_status_fit") and self.btn_status_fit is not None:
            if is_fit:
                self.btn_status_fit.setIcon(make_wlpg_icon("actual_size", 18))
                self.btn_status_fit.setToolTip("Actual size (1)")
            else:
                self.btn_status_fit.setIcon(make_wlpg_icon("fit_window", 18))
                self.btn_status_fit.setToolTip("Fit to window (F)")

    def _on_status_zoom_toggle_clicked(self) -> None:
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            if getattr(ws, "_is_fit_mode", True):
                ws.zoom_actual()
            else:
                ws.zoom_fit()
            return
        mv = getattr(self, "_media_viewer", None)
        if mv is None:
            return
        if self._is_viewer_image_bigger_than_window():
            mv.set_zoom_mode("fit")
        else:
            if getattr(mv, "current_zoom_mode", "") == "100":
                mv.set_zoom_mode("fit")
            else:
                mv.set_zoom_mode("100")
        self._update_status_zoom_toggle_button()

    def _on_status_grid_or_details_clicked(self) -> None:
        """
        In Grid View: toggles 'All details' (equivalent to View -> All details).
        In Single Image View or other views: returns to Thumbnail Grid view.
        """
        if self.central_stack.currentWidget() == self.grid_view:
            if hasattr(self, "ribbon") and hasattr(self.ribbon, "chk_all_details"):
                self.ribbon.chk_all_details.setChecked(
                    not self.ribbon.chk_all_details.isChecked()
                )
            self._update_status_grid_button()
        else:
            self.trigger_thumbnail_view()

    def trigger_thumbnail_view(self) -> None:
        """Switches to Thumbnail View (Ctrl+0) from Single Image View, All Details mode, or auxiliary views."""
        if getattr(self, "_active_create_workspace", None) is not None:
            if not self.close_create_workspace():
                return
        keep_view_tab = (
            hasattr(self, "ribbon")
            and hasattr(self.ribbon, "tab_widget")
            and hasattr(self.ribbon, "tab_view")
            and self.ribbon.tab_widget.currentWidget() == self.ribbon.tab_view
        )
        self._prev_central_widget = None
        if hasattr(self, "_prev_ribbon_tab"):
            delattr(self, "_prev_ribbon_tab")
        if self._is_active_lazy_view("_batch_people_view"):
            self.close_batch_people_view()
            if keep_view_tab and self.central_stack.currentWidget() == self.grid_view:
                self.ribbon.tab_widget.setCurrentWidget(self.ribbon.tab_view)
        else:
            self.show_grid_view(preserve_view_tab=keep_view_tab)
        if (
            self.central_stack.currentWidget() == self.grid_view
            and hasattr(self, "ribbon")
            and hasattr(self.ribbon, "chk_all_details")
            and self.ribbon.chk_all_details.isChecked()
        ):
            self.ribbon.chk_all_details.setChecked(False)
        self._update_status_grid_button()

    def _update_status_grid_button(self) -> None:
        if not hasattr(self, "btn_status_grid"):
            return
        in_grid = (
            hasattr(self, "central_stack")
            and hasattr(self, "grid_view")
            and self.central_stack.currentWidget() == self.grid_view
        )
        in_all_details = bool(
            hasattr(self, "ribbon")
            and hasattr(self.ribbon, "chk_all_details")
            and self.ribbon.chk_all_details.isChecked()
        )
        if in_grid and not in_all_details:
            self.btn_status_grid.setIcon(make_wlpg_icon("view_details", 18))
            self.btn_status_grid.setToolTip("View Details")
        else:
            self.btn_status_grid.setIcon(make_wlpg_icon("thumbnail_view", 18))
            self.btn_status_grid.setToolTip("Gallery view (Ctrl+0)")

    def _update_status_zoom_toggle_button(self) -> None:
        if not hasattr(self, "btn_status_fit"):
            return
        if self._is_viewer_image_bigger_than_window():
            self.btn_status_fit.setIcon(make_wlpg_icon("fit_window", 18))
            self.btn_status_fit.setToolTip("Fit to window")
        else:
            self.btn_status_fit.setIcon(make_wlpg_icon("actual_size", 18))
            self.btn_status_fit.setToolTip("Actual size (Ctrl+1)")

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._update_status_zoom_toggle_button()

    # -------------------------------------------------------------------------
    # Ribbon Exposure, Color & Effects Real-Time Previews & Commitments
    # -------------------------------------------------------------------------
    def _on_exposure_preview(self, brightness: float, contrast: float) -> None:
        from src.ui.grid_quick_edit_helper import _on_exposure_preview
        return _on_exposure_preview(self, brightness, contrast)

    def _on_auto_exposure_preview(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_auto_exposure_preview
        return _on_auto_exposure_preview(self)

    def _on_preview_cancelled(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_preview_cancelled
        return _on_preview_cancelled(self)

    def _on_exposure_selected(self, brightness: float, contrast: float) -> None:
        from src.ui.grid_quick_edit_helper import _on_exposure_selected
        return _on_exposure_selected(self, brightness, contrast)

    def _on_auto_exposure_selected(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_auto_exposure_selected
        return _on_auto_exposure_selected(self)

    def _on_exposure_menu_about_to_show(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_exposure_menu_about_to_show
        return _on_exposure_menu_about_to_show(self)

    def _on_color_preview(self, temp: float, tint: float) -> None:
        from src.ui.grid_quick_edit_helper import _on_color_preview
        return _on_color_preview(self, temp, tint)

    def _on_auto_color_preview(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_auto_color_preview
        return _on_auto_color_preview(self)

    def _on_color_selected(self, temp: float, tint: float) -> None:
        from src.ui.grid_quick_edit_helper import _on_color_selected
        return _on_color_selected(self, temp, tint)

    def _on_auto_color_selected(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_auto_color_selected
        return _on_auto_color_selected(self)

    def _on_color_menu_about_to_show(self) -> None:
        from src.ui.grid_quick_edit_helper import _on_color_menu_about_to_show
        return _on_color_menu_about_to_show(self)

    def _on_effect_hovered(self, eff_id: str) -> None:
        from src.ui.grid_quick_edit_helper import _on_effect_hovered
        return _on_effect_hovered(self, eff_id)

    def _on_icon_theme_changed(self, _theme_name: str = "") -> None:
        """Refreshes status bar and right dock icons when the icon theme changes in Options."""
        if hasattr(self, "btn_status_prev"):
            self.btn_status_prev.setIcon(make_wlpg_icon("prev_media", 18))
        if hasattr(self, "btn_status_next"):
            self.btn_status_next.setIcon(make_wlpg_icon("next_media", 18))
        if hasattr(self, "btn_status_rot_ccw"):
            self.btn_status_rot_ccw.setIcon(make_wlpg_icon("rotate_ccw", 18))
        if hasattr(self, "btn_status_rot_cw"):
            self.btn_status_rot_cw.setIcon(make_wlpg_icon("rotate_cw", 18))
        if hasattr(self, "btn_status_delete"):
            self.btn_status_delete.setIcon(make_wlpg_icon("recycle_bin", 16))
        if hasattr(self, "btn_status_slideshow"):
            self.btn_status_slideshow.setIcon(make_wlpg_icon("slideshow", 18))
        if hasattr(self, "btn_status_zoom_out"):
            self.btn_status_zoom_out.setIcon(make_wlpg_icon("zoom_out", 18))
        if hasattr(self, "btn_status_zoom_in"):
            self.btn_status_zoom_in.setIcon(make_wlpg_icon("zoom_in", 18))
        self._update_status_grid_button()
        self._update_status_zoom_toggle_button()
        if hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
            if hasattr(self.right_tag_dock, "btn_copy_subject"):
                self.right_tag_dock.btn_copy_subject.setIcon(make_wlpg_icon("copy_subject", 16))
            if hasattr(self.right_tag_dock, "btn_remove_bg"):
                self.right_tag_dock.btn_remove_bg.setIcon(make_wlpg_icon("remove_background", 16))

    # -------------------------------------------------------------------------
    # Theme Application, Keyboard Shortcuts & Clean Shutdown
    # -------------------------------------------------------------------------
    def _on_update_pill_clicked(self) -> None:
        info = getattr(self, "_available_update_info", None) or getattr(self, "_pending_update_info", None)
        if not info:
            return
        from src.ui.dialogs import UpdateAvailableDialog

        dlg = UpdateAvailableDialog(info, parent=self)
        dlg.exec()
        if dlg.skipped_this_version:
            self._available_update_info = None
            self._pending_update_info = None
            if hasattr(self, "btn_update_pill"):
                self.btn_update_pill.setVisible(False)
            if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_update_available"):
                self.ribbon.set_update_available(None)

    def _schedule_startup_update_check(self) -> None:
        from src.ui.main_window_workers_controller import _schedule_startup_update_check
        return _schedule_startup_update_check(self)

    def prepare_for_db_relocation(self) -> None:
        """Stops all worker pools and checkpoints/closes SQLite handles cleanly before moving DB files."""
        self.shutdown()
        if hasattr(self, "engine") and self.engine is not None and hasattr(self.engine, "checkpoint_and_close_all"):
            self.engine.checkpoint_and_close_all()

    def _schedule_startup_integrity_check(self) -> None:
        from src.ui.main_window_workers_controller import _schedule_startup_integrity_check
        return _schedule_startup_integrity_check(self)

    def rebuild_thumbnail_cache(self) -> None:
        from src.ui.main_window_settings_controller import rebuild_thumbnail_cache
        return rebuild_thumbnail_cache(self)

    def apply_theme(self, theme_name: str, *, preserve_icon_theme: bool = False) -> None:
        self.setUpdatesEnabled(False)
        try:
            from src.ui.theme_tokens import (
                build_shared_roles_qss,
                get_theme_tokens,
                install_universal_tooltip_filter,
                status_bar_qss,
                sync_app_tooltip_chrome,
            )

            tok = get_theme_tokens(theme_name)
            self.current_theme = tok.name  # type: ignore[assignment]
            is_dark = tok.is_dark
            if hasattr(self, "welcome_overlay") and self.welcome_overlay is not None:
                self.welcome_overlay.apply_theme(tok.name)
            if hasattr(self, "startup_loading_page") and self.startup_loading_page is not None:
                load_bg = tok.bg_surface if is_dark else tok.bg_elevated
                load_fg = tok.text_secondary if is_dark else "#9CA3AF"
                self.startup_loading_page.setStyleSheet(
                    f"QWidget#StartupLoadingPage {{ background-color: {load_bg}; }}"
                    f"QLabel#StartupLoadingLabel {{ color: {load_fg}; font-family: 'Segoe UI'; font-size: 14pt; background: transparent; }}"
                )
            if not preserve_icon_theme:
                icon_provider.set_icon_theme(tok.icon_theme)
                self.current_icon_theme = tok.icon_theme

            qss_name = tok.base_qss_name or tok.name
            theme_file = get_themes_dir() / f"{qss_name}.qss"
            if theme_file.exists():
                qss = theme_file.read_text(encoding="utf-8")
                icons_dir = get_icons_dir().as_posix()
                qss = qss.replace("{ICONS_PATH}", icons_dir)
                qss = qss + "\n" + build_shared_roles_qss(tok)
                if getattr(self, "_last_main_qss", None) != qss:
                    self.setStyleSheet(qss)
                    self._last_main_qss = qss
                # Sync native QPalette Window/Base colors so Win32 WM_ERASEBKGND never
                # flashes white behind modal dialogs in Dark Studio / Dark Modern.
                sel_bg = tok.accent if is_dark else tok.selection_bg
                sel_fg = tok.text_on_accent if is_dark else tok.selection_text
                win_pal = self.palette()
                win_pal.setColor(QPalette.ColorRole.Window, QColor(tok.bg_surface))
                win_pal.setColor(QPalette.ColorRole.Base, QColor(tok.bg_elevated))
                win_pal.setColor(QPalette.ColorRole.WindowText, QColor(tok.text_primary))
                win_pal.setColor(QPalette.ColorRole.Text, QColor(tok.text_primary))
                win_pal.setColor(QPalette.ColorRole.Highlight, QColor(sel_bg))
                win_pal.setColor(QPalette.ColorRole.HighlightedText, QColor(sel_fg))
                self.setPalette(win_pal)
                app = QApplication.instance()
                if app:
                    app._active_theme_name = tok.name
                    pal = app.palette()
                    pal.setColor(QPalette.ColorRole.Window, QColor(tok.bg_surface))
                    pal.setColor(QPalette.ColorRole.Base, QColor(tok.bg_elevated))
                    pal.setColor(QPalette.ColorRole.WindowText, QColor(tok.text_primary))
                    pal.setColor(QPalette.ColorRole.Text, QColor(tok.text_primary))
                    pal.setColor(QPalette.ColorRole.Highlight, QColor(sel_bg))
                    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(sel_fg))
                    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(tok.bg_elevated))
                    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(tok.text_primary))
                    app.setPalette(pal)
                    QToolTip.setFont(QFont("Segoe UI", 9))
                    sync_app_tooltip_chrome(app, tok)
                    install_universal_tooltip_filter(app)

            # Propagate theme mode to ribbon and panels
            from src.utils.scan_logger import record_startup_timing

            _ribbon_ref = getattr(self, "ribbon", None)
            _left_ref = getattr(self, "left_nav_dock", None)
            _right_ref = getattr(self, "right_tag_dock", None)
            for w in (
                _ribbon_ref,
                _left_ref,
                getattr(self, "grid_view", None),
                getattr(self, "_media_viewer", None),
                _right_ref,
                getattr(self, "bottom_dock", None),
                getattr(self, "_active_create_workspace", None),
                getattr(self, "person_header_bar", None),
                getattr(self, "scope_bar", None),
                getattr(self, "query_interp_bar", None),
                getattr(self, "_people_directory_view", None),
                getattr(self, "_albums_view", None),
                getattr(self, "_timeline_view", None),
                getattr(self, "_category_grid_view", None),
                getattr(self, "_date_heatmap_popover", None),
                getattr(self, "_batch_people_view", None),
                getattr(self, "_duplicate_finder_view", None),
                getattr(self, "_import_workspace", None),
                getattr(self, "_compare_view", None),
                getattr(self, "_map_view", None),
                getattr(self, "_image_basket_ctrl", None),
                getattr(self, "_library_alert_banner", None),
                getattr(self, "_picasa_library_banner_ctrl", None),
            ):
                if w is not None:
                    if hasattr(w, "apply_theme_mode"):
                        w.apply_theme_mode(tok.name)
                    elif hasattr(w, "set_dark_mode"):
                        w.set_dark_mode(is_dark)
                    if w is getattr(self, "_compare_view", None):
                        from src.ui.secondary_view_factory import sync_compare_ribbon_controls

                        sync_compare_ribbon_controls(self)
                    if w is _ribbon_ref:
                        record_startup_timing("theme_ribbon_done")
                    elif w is _left_ref:
                        record_startup_timing("theme_left_nav_done")
                    elif w is _right_ref:
                        record_startup_timing("theme_right_dock_done")

            # Update status bar styling from ThemeTokens (works for any registered theme)
            sb = self.statusBar()
            if sb is not None:
                sb.setStyleSheet(status_bar_qss(theme_name=tok.name))
                accent_hover = "#60A5FA" if is_dark else tok.accent
                if hasattr(self, "lbl_status_counts"):
                    self.lbl_status_counts.setStyleSheet(
                        f"color: {tok.text_primary}; padding-left: 6px; font-weight: bold; background: transparent;"
                    )
                if hasattr(self, "btn_pause_workers"):
                    self.btn_pause_workers.setStyleSheet(
                        f"QPushButton {{ font-family: 'Segoe UI Symbol', 'Segoe UI', sans-serif; "
                        f"font-size: 11pt; border: none; background: transparent; color: {tok.text_primary}; "
                        f"padding: 0; min-width: 18px; max-width: 20px; height: 18px; }}"
                        f"QPushButton:hover {{ color: {accent_hover}; }}"
                    )
                if hasattr(self, "lbl_worker_monitor"):
                    self.lbl_worker_monitor.setStyleSheet(
                        f"QLabel {{ color: {tok.text_secondary}; font-size: 8.5pt; padding: 1px 4px; "
                        f"border-radius: {tok.radius_sm}px; background: transparent; }}"
                        f"QLabel:hover {{ color: {accent_hover}; background: {tok.bg_hover}; }}"
                    )
                if hasattr(self, "lbl_sync_status"):
                    self.lbl_sync_status.setStyleSheet(
                        f"color: {accent_hover}; padding-left: 4px; background: transparent;"
                    )
                if hasattr(self, "btn_update_pill"):
                    pill_bg = "#1E3A5F" if is_dark else "#E0F2FE"
                    pill_fg = "#93C5FD" if is_dark else "#0369A1"
                    pill_bdr = "#3B82F6" if is_dark else "#7DD3FC"
                    pill_hbg = "#1D4ED8" if is_dark else "#BAE6FD"
                    pill_hfg = "#FFFFFF" if is_dark else "#0369A1"
                    self.btn_update_pill.setStyleSheet(
                        f"QPushButton {{ background: {pill_bg}; color: {pill_fg}; border: 1px solid {pill_bdr}; "
                        f"border-radius: 9px; padding: 1px 10px; font-size: 8.5pt; font-weight: 600; }}"
                        f"QPushButton:hover {{ background: {pill_hbg}; color: {pill_hfg}; }}"
                    )
                if hasattr(self, "sep_status_msg"):
                    self.sep_status_msg.setStyleSheet(f"color: {tok.border_subtle}; margin: 3px 6px;")
        finally:
            self.setUpdatesEnabled(True)
            self.update()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        mv = getattr(self, "_media_viewer", None)
        if event.key() in (Qt.Key_B, Qt.Key_Backslash):
            if event.isAutoRepeat():
                event.accept()
                return
            if mv is not None and getattr(mv, "_is_comparing", False):
                mv.set_compare_mode(False)
                event.accept()
                return
        super().keyReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        qp = getattr(self, "_quick_preview_dialog", None)
        if qp is not None and qp.isVisible():
            qp.keyPressEvent(event)
            if event.isAccepted():
                return
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            if event.key() == Qt.Key_Escape:
                self.close_create_workspace()
                event.accept()
                return
            if ws.handle_key_press(event):
                event.accept()
                return
            if event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
                event.accept()
                return
            super().keyPressEvent(event)
            return
        focus_w = QApplication.focusWidget() or self.focusWidget()
        if not focus_w and hasattr(self, "right_tag_dock") and self.right_tag_dock is not None:
            focus_w = self.right_tag_dock.focusWidget()
        from PySide6.QtWidgets import QAbstractSpinBox
        is_text_entry = isinstance(focus_w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

        mv = getattr(self, "_media_viewer", None)
        if (
            not is_text_entry
            and event.key() in (Qt.Key_B, Qt.Key_Backslash)
            and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier))
            and mv is not None
            and self.central_stack.currentWidget() is mv
            and not getattr(mv, "current_is_video", False)
            and (not hasattr(mv, "is_split_compare_allowed") or mv.is_split_compare_allowed())
        ):
            if not event.isAutoRepeat():
                mv.set_compare_mode(True)
            event.accept()
            return

        if (
            not is_text_entry
            and event.key() == Qt.Key_Y
            and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier))
            and mv is not None
            and self.central_stack.currentWidget() is mv
            and not getattr(mv, "current_is_video", False)
            and (not hasattr(mv, "is_split_compare_allowed") or mv.is_split_compare_allowed())
        ):
            if not event.isAutoRepeat():
                mv.toggle_split_compare_mode()
            event.accept()
            return

        cv = getattr(self, "_compare_view", None)
        if (
            not is_text_entry
            and cv is not None
            and self.central_stack.currentWidget() is cv
            and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier))
        ):
            cv.keyPressEvent(event)
            if event.isAccepted():
                return

        # Star ratings: 0..5 (or Shift+0..5 to auto-advance) and Flag: Z / Shift+Z (when not focused on a text entry)
        if not is_text_entry and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            shift_held = bool(event.modifiers() & Qt.ShiftModifier)
            _SHIFT_DIGIT_KEYS = {
                Qt.Key_ParenRight: 0,
                Qt.Key_Exclam: 1,
                Qt.Key_At: 2,
                Qt.Key_QuoteDbl: 2,
                Qt.Key_NumberSign: 3,
                Qt.Key_sterling: 3,
                Qt.Key_Dollar: 4,
                Qt.Key_Percent: 5,
            }
            rating_val: int | None = None
            if Qt.Key_0 <= event.key() <= Qt.Key_5:
                rating_val = event.key() - Qt.Key_0
            elif shift_held and event.key() in _SHIFT_DIGIT_KEYS:
                rating_val = _SHIFT_DIGIT_KEYS[event.key()]
            elif shift_held and 0x30 <= int(event.nativeVirtualKey() or 0) <= 0x35:
                rating_val = int(event.nativeVirtualKey()) - 0x30
            if rating_val is not None:
                self.apply_rating_to_selection(rating_val, advance=shift_held)
                event.accept()
                return
            if event.key() == Qt.Key_Z:
                target_ids = self.get_active_target_ids()
                if target_ids:
                    has_non_picked = any(
                        int(getattr(self.catalog_model.record_by_id(mid), "flag", 0) or 0) != 1
                        for mid in target_ids
                    )
                    self.apply_flag_to_selection(1 if has_non_picked else 0, advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_X:
                target_ids = self.get_active_target_ids()
                if target_ids:
                    has_non_rejected = any(
                        int(getattr(self.catalog_model.record_by_id(mid), "flag", 0) or 0) != -1
                        for mid in target_ids
                    )
                    self.apply_flag_to_selection(-1 if has_non_rejected else 0, advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_U:
                if self.get_active_target_ids():
                    self.apply_flag_to_selection(0, advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_F:
                if self.get_active_target_ids():
                    self.toggle_favourite_selection(advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_F2 and not shift_held:
                if self.central_stack.currentWidget() in (self.grid_view, getattr(self, "_media_viewer", None)):
                    self.rename_selection()
                    event.accept()
                    return

        # Single Media Viewer: Ctrl+Left / Ctrl+Right video skip (±5s), Left / Right arrow navigation
        if self._is_active_lazy_view("_media_viewer"):
            if not is_text_entry and not self.media_viewer.is_crop_mode:
                if (
                    getattr(self.media_viewer, "current_is_video", False)
                    and event.key() in (Qt.Key_Left, Qt.Key_Right)
                    and (event.modifiers() & Qt.ControlModifier)
                    and not (event.modifiers() & (Qt.AltModifier | Qt.ShiftModifier))
                ):
                    if self.media_viewer.seek_video_relative(-5000 if event.key() == Qt.Key_Left else 5000):
                        event.accept()
                        return
                if event.key() == Qt.Key_Left and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
                    self.navigate_single_viewer(-1)
                    event.accept()
                    return
                elif event.key() == Qt.Key_Right and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier):
                    self.navigate_single_viewer(1)
                    event.accept()
                    return

        # Thumbnail Grid View: Arrow / Home / End / Page navigation (when not focused on a text entry)
        if self.central_stack.currentWidget() == self.grid_view:
            if not is_text_entry and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
                if event.key() in (
                    Qt.Key_Left,
                    Qt.Key_Right,
                    Qt.Key_Up,
                    Qt.Key_Down,
                    Qt.Key_Home,
                    Qt.Key_End,
                    Qt.Key_PageUp,
                    Qt.Key_PageDown,
                ):
                    self.grid_view.keyPressEvent(event)
                    event.accept()
                    return

        if event.key() in (Qt.Key_F11, Qt.Key_F12):
            self.dispatch_ribbon_action("slide_show")
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            from src.ui.main_window_nav_helpers import handle_hierarchical_escape

            if handle_hierarchical_escape(self):
                event.accept()
            return

        if event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_T:
            self.focus_descriptive_tag_box()
            event.accept()
            return

        if not is_text_entry:
            # Enter / Return: Grid -> Open Single Viewer; Viewer -> Return to Grid
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                if self.central_stack.currentWidget() == self.grid_view:
                    grid_sel = self.grid_view.selected_media_ids()
                    target_id = (
                        self._lead_selected_id
                        if self._lead_selected_id in grid_sel
                        else (grid_sel[-1] if grid_sel else (self._selected_ids[0] if self._selected_ids else None))
                    )
                    if target_id is not None:
                        self.open_single_viewer(target_id)
                        event.accept()
                        return
                elif self._is_active_lazy_view("_media_viewer"):
                    self.show_grid_view()
                    event.accept()
                    return

            # Space: Grid -> Quick Preview; Viewer -> Next slide
            if event.key() == Qt.Key_Space:
                if event.isAutoRepeat():
                    event.accept()
                    return
                if self.central_stack.currentWidget() == self.grid_view:
                    grid_sel = self.grid_view.selected_media_ids()
                    target_id = (
                        self._lead_selected_id
                        if self._lead_selected_id in grid_sel
                        else (grid_sel[-1] if grid_sel else (self._selected_ids[0] if self._selected_ids else None))
                    )
                    if target_id is not None:
                        self.show_quick_preview(target_id)
                        event.accept()
                        return
                elif self._is_active_lazy_view("_media_viewer"):
                    if not self.media_viewer.is_crop_mode:
                        self.navigate_single_viewer(1)
                        event.accept()
                        return

            # Clipboard shortcuts: Ctrl+X (Cut), Ctrl+C (Copy), Ctrl+V (Paste)
            if event.modifiers() == Qt.ControlModifier:
                if event.key() == Qt.Key_X:
                    self.cut_selection_to_clipboard()
                    event.accept()
                    return
                elif event.key() == Qt.Key_C:
                    self.copy_selection_to_clipboard()
                    event.accept()
                    return
                elif event.key() == Qt.Key_V:
                    self.paste_from_clipboard()
                    event.accept()
                    return

            # Delete / Backspace: Markup deletion & photo deletion in Grid / Viewer modes
            if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                if self._is_active_lazy_view("_media_viewer"):
                    if getattr(self.media_viewer, "is_markup_mode", False):
                        if getattr(self.media_viewer, "_active_movable_element", None) is not None:
                            self.media_viewer.delete_active_markup_element()
                        event.accept()
                        return
                    if event.key() == Qt.Key_Delete:
                        if (
                            self.media_viewer.is_in_edit_mode()
                            or getattr(self.media_viewer, "is_face_tag_mode", False)
                            or getattr(self.media_viewer, "is_face_adjust_mode", False)
                        ):
                            event.accept()
                            return
                        curr_id = self.media_viewer.current_media_id
                        if curr_id is not None:
                            self._selected_ids = [curr_id]
                            self.delete_selection_to_recycle_bin()
                        event.accept()
                        return
                elif event.key() == Qt.Key_Delete and self.central_stack.currentWidget() == self.grid_view:
                    self.delete_selection_to_recycle_bin()
                    event.accept()
                    return
        super().keyPressEvent(event)

    def _save_app_state(self, force: bool = False) -> None:
        from src.ui.app_state_helper import _save_app_state
        return _save_app_state(self, force)

    def _safe_deduplicate_media_people_async(self) -> None:
        """Runs phantom/duplicate person-tag cleanup off the GUI thread after startup."""
        from src.ui.main_window_workers_controller import run_deduplicate_media_people_async
        run_deduplicate_media_people_async(self)

    def _restore_app_state(self, force: bool = False) -> None:
        from src.ui.app_state_helper import _restore_app_state
        return _restore_app_state(self, force)

    def _schedule_single_shot(self, ms: int, cb: Any) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        t = QTimer(self)
        t.setSingleShot(True)
        timers = getattr(self, "_startup_timers", None)
        if timers is None:
            timers = []
            self._startup_timers = timers
        timers.append(t)

        def _fire() -> None:
            if t in timers:
                timers.remove(t)
            t.deleteLater()
            if not getattr(self, "_is_shutting_down", False):
                cb()

        t.timeout.connect(_fire)
        t.start(int(ms))

    def shutdown(self) -> None:
        """Cleanly stops all background workers, flushes XMP queue, prunes backups, and closes SQLite."""
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        for t in list(getattr(self, "_startup_timers", ())):
            try:
                t.stop()
                t.deleteLater()
            except Exception:
                pass
        if hasattr(self, "_startup_timers"):
            self._startup_timers.clear()
        app_inst = QApplication.instance()
        if app_inst is not None:
            rf = getattr(self, "_resize_filter", None)
            if isinstance(rf, QObject):
                try:
                    app_inst.removeEventFilter(rf)
                except TypeError:
                    pass
            if isinstance(self, QObject):
                try:
                    app_inst.removeEventFilter(self)
                except TypeError:
                    pass
            try:
                app_inst.clipboard().dataChanged.disconnect(self._on_clipboard_data_changed)
            except Exception:
                pass
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            try:
                ws.cleanup()
            except Exception:
                pass

        # 1. Signal cancellation to all workers simultaneously before waiting
        self._scanner_cancel.set()
        for flag in self._active_thumb_flags.values():
            flag.set()
        self._active_thumb_flags.clear()
        if getattr(self, "_map_view", None) is not None and hasattr(self._map_view, "cancel_pending_thumbnail_work"):
            self._map_view.cancel_pending_thumbnail_work()
        self.stop_face_detection()
        if hasattr(self, "_monitor_timer") and self._monitor_timer.isActive():
            self._monitor_timer.stop()
        if getattr(self, "_active_ocr_worker", None) is not None:
            self._active_ocr_worker.cancel()
        if getattr(self, "_semantic_cancel", None) is not None:
            try:
                self._semantic_cancel.set()
            except Exception:
                pass
        # Shared monotonic shutdown deadline so exit never chains sequential multi-second stalls
        import time
        _deadline = time.monotonic() + 1.8
        _rem_ms = lambda: max(0, int((_deadline - time.monotonic()) * 1000))
        dl_thread = getattr(self, "_semantic_dl_thread", None)
        if dl_thread is not None and dl_thread.isRunning():
            try:
                dl_thread.cancel()
            except Exception:
                pass
        if getattr(self, "_sig_backfill_cancel", None) is not None:
            try:
                self._sig_backfill_cancel.set()
            except Exception:
                pass
        for _cf_attr in ("_focal35_backfill_cancel", "_face_crop_cancel"):
            _cf = getattr(self, _cf_attr, None)
            if _cf is not None:
                try:
                    _cf.set()
                except Exception:
                    pass
        self._active_sig_backfill_worker = None
        for _ad_t in list((getattr(self, "_addon_dl_threads", None) or {}).values()):
            if _ad_t is not None and _ad_t.isRunning():
                try:
                    _ad_t.cancel()
                except Exception:
                    pass
        _bk_w = getattr(self, "_auto_backup_worker", None)
        if _bk_w is not None and hasattr(_bk_w, "cancel"):
            try:
                _bk_w.cancel()
            except Exception:
                pass
        if hasattr(self, "folder_watcher"):
            self.folder_watcher.stop()
        if hasattr(self, "xmp_daemon"):
            self.xmp_daemon.stop_requested.set()
            if getattr(self.xmp_daemon, "_timer", None) is not None and self.xmp_daemon._timer.isActive():
                self.xmp_daemon._timer.stop()
        from src.ui.exiftool_enrichment_helper import cancel_exiftool_enrichment
        cancel_exiftool_enrichment(self)
        mv_v = getattr(self, "_media_viewer", None)
        if mv_v is not None:
            mv_v._is_shutting_down = True
            if hasattr(mv_v, "_prefetch_cache"):
                try:
                    mv_v._prefetch_cache.shutdown()
                except Exception:
                    pass

        # 2. Drop any queued (not-yet-started) runnables from all pools
        self.scanner_pool.clear()
        if hasattr(self, "thumb_cache_pool"):
            self.thumb_cache_pool.clear()
        self.thumbnail_pool.clear()
        self.face_pool.clear()
        self.priority_face_pool.clear()
        QThreadPool.globalInstance().clear()

        # 3. Wait for active tasks against the single shared deadline and flush buffered WebP writes
        if dl_thread is not None and dl_thread.isRunning():
            try:
                dl_thread.wait(_rem_ms())
            except Exception:
                pass
        for _ad_t in list((getattr(self, "_addon_dl_threads", None) or {}).values()):
            if _ad_t is not None and _ad_t.isRunning():
                try:
                    _ad_t.wait(_rem_ms())
                except Exception:
                    pass
        _bk_w = getattr(self, "_auto_backup_worker", None)
        if _bk_w is not None and hasattr(_bk_w, "isRunning") and _bk_w.isRunning():
            try:
                _bk_w.wait(_rem_ms())
            except Exception:
                pass
        self.scanner_pool.waitForDone(_rem_ms())
        if hasattr(self, "thumb_cache_pool"):
            self.thumb_cache_pool.waitForDone(_rem_ms())
        self.thumbnail_pool.waitForDone(_rem_ms())
        if hasattr(self, "thumb_write_coalescer"):
            try:
                self.thumb_write_coalescer.flush()
            except Exception:
                pass
        self.face_pool.waitForDone(_rem_ms())
        self.priority_face_pool.waitForDone(_rem_ms())
        if hasattr(self, "xmp_daemon"):
            self.xmp_daemon.stop(_rem_ms())
        QThreadPool.globalInstance().waitForDone(_rem_ms())
        from src.ui.exiftool_enrichment_helper import shutdown_exiftool_enrichment
        shutdown_exiftool_enrichment(self)
        if hasattr(self, "_inflight_workers"):
            self._inflight_workers.clear()
        if getattr(self, "semantic_repo", None) is not None:
            try:
                self.semantic_repo.close()
            except Exception:
                pass

        # Prune expired backups older than self.retention_days
        try:
            prune_expired_originals(self.catalog_repo, self.retention_days)
        except Exception:
            pass

        # Tear down QMediaPlayer, LaMa warmup thread, and QWebEngineView/Page so no QtWebEngineProcess or DLL locks linger
        try:
            if mv_v is not None:
                wt = getattr(mv_v, "_lama_warmup_thread", None)
                if wt is not None and wt.is_alive():
                    wt.join(timeout=max(0.0, _deadline - time.monotonic()))
                if getattr(mv_v, "media_player", None) is not None:
                    mv_v.media_player.stop()
                    mv_v.media_player.setSource(QUrl())
        except Exception:
            pass
        try:
            mv = getattr(self, "_map_view", None)
            if mv is not None:
                wv = getattr(mv, "web_view", None)
                if wv is not None:
                    page = wv.page()
                    wv.stop()
                    wv.setParent(None)
                    wv.deleteLater()
                    if page is not None:
                        page.deleteLater()
                mv.close()
                mv.deleteLater()
                self._map_view = None
        except Exception:
            pass

        app = QApplication.instance()
        if app:
            try:
                app.removeEventFilter(self)
                app.processEvents()
            except Exception:
                pass

        self.engine.close_all()

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if getattr(self, "_is_shutting_down", False):
            return False
        try:
            return self._event_filter_impl(watched, event)
        except RuntimeError:
            return False

    def _event_filter_impl(self, watched: Any, event: Any) -> bool:
        ev_type = event.type()
        if ev_type not in (
            QEvent.Type.KeyPress,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ):
            return False
        if ev_type == QEvent.Type.KeyPress:
            from PySide6.QtWidgets import QAbstractItemView, QAbstractSpinBox, QComboBox
            if (
                QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None
                and (QApplication.activeWindow() in (None, self) or self.isActiveWindow())
            ):
                app_focus = QApplication.focusWidget()
                focus_w = app_focus or self.focusWidget()
                win_handle = self.windowHandle()
                is_target = (
                    (watched is app_focus)
                    if app_focus is not None
                    else (watched is self or (win_handle is not None and watched is win_handle))
                )
                is_text_input = isinstance(
                    focus_w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
                )
                is_combo = isinstance(focus_w, QComboBox)
                is_input_w = is_text_input or is_combo
                no_ctrl_alt_shift = not (
                    event.modifiers()
                    & (Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier | Qt.MetaModifier)
                )
                if is_target:
                    tv = getattr(self, "_timeline_view", None)
                    if tv is not None and self.central_stack.currentWidget() == tv and event.key() == Qt.Key_Escape and no_ctrl_alt_shift:
                        tv.handle_escape_key(); event.accept(); return True
                    map_v = getattr(self, "_map_view", None)
                    if map_v is not None and self.central_stack.currentWidget() == map_v and event.key() == Qt.Key_Escape and no_ctrl_alt_shift and not (is_text_input or (is_combo and focus_w.isEditable())):
                        from src.ui.main_window_nav_helpers import handle_hierarchical_escape
                        if handle_hierarchical_escape(self): event.accept(); return True
                    mv = getattr(self, "_media_viewer", None)
                    if mv is not None and self.central_stack.currentWidget() == mv:
                        if event.key() == Qt.Key_Escape and no_ctrl_alt_shift:
                            if is_text_input or (is_combo and focus_w.isEditable()):
                                if getattr(mv, "_inline_text_input", None) is focus_w:
                                    mv.handle_escape_key()
                                else:
                                    focus_w.clearFocus()
                                    if hasattr(mv, "graphics_view"):
                                        mv.graphics_view.setFocus()
                                event.accept()
                                return True
                            if hasattr(mv, "handle_escape_key"):
                                mv.handle_escape_key()
                            else:
                                mv.request_close()
                            event.accept()
                            return True
                        if (
                            not is_input_w
                            and getattr(mv, "current_is_video", False)
                            and event.key() in (Qt.Key_Left, Qt.Key_Right)
                            and (event.modifiers() & Qt.ControlModifier)
                            and not (event.modifiers() & (Qt.AltModifier | Qt.ShiftModifier))
                        ):
                            if mv.seek_video_relative(
                                -5000 if event.key() == Qt.Key_Left else 5000
                            ):
                                event.accept()
                                return True
                        if (
                            not is_input_w
                            and not getattr(mv, "is_crop_mode", False)
                            and event.key() in (Qt.Key_Left, Qt.Key_Right)
                            and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier)
                        ):
                            self.navigate_single_viewer(-1 if event.key() == Qt.Key_Left else 1, is_repeat=bool(event.isAutoRepeat()))
                            event.accept()
                            return True
                    elif not is_input_w and self.central_stack.currentWidget() == self.grid_view:
                        # Allow left_nav_dock trees to keep their own arrow navigation when focused;
                        # otherwise (ribbon buttons, status bar buttons, grid, or main window) navigate grid!
                        in_left_dock = (
                            focus_w is not None
                            and hasattr(self, "left_nav_dock")
                            and self.left_nav_dock is not None
                            and self.left_nav_dock.isAncestorOf(focus_w)
                            and isinstance(focus_w, QAbstractItemView)
                        )
                        if (
                            not in_left_dock
                            and focus_w is not self.grid_view
                            and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier))
                            and event.key() in (
                                Qt.Key_Left,
                                Qt.Key_Right,
                                Qt.Key_Up,
                                Qt.Key_Down,
                                Qt.Key_Home,
                                Qt.Key_End,
                                Qt.Key_PageUp,
                                Qt.Key_PageDown,
                            )
                        ):
                            if self.grid_view._navigate_by_key(event.key(), event.modifiers()):
                                self.grid_view.setFocus()
                                event.accept()
                                return True
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            from PySide6.QtGui import QMouseEvent
            if isinstance(event, QMouseEvent):
                if event.button() == Qt.MouseButton.BackButton:
                    if event.type() == QEvent.Type.MouseButtonPress:
                        self.navigate_history_back()
                    return True
                elif event.button() == Qt.MouseButton.ForwardButton:
                    if event.type() == QEvent.Type.MouseButtonPress:
                        self.navigate_history_forward()
                    return True
        return super().eventFilter(watched, event)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_win32_frameless_styles(int(self.winId()))
        if not getattr(self, "_initial_show_done", False):
            self._initial_show_done = True
            mv = getattr(self, "_media_viewer", None)
            if mv is not None and self.central_stack.currentWidget() == mv:
                mv.graphics_view.setFocus()
                self._schedule_single_shot(0, mv.graphics_view.setFocus)
            elif self.central_stack.currentWidget() == getattr(self, "startup_loading_page", None):
                pass
            else:
                self.left_nav_dock.setVisible(True)
                self.left_nav_dock.show()
                self.resizeDocks([self.left_nav_dock], [230], Qt.Horizontal)
                if hasattr(self.ribbon, "btn_toggle_nav_pane"):
                    self.ribbon.btn_toggle_nav_pane.setChecked(True)
                if self.central_stack.currentWidget() == self.grid_view:
                    self.grid_view.setFocus()
                    self._schedule_single_shot(0, self.grid_view.setFocus)
            if (
                getattr(self, "find_people_enabled", True)
                and "PYTEST_CURRENT_TEST" not in os.environ
                and self.catalog_model.rowCount() > 0
            ):
                self._schedule_single_shot(9500, self._maybe_start_startup_face_scan)
            if "PYTEST_CURRENT_TEST" not in os.environ:
                self._schedule_single_shot(450, self._maybe_show_first_run_setup_wizard)
            self._schedule_single_shot(5000, self._maybe_run_scheduled_catalog_backup)

    def nativeEvent(self, eventType, message):
        res = handle_win32_native_event(self, eventType, message)
        if res is not None:
            return res
        return super().nativeEvent(eventType, message)

    # -------------------------------------------------------------------------
    # Static Albums & Smart Albums
    # -------------------------------------------------------------------------
    def _refresh_albums_ui(self) -> None:
        from src.ui.main_window_albums import _refresh_albums_ui as _fn
        _fn(self)

    def add_media_to_album(self, album_id: int, media_ids: Sequence[int]) -> int:
        from src.ui.main_window_albums import add_media_to_album as _fn
        return _fn(self, album_id, media_ids)

    def create_album_from_media(self, media_ids: Sequence[int]) -> int | None:
        from src.ui.main_window_albums import create_album_from_media as _fn
        return _fn(self, media_ids)

    def save_group_as_album(self, group_title: str, media_ids: list[int]) -> int | None:
        from src.ui.main_window_albums import save_group_as_album as _fn
        return _fn(self, group_title, media_ids)

    def remove_media_from_album(self, album_id: int, media_ids: Sequence[int]) -> int:
        from src.ui.main_window_albums import remove_media_from_album as _fn
        return _fn(self, album_id, media_ids)

    def set_album_cover(self, album_id: int, media_id: int) -> None:
        from src.ui.main_window_albums import set_album_cover as _fn
        _fn(self, album_id, media_id)

    def set_smart_album_cover(self, smart_album_id: int, media_id: int) -> None:
        from src.ui.main_window_albums import set_smart_album_cover as _fn
        _fn(self, smart_album_id, media_id)

    def _open_cover_picker_dialog(self, title: str, candidates: list[dict[str, Any]], on_picked: Any) -> None:
        from src.ui.main_window_albums import _open_cover_picker_dialog as _fn
        _fn(self, title, candidates, on_picked)

    def _on_set_album_cover_requested(self, album_id: int, album_name: str) -> None:
        from src.ui.main_window_albums import _on_set_album_cover_requested as _fn
        _fn(self, album_id, album_name)

    def _on_set_smart_album_cover_requested(self, smart_album_id: int, album_name: str) -> None:
        from src.ui.main_window_albums import _on_set_smart_album_cover_requested as _fn
        _fn(self, smart_album_id, album_name)

    def _on_new_album_requested(self) -> None:
        from src.ui.main_window_albums import _on_new_album_requested as _fn
        _fn(self)

    def _on_rename_album_requested(self, album_id: int, current_name: str) -> None:
        from src.ui.main_window_albums import _on_rename_album_requested as _fn
        _fn(self, album_id, current_name)

    def _on_delete_album_requested(self, album_id: int, current_name: str) -> None:
        from src.ui.main_window_albums import _on_delete_album_requested as _fn
        _fn(self, album_id, current_name)

    def _on_delete_albums_requested(self, albums: list[tuple[int, str]]) -> None:
        from src.ui.main_window_albums import _on_delete_albums_requested as _fn
        _fn(self, albums)

    def _on_new_smart_album_requested(self, initial_name: str = '', initial_rules: dict[str, Any] | None = None) -> None:
        from src.ui.main_window_albums import _on_new_smart_album_requested as _fn
        _fn(self, initial_name, initial_rules)

    def _on_edit_smart_album_requested(self, smart_album_id: int) -> None:
        from src.ui.main_window_albums import _on_edit_smart_album_requested as _fn
        _fn(self, smart_album_id)

    def _on_rename_smart_album_requested(self, smart_album_id: int, current_name: str) -> None:
        from src.ui.main_window_albums import _on_rename_smart_album_requested as _fn
        _fn(self, smart_album_id, current_name)

    def _on_delete_smart_album_requested(self, smart_album_id: int, current_name: str) -> None:
        from src.ui.main_window_albums import _on_delete_smart_album_requested as _fn
        _fn(self, smart_album_id, current_name)

    def _on_delete_smart_albums_requested(self, smart_albums: list[tuple[int, str]]) -> None:
        from src.ui.main_window_albums import _on_delete_smart_albums_requested as _fn
        _fn(self, smart_albums)

    def _build_rules_dict_from_current_filter(self) -> dict[str, Any]:
        from src.ui.main_window_albums import _build_rules_dict_from_current_filter as _fn
        return _fn(self)

    def _on_save_filter_as_smart_album_requested(self) -> None:
        from src.ui.main_window_albums import _on_save_filter_as_smart_album_requested as _fn
        _fn(self)


    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.WinIdChange:
            log_video_window_anomaly(self, "WINID_CHANGE", f"state={self.windowState()} geo={self.geometry()}")
            if self.isVisible() and not getattr(self, "_is_shutting_down", False):
                apply_win32_frameless_styles(int(self.winId()))
        return super().event(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            log_video_window_anomaly(self, "STATE_CHANGE", f"state={self.windowState()} geo={self.geometry()}")
            if hasattr(self, "ribbon") and hasattr(self.ribbon, "update_window_controls"):
                self.ribbon.update_window_controls()

    def _ensure_image_basket(self) -> Any:
        if getattr(self, "_image_basket_ctrl", None) is None:
            from src.ui.image_basket import ImageBasketController

            self._image_basket_ctrl = ImageBasketController(self)
        return self._image_basket_ctrl

    def add_to_image_basket(self, media_ids: Sequence[int]) -> int:
        ids = [int(m) for m in media_ids if m is not None]
        if not ids:
            return 0
        return int(self._ensure_image_basket().add_media_ids(ids))

    def toggle_selection_in_basket(self, media_ids: Sequence[int] | None = None) -> None:
        ids = list(media_ids) if media_ids is not None else list(self.get_active_target_ids())
        if not ids:
            return
        ctrl = self._ensure_image_basket()
        added = ctrl.toggle_media_ids(ids)
        n = len(ids)
        self.show_status_message(
            f"{'Added' if added else 'Removed'} {n} item{'s' if n != 1 else ''} {'to' if added else 'from'} Basket",
            2200,
        )

    def _on_central_stack_changed(self, _index: int = -1) -> None:
        self._update_status_grid_button()
        self._sync_window_title_for_current_view()
        if getattr(self, "_image_basket_ctrl", None) is not None:
            self._image_basket_ctrl.sync_visibility_for_current_view()

    def _sync_window_title_for_current_view(self) -> None:
        ws = getattr(self, "_active_create_workspace", None)
        if ws is not None:
            self.setWindowTitle(f"{ws.display_title} - Essentials Photo Gallery")
            return
        w = self.central_stack.currentWidget() if hasattr(self, "central_stack") else None
        if w is None:
            return
        if w == getattr(self, "_media_viewer", None):
            cur_p = getattr(self._media_viewer, "current_file_path", None)
            if cur_p:
                self.setWindowTitle(f"{cur_p.name} - Essentials Photo Gallery")
            else:
                self.setWindowTitle("Essentials Photo Gallery")
        elif w == getattr(self, "_map_view", None):
            self.setWindowTitle("Map - Essentials Photo Gallery")
        elif w == getattr(self, "_people_directory_view", None):
            self.setWindowTitle("People - Essentials Photo Gallery")
        elif w == getattr(self, "_albums_view", None):
            self.setWindowTitle("Albums - Essentials Photo Gallery")
        elif w == getattr(self, "_timeline_view", None):
            yr = self._timeline_view.current_year() if self._timeline_view.current_level() == "months" else None
            self.setWindowTitle(f"Timeline · {yr} - Essentials Photo Gallery" if yr is not None else "Timeline - Essentials Photo Gallery")
        elif w == getattr(self, "_category_grid_view", None):
            tmap = {"places": "Places", "cameras": "Cameras", "subjects": "Subjects"}
            self.setWindowTitle(f"{tmap.get(self._category_grid_view.current_mode(), 'Browse')} - Essentials Photo Gallery")
        elif w == getattr(self, "_compare_view", None):
            self.setWindowTitle("Compare - Essentials Photo Gallery")
        elif w == getattr(self, "_batch_people_view", None):
            self.setWindowTitle("Batch People Tagging - Essentials Photo Gallery")
        elif w == getattr(self, "_duplicate_finder_view", None):
            self.setWindowTitle("Find Duplicates & Bursts - Essentials Photo Gallery")
        elif w == getattr(self, "_import_workspace", None):
            self.setWindowTitle("Import - Essentials Photo Gallery")
        else:
            self.setWindowTitle("Essentials Photo Gallery")

    def setWindowTitle(self, title: str) -> None:
        super().setWindowTitle(title)
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "lbl_app_title"):
            self.ribbon.lbl_app_title.setText(title)

    def closeEvent(self, event) -> None:
        if getattr(self, "_active_create_workspace", None) is not None:
            if not self.close_create_workspace():
                event.ignore()
                return
        mv_v = getattr(self, "_media_viewer", None)
        if (
            hasattr(self, "central_stack")
            and mv_v is not None
            and self.central_stack.currentWidget() == mv_v
        ):
            if getattr(mv_v, "_inline_text_input", None) is not None:
                mv_v._commit_inline_text()
            if getattr(mv_v, "_active_movable_element", None) is not None and hasattr(
                mv_v, "_finalize_movable_markup"
            ):
                mv_v._finalize_movable_markup()
            if mv_v.has_unsaved_adjustments():
                if not mv_v.prompt_save_changes_if_needed("close"):
                    event.ignore()
                    return
        if getattr(self, "_single_instance_server", None) is not None: self._single_instance_server.close()
        if getattr(self, "_timeline_view", None) is not None: self._timeline_view.shutdown_workers()
        if getattr(self, "_category_grid_view", None) is not None: self._category_grid_view.shutdown_workers()
        if getattr(self, "_import_workspace", None) is not None: self._import_workspace.shutdown_workers()
        if mv_v is not None and hasattr(mv_v, "_prefetch_cache"): mv_v._prefetch_cache.shutdown()
        self._save_app_state()
        self.hide()
        self.shutdown()
        super().closeEvent(event)
