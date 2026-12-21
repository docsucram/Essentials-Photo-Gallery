"""
Dry-run & import dialog + library folder manager for Google Picasa 3 metadata (.picasa.ini & contacts.xml).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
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
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.picasa_importer import (
    PicasaImportPlan,
    apply_picasa_import,
    count_plan_catalog_matches,
    find_picasa_contacts_xml,
    parse_picasa_contacts_xml,
    scan_picasa_tree,
)
from src.db.repository import CatalogRepository
from src.ui.app_state_helper import get_app_settings
from src.ui.theme_tokens import (
    build_combobox_qss,
    button_qss,
    dialog_base_qss,
    get_theme_tokens,
    make_chevron_icon,
    scrollbar_qss,
)

_IMPORTED_FOLDERS_KEY = "picasa_imported_folders"
_IMPORTED_MTIMES_KEY = "picasa_imported_folder_mtimes"
_INI_NAMES = (".picasa.ini", "Picasa.ini", "picasa.ini")


def _norm_folder_key(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def get_imported_picasa_folders() -> set[str]:
    """Returns normalized folder paths whose Picasa metadata has already been imported."""
    settings = get_app_settings()
    raw = settings.value(_IMPORTED_FOLDERS_KEY, [])
    if isinstance(raw, (list, tuple)):
        return {_norm_folder_key(p) for p in raw if p}
    if raw:
        return {_norm_folder_key(str(raw))}
    return set()


def get_imported_picasa_folder_mtimes() -> dict[str, int]:
    """Returns `{norm_folder_key: recorded_ini_mtime}` from app settings."""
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
) -> None:
    """Persists normalized folder paths (and optional `.picasa.ini` mtimes) in app settings."""
    if not paths and not folder_mtimes:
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


def _folder_ini_mtime(folder_path: Path) -> int:
    for nm in _INI_NAMES:
        cand = folder_path / nm
        try:
            if cand.is_file():
                return int(cand.stat().st_mtime)
        except OSError:
            continue
    return 0


class _FnWorker(QRunnable):
    """Retained QRunnable executing `fn()` off-thread and emitting completion via a queued callback."""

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
    scan_done = Signal(int, object, object, object)        # gen, plan, (matched, unmatched), err
    import_done = Signal(int, object, object)               # gen, stats, err
    progress = Signal(int, int, str)                        # done, total, label

    folders_scan_done = Signal(int, object, object)         # gen, rows, err
    folder_import_done = Signal(int, str, object, object)   # gen, norm_key, stats, err
    batch_import_done = Signal(int, object, object, object) # gen, imported_map, total_faces, err


class PicasaImportDialog(QDialog):
    """Scans a folder tree for .picasa.ini files asynchronously, previews counts, and imports into catalog.db."""

    def __init__(
        self,
        repo: CatalogRepository,
        initial_dir: str = "",
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
        contacts_xml_path: str = "",
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self._engine = getattr(repo, "engine", None)
        self._plan: PicasaImportPlan | None = None
        self.import_stats: dict[str, int] | None = None
        self._contacts_xml_path: str = str(contacts_xml_path or "")
        self._scan_gen: int = 0
        self._import_gen: int = 0
        self._busy_importing: bool = False
        self._closed: bool = False
        self._cancel_event = threading.Event()
        self._active_workers: set[QRunnable] = set()

        self._tok = get_theme_tokens(_resolve_theme_name(parent, theme_name))
        self._is_dark = bool(self._tok.is_dark)

        self._sigs = _WorkerSignals(self)
        self._sigs.scan_done.connect(self._on_scan_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.import_done.connect(self._on_import_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)

        self.setObjectName("PicasaImportDialog")
        self.setWindowTitle("Import from Google Picasa")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(520)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(18, 16, 18, 14)
        vbox.setSpacing(10)

        lbl_intro = QLabel(
            "Choose a photo folder (and optionally its subfolders) to import your Google Picasa stars, "
            "captions, tags, people, and albums non-destructively.",
            self,
        )
        lbl_intro.setWordWrap(True)
        vbox.addWidget(lbl_intro)

        row_dir = QHBoxLayout()
        row_dir.setSpacing(8)
        self.txt_root = QLineEdit(initial_dir, self)
        self.txt_root.setPlaceholderText("Select photo folder...")
        self.txt_root.returnPressed.connect(self._on_scan)
        self.btn_browse = QPushButton("Browse...", self)
        self.btn_browse.clicked.connect(self._on_browse)
        row_dir.addWidget(self.txt_root, 1)
        row_dir.addWidget(self.btn_browse)
        vbox.addLayout(row_dir)

        self.chk_subfolders = QCheckBox("Include subfolders", self)
        self.chk_subfolders.setChecked(True)
        self.chk_subfolders.toggled.connect(self._on_scan)
        vbox.addWidget(self.chk_subfolders)

        # Summary card
        self.summary_card = QFrame(self)
        self.summary_card.setObjectName("PicasaSummaryCard")
        card_lay = QVBoxLayout(self.summary_card)
        card_lay.setContentsMargins(12, 10, 12, 10)
        card_lay.setSpacing(6)

        self.lbl_summary = QLabel("Select a folder to scan for Picasa metadata.", self.summary_card)
        self.lbl_summary.setWordWrap(True)
        card_lay.addWidget(self.lbl_summary)

        # Contextual notice for missing contacts.xml when unresolved faces exist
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

        # Contextual notice for unmatched entries in folders not in the library
        self.lbl_unmatched_notice = QLabel("", self.summary_card)
        self.lbl_unmatched_notice.setWordWrap(True)
        self.lbl_unmatched_notice.setVisible(False)
        card_lay.addWidget(self.lbl_unmatched_notice)

        vbox.addWidget(self.summary_card)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setVisible(False)
        vbox.addWidget(self.progress_bar)

        # Collapsible options drawer (collapsed by default for clean 1-click import)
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
        lbl_xml_title = QLabel("contacts.xml:", self._opts_box)
        self.lbl_contacts_path = QLabel("Not found", self._opts_box)
        self.lbl_contacts_path.setObjectName("PicasaContactsPathLabel")
        self.lbl_contacts_path.setWordWrap(False)
        self.btn_browse_contacts = QPushButton("Browse…", self._opts_box)
        self.btn_browse_contacts.clicked.connect(self._on_browse_contacts_xml)
        row_xml.addWidget(lbl_xml_title)
        row_xml.addWidget(self.lbl_contacts_path, 1)
        row_xml.addWidget(self.btn_browse_contacts)
        opts_lay.addLayout(row_xml)

        self.chk_stars.toggled.connect(self.cmb_star_mode.setEnabled)
        self.chk_captions.toggled.connect(self.chk_only_empty_captions.setEnabled)
        self.chk_faces.toggled.connect(self._sync_faces_controls)
        self._opts_box.setVisible(False)
        vbox.addWidget(self._opts_box)

        self.btn_customize.clicked.connect(self._toggle_opts)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.clicked.connect(self._on_cancel)
        self.btn_import = QPushButton("Import", self)
        self.btn_import.setDefault(True)
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self._on_accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_import)
        vbox.addLayout(btn_row)

        self._apply_theme()
        self._refresh_contacts_label()

        if initial_dir and Path(initial_dir).is_dir():
            self._on_scan()

    def _apply_theme(self) -> None:
        tok = self._tok
        self.setStyleSheet(
            dialog_base_qss(theme_name=tok.name)
            + f"QDialog#PicasaImportDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            + f"QFrame#PicasaSummaryCard {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 6px; }}"
            + f"QPushButton#PicasaCustomizeToggle {{ border: none; background: transparent; color: {tok.text_secondary}; text-align: left; padding: 2px 0px; font-size: 8.5pt; }}"
            + f"QPushButton#PicasaCustomizeToggle:hover {{ color: {tok.text_primary}; }}"
            + f"QLabel#PicasaContactsPathLabel {{ color: {tok.text_secondary}; font-size: 8.5pt; background: transparent; }}"
            + f"QProgressBar {{ background-color: {tok.bg_input}; border: none; border-radius: 3px; }}"
            + f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
        )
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
        self._opts_box.setVisible(vis)
        self.btn_customize.setIcon(make_chevron_icon(expanded=vis, color=self._tok.text_secondary, size=12))
        self.adjustSize()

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
            self._on_scan()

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
            self._on_scan()

    def _on_scan(self) -> None:
        if self._busy_importing or self._closed:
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
            if not self._closed:
                if err or not isinstance(res, tuple):
                    self._sigs.scan_done.emit(gen, None, (0, 0), err or "Scan failed")
                else:
                    self._sigs.scan_done.emit(gen, res[0], res[1], None)

        self._start_worker(_work, _done)

    @Slot(int, object, object, object)
    def _on_scan_done(self, gen: int, plan: Any, matches: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen or self._busy_importing:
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
                    f"Found {plan.unresolved_faces_count} face box(es) without names because contacts.xml was not found."
                )
                self._contacts_notice.setVisible(True)
            self.btn_import.setEnabled(False)
            return

        parts: list[str] = []
        if plan.stars_count:
            parts.append(f"• {plan.stars_count} starred photo(s)")
        if plan.captions_count:
            parts.append(f"• {plan.captions_count} caption(s)")
        if plan.tags_count:
            parts.append(f"• {plan.tags_count} keyword tag(s)")
        if plan.faces_count:
            parts.append(f"• {plan.faces_count} face region(s)")
        if plan.albums:
            parts.append(f"• {len(plan.albums)} album(s)")
        details_html = "<br>".join(parts) if parts else "• Metadata entries ready to import"
        folder_suffix = (
            f" across <b>{plan.ini_files}</b> folder(s)"
            if plan.ini_files > 1
            else ""
        )
        self.lbl_summary.setText(
            f"Found Picasa metadata for <b>{len(plan.entries)}</b> photo(s){folder_suffix}:<br>{details_html}"
        )

        if plan.unresolved_faces_count > 0 and plan.contacts_xml_path is None:
            self.lbl_contacts_notice.setText(
                f"{plan.unresolved_faces_count} face box(es) could not be matched to names (contacts.xml not found)."
            )
            self._contacts_notice.setVisible(True)
        else:
            self._contacts_notice.setVisible(False)

        _matched, unmatched = matches if isinstance(matches, tuple) else (0, 0)
        if unmatched > 0:
            self.lbl_unmatched_notice.setText(
                f"Note: {unmatched} item(s) are in folders not yet added to your library and will be skipped."
            )
            self.lbl_unmatched_notice.setVisible(True)
        else:
            self.lbl_unmatched_notice.setVisible(False)

        self.btn_import.setEnabled(True)

    @Slot(int, int, str)
    def _on_progress(self, done: int, total: int, label: str) -> None:
        if self._closed:
            return
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(max(0, done), max(1, total)))
        if label:
            self.lbl_summary.setText(label)

    def _on_accept(self) -> None:
        if self._plan is None or self._busy_importing:
            return
        self._busy_importing = True
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._import_gen += 1
        gen = self._import_gen
        plan = self._plan

        import_stars = self.chk_stars.isChecked()
        import_captions = self.chk_captions.isChecked()
        import_tags = self.chk_tags.isChecked()
        import_faces = self.chk_faces.isChecked()
        import_albums = self.chk_albums.isChecked()
        star_mode = str(self.cmb_star_mode.currentData() or "favourites")
        overwrite_captions = not self.chk_only_empty_captions.isChecked()
        engine = self._engine
        fallback_repo = self.repo

        self.btn_import.setEnabled(False)
        self.btn_browse.setEnabled(False)
        self.chk_subfolders.setEnabled(False)
        self._contacts_notice.setVisible(False)
        self.lbl_unmatched_notice.setVisible(False)
        self.progress_bar.setRange(0, max(1, len(plan.entries)))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.lbl_summary.setText("Importing Google Picasa metadata…")

        def _work() -> dict[str, int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                return apply_picasa_import(
                    repo,
                    plan,
                    import_stars=import_stars,
                    import_captions=import_captions,
                    import_tags=import_tags,
                    import_faces=import_faces,
                    import_albums=import_albums,
                    star_mode=star_mode,  # type: ignore[arg-type]
                    overwrite_captions=overwrite_captions,
                    progress_cb=lambda d, t: self._sigs.progress.emit(d, t, f"Importing metadata… ({d}/{t})"),
                    cancel_check=cancel_ev.is_set,
                )
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if not self._closed:
                self._sigs.import_done.emit(gen, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, object, object)
    def _on_import_done(self, gen: int, stats: Any, err: Any) -> None:
        if self._closed or gen != self._import_gen:
            return
        self._busy_importing = False
        self.progress_bar.setVisible(False)
        self.btn_browse.setEnabled(True)
        self.chk_subfolders.setEnabled(True)

        if err or not isinstance(stats, dict) or self._plan is None:
            self.lbl_summary.setText(f"Import failed: {err}")
            self.btn_import.setEnabled(self._plan is not None)
            return

        self.import_stats = stats
        imported_dirs = {e.folder_path for e in self._plan.entries}
        imported_dirs.add(self._plan.root_dir)
        mark_picasa_folders_imported(imported_dirs, folder_mtimes=self._plan.folder_ini_mtimes)

        if int(stats.get("faces", 0) or 0) > 0:
            owner = self.parent().window() if self.parent() is not None else None
            if owner is not None and hasattr(owner, "_start_async_avatar_backfill"):
                owner._start_async_avatar_backfill()

        self.accept()

    def _on_cancel(self) -> None:
        self._cancel_event.set()
        self.reject()

    def reject(self) -> None:
        self._closed = True
        self._cancel_event.set()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        self._closed = True
        self._cancel_event.set()
        super().closeEvent(event)


class PicasaFoldersDialog(QDialog):
    """Lists all library folders containing .picasa.ini metadata with async scan, filter & in-place updates."""

    def __init__(
        self,
        repo: CatalogRepository,
        parent: QWidget | None = None,
        *,
        theme_name: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self._engine = getattr(repo, "engine", None)
        self.any_imported: bool = False
        self._plans_by_folder: dict[str, PicasaImportPlan] = {}
        self._row_meta: dict[str, tuple[QTreeWidgetItem, QPushButton, str]] = {}  # key -> (item, btn, status)
        self._contacts_xml_path: str = ""
        self._scan_gen: int = 0
        self._batch_busy: bool = False
        self._closed: bool = False
        self._cancel_event = threading.Event()
        self._active_workers: set[QRunnable] = set()

        self._tok = get_theme_tokens(_resolve_theme_name(parent, theme_name))
        self._is_dark = bool(self._tok.is_dark)

        self._sigs = _WorkerSignals(self)
        self._sigs.folders_scan_done.connect(self._on_folders_scan_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.folder_import_done.connect(self._on_folder_import_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.batch_import_done.connect(self._on_batch_import_done, Qt.ConnectionType.QueuedConnection)
        self._sigs.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)

        self.setObjectName("PicasaFoldersDialog")
        self.setWindowTitle("Google Picasa Folders in Library")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumSize(760, 440)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(16, 14, 16, 12)
        vbox.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        self.lbl_header = QLabel(
            "Scanning library folders for Picasa metadata…",
            self,
        )
        self.lbl_header.setWordWrap(True)
        top_row.addWidget(self.lbl_header, 1)

        self._filter_group = QButtonGroup(self)
        self.btn_filter_all = QPushButton("All", self)
        self.btn_filter_all.setCheckable(True)
        self.btn_filter_all.setChecked(True)
        self.btn_filter_pending = QPushButton("Pending only", self)
        self.btn_filter_pending.setCheckable(True)
        self._filter_group.addButton(self.btn_filter_all)
        self._filter_group.addButton(self.btn_filter_pending)
        self.btn_filter_all.toggled.connect(self._apply_filter)
        top_row.addWidget(self.btn_filter_all)
        top_row.addWidget(self.btn_filter_pending)
        vbox.addLayout(top_row)

        self.tree = QTreeWidget(self)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Folder", "Metadata", "Status", "Actions"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(3, 190)
        vbox.addWidget(self.tree, 1)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setVisible(False)
        vbox.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_import_all = QPushButton("Import All Pending", self)
        self.btn_import_all.setEnabled(False)
        self.btn_import_all.clicked.connect(self._on_import_all_pending)
        btn_row.addWidget(self.btn_import_all)
        self.btn_locate_contacts = QPushButton("Locate contacts.xml…", self)
        self.btn_locate_contacts.setVisible(False)
        self.btn_locate_contacts.clicked.connect(self._on_locate_contacts_xml)
        btn_row.addWidget(self.btn_locate_contacts)
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self._on_close_or_cancel)
        btn_row.addWidget(self.btn_close)
        vbox.addLayout(btn_row)

        self._apply_theme()
        self._populate()

    def _apply_theme(self) -> None:
        tok = self._tok
        self.setStyleSheet(
            dialog_base_qss(theme_name=tok.name)
            + f"QDialog#PicasaFoldersDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            + f"QTreeWidget {{ background-color: {tok.bg_input}; alternate-background-color: {tok.bg_card}; color: {tok.text_primary}; border: 1px solid {tok.border_subtle}; border-radius: 4px; }}"
            + f"QHeaderView::section {{ background-color: {tok.bg_card}; color: {tok.text_primary}; border: none; border-bottom: 1px solid {tok.border_subtle}; padding: 4px 6px; font-weight: 600; }}"
            + f"QProgressBar {{ background-color: {tok.bg_input}; border: none; border-radius: 3px; }}"
            + f"QProgressBar::chunk {{ background-color: {tok.accent}; border-radius: 3px; }}"
            + scrollbar_qss(theme_name=tok.name)
        )
        filter_btn_qss = (
            button_qss("secondary", theme_name=tok.name, compact=True)
            + f"QPushButton:checked {{ background-color: {tok.accent}; color: {tok.text_on_accent}; "
            f"border-color: {tok.accent}; font-weight: 600; }}"
            + f"QPushButton:checked:hover {{ background-color: {tok.accent_hover}; border-color: {tok.accent_hover}; }}"
        )
        self.btn_filter_all.setStyleSheet(filter_btn_qss)
        self.btn_filter_pending.setStyleSheet(filter_btn_qss)
        self.btn_import_all.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.btn_locate_contacts.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_close.setStyleSheet(button_qss("secondary", theme_name=tok.name))

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_dark_titlebar(self, self._is_dark)

    def _start_worker(self, fn: Callable[[], Any], on_done: Callable[[Any, Any], None]) -> None:
        w = _FnWorker(fn, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            on_done(res, err)

        w._on_done = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    def _on_locate_contacts_xml(self) -> None:
        start_dir = str(Path(self._contacts_xml_path).parent) if self._contacts_xml_path else ""
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Locate Picasa contacts.xml",
            start_dir,
            "Picasa Contacts (contacts.xml);;XML Files (*.xml);;All Files (*)",
        )
        if chosen:
            self._contacts_xml_path = chosen
            self._populate()

    def _populate(self) -> None:
        self.tree.clear()
        self._plans_by_folder.clear()
        self._row_meta.clear()
        self.btn_import_all.setEnabled(False)
        self.btn_locate_contacts.setVisible(False)
        self.lbl_header.setText("Scanning library folders for Picasa metadata…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._scan_gen += 1
        gen = self._scan_gen
        engine = self._engine
        fallback_repo = self.repo
        contacts_override = self._contacts_xml_path

        def _work() -> list[tuple[str, Path, PicasaImportPlan, str]]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                imported_set = get_imported_picasa_folders()
                recorded_mtimes = get_imported_picasa_folder_mtimes()
                xml_path = Path(contacts_override) if contacts_override else find_picasa_contacts_xml()
                preloaded = parse_picasa_contacts_xml(xml_path) if xml_path is not None and xml_path.is_file() else {}
                rows: list[tuple[str, Path, PicasaImportPlan, str]] = []
                for f in repo.get_folders():
                    if cancel_ev.is_set():
                        break
                    fpath = Path(str(f["path"]))
                    if not fpath.is_dir():
                        continue
                    if not any((fpath / nm).is_file() for nm in _INI_NAMES):
                        continue
                    plan = scan_picasa_tree(
                        fpath,
                        contacts_xml_path=str(xml_path) if xml_path is not None and xml_path.is_file() else None,
                        include_subfolders=False,
                        preloaded_contacts=preloaded,
                        cancel_check=cancel_ev.is_set,
                    )
                    if not plan.entries:
                        continue
                    norm_key = _norm_folder_key(fpath)
                    ini_mtime = plan.folder_ini_mtimes.get(norm_key) or _folder_ini_mtime(fpath)
                    if norm_key in imported_set:
                        prev_m = recorded_mtimes.get(norm_key)
                        status = "Updated" if (prev_m is not None and ini_mtime > prev_m) else "✓ Imported"
                    else:
                        status = "Not imported"
                    rows.append((norm_key, fpath, plan, status))
                return rows
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if not self._closed:
                self._sigs.folders_scan_done.emit(gen, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, object, object)
    def _on_folders_scan_done(self, gen: int, rows: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen:
            return
        self.progress_bar.setVisible(False)
        if err or not isinstance(rows, list):
            self.lbl_header.setText(f"Could not scan library folders: {err}")
            return

        tok = self._tok
        for norm_key, fpath, plan, status in rows:
            self._plans_by_folder[norm_key] = plan
            parts: list[str] = [f"{len(plan.entries)} photo(s)"]
            if plan.faces_count:
                parts.append(f"{plan.faces_count} faces")
            if plan.stars_count:
                parts.append(f"{plan.stars_count} starred")
            if plan.tags_count:
                parts.append(f"{plan.tags_count} tags")
            if plan.albums:
                parts.append(f"{len(plan.albums)} album(s)")

            item = QTreeWidgetItem([str(fpath), ", ".join(parts), status, ""])
            item.setToolTip(0, str(fpath))
            item.setData(0, Qt.ItemDataRole.UserRole, norm_key)
            self.tree.addTopLevelItem(item)

            act_w = QWidget(self.tree)
            act_l = QHBoxLayout(act_w)
            act_l.setContentsMargins(4, 2, 4, 2)
            act_l.setSpacing(6)
            btn_imp = QPushButton("Re-import" if status == "✓ Imported" else "Import", act_w)
            btn_imp.setFixedHeight(24)
            btn_imp.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
            btn_imp.clicked.connect(lambda _c=False, k=norm_key, fp=fpath: self._import_one(k, fp))
            btn_open = QPushButton("Open Folder", act_w)
            btn_open.setFixedHeight(24)
            btn_open.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
            btn_open.clicked.connect(lambda _c=False, fp=fpath: self._open_folder(fp))
            act_l.addWidget(btn_imp)
            act_l.addWidget(btn_open)
            self.tree.setItemWidget(item, 3, act_w)

            self._row_meta[norm_key] = (item, btn_imp, status)

        has_unresolved = any(
            p.unresolved_faces_count > 0 and p.contacts_xml_path is None
            for p in self._plans_by_folder.values()
        )
        self.btn_locate_contacts.setVisible(has_unresolved)
        self._refresh_header_counts()
        self._apply_filter()

    def _refresh_header_counts(self) -> None:
        found = len(self._row_meta)
        pending = sum(1 for _, _, st in self._row_meta.values() if st != "✓ Imported")
        if found == 0:
            self.lbl_header.setText("No folders with Google Picasa metadata (.picasa.ini) were found in your library.")
        else:
            self.lbl_header.setText(
                f"Found {found} library folder(s) with Google Picasa metadata ({pending} pending import)."
            )
        self.btn_import_all.setEnabled(pending > 0 and not self._batch_busy)

    def _apply_filter(self) -> None:
        pending_only = self.btn_filter_pending.isChecked()
        for _key, (item, _btn, status) in self._row_meta.items():
            item.setHidden(pending_only and status == "✓ Imported")

    def _open_folder(self, folder_path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder_path)))

    def _trigger_avatar_backfill_if_needed(self, faces_count: int) -> None:
        if faces_count > 0:
            owner = self.parent().window() if self.parent() is not None else None
            if owner is not None and hasattr(owner, "_start_async_avatar_backfill"):
                owner._start_async_avatar_backfill()

    def _import_one(self, norm_key: str, folder_path: Path) -> None:
        plan = self._plans_by_folder.get(norm_key)
        meta = self._row_meta.get(norm_key)
        if plan is None or meta is None or self._batch_busy:
            return
        _item, btn_imp, _status = meta
        btn_imp.setEnabled(False)
        btn_imp.setText("Importing…")
        gen = self._scan_gen
        engine = self._engine
        fallback_repo = self.repo

        def _work() -> dict[str, int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                return apply_picasa_import(repo, plan)
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if not self._closed:
                self._sigs.folder_import_done.emit(gen, norm_key, res if err is None else None, err)

        self._start_worker(_work, _done)

    @Slot(int, str, object, object)
    def _on_folder_import_done(self, gen: int, norm_key: str, stats: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen:
            return
        meta = self._row_meta.get(norm_key)
        plan = self._plans_by_folder.get(norm_key)
        if meta is None or plan is None:
            return
        item, btn_imp, old_status = meta
        btn_imp.setEnabled(True)
        if err or not isinstance(stats, dict):
            btn_imp.setText("Re-import" if old_status == "✓ Imported" else "Import")
            return

        mark_picasa_folders_imported([plan.root_dir], folder_mtimes=plan.folder_ini_mtimes)
        self.any_imported = True
        item.setText(2, "✓ Imported")
        btn_imp.setText("Re-import")
        self._row_meta[norm_key] = (item, btn_imp, "✓ Imported")
        has_unresolved = any(
            p.unresolved_faces_count > 0 and p.contacts_xml_path is None
            for p in self._plans_by_folder.values()
        )
        self.btn_locate_contacts.setVisible(has_unresolved)
        self._refresh_header_counts()
        self._apply_filter()
        self._trigger_avatar_backfill_if_needed(int(stats.get("faces", 0) or 0))

    def _on_import_all_pending(self) -> None:
        if self._batch_busy:
            return
        pending = [
            (k, self._plans_by_folder[k])
            for k, (_item, _btn, st) in self._row_meta.items()
            if st != "✓ Imported" and k in self._plans_by_folder
        ]
        if not pending:
            return
        self._batch_busy = True
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        gen = self._scan_gen
        engine = self._engine
        fallback_repo = self.repo

        self.btn_import_all.setEnabled(False)
        self.btn_close.setText("Cancel")
        self.progress_bar.setRange(0, len(pending))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)

        def _work() -> tuple[dict[str, tuple[Path, dict[str, int]]], int]:
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            imported_map: dict[str, tuple[Path, dict[str, int]]] = {}
            total_faces = 0
            try:
                for idx, (k, plan) in enumerate(pending, 1):
                    if cancel_ev.is_set():
                        break
                    st = apply_picasa_import(repo, plan, cancel_check=cancel_ev.is_set)
                    total_faces += int(st.get("faces", 0) or 0)
                    imported_map[k] = (plan.root_dir, plan.folder_ini_mtimes)
                    self._sigs.progress.emit(idx, len(pending), f"Imported {idx} / {len(pending)} folder(s)…")
                return imported_map, total_faces
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _done(res: Any, err: Any) -> None:
            if not self._closed:
                if err or not isinstance(res, tuple):
                    self._sigs.batch_import_done.emit(gen, {}, 0, err or "Batch import failed")
                else:
                    self._sigs.batch_import_done.emit(gen, res[0], res[1], None)

        self._start_worker(_work, _done)

    @Slot(int, int, str)
    def _on_progress(self, done: int, total: int, label: str) -> None:
        if self._closed:
            return
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(max(0, done), max(1, total)))
        if label:
            self.lbl_header.setText(label)

    @Slot(int, object, object, object)
    def _on_batch_import_done(self, gen: int, imported_map: Any, total_faces: Any, err: Any) -> None:
        if self._closed or gen != self._scan_gen:
            return
        self._batch_busy = False
        self.progress_bar.setVisible(False)
        self.btn_close.setText("Close")
        if isinstance(imported_map, dict) and imported_map:
            all_paths: list[Path] = []
            all_mtimes: dict[str, int] = {}
            for k, (rp, mtimes) in imported_map.items():
                all_paths.append(rp)
                all_mtimes.update(mtimes)
                meta = self._row_meta.get(k)
                if meta is not None:
                    item, btn_imp, _st = meta
                    item.setText(2, "✓ Imported")
                    btn_imp.setText("Re-import")
                    self._row_meta[k] = (item, btn_imp, "✓ Imported")
            mark_picasa_folders_imported(all_paths, folder_mtimes=all_mtimes)
            self.any_imported = True
            self._trigger_avatar_backfill_if_needed(int(total_faces or 0))
        has_unresolved = any(
            p.unresolved_faces_count > 0 and p.contacts_xml_path is None
            for p in self._plans_by_folder.values()
        )
        self.btn_locate_contacts.setVisible(has_unresolved)
        self._refresh_header_counts()
        self._apply_filter()

    def _on_close_or_cancel(self) -> None:
        if self._batch_busy:
            self._cancel_event.set()
            return
        self.accept()

    def reject(self) -> None:
        self._closed = True
        self._cancel_event.set()
        super().reject()

    def closeEvent(self, event: Any) -> None:
        self._closed = True
        self._cancel_event.set()
        super().closeEvent(event)
