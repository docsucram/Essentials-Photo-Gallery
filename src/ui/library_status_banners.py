"""
Non-blocking, ThemeTokens-styled status banners for offline library roots
and mass-disappearance safety-brake alerts in Essentials Photo Gallery.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import Any

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.ui.theme_tokens import button_qss, get_theme_tokens

QUIET_OFFLINE_SETTINGS_KEY = "offline/quiet_root_paths"
_SETTINGS_ORG = "EssentialsPhotoGallery"
_SETTINGS_APP = "EssentialsPhotoGallery"


def normalize_root_path(path: str) -> str:
    """Normalizes a root folder path for case-insensitive quiet-offline matching."""
    cleaned = str(path or "").strip()
    if not cleaned:
        return ""
    return os.path.normcase(os.path.normpath(cleaned).rstrip("/\\"))


def load_quiet_offline_root_paths() -> set[str]:
    """Loads the persisted set of normalized quiet-offline root folder paths."""
    qs = QSettings(_SETTINGS_ORG, _SETTINGS_APP)
    raw = qs.value(QUIET_OFFLINE_SETTINGS_KEY, [])
    if isinstance(raw, str):
        items = [raw] if raw.strip() else []
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw if str(x or "").strip()]
    else:
        items = []
    return {p for p in (normalize_root_path(x) for x in items) if p}


def save_quiet_offline_root_paths(paths: Iterable[str]) -> set[str]:
    """Persists the normalized quiet-offline root folder path set to QSettings."""
    normalized = {p for p in (normalize_root_path(x) for x in paths) if p}
    qs = QSettings(_SETTINGS_ORG, _SETTINGS_APP)
    qs.setValue(QUIET_OFFLINE_SETTINGS_KEY, sorted(normalized))
    qs.sync()
    return normalized


def add_quiet_offline_root_paths(paths: Iterable[str]) -> set[str]:
    """Adds root paths to the quiet-offline list and persists the updated set."""
    current = load_quiet_offline_root_paths()
    current.update(p for p in (normalize_root_path(x) for x in paths) if p)
    return save_quiet_offline_root_paths(current)


def remove_quiet_offline_root_path(path: str) -> set[str]:
    """Removes a single root path from the quiet-offline list and persists it."""
    norm = normalize_root_path(path)
    current = load_quiet_offline_root_paths()
    if norm in current:
        current.discard(norm)
        return save_quiet_offline_root_paths(current)
    return current


def _extract_drive_label(path: str) -> str:
    drive, _ = os.path.splitdrive(str(path or ""))
    return drive.upper() if drive else ""


def format_offline_roots_banner_text(roots: list[dict[str, Any]]) -> str:
    """Builds a calm, single-line summary for one or more offline library roots."""
    if not roots:
        return ""
    if len(roots) == 1:
        item = roots[0]
        f_path = str(item.get("path", "") or "")
        f_name = str(item.get("name", "") or "").strip() or os.path.basename(f_path.rstrip("/\\")) or f_path
        cnt = int(item.get("item_count", 0) or 0)
        suffix = f" ({cnt:,} cached items)" if cnt > 0 else " — showing cached thumbnails"
        return f"Offline folder: '{f_name}' ({f_path}){suffix}"

    drives = {_extract_drive_label(str(r.get("path", "") or "")) for r in roots}
    drives.discard("")
    total_items = sum(int(r.get("item_count", 0) or 0) for r in roots)
    item_suffix = f" ({total_items:,} cached items)" if total_items > 0 else " — showing cached thumbnails"
    if len(drives) == 1:
        drive = next(iter(drives))
        return f"{len(roots):,} folders on drive {drive} are offline{item_suffix}"
    return f"{len(roots):,} library folders are offline{item_suffix}"


def format_mass_missing_banner_text(items: list[dict[str, Any]]) -> str:
    """Builds a calm, single-line summary for mass-disappearance safety-brake events."""
    if not items:
        return ""
    if len(items) == 1:
        it = items[0]
        cnt = int(it.get("missing_count", 0) or 0)
        f_path = str(it.get("folder_path", "") or "")
        f_name = str(it.get("folder_name", "") or "").strip() or os.path.basename(f_path.rstrip("/\\")) or f_path
        return f"{cnt:,} items suddenly missing in '{f_name}' (marked offline instead of removed)"

    total_cnt = sum(int(it.get("missing_count", 0) or 0) for it in items)
    return f"{total_cnt:,} items suddenly missing across {len(items):,} folders (marked offline instead of removed)"


class LibraryAlertBanner(QFrame):
    """
    Non-blocking, dismissible top banner widget showing offline library roots
    and/or mass-disappearance safety-brake alerts without modal dialogs.
    """

    locate_folder_requested = Signal(int, str)      # folder_id, folder_path
    folder_manager_requested = Signal(int)          # folder_id (0 if unspecified)
    quiet_roots_requested = Signal(list)            # list[str] root paths
    review_offline_missing_requested = Signal()
    dismissed = Signal(str)                         # "offline" | "mass_missing"

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        theme_name: str = "wlpg_aero",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("LibraryAlertBanner")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._theme_name = str(theme_name or "wlpg_aero")
        self._offline_roots: list[dict[str, Any]] = []
        self._mass_missing_items: list[dict[str, Any]] = []

        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Row 1: Offline Drive / Missing Roots
        self._offline_row = QFrame(self)
        self._offline_row.setObjectName("LibraryOfflineAlertRow")
        off_lay = QHBoxLayout(self._offline_row)
        off_lay.setContentsMargins(14, 6, 10, 6)
        off_lay.setSpacing(8)

        self._lbl_offline = QLabel("", self._offline_row)
        self._lbl_offline.setObjectName("LibraryOfflineAlertLabel")
        self._lbl_offline.setWordWrap(False)
        off_lay.addWidget(self._lbl_offline, 1)

        self._btn_locate = QPushButton("Locate Folder…", self._offline_row)
        self._btn_locate.setObjectName("LibraryOfflineLocateBtn")
        self._btn_locate.clicked.connect(self._on_locate_clicked)
        off_lay.addWidget(self._btn_locate)

        self._btn_folder_mgr = QPushButton("Folder Manager…", self._offline_row)
        self._btn_folder_mgr.setObjectName("LibraryOfflineFolderMgrBtn")
        self._btn_folder_mgr.clicked.connect(self._on_folder_manager_clicked)
        off_lay.addWidget(self._btn_folder_mgr)

        self._btn_quiet = QPushButton("Don't notify for these folders", self._offline_row)
        self._btn_quiet.setObjectName("LibraryOfflineQuietBtn")
        self._btn_quiet.clicked.connect(self._on_quiet_clicked)
        off_lay.addWidget(self._btn_quiet)

        self._btn_offline_dismiss = QPushButton("×", self._offline_row)
        self._btn_offline_dismiss.setObjectName("LibraryOfflineDismissBtn")
        self._btn_offline_dismiss.setToolTip("Dismiss for this session")
        self._btn_offline_dismiss.setFixedWidth(26)
        self._btn_offline_dismiss.clicked.connect(self.dismiss_offline)
        off_lay.addWidget(self._btn_offline_dismiss)

        self._offline_row.setVisible(False)
        root_lay.addWidget(self._offline_row)

        # Row 2: Mass-Disappearance Safety Brake
        self._mass_row = QFrame(self)
        self._mass_row.setObjectName("LibraryMassMissingAlertRow")
        mass_lay = QHBoxLayout(self._mass_row)
        mass_lay.setContentsMargins(14, 6, 10, 6)
        mass_lay.setSpacing(8)

        self._lbl_mass = QLabel("", self._mass_row)
        self._lbl_mass.setObjectName("LibraryMassMissingAlertLabel")
        self._lbl_mass.setWordWrap(False)
        mass_lay.addWidget(self._lbl_mass, 1)

        self._btn_review_missing = QPushButton("Review Offline / Missing", self._mass_row)
        self._btn_review_missing.setObjectName("LibraryMassMissingReviewBtn")
        self._btn_review_missing.clicked.connect(self._on_review_missing_clicked)
        mass_lay.addWidget(self._btn_review_missing)

        self._btn_mass_dismiss = QPushButton("Dismiss", self._mass_row)
        self._btn_mass_dismiss.setObjectName("LibraryMassMissingDismissBtn")
        self._btn_mass_dismiss.clicked.connect(self.dismiss_mass_missing)
        mass_lay.addWidget(self._btn_mass_dismiss)

        self._mass_row.setVisible(False)
        root_lay.addWidget(self._mass_row)

        self.setVisible(False)
        self.apply_theme_mode(self._theme_name)

    def current_offline_roots(self) -> list[dict[str, Any]]:
        return list(self._offline_roots)

    def current_mass_missing_items(self) -> list[dict[str, Any]]:
        return list(self._mass_missing_items)

    def show_offline_roots(self, roots: list[dict[str, Any]]) -> None:
        """Displays or merges newly detected offline roots into a single banner line."""
        if not roots:
            return
        seen = {normalize_root_path(str(r.get("path", "") or "")) for r in self._offline_roots}
        for r in roots:
            norm = normalize_root_path(str(r.get("path", "") or ""))
            if norm and norm not in seen:
                seen.add(norm)
                self._offline_roots.append(dict(r))
        if not self._offline_roots:
            return
        self._lbl_offline.setText(format_offline_roots_banner_text(self._offline_roots))
        self._offline_row.setVisible(True)
        self._sync_visibility()

    def show_mass_missing(self, items: list[dict[str, Any]]) -> None:
        """Displays or merges mass-disappearance safety-brake alerts into one banner line."""
        if not items:
            return
        by_fid = {int(it.get("folder_id", 0) or 0): dict(it) for it in self._mass_missing_items}
        for it in items:
            fid = int(it.get("folder_id", 0) or 0)
            if fid:
                by_fid[fid] = dict(it)
            else:
                self._mass_missing_items.append(dict(it))
        self._mass_missing_items = [v for v in by_fid.values()] + [
            it for it in self._mass_missing_items if not int(it.get("folder_id", 0) or 0)
        ]
        self._lbl_mass.setText(format_mass_missing_banner_text(self._mass_missing_items))
        self._mass_row.setVisible(True)
        self._sync_visibility()

    def dismiss_offline(self) -> None:
        self._offline_roots.clear()
        self._offline_row.setVisible(False)
        self._sync_visibility()
        self.dismissed.emit("offline")

    def dismiss_mass_missing(self) -> None:
        self._mass_missing_items.clear()
        self._mass_row.setVisible(False)
        self._sync_visibility()
        self.dismissed.emit("mass_missing")

    def _sync_visibility(self) -> None:
        self.setVisible((not self._offline_row.isHidden()) or (not self._mass_row.isHidden()))

    def _on_locate_clicked(self) -> None:
        if not self._offline_roots:
            return
        first = self._offline_roots[0]
        fid = int(first.get("id", 0) or 0)
        f_path = str(first.get("path", "") or "")
        self.locate_folder_requested.emit(fid, f_path)

    def _on_folder_manager_clicked(self) -> None:
        fid = int(self._offline_roots[0].get("id", 0) or 0) if self._offline_roots else 0
        self.folder_manager_requested.emit(fid)

    def _on_quiet_clicked(self) -> None:
        paths = [str(r.get("path", "") or "") for r in self._offline_roots if r.get("path")]
        if paths:
            add_quiet_offline_root_paths(paths)
        self.dismiss_offline()
        self.quiet_roots_requested.emit(paths)

    def _on_review_missing_clicked(self) -> None:
        self.review_offline_missing_requested.emit()
        self.dismiss_mass_missing()

    def apply_theme_mode(self, theme_name: str) -> None:
        """Applies ThemeTokens styling across wlpg_aero, modern, dark, and dark_modern."""
        tok = get_theme_tokens(str(theme_name or "wlpg_aero"))
        self._theme_name = tok.name
        bg = tok.banner_info_bg or tok.bg_card
        border = tok.banner_info_border or tok.warning
        fg = tok.banner_info_text or tok.text_primary
        self.setStyleSheet(
            f"QFrame#LibraryAlertBanner {{ background: transparent; border: none; }}"
            f"QFrame#LibraryOfflineAlertRow, QFrame#LibraryMassMissingAlertRow {{"
            f"  background-color: {bg};"
            f"  border-top: 1px solid {border};"
            f"  border-bottom: 1px solid {border};"
            f"}}"
            f"QLabel#LibraryOfflineAlertLabel, QLabel#LibraryMassMissingAlertLabel {{"
            f"  color: {fg}; background: transparent; font-size: 9pt;"
            f"}}"
        )
        primary_qss = button_qss("primary", theme_name=tok.name, compact=True)
        secondary_qss = button_qss("secondary", theme_name=tok.name, compact=True)
        self._btn_locate.setStyleSheet(primary_qss)
        self._btn_folder_mgr.setStyleSheet(secondary_qss)
        self._btn_quiet.setStyleSheet(secondary_qss)
        self._btn_offline_dismiss.setStyleSheet(secondary_qss)
        self._btn_review_missing.setStyleSheet(primary_qss)
        self._btn_mass_dismiss.setStyleSheet(secondary_qss)
