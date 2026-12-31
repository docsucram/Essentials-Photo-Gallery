"""
Unified Google Picasa 3 import dialog (`My Library` & `Specific Folder…`) with
virtualized folder table, chunked live-updating batch import, and Registry->DB migration.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QModelIndex, QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from src.core.picasa_importer import (
    PicasaImportPlan,
    apply_picasa_import,
    apply_picasa_import_batch,
    count_plan_catalog_matches,
    scan_library_picasa_folders,
    scan_picasa_tree,
)
from src.db.repository import CatalogRepository
from src.ui.app_state_helper import get_app_settings
from src.ui.picasa_folder_table_model import (
    STATUS_IMPORTED,
    STATUS_IMPORTING,
    PicasaFolderTableModel,
    plural,
)
from src.ui.theme_tokens import (
    build_combobox_qss,
    button_qss,
    dialog_base_qss,
    get_theme_tokens,
    make_chevron_icon,
    menu_stylesheet,
    scrollbar_qss,
)

_IMPORTED_FOLDERS_KEY = "picasa_imported_folders"
_IMPORTED_MTIMES_KEY = "picasa_imported_folder_mtimes"
_INI_NAMES = (".picasa.ini", "Picasa.ini", "picasa.ini")


def _norm_folder_key(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def migrate_legacy_picasa_qsettings_to_db(repo: CatalogRepository | None) -> int:
    """One-time migration moving legacy Registry Picasa tracking keys into `folders.picasa_imported_mtime`.

    Skips immediately if neither legacy key exists. Deletes both keys after persisting to `catalog.db`.
    """
    if repo is None or not hasattr(repo, "mark_picasa_folders_imported_db"):
        return 0
    settings = get_app_settings()
    raw_folders = settings.value(_IMPORTED_FOLDERS_KEY, None)
    raw_mtimes = settings.value(_IMPORTED_MTIMES_KEY, None)
    if raw_folders is None and raw_mtimes is None:
        return 0

    merged: dict[str, int] = {}
    if isinstance(raw_folders, (list, tuple)):
        for p in raw_folders:
            if p:
                merged[_norm_folder_key(p)] = 0
    elif raw_folders:
        merged[_norm_folder_key(str(raw_folders))] = 0

    if isinstance(raw_mtimes, str) and raw_mtimes.strip():
        try:
            data = json.loads(raw_mtimes)
            if isinstance(data, dict):
                for k, v in data.items():
                    nk = _norm_folder_key(k)
                    try:
                        merged[nk] = int(v)
                    except (TypeError, ValueError):
                        merged.setdefault(nk, 0)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    updated = repo.mark_picasa_folders_imported_db(merged) if merged else 0
    settings.remove(_IMPORTED_FOLDERS_KEY)
    settings.remove(_IMPORTED_MTIMES_KEY)
    return updated


def get_imported_picasa_folders(repo: CatalogRepository | None = None) -> set[str]:
    """Returns normalized folder paths whose Picasa metadata has already been imported."""
    if repo is not None and hasattr(repo, "get_picasa_imported_mtimes"):
        migrate_legacy_picasa_qsettings_to_db(repo)
        return set(repo.get_picasa_imported_mtimes().keys())
    settings = get_app_settings()
    raw = settings.value(_IMPORTED_FOLDERS_KEY, [])
    if isinstance(raw, (list, tuple)):
        return {_norm_folder_key(p) for p in raw if p}
    if raw:
        return {_norm_folder_key(str(raw))}
    return set()


def get_imported_picasa_folder_mtimes(repo: CatalogRepository | None = None) -> dict[str, int]:
    """Returns `{norm_folder_key: recorded_ini_mtime}` from `catalog.db` (or legacy settings if no repo)."""
    if repo is not None and hasattr(repo, "get_picasa_imported_mtimes"):
        migrate_legacy_picasa_qsettings_to_db(repo)
        return repo.get_picasa_imported_mtimes()
    settings = get_app_settings()
    raw = settings.value(_IMPORTED_MTIMES_KEY, "")
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return {}
        out: dict[str, int] = {}
        for k, v in data.items():
            try:
                out[_norm_folder_key(k)] = int(v)
            except (TypeError, ValueError):
                continue
        return out
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}


def mark_picasa_folders_imported(
    paths: list[str | Path] | set[str | Path],
    *,
    folder_mtimes: dict[str, int] | None = None,
    unresolved_faces_by_folder: dict[str, int] | None = None,
    repo: CatalogRepository | None = None,
) -> None:
    """Persists normalized folder paths and optional `.picasa.ini` mtimes to `catalog.db` when `repo` is given."""
    if not paths and not folder_mtimes:
        return
    if repo is not None and hasattr(repo, "mark_picasa_folders_imported_db"):
        migrate_legacy_picasa_qsettings_to_db(repo)
        payload: dict[str, int] = {}
        for p in paths or ():
            if p:
                payload[_norm_folder_key(p)] = 0
        if folder_mtimes:
            for k, v in folder_mtimes.items():
                try:
                    payload[_norm_folder_key(k)] = int(v)
                except (TypeError, ValueError):
                    payload.setdefault(_norm_folder_key(k), 0)
        if payload:
            repo.mark_picasa_folders_imported_db(
                payload,
                unresolved_faces_by_folder=unresolved_faces_by_folder,
            )
        return

    settings = get_app_settings()
    existing = get_imported_picasa_folders()
    for p in paths or ():
        if p:
            existing.add(_norm_folder_key(p))
    if folder_mtimes:
        mtimes = get_imported_picasa_folder_mtimes()
        for k, v in folder_mtimes.items():
            nk = _norm_folder_key(k)
            existing.add(nk)
            try:
                mtimes[nk] = int(v)
            except (TypeError, ValueError):
                continue
        settings.setValue(_IMPORTED_MTIMES_KEY, json.dumps(mtimes))
    settings.setValue(_IMPORTED_FOLDERS_KEY, sorted(existing))


def _resolve_theme_name(parent: QWidget | None = None, theme_name: str | None = None) -> str:
    if theme_name:
        return str(theme_name)
    for cand in (parent, parent.window() if parent is not None else None):
        if cand is not None:
            t = getattr(cand, "current_theme", None)
            if t:
                return str(t)
    try:
        val = str(get_app_settings().value("theme", "wlpg_aero") or "").strip()
        if val:
            return val
    except Exception:
        pass
    return "wlpg_aero"


def _apply_dark_titlebar(dlg: QWidget, is_dark: bool) -> None:
    try:
        from src.ui.win32_frame import apply_windows_dark_titlebar

        apply_windows_dark_titlebar(dlg, bool(is_dark))
        QTimer.singleShot(0, lambda d=dlg, dark=bool(is_dark): apply_windows_dark_titlebar(d, dark))
    except Exception:
        pass


class _FnWorker(QRunnable):
    """Retained QRunnable executing `fn()` off-thread and invoking completion callback."""

    def __init__(self, fn: Callable[[], Any], on_done: Callable[[Any, Any], None]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._fn = fn
        self._on_done = on_done

    @Slot()
    def run(self) -> None:
        try:
            res = self._fn()
            self._on_done(res, None)
        except Exception as exc:
            try:
                self._on_done(None, str(exc))
            except RuntimeError:
                pass


class _WorkerSignals(QObject):
    folder_scan_done = Signal(int, object, object, object)     # gen, plan, (matched, unmatched), err
    folder_import_progress = Signal(int, int, int)             # gen, done_entries, total_entries
    folder_import_done = Signal(int, object, object)           # gen, stats, err
    lib_scan_done = Signal(int, object, object, object)        # gen, rows, xml_path, err
    lib_scan_progress = Signal(int, int, int, int)             # gen, checked, total, found
    batch_import_progress = Signal(int, int, int)              # gen, done_folders, total_folders
    batch_chunk_committed = Signal(int, object)                # gen, list[norm_key]
    batch_import_done = Signal(int, object, object)            # gen, stats, err
    single_row_import_done = Signal(int, str, object, object)  # gen, norm_key, stats, err


class PicasaImportDialog(QDialog):
    """Unified Google Picasa metadata import hub supporting `My Library` and `Specific Folder…`."""

    SCOPE_LIBRARY = "library"
    SCOPE_FOLDER = "folder"

    def __init__(
        self,
        repo: CatalogRepository,
        initial_dir: str = "",
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
        contacts_xml_path: str = "",
        initial_scope: str | None = None,
        pending_only: bool = False,
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self._engine = getattr(repo, "engine", None)
        self._plan: PicasaImportPlan | None = None
        self.import_stats: dict[str, int] | None = None
        self.any_imported: bool = False
        self._contacts_xml_path: str = str(contacts_xml_path or "")
        self._scan_gen: int = 0
        self._import_gen: int = 0
        self._busy_importing: bool = False
        self._closed: bool = False
        self._last_import_summary: str = ""
        self._collapsed_height: int | None = None
        self._row_prev_status: dict[str, str] = {}
        self._cancel_event = threading.Event()
        self._active_workers: set[QRunnable] = set()

        if initial_scope in (self.SCOPE_LIBRARY, self.SCOPE_FOLDER):
            self._scope = initial_scope
        else:
            self._scope = self.SCOPE_FOLDER if str(initial_dir or "").strip() else self.SCOPE_LIBRARY

        self._tok = get_theme_tokens(_resolve_theme_name(parent, theme_name))
        self._is_dark = bool(self._tok.is_dark)

        self._sigs = _WorkerSignals(self)
        self._sigs.folder_scan_done.connect(self._on_folder_scan_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.folder_import_progress.connect(self._on_folder_import_progress, Qt.ConnectionType.QueuedConnection)
        self._sigs.folder_import_done.connect(self._on_folder_import_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.lib_scan_done.connect(self._on_lib_scan_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.lib_scan_progress.connect(self._on_lib_scan_progress, Qt.ConnectionType.QueuedConnection)
        self._sigs.batch_import_progress.connect(self._on_batch_import_progress, Qt.ConnectionType.QueuedConnection)
        self._sigs.batch_chunk_committed.connect(self._on_batch_chunk_committed, Qt.ConnectionType.QueuedConnection)
        self._sigs.batch_import_done.connect(self._on_batch_import_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.single_row_import_done.connect(self._on_single_row_import_done, Qt.ConnectionType.QueuedConnection)

        self.setObjectName("PicasaImportDialog")
        self.setWindowTitle("Import from Google Picasa")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumSize(780, 500)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 14, 16, 12)
        vbox.setSpacing(10)

        # Scope switcher
        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        self._scope_group = QButtonGroup(self)
        self.btn_scope_library = QPushButton("My Library", self)
        self.btn_scope_library.setCheckable(True)
        self.btn_scope_folder = QPushButton("Specific Folder…", self)
        self.btn_scope_folder.setCheckable(True)
        self._scope_group.addButton(self.btn_scope_library)
        self._scope_group.addButton(self.btn_scope_folder)
        scope_row.addWidget(self.btn_scope_library)
        scope_row.addWidget(self.btn_scope_folder)
        scope_row.addStretch(1)
        vbox.addLayout(scope_row)

        # Specific Folder controls (shown only in folder scope)
        self._folder_panel = QWidget(self)
        fp_lay = QVBoxLayout(self._folder_panel)
        fp_lay.setContentsMargins(0, 0, 0, 0)
        fp_lay.setSpacing(6)
        row_dir = QHBoxLayout()
        row_dir.setSpacing(8)
        self.txt_root = QLineEdit(initial_dir, self._folder_panel)
        self.txt_root.setPlaceholderText("Select photo folder…")
        self.txt_root.returnPressed.connect(self._on_scan_folder)
        self.btn_browse = QPushButton("Browse…", self._folder_panel)
        self.btn_browse.clicked.connect(self._on_browse)
        row_dir.addWidget(self.txt_root, 1)
        row_dir.addWidget(self.btn_browse)
        fp_lay.addLayout(row_dir)
        self.chk_subfolders = QCheckBox("Include subfolders", self._folder_panel)
        self.chk_subfolders.setChecked(True)
        self.chk_subfolders.toggled.connect(self._on_scan_folder)
        fp_lay.addWidget(self.chk_subfolders)
        vbox.addWidget(self._folder_panel)

        # Live aggregate summary card
        self.summary_card = QFrame(self)
        self.summary_card.setObjectName("PicasaSummaryCard")
        card_lay = QVBoxLayout(self.summary_card)
        card_lay.setContentsMargins(12, 10, 12, 10)
        card_lay.setSpacing(6)

        self.lbl_summary = QLabel("", self.summary_card)
        self.lbl_summary.setWordWrap(True)
        card_lay.addWidget(self.lbl_summary)

        self._contacts_notice = QWidget(self.summary_card)
        cn_lay = QHBoxLayout(self._contacts_notice)
        cn_lay.setContentsMargins(0, 2, 0, 0)
        cn_lay.setSpacing(8)
        self.lbl_contacts_notice = QLabel("", self._contacts_notice)
        self.lbl_contacts_notice.setWordWrap(True)
        self.btn_locate_contacts = QPushButton("Locate contacts.xml…", self._contacts_notice)
        self.btn_locate_contacts.clicked.connect(self._on_browse_contacts_xml)
        cn_lay.addWidget(self.lbl_contacts_notice, 1)
        cn_lay.addWidget(self.btn_locate_contacts)
        self._contacts_notice.setVisible(False)
        card_lay.addWidget(self._contacts_notice)

        self.lbl_unmatched_notice = QLabel("", self.summary_card)
        self.lbl_unmatched_notice.setWordWrap(True)
        self.lbl_unmatched_notice.setVisible(False)
        card_lay.addWidget(self.lbl_unmatched_notice)

        vbox.addWidget(self.summary_card)

        # Library folder table panel (shown only in library scope)
        self._library_panel = QWidget(self)
        lp_lay = QVBoxLayout(self._library_panel)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(6)

        tbl_bar = QHBoxLayout()
        tbl_bar.setSpacing(6)
        self._filter_group = QButtonGroup(self)
        self.btn_filter_all = QPushButton("All (0)", self._library_panel)
        self.btn_filter_all.setCheckable(True)
        self.btn_filter_all.setChecked(not pending_only)
        self.btn_filter_pending = QPushButton("Pending (0)", self._library_panel)
        self.btn_filter_pending.setCheckable(True)
        self.btn_filter_pending.setChecked(bool(pending_only))
        self._filter_group.addButton(self.btn_filter_all)
        self._filter_group.addButton(self.btn_filter_pending)
        tbl_bar.addWidget(self.btn_filter_all)
        tbl_bar.addWidget(self.btn_filter_pending)
        self.txt_filter_folders = QLineEdit(self._library_panel)
        self.txt_filter_folders.setObjectName("PicasaFolderFilterInput")
        self.txt_filter_folders.setPlaceholderText("Filter folders…")
        self.txt_filter_folders.setClearButtonEnabled(True)
        self.txt_filter_folders.setMinimumWidth(140)
        tbl_bar.addWidget(self.txt_filter_folders, 1)
        self.btn_select_pending = QPushButton("Select Pending", self._library_panel)
        self.btn_select_none = QPushButton("Select None", self._library_panel)
        tbl_bar.addWidget(self.btn_select_pending)
        tbl_bar.addWidget(self.btn_select_none)
        lp_lay.addLayout(tbl_bar)

        self.table_model = PicasaFolderTableModel(self)
        if pending_only:
            self.table_model.set_pending_only(True)
        self.table_view = QTableView(self._library_panel)
        self.table_view.setModel(self.table_model)
        self.table_view.setMinimumHeight(220)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table_view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table_view.setShowGrid(False)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.verticalHeader().setDefaultSectionSize(28)
        self.table_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self._on_table_context_menu)
        hdr = self.table_view.horizontalHeader()
        hdr.setSectionResizeMode(PicasaFolderTableModel.COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table_view.setColumnWidth(PicasaFolderTableModel.COL_CHECK, 32)
        hdr.setSectionResizeMode(PicasaFolderTableModel.COL_FOLDER, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(PicasaFolderTableModel.COL_META, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(PicasaFolderTableModel.COL_STATUS, QHeaderView.ResizeMode.Fixed)
        self.table_view.setColumnWidth(PicasaFolderTableModel.COL_STATUS, 110)
        lp_lay.addWidget(self.table_view, 1)

        vbox.addWidget(self._library_panel, 1)

        self.table_model.dataChanged.connect(self._on_model_changed)
        self.table_model.modelReset.connect(self._on_model_changed)
        self.btn_filter_all.toggled.connect(self._on_filter_toggled)
        self.txt_filter_folders.textChanged.connect(self.table_model.set_filter_text)
        self.btn_select_pending.clicked.connect(self.table_model.select_pending)
        self.btn_select_none.clicked.connect(self.table_model.select_none)

        # Progress bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setVisible(False)
        vbox.addWidget(self.progress_bar)

        # Shared collapsed Customize drawer
        self.btn_customize = QPushButton("Customize what to import", self)
        self.btn_customize.setObjectName("PicasaCustomizeToggle")
        self.btn_customize.setFlat(True)
        self.btn_customize.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_customize.setIconSize(QSize(12, 12))
        self.btn_customize.setIcon(make_chevron_icon(expanded=False, color=self._tok.text_secondary, size=12))
        vbox.addWidget(self.btn_customize, 0, Qt.AlignmentFlag.AlignLeft)

        self._opts_box = QWidget(self)
        opts_lay = QVBoxLayout(self._opts_box)
        opts_lay.setContentsMargins(14, 2, 0, 4)
        opts_lay.setSpacing(6)

        self.chk_stars = QCheckBox("Starred photos", self._opts_box)
        self.chk_stars.setChecked(True)
        self.chk_captions = QCheckBox("Captions && descriptions", self._opts_box)
        self.chk_captions.setChecked(True)
        self.chk_tags = QCheckBox("Keywords && tags", self._opts_box)
        self.chk_tags.setChecked(True)
        self.chk_faces = QCheckBox("People && face regions", self._opts_box)
        self.chk_faces.setChecked(True)
        self.chk_albums = QCheckBox("Albums", self._opts_box)
        self.chk_albums.setChecked(True)

        for chk in (self.chk_stars, self.chk_captions, self.chk_tags, self.chk_faces, self.chk_albums):
            opts_lay.addWidget(chk)

        row_star_mode = QHBoxLayout()
        row_star_mode.setSpacing(8)
        lbl_star_mode = QLabel("Starred photos as:", self._opts_box)
        self.cmb_star_mode = QComboBox(self._opts_box)
        self.cmb_star_mode.addItem("Favourites (♥)", "favourites")
        self.cmb_star_mode.addItem("5 Stars (★★★★★)", "five_stars")
        self.cmb_star_mode.addItem("Both (♥ + 5 Stars)", "both")
        row_star_mode.addWidget(lbl_star_mode)
        row_star_mode.addWidget(self.cmb_star_mode, 1)
        opts_lay.addLayout(row_star_mode)

        self.chk_only_empty_captions = QCheckBox("Only fill empty captions", self._opts_box)
        self.chk_only_empty_captions.setChecked(True)
        self.chk_only_empty_captions.setToolTip(
            "When checked, existing captions in your library are preserved."
        )
        opts_lay.addWidget(self.chk_only_empty_captions)

        row_xml = QHBoxLayout()
        row_xml.setSpacing(8)
        self._xml_row_widget = QWidget(self._opts_box)
        self._xml_row_widget.setLayout(row_xml)
        row_xml.setContentsMargins(0, 0, 0, 0)
        lbl_xml_title = QLabel("contacts.xml:", self._xml_row_widget)
        self.lbl_contacts_path = QLabel("Not found", self._xml_row_widget)
        self.lbl_contacts_path.setObjectName("PicasaContactsPathLabel")
        self.lbl_contacts_path.setWordWrap(False)
        self.btn_browse_contacts = QPushButton("Browse…", self._xml_row_widget)
        self.btn_browse_contacts.clicked.connect(self._on_browse_contacts_xml)
        row_xml.addWidget(lbl_xml_title)
        row_xml.addWidget(self.lbl_contacts_path, 1)
        row_xml.addWidget(self.btn_browse_contacts)
        opts_lay.addWidget(self._xml_row_widget)

        self.chk_stars.toggled.connect(self.cmb_star_mode.setEnabled)
        self.chk_captions.toggled.connect(self.chk_only_empty_captions.setEnabled)
        self.chk_faces.toggled.connect(self._sync_faces_controls)
        self._opts_box.setVisible(False)
        vbox.addWidget(self._opts_box)
        self.btn_customize.clicked.connect(self._toggle_opts)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton("Close", self)
        self.btn_cancel.clicked.connect(self._on_close_or_cancel)
        self.btn_import = QPushButton("Import Selected", self)
        self.btn_import.setDefault(True)
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self._on_import_clicked)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_import)
        vbox.addLayout(btn_row)

        self._apply_theme()
        self._refresh_contacts_label()

        if self._scope == self.SCOPE_LIBRARY:
            self.btn_scope_library.setChecked(True)
        else:
            self.btn_scope_folder.setChecked(True)
        self.btn_scope_library.toggled.connect(self._on_scope_toggled)
        self._sync_scope_ui(trigger_scan=True)

    def _apply_theme(self) -> None:
        tok = self._tok
        self.setStyleSheet(
            dialog_base_qss(theme_name=tok.name)
            + f"QDialog#PicasaImportDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            + f"QFrame#PicasaSummaryCard {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 6px; }}"
            + f"QPushButton#PicasaCustomizeToggle {{ border: none; background: transparent; color: {tok.text_secondary}; text-align: left; padding: 2px 0px; font-size: 8.5pt; }}"
            + f"QPushButton#PicasaCustomizeToggle:hover {{ color: {tok.text_primary}; }}"
            + f"QLabel#PicasaContactsPathLabel {{ color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; }}"
            + f"QTableView {{ background-color: {tok.bg_input}; alternate-background-color: {tok.bg_card}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; border-radius: 4px; selection-background-color: {tok.selection_bg}; selection-color: {tok.selection_text}; }}"
            + f"QHeaderView::section {{ background-color: {tok.bg_card}; color: {tok.text_primary}; border: none; border-bottom: 1px solid {tok.border_subtle}; padding: 4px 6px; font-weight: 600; }}"
            + f"QProgressBar {{ background-color: {tok.bg_input}; border: none; border-radius: 3px; }}"
            + f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
            + scrollbar_qss(theme_name=tok.name)
        )
        seg_qss = (
            button_qss("secondary", theme_name=tok.name, compact=True)
            + f"QPushButton:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border-color: {tok.accent}; font-weight: 600; }}"
            + f"QPushButton:checked:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
        )
        for b in (self.btn_scope_library, self.btn_scope_folder, self.btn_filter_all, self.btn_filter_pending):
            b.setStyleSheet(seg_qss)
        self.btn_select_pending.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_select_none.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.lbl_summary.setStyleSheet(f"color: {tok.text_primary}; background: transparent;")
        self.lbl_contacts_notice.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.4pt; background: transparent;")
        self.lbl_unmatched_notice.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.4pt; background: transparent;")
        self.btn_browse.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self.btn_locate_contacts.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_browse_contacts.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_cancel.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self.btn_import.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.cmb_star_mode.setStyleSheet(build_combobox_qss(self._is_dark))

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_dark_titlebar(self, self._is_dark)

    def _toggle_opts(self) -> None:
        vis = self._opts_box.isHidden()
        if vis:
            self._collapsed_height = self.height()
            self._opts_box.setVisible(True)
            self.btn_customize.setIcon(make_chevron_icon(expanded=True, color=self._tok.text_secondary, size=12))
            delta_h = max(180, self._opts_box.sizeHint().height())
            target_h = self._collapsed_height + delta_h
            scr = self.screen() or QGuiApplication.primaryScreen()
            if scr is not None:
                target_h = min(target_h, max(self.minimumHeight(), scr.availableGeometry().height() - 80))
            self.resize(self.width(), max(self._collapsed_height, target_h))
        else:
            self._opts_box.setVisible(False)
            self.btn_customize.setIcon(make_chevron_icon(expanded=False, color=self._tok.text_secondary, size=12))
            if self._collapsed_height is not None:
                self.resize(self.width(), self._collapsed_height)
        self._sync_contacts_picker_visibility()

    def _sync_contacts_picker_visibility(self) -> None:
        """Keep at most one contacts.xml picker visible at a time."""
        notice_vis = not self._contacts_notice.isHidden()
        if hasattr(self, "_xml_row_widget"):
            self._xml_row_widget.setVisible(not notice_vis)

    def _sync_faces_controls(self, enabled: bool) -> None:
        self.lbl_contacts_path.setEnabled(enabled)
        self.btn_browse_contacts.setEnabled(enabled)

    def _refresh_contacts_label(self) -> None:
        if self._contacts_xml_path:
            p = Path(self._contacts_xml_path)
            self.lbl_contacts_path.setText(str(p))
            self.lbl_contacts_path.setToolTip(str(p))
        else:
            self.lbl_contacts_path.setText("Auto-detect")
            self.lbl_contacts_path.setToolTip("Automatically searches the selected folder and Picasa AppData.")

    def _current_import_options(self) -> dict[str, Any]:
        return {
            "import_stars": self.chk_stars.isChecked(),
            "import_captions": self.chk_captions.isChecked(),
            "import_tags": self.chk_tags.isChecked(),
            "import_faces": self.chk_faces.isChecked(),
            "import_albums": self.chk_albums.isChecked(),
            "star_mode": str(self.cmb_star_mode.currentData() or "favourites"),
            "overwrite_captions": not self.chk_only_empty_captions.isChecked(),
        }

    def _on_scope_toggled(self, library_checked: bool) -> None:
        if self._busy_importing:
            return
        self._scope = self.SCOPE_LIBRARY if library_checked else self.SCOPE_FOLDER
        self._sync_scope_ui(trigger_scan=True)

    def _sync_scope_ui(self, *, trigger_scan: bool = False) -> None:
        is_lib = self._scope == self.SCOPE_LIBRARY
        self._library_panel.setVisible(is_lib)
        self._folder_panel.setVisible(not is_lib)
        self.lbl_unmatched_notice.setVisible(False)
        self._contacts_notice.setVisible(False)
        if is_lib:
            self.btn_import.setText("Import Selected")
            if trigger_scan:
                self._on_scan_library()
        else:
            self.btn_import.setText("Import")
            if trigger_scan:
                if self.txt_root.text().strip() and Path(self.txt_root.text().strip()).is_dir():
                    self._on_scan_folder()
                else:
                    self._plan = None
                    self.lbl_summary.setText("Select a folder to scan for Google Picasa metadata.")
                    self.progress_bar.setVisible(False)
                    self.btn_import.setEnabled(False)

    def _start_worker(self, fn: Callable[[], Any], on_done: Callable[[Any, Any], None]) -> None:
        w = _FnWorker(fn, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            on_done(res, err)

        w._on_done = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    def _on_browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Picasa Photo Folder", self.txt_root.text())
        if chosen:
            self.txt_root.setText(chosen)
            self._on_scan_folder()

    def _on_browse_contacts_xml(self) -> None:
        start_dir = str(Path(self._contacts_xml_path).parent) if self._contacts_xml_path else self.txt_root.text()
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Locate Picasa contacts.xml",
            start_dir,
            "Picasa Contacts (contacts.xml);;XML Files (*.xml);;All Files (*)",
        )
        if chosen:
            self._contacts_xml_path = chosen
            self._refresh_contacts_label()
            if self._scope == self.SCOPE_LIBRARY:
                self._on_scan_library()
            else:
                self._on_scan_folder()

    def _on_filter_toggled(self) -> None:
        self.table_model.set_pending_only(self.btn_filter_pending.isChecked())

    def _on_model_changed(self) -> None:
        if self._scope != self.SCOPE_LIBRARY or self._busy_importing:
            return
        self._refresh_library_summary()

    def _refresh_library_summary(self) -> None:
        total, pending = self.table_model.counts()
        self.btn_filter_all.setText(f"All ({total:,})")
        self.btn_filter_pending.setText(f"Pending ({pending:,})")
        if total == 0:
            self.lbl_summary.setText(
                "No folders with Google Picasa metadata (.picasa.ini) were found in your library."
            )
            self._contacts_notice.setVisible(False)
            self._sync_contacts_picker_visibility()
            self.btn_import.setText("Import Folders")
            self.btn_import.setEnabled(False)
            return

        sel = self.table_model.selected_summary()
        if self._last_import_summary:
            prefix = f"{self._last_import_summary}<br>"
        else:
            prefix = ""
        if sel["folders"] > 0:
            parts = [plural(sel["folders"], "folder") + " selected"]
            if sel["photos"]:
                parts.append(plural(sel["photos"], "photo"))
            if sel["faces"]:
                parts.append(plural(sel["faces"], "named face"))
            if sel["stars"]:
                parts.append(f"{sel['stars']:,} starred")
            if sel["albums"]:
                parts.append(plural(sel["albums"], "album"))
            line = " · ".join(parts)
            self.lbl_summary.setText(f"{prefix}<b>{line}</b>")
            self.btn_import.setText(f"Import {plural(sel['folders'], 'Folder')}")
            self.btn_import.setEnabled(True)
        else:
            self.lbl_summary.setText(
                f"{prefix}Found {plural(total, 'library folder')} with Picasa metadata "
                f"({pending:,} pending). Check folders to import."
            )
            self.btn_import.setText("Import Folders")
            self.btn_import.setEnabled(False)

        if sel["folders"] > 0:
            candidate_entries = self.table_model.checked_entries()
        else:
            candidate_entries = [e for e in self.table_model.all_entries() if e.status != STATUS_IMPORTED]
        unresolved_total = sum(
            e.unresolved_faces
            for e in candidate_entries
            if e.plan is None or e.plan.contacts_xml_path is None
        )
        if unresolved_total > 0:
            self.lbl_contacts_notice.setText(
                f"{plural(unresolved_total, 'face tag')} will be skipped because contacts.xml wasn't found "
                "(other metadata will still import)."
            )
            self.lbl_contacts_notice.setToolTip(
                "On your old PC, Picasa usually stored contacts.xml in "
                "AppData\\Local\\Google\\Picasa2\\contacts."
            )
            self._contacts_notice.setVisible(True)
        else:
            self._contacts_notice.setVisible(False)
        self._sync_contacts_picker_visibility()

    # ---- Library scan ----

    def _on_scan_library(self) -> None:
        if self._busy_importing or self._closed:
            return
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._scan_gen += 1
        gen = self._scan_gen
        self._last_import_summary = ""
        self.table_model.clear()
        self.btn_import.setEnabled(False)
        self._contacts_notice.setVisible(False)
        self.lbl_summary.setText("Scanning library folders for Google Picasa metadata…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        engine = self._engine
        fallback_repo = self.repo
        xml_override = self._contacts_xml_path or None

        def _work() -> tuple[list[Any], Path | None]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                migrate_legacy_picasa_qsettings_to_db(repo)
                return scan_library_picasa_folders(
                    repo,
                    contacts_xml_path=xml_override,
                    progress_cb=lambda c, t, f: self._safe_emit(self._sigs.lib_scan_progress, gen, c, t, f),
                    cancel_check=cancel_ev.is_set,
                )
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if err or not isinstance(res, tuple):
                self._safe_emit(self._sigs.lib_scan_done, gen, None, None, err or "Library scan failed")
            else:
                self._safe_emit(self._sigs.lib_scan_done, gen, res[0], res[1], None)

        self._start_worker(_work, _done)

    @Slot(int, int, int, int)
    def _on_lib_scan_progress(self, gen: int, checked: int, total: int, found: int) -> None:
        if self._closed or gen != self._scan_gen or self._scope != self.SCOPE_LIBRARY or self._busy_importing:
            return
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(checked, max(1, total)))
        self.lbl_summary.setText(
            f"Scanning library folders: {checked:,} / {total:,} checked · {found:,} with Picasa metadata…"
        )

    @Slot(int, object, object, object)
    def _on_lib_scan_done(self, gen: int, rows: Any, xml_path: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen or self._scope != self.SCOPE_LIBRARY:
            return
        self.progress_bar.setVisible(False)
        if err or not isinstance(rows, list):
            self.lbl_summary.setText(f"Could not scan library folders: {err}")
            return
        if xml_path is not None:
            self.lbl_contacts_path.setText(str(xml_path))
            self.lbl_contacts_path.setToolTip(str(xml_path))
        self.table_model.set_rows(rows)
        self._refresh_library_summary()

    # ---- Specific Folder scan ----

    def _on_scan_folder(self) -> None:
        if self._busy_importing or self._closed or self._scope != self.SCOPE_FOLDER:
            return
        root_str = self.txt_root.text().strip()
        if not root_str or not Path(root_str).is_dir():
            self._plan = None
            self.lbl_summary.setText("Please select a valid folder.")
            self._contacts_notice.setVisible(False)
            self.lbl_unmatched_notice.setVisible(False)
            self.btn_import.setEnabled(False)
            self.progress_bar.setVisible(False)
            return

        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._scan_gen += 1
        gen = self._scan_gen
        include_sub = self.chk_subfolders.isChecked()
        xml_override = self._contacts_xml_path or None
        engine = self._engine
        fallback_repo = self.repo

        self.btn_import.setEnabled(False)
        self._contacts_notice.setVisible(False)
        self.lbl_unmatched_notice.setVisible(False)
        self.lbl_summary.setText("Scanning for Google Picasa metadata…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        def _work() -> tuple[PicasaImportPlan, tuple[int, int]]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                migrate_legacy_picasa_qsettings_to_db(repo)
                plan = scan_picasa_tree(
                    root_str,
                    contacts_xml_path=xml_override,
                    include_subfolders=include_sub,
                    cancel_check=cancel_ev.is_set,
                )
                matches = count_plan_catalog_matches(repo, plan) if plan.entries and not cancel_ev.is_set() else (0, 0)
                return plan, matches
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if err or not isinstance(res, tuple):
                self._safe_emit(self._sigs.folder_scan_done, gen, None, (0, 0), err or "Scan failed")
            else:
                self._safe_emit(self._sigs.folder_scan_done, gen, res[0], res[1], None)

        self._start_worker(_work, _done)

    @Slot(int, object, object, object)
    def _on_folder_scan_done(self, gen: int, plan: Any, matches: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen or self._busy_importing or self._scope != self.SCOPE_FOLDER:
            return
        self.progress_bar.setVisible(False)
        if err or plan is None:
            self._plan = None
            self.lbl_summary.setText(f"Could not scan folder: {err}")
            self.btn_import.setEnabled(False)
            return

        self._plan = plan
        if plan.contacts_xml_path is not None:
            self.lbl_contacts_path.setText(str(plan.contacts_xml_path))
            self.lbl_contacts_path.setToolTip(str(plan.contacts_xml_path))
        elif plan.unresolved_faces_count > 0:
            self.lbl_contacts_path.setText("Not found (auto-detect)")
            self.lbl_contacts_path.setToolTip("contacts.xml was not found automatically. Click Browse… to locate it.")
        elif not self._contacts_xml_path:
            self.lbl_contacts_path.setText("Auto-detect")
            self.lbl_contacts_path.setToolTip("Automatically searches the selected folder and Picasa AppData.")

        if not plan.entries:
            scope = "this folder or its subfolders" if self.chk_subfolders.isChecked() else "this folder"
            self.lbl_summary.setText(f"No Google Picasa metadata was found in {scope}.")
            if plan.unresolved_faces_count > 0 and plan.contacts_xml_path is None:
                self.lbl_contacts_notice.setText(
                    f"{plural(plan.unresolved_faces_count, 'face tag')} will be skipped because contacts.xml wasn't found."
                )
                self.lbl_contacts_notice.setToolTip(
                    "On your old PC, Picasa usually stored contacts.xml in "
                    "AppData\\Local\\Google\\Picasa2\\contacts."
                )
                self._contacts_notice.setVisible(True)
            else:
                self._contacts_notice.setVisible(False)
            self._sync_contacts_picker_visibility()
            self.btn_import.setEnabled(False)
            return

        parts: list[str] = [plural(len(plan.entries), "photo")]
        if plan.stars_count:
            parts.append(f"{plan.stars_count:,} starred")
        if plan.captions_count:
            parts.append(plural(plan.captions_count, "caption"))
        if plan.tags_count:
            parts.append(plural(plan.tags_count, "tag"))
        if plan.faces_count:
            parts.append(plural(plan.faces_count, "named face"))
        if plan.albums:
            parts.append(plural(len(plan.albums), "album"))
        folder_suffix = f" across {plural(plan.ini_files, 'folder')}" if plan.ini_files > 1 else ""
        self.lbl_summary.setText(f"<b>{' · '.join(parts)}</b>{folder_suffix}")

        if plan.unresolved_faces_count > 0 and plan.contacts_xml_path is None:
            self.lbl_contacts_notice.setText(
                f"{plural(plan.unresolved_faces_count, 'face tag')} will be skipped because contacts.xml wasn't found "
                "(other metadata will still import)."
            )
            self.lbl_contacts_notice.setToolTip(
                "On your old PC, Picasa usually stored contacts.xml in "
                "AppData\\Local\\Google\\Picasa2\\contacts."
            )
            self._contacts_notice.setVisible(True)
        else:
            self._contacts_notice.setVisible(False)
        self._sync_contacts_picker_visibility()

        _matched, unmatched = matches if isinstance(matches, tuple) else (0, 0)
        if unmatched > 0:
            self.lbl_unmatched_notice.setText(
                f"Note: {plural(unmatched, 'item')} in folders not yet added to your library will be skipped."
            )
            self.lbl_unmatched_notice.setVisible(True)
        else:
            self.lbl_unmatched_notice.setVisible(False)

        self.btn_import.setEnabled(True)

    # ---- Import actions ----

    def _safe_emit(self, sig: Any, *args: Any) -> None:
        if self._closed:
            return
        try:
            sig.emit(*args)
        except RuntimeError:
            pass

    def _set_controls_enabled_for_import(self, enabled: bool) -> None:
        self.btn_scope_library.setEnabled(enabled)
        self.btn_scope_folder.setEnabled(enabled)
        self.btn_filter_all.setEnabled(enabled)
        self.btn_filter_pending.setEnabled(enabled)
        self.txt_filter_folders.setEnabled(enabled)
        self.btn_select_pending.setEnabled(enabled)
        self.btn_select_none.setEnabled(enabled)
        self.table_view.setEnabled(enabled)
        self.btn_browse.setEnabled(enabled)
        self.txt_root.setEnabled(enabled)
        self.chk_subfolders.setEnabled(enabled)
        self.btn_locate_contacts.setEnabled(enabled)
        self.btn_browse_contacts.setEnabled(enabled)
        self._opts_box.setEnabled(enabled)
        self.btn_import.setEnabled(enabled)

    def _on_import_clicked(self) -> None:
        if self._scope == self.SCOPE_LIBRARY:
            self._start_batch_library_import()
        else:
            self._start_single_folder_import()

    def _start_batch_library_import(self) -> None:
        if self._busy_importing:
            return
        selected = [e for e in self.table_model.checked_entries() if e.plan is not None]
        if not selected:
            return

        self._busy_importing = True
        self._last_import_summary = ""
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._import_gen += 1
        gen = self._import_gen

        plans = [e.plan for e in selected if e.plan is not None]
        opts = self._current_import_options()
        engine = self._engine
        fallback_repo = self.repo

        self._set_controls_enabled_for_import(False)
        self.btn_cancel.setText("Cancel")
        self.btn_cancel.setEnabled(True)
        self._contacts_notice.setVisible(False)
        self.progress_bar.setRange(0, max(1, len(plans)))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.lbl_summary.setText(f"Importing 0 / {len(plans):,} folders…")

        def _work() -> dict[str, int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                return apply_picasa_import_batch(
                    repo,
                    plans,
                    **opts,
                    chunk_size=25,
                    progress_cb=lambda d, t: self._safe_emit(self._sigs.batch_import_progress, gen, d, t),
                    chunk_committed_cb=lambda keys: self._safe_emit(self._sigs.batch_chunk_committed, gen, list(keys)),
                    cancel_check=cancel_ev.is_set,
                )
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            self._safe_emit(self._sigs.batch_import_done, gen, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, int, int)
    def _on_batch_import_progress(self, gen: int, done_folders: int, total_folders: int) -> None:
        if self._closed or gen != self._import_gen:
            return
        self.progress_bar.setRange(0, max(1, total_folders))
        self.progress_bar.setValue(min(done_folders, max(1, total_folders)))
        if self._cancel_event.is_set():
            self.lbl_summary.setText(f"Cancelling… ({done_folders:,} / {total_folders:,} folders completed)")
        else:
            self.lbl_summary.setText(f"Importing {done_folders:,} / {total_folders:,} folders…")

    @Slot(int, object)
    def _on_batch_chunk_committed(self, gen: int, norm_keys: Any) -> None:
        if self._closed or gen != self._import_gen or not isinstance(norm_keys, list):
            return
        self.table_model.set_status_for_keys(norm_keys, STATUS_IMPORTED, uncheck=True)
        self.any_imported = True

    @Slot(int, object, object)
    def _on_batch_import_done(self, gen: int, stats: Any, err: Any) -> None:
        if self._closed or gen != self._import_gen:
            return
        self._busy_importing = False
        self.progress_bar.setVisible(False)
        self._set_controls_enabled_for_import(True)
        self.btn_cancel.setText("Close")
        self.btn_cancel.setEnabled(True)

        if err or not isinstance(stats, dict):
            self.lbl_summary.setText(f"Import failed: {err}")
            return

        self.import_stats = stats
        folders_done = int(stats.get("folders_imported", 0) or 0)
        faces = int(stats.get("faces", 0) or 0)
        people = int(stats.get("people_touched", 0) or 0)
        stars = int(stats.get("stars", 0) or 0)
        albums = int(stats.get("albums", 0) or 0)

        bits: list[str] = []
        if faces:
            p_txt = f" across {plural(people, 'person', 'people')}" if people else ""
            bits.append(f"{plural(faces, 'face')}{p_txt}")
        if stars:
            bits.append(plural(stars, "favourite"))
        if albums:
            bits.append(plural(albums, "album"))
        detail = ", ".join(bits) if bits else plural(stats.get("matched", 0), "photo")
        if self._cancel_event.is_set():
            self._last_import_summary = f"Import cancelled — imported {detail} from {plural(folders_done, 'folder')}"
        else:
            self._last_import_summary = f"✓ Imported {detail} from {plural(folders_done, 'folder')}"
        if folders_done > 0:
            self.any_imported = True
        self._trigger_avatar_backfill_if_needed(faces)
        self._refresh_library_summary()

    def _start_single_folder_import(self) -> None:
        if self._plan is None or self._busy_importing:
            return
        self._busy_importing = True
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._import_gen += 1
        gen = self._import_gen
        plan = self._plan
        opts = self._current_import_options()
        engine = self._engine
        fallback_repo = self.repo

        self._set_controls_enabled_for_import(False)
        self.btn_cancel.setText("Cancel")
        self._contacts_notice.setVisible(False)
        self.lbl_unmatched_notice.setVisible(False)
        self.progress_bar.setRange(0, max(1, len(plan.entries)))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.lbl_summary.setText("Importing Google Picasa metadata…")

        def _work() -> dict[str, int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                st = apply_picasa_import(
                    repo,
                    plan,
                    **opts,
                    progress_cb=lambda d, t: self._safe_emit(self._sigs.folder_import_progress, gen, d, t),
                    cancel_check=cancel_ev.is_set,
                )
                if not cancel_ev.is_set():
                    imported_dirs = {e.folder_path for e in plan.entries}
                    imported_dirs.add(plan.root_dir)
                    mark_picasa_folders_imported(
                        imported_dirs,
                        folder_mtimes=plan.folder_ini_mtimes,
                        unresolved_faces_by_folder=plan.folder_unresolved_faces,
                        repo=repo,
                    )
                return st
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            self._safe_emit(self._sigs.folder_import_done, gen, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, int, int)
    def _on_folder_import_progress(self, gen: int, done_entries: int, total_entries: int) -> None:
        if self._closed or gen != self._import_gen:
            return
        self.progress_bar.setRange(0, max(1, total_entries))
        self.progress_bar.setValue(min(done_entries, max(1, total_entries)))

    @Slot(int, object, object)
    def _on_folder_import_done(self, gen: int, stats: Any, err: Any) -> None:
        if self._closed or gen != self._import_gen:
            return
        self._busy_importing = False
        self.progress_bar.setVisible(False)
        self._set_controls_enabled_for_import(True)
        self.btn_cancel.setText("Close")

        if err or not isinstance(stats, dict) or self._plan is None:
            self.lbl_summary.setText(f"Import failed: {err}")
            return

        if self._cancel_event.is_set():
            self.lbl_summary.setText("Import cancelled.")
            return

        self.import_stats = stats
        self.any_imported = True
        self._trigger_avatar_backfill_if_needed(int(stats.get("faces", 0) or 0))
        self.accept()

    # ---- Table context menu ----

    def _on_table_context_menu(self, pos: Any) -> None:
        if self._busy_importing:
            return
        idx: QModelIndex = self.table_view.indexAt(pos)
        if not idx.isValid():
            return
        entry = self.table_model.entry_at_row(idx.row())
        if entry is None:
            return
        menu = QMenu(self)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tok.name))
        act_import = menu.addAction("Import this folder")
        act_import.setEnabled(entry.plan is not None)
        act_open = menu.addAction("Open in File Explorer")
        act_copy = menu.addAction("Copy folder path")
        chosen = menu.exec(self.table_view.viewport().mapToGlobal(pos))
        if chosen is act_import:
            self._import_single_row(entry.norm_key)
        elif chosen is act_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(entry.folder_path)))
        elif chosen is act_copy:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(str(entry.folder_path))

    def _import_single_row(self, norm_key: str) -> None:
        entry = self.table_model.get_entry(norm_key)
        if entry is None or entry.plan is None or self._busy_importing:
            return
        self._row_prev_status[norm_key] = entry.status
        self.table_model.set_status_for_keys([norm_key], STATUS_IMPORTING)
        gen = self._scan_gen
        plan = entry.plan
        opts = self._current_import_options()
        engine = self._engine
        fallback_repo = self.repo

        def _work() -> dict[str, int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                st = apply_picasa_import(repo, plan, **opts)
                mark_picasa_folders_imported(
                    [plan.root_dir],
                    folder_mtimes=plan.folder_ini_mtimes,
                    unresolved_faces_by_folder=plan.folder_unresolved_faces,
                    repo=repo,
                )
                return st
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            self._safe_emit(self._sigs.single_row_import_done, gen, norm_key, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, str, object, object)
    def _on_single_row_import_done(self, gen: int, norm_key: str, stats: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen:
            return
        prev_status = self._row_prev_status.pop(norm_key, None)
        if err or not isinstance(stats, dict):
            if prev_status is not None:
                self.table_model.set_status_for_keys([norm_key], prev_status)
            self.lbl_summary.setText(f"Could not import folder: {err or 'Import failed'}")
            return
        self.table_model.set_status_for_keys([norm_key], STATUS_IMPORTED, uncheck=True)
        self.any_imported = True
        self._trigger_avatar_backfill_if_needed(int(stats.get("faces", 0) or 0))
        self._refresh_library_summary()

    def _trigger_avatar_backfill_if_needed(self, faces_count: int) -> None:
        if faces_count > 0:
            owner = self.parent().window() if self.parent() is not None else None
            if owner is not None and hasattr(owner, "_start_async_avatar_backfill"):
                owner._start_async_avatar_backfill()

    def _on_close_or_cancel(self) -> None:
        if self._busy_importing:
            self._cancel_event.set()
            self.btn_cancel.setEnabled(False)
            self.lbl_summary.setText("Cancelling… finishing current chunk.")
            return
        if self.any_imported:
            self.accept()
        else:
            self.reject()

    def reject(self) -> None:
        self._closed = True
        self._cancel_event.set()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        self._closed = True
        self._cancel_event.set()
        super().closeEvent(event)


class PicasaFoldersDialog(PicasaImportDialog):
    """Compatibility wrapper opening the unified Google Picasa dialog in `My Library` mode."""

    def __init__(
        self,
        repo: CatalogRepository,
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
        pending_only: bool = False,
    ) -> None:
        super().__init__(
            repo,
            initial_dir="",
            parent=parent,
            theme_name=theme_name,
            initial_scope=PicasaImportDialog.SCOPE_LIBRARY,
            pending_only=pending_only,
        )
