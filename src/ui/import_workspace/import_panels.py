"""
Left Sources Sidebar (`ImportSourcesPanel`) & Right Destination Inspector (`ImportDestinationPanel`)
for the full-window Import Workspace (`src/ui/import_workspace/import_panels.py`).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.core.import_engine import FOLDER_TEMPLATE_PRESETS, ImportSourceInfo
from src.ui.import_workspace.cloud_sources_tree import CloudProviderCard, build_provider_entries
from src.ui.import_workspace.tag_completer import CommaTagCompleter
from src.ui.app_state_helper import get_app_settings
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import (
    ThemeTokens,
    build_combobox_qss,
    button_qss,
    get_theme_tokens,
    make_chevron_icon,
    menu_stylesheet,
    scrollbar_qss,
)
from src.utils.paths import get_user_pictures_dir

_FOLDER_PRESET_LABELS: list[tuple[str, str]] = [
    ("ym", "YYYY_MM"),
    ("ym_event", "YYYY_MM [Event]"),
    ("ymd_event", "YYYY-MM-DD [Event]"),
    ("single", "Single Folder (No subfolders)"),
    ("year_ymd_event", "YYYY / YYYY-MM-DD [Event]"),
    ("year_ym", "YYYY / YYYY_MM"),
    ("year_md_event", "YYYY / MM_DD [Event]"),
    ("year_event_or_loc", "YYYY / Location or Event"),
    ("custom", "Custom…"),
]

_CUSTOM_DATA_PREFIX = "saved_custom:"

_FILENAME_PRESET_LABELS: list[tuple[str, str]] = [
    ("original", "Keep original filename"),
    ("datetime", "YYYY-MM-DD HH.MM.SS"),
    ("event_seq", "Event_001"),
    ("custom", "Custom…"),
]

_SOURCE_GROUPS: list[tuple[str, str]] = [
    ("devices", "Devices & Drives"),
    ("cloud_upload", "Cloud Drives"),
    ("pinned", "Pinned Folders"),
    ("folder", "Recent Folders"),
]


def _format_byte_size(num_bytes: int) -> str:
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / (1024.0 ** 3):.1f} GB"
    if num_bytes >= 1024 * 1024 * 0.1:
        return f"{num_bytes / (1024.0 * 1024.0):.1f} MB"
    return f"{max(1, num_bytes // 1024)} KB" if num_bytes > 0 else "0 KB"


class _PreviewFolderRow(QFrame):
    """Clickable 3-column destination preview row (icon+folder | item count | status)."""

    clicked = Signal(str)

    def __init__(self, rel_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rel_path = rel_path
        self.setObjectName("ImportPreviewRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._rel_path)
            event.accept()
            return
        super().mousePressEvent(event)


def _cloud_provider_label(src: ImportSourceInfo) -> str:
    low = (src.source_id or "").lower()
    if "onedrive" in low:
        return "OneDrive"
    if "dropbox" in low:
        return "Dropbox"
    if "gdrive" in low or "google" in low:
        return "Google Drive"
    if "icloud" in low:
        return "iCloud Drive"
    if "samsung" in low:
        return "Samsung Gallery"
    return src.cloud_root.name if src.cloud_root is not None else "Cloud Drive"


def _source_group_key(src: ImportSourceInfo) -> str:
    if src.kind in ("mtp", "phone_link", "sd_card"):
        return "devices"
    if src.kind == "folder" and src.is_pinned:
        return "pinned"
    return src.kind


def _source_icon_key(src: ImportSourceInfo) -> str:
    if src.kind == "mtp":
        return "camera"
    if src.kind == "phone_link":
        return "phone_link"
    if src.kind == "sd_card":
        return "folder"
    if src.kind == "cloud_upload":
        return "cloud"
    return "folder_open"


LAN_WIFI_SOURCE_ID = "__lan_wifi__"


class ImportSourcesPanel(QFrame):
    """Collapsible ~224 px left sidebar displaying discovered import sources."""

    source_selected = Signal(object)  # ImportSourceInfo
    refresh_requested = Signal()
    browse_requested = Signal()
    add_pinned_requested = Signal()
    browse_cloud_root_requested = Signal(object, str)  # (Path cloud_root, provider_label)
    pin_requested = Signal(object)  # ImportSourceInfo
    unpin_requested = Signal(object)  # ImportSourceInfo
    hide_requested = Signal(object)  # ImportSourceInfo
    unhide_requested = Signal(str)  # source_id
    unhide_all_requested = Signal()
    remove_recent_requested = Signal(object)  # ImportSourceInfo
    clear_recent_requested = Signal()
    scan_entire_drive_requested = Signal(object)  # ImportSourceInfo
    lan_transfer_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._applied_theme_name: str | None = None
        self._sources: list[ImportSourceInfo] = []
        self._hidden_sources: list[ImportSourceInfo] = []
        self._cloud_roots: list[tuple[str, str, Path]] = []
        self._expanded_providers: set[str] = set()
        self._provider_cards: dict[str, CloudProviderCard] = {}
        self._active_source_id: str | None = None
        self._source_buttons: dict[str, QPushButton] = {}
        self.setMinimumWidth(196)
        self.setMaximumWidth(280)
        self.resize(224, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_title = QLabel("Sources", self)
        self.lbl_title.setStyleSheet("font-weight: 700; font-size: 10pt;")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch(1)

        self.btn_manage_sources = QToolButton(self)
        self.btn_manage_sources.setIcon(make_wlpg_icon("options", 14))
        self.btn_manage_sources.setIconSize(QSize(14, 14))
        self.btn_manage_sources.setFixedSize(24, 24)
        self.btn_manage_sources.setToolTip("Manage sources, pin folders, and browse cloud drives")
        self.btn_manage_sources.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._manage_menu = QMenu(self.btn_manage_sources)
        self._manage_menu.aboutToShow.connect(self._populate_manage_menu)
        self.btn_manage_sources.setMenu(self._manage_menu)
        hdr.addWidget(self.btn_manage_sources)

        self.btn_refresh = QPushButton(self)
        self.btn_refresh.setIcon(make_wlpg_icon("refresh", 14))
        self.btn_refresh.setIconSize(QSize(14, 14))
        self.btn_refresh.setFixedSize(24, 24)
        self.btn_refresh.setToolTip("Refresh devices and folders")
        self.btn_refresh.clicked.connect(self.refresh_requested.emit)
        hdr.addWidget(self.btn_refresh)
        root.addLayout(hdr)

        self.btn_browse = QPushButton("Browse Folder…", self)
        self.btn_browse.clicked.connect(self.browse_requested.emit)
        root.addWidget(self.btn_browse)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._list_host = QWidget(self.scroll)
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 4, 0, 4)
        self._list_lay.setSpacing(4)
        self._list_lay.addStretch(1)
        self.scroll.setWidget(self._list_host)
        root.addWidget(self.scroll, 1)

        self.apply_theme_mode(self._tokens.name)

    def set_sources(
        self,
        sources: Sequence[ImportSourceInfo],
        *,
        active_id: str | None = None,
        hidden_sources: Sequence[ImportSourceInfo] = (),
        cloud_roots: Sequence[tuple[str, str, Path]] | None = None,
    ) -> None:
        self._sources = list(sources)
        self._hidden_sources = list(hidden_sources)
        if cloud_roots is not None:
            self._cloud_roots = list(cloud_roots)
        if active_id is not None:
            self._active_source_id = active_id
        self._rebuild_list()

    def set_active_source_id(self, source_id: str | None) -> None:
        self._active_source_id = source_id
        self._style_source_buttons()

    def _detected_cloud_roots(self) -> list[tuple[str, Path]]:
        roots: list[tuple[str, Path]] = []
        seen: set[str] = set()
        for _pkey, display_name, root_path in self._cloud_roots:
            key = str(root_path).lower()
            if key in seen:
                continue
            seen.add(key)
            roots.append((display_name, root_path))
        for src in (*self._sources, *self._hidden_sources):
            if src.kind != "cloud_upload" or src.cloud_root is None:
                continue
            key = str(src.cloud_root).lower()
            if key in seen:
                continue
            seen.add(key)
            roots.append((_cloud_provider_label(src), src.cloud_root))
        return roots

    def _populate_manage_menu(self) -> None:
        m = self._manage_menu
        m.clear()
        m.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))

        act_pin = m.addAction("Add Pinned Folder…")
        act_pin.triggered.connect(self.add_pinned_requested.emit)

        cloud_roots = self._detected_cloud_roots()
        sub_cloud = m.addMenu("Browse Cloud Drive…")
        sub_cloud.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        if cloud_roots:
            for prov_label, root_path in cloud_roots:
                act = sub_cloud.addAction(f"{prov_label} ({root_path})")
                act.triggered.connect(
                    lambda _chk=False, rp=root_path, pl=prov_label: self.browse_cloud_root_requested.emit(rp, pl)
                )
        else:
            no_cloud = sub_cloud.addAction("No cloud drives detected")
            no_cloud.setEnabled(False)

        m.addSeparator()

        n_hidden = len(self._hidden_sources)
        sub_hidden = m.addMenu(f"Show Hidden Sources ({n_hidden})")
        sub_hidden.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        if n_hidden > 0:
            for hsrc in self._hidden_sources:
                act_h = sub_hidden.addAction(f"Restore {hsrc.label}")
                act_h.triggered.connect(lambda _chk=False, sid=hsrc.source_id: self.unhide_requested.emit(sid))
            sub_hidden.addSeparator()
            act_all = sub_hidden.addAction("Restore All Hidden Sources")
            act_all.triggered.connect(self.unhide_all_requested.emit)
        else:
            sub_hidden.setEnabled(False)

        act_clear = m.addAction("Clear Recent Folders")
        act_clear.triggered.connect(self.clear_recent_requested.emit)

    def _show_source_context_menu(self, src: ImportSourceInfo, btn: QPushButton, pos: QPoint) -> None:
        menu = QMenu(btn)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))

        if src.kind == "cloud_upload":
            prov = _cloud_provider_label(src)
            if src.cloud_root is not None:
                act_browse = menu.addAction(f"Browse other folders in {prov}…")
                act_browse.triggered.connect(
                    lambda _chk=False, rp=src.cloud_root, pl=prov: self.browse_cloud_root_requested.emit(rp, pl)
                )
                menu.addSeparator()
            if src.is_pinned:
                act_pin = menu.addAction("Unpin")
                act_pin.triggered.connect(lambda _chk=False, s=src: self.unpin_requested.emit(s))
            else:
                act_pin = menu.addAction("Pin folder")
                act_pin.triggered.connect(lambda _chk=False, s=src: self.pin_requested.emit(s))
            act_hide = menu.addAction("Hide from Sources")
            act_hide.triggered.connect(lambda _chk=False, s=src: self.hide_requested.emit(s))
        elif src.kind == "folder":
            if src.is_pinned:
                act_unpin = menu.addAction("Unpin")
                act_unpin.triggered.connect(lambda _chk=False, s=src: self.unpin_requested.emit(s))
            else:
                act_pin = menu.addAction("Pin to Sources")
                act_pin.triggered.connect(lambda _chk=False, s=src: self.pin_requested.emit(s))
                act_rem = menu.addAction("Remove from Recent")
                act_rem.triggered.connect(lambda _chk=False, s=src: self.remove_recent_requested.emit(s))
            if src.path is not None:
                menu.addSeparator()
                act_exp = menu.addAction("Open in File Explorer")
                act_exp.triggered.connect(
                    lambda _chk=False, p=src.path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
                )
        elif src.kind == "phone_link" and src.path is not None:
            if src.drive_root is not None and src.drive_root != src.path:
                act_full = menu.addAction("Scan entire phone storage…")
                act_full.triggered.connect(
                    lambda _chk=False, s=src: self.scan_entire_drive_requested.emit(s)
                )
                menu.addSeparator()
            act_exp = menu.addAction("Open in File Explorer")
            act_exp.triggered.connect(
                lambda _chk=False, p=src.path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
            )
        elif src.kind == "sd_card" and src.path is not None:
            if src.drive_root is not None and src.drive_root != src.path:
                drive_label = str(src.drive_root).rstrip("\\/")
                act_full = menu.addAction(f"Scan entire drive ({drive_label})…")
                act_full.triggered.connect(
                    lambda _chk=False, s=src: self.scan_entire_drive_requested.emit(s)
                )
                menu.addSeparator()
            act_exp = menu.addAction("Open in File Explorer")
            act_exp.triggered.connect(
                lambda _chk=False, p=src.path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
            )

        if menu.actions():
            menu.exec(btn.mapToGlobal(pos))

    def _rebuild_list(self) -> None:
        for pkey, card in self._provider_cards.items():
            if card.is_expanded():
                self._expanded_providers.add(pkey)
            else:
                self._expanded_providers.discard(pkey)
        self._provider_cards.clear()
        self._source_buttons.clear()
        self.btn_lan_transfer: QPushButton | None = None
        while self._list_lay.count() > 0:
            item = self._list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        tok = self._tokens
        for group_key, section_title in _SOURCE_GROUPS:
            group_items = [s for s in self._sources if _source_group_key(s) == group_key]
            if group_key == "devices":
                _dev_order = {"mtp": 0, "phone_link": 1, "sd_card": 2}
                group_items.sort(key=lambda s: _dev_order.get(s.kind, 3))
            elif group_key == "cloud_upload":
                provider_entries = build_provider_entries(self._cloud_roots, group_items)
                if not provider_entries:
                    continue
                sec_lbl = QLabel(section_title, self._list_host)
                sec_lbl.setStyleSheet(
                    f"color: {tok.text_secondary}; font-size: 8.5pt; font-weight: 700; "
                    f"padding-top: 6px; padding-bottom: 2px;"
                )
                self._list_lay.addWidget(sec_lbl)
                for pkey, dname, rpath, upload_srcs in provider_entries:
                    card = CloudProviderCard(
                        pkey,
                        dname,
                        rpath,
                        upload_srcs,
                        tok,
                        expanded=(pkey in self._expanded_providers),
                        parent=self._list_host,
                    )
                    card.source_selected.connect(self._on_source_clicked)
                    card.browse_cloud_root_requested.connect(self.browse_cloud_root_requested.emit)
                    card.pin_requested.connect(self.pin_requested.emit)
                    card.unpin_requested.connect(self.unpin_requested.emit)
                    card.hide_requested.connect(self.hide_requested.emit)
                    card.context_menu_requested.connect(self._show_source_context_menu)
                    self._provider_cards[pkey] = card
                    self._source_buttons.update(card.source_buttons)
                    self._list_lay.addWidget(card)
                continue
            elif not group_items:
                continue

            sec_lbl = QLabel(section_title, self._list_host)
            sec_lbl.setStyleSheet(
                f"color: {tok.text_secondary}; font-size: 8.5pt; font-weight: 700; "
                f"padding-top: 6px; padding-bottom: 2px;"
            )
            self._list_lay.addWidget(sec_lbl)

            if group_key == "devices" and not group_items:
                empty_dev = QLabel("No cameras, phones, or drives connected", self._list_host)
                empty_dev.setWordWrap(True)
                empty_dev.setStyleSheet(
                    f"color: {tok.text_secondary}; font-size: 8.5pt; font-style: italic; "
                    f"padding: 2px 4px 4px 4px;"
                )
                self._list_lay.addWidget(empty_dev)

            for src in group_items:
                btn = QPushButton(src.label, self._list_host)
                btn.setIcon(make_wlpg_icon(_source_icon_key(src), 16))
                btn.setIconSize(QSize(16, 16))
                btn.setCheckable(True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                btn.setToolTip(str(src.path) if src.path else src.label)
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, s=src, b=btn: self._show_source_context_menu(s, b, pos)
                )
                btn.clicked.connect(lambda _checked=False, s=src: self._on_source_clicked(s))
                self._source_buttons[src.source_id] = btn
                self._list_lay.addWidget(btn)

            if group_key == "devices":
                wifi_btn = QPushButton("Receive from Phone (Wi-Fi QR)…", self._list_host)
                wifi_btn.setObjectName("BtnLanPhoneTransfer")
                wifi_btn.setIcon(make_wlpg_icon("wifi_phone", 16))
                wifi_btn.setIconSize(QSize(16, 16))
                wifi_btn.setCheckable(True)
                wifi_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                wifi_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                wifi_btn.setToolTip("Start a local Wi-Fi QR upload session to receive photos and videos from your phone browser")
                wifi_btn.clicked.connect(self._on_lan_transfer_clicked)
                self.btn_lan_transfer = wifi_btn
                self._source_buttons[LAN_WIFI_SOURCE_ID] = wifi_btn
                self._list_lay.addWidget(wifi_btn)

        self._list_lay.addStretch(1)
        self._style_source_buttons()

    def _on_lan_transfer_clicked(self) -> None:
        self._active_source_id = LAN_WIFI_SOURCE_ID
        self._style_source_buttons()
        self.lan_transfer_requested.emit()

    def _on_source_clicked(self, src: ImportSourceInfo) -> None:
        self._active_source_id = src.source_id
        self._style_source_buttons()
        self.source_selected.emit(src)

    def _style_source_buttons(self) -> None:
        tok = self._tokens
        for sid, btn in self._source_buttons.items():
            active = sid == self._active_source_id
            btn.setChecked(active)
            bg = tok.selection_bg if active else "transparent"
            fg = tok.selection_text if active else tok.text_primary
            bd = tok.accent if active else "transparent"
            pad_left = 18 if btn.property("_cloud_indent") else 8
            btn.setStyleSheet(
                f"QPushButton {{ text-align: left; padding: 5px 8px 5px {pad_left}px; border-radius: {tok.radius_md}px; "
                f"background: {bg}; color: {fg}; border: 1px solid {bd}; font-size: 9pt; }}"
                f"QPushButton:hover {{ background: {tok.selection_bg if active else tok.bg_hover}; }}"
            )

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        if self._applied_theme_name == tok.name:
            return
        self._applied_theme_name = tok.name
        self._tokens = tok
        self.setStyleSheet(
            f"ImportSourcesPanel {{ background: {tok.bg_elevated}; "
            f"border-right: 1px solid {tok.border_subtle}; }}"
        )
        self.lbl_title.setStyleSheet(f"color: {tok.text_primary}; font-weight: 700; font-size: 10pt; background: transparent;")
        self.scroll.setStyleSheet(
            f"QScrollArea {{ background: transparent; border: none; }}"
            + scrollbar_qss(theme_name=tok.name)
        )
        self._list_host.setStyleSheet("background: transparent;")
        self.btn_refresh.setIcon(make_wlpg_icon("refresh", 14))
        self.btn_refresh.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        self.btn_manage_sources.setIcon(make_wlpg_icon("options", 14))
        self.btn_manage_sources.setStyleSheet(
            button_qss("secondary", theme_name=tok.name, compact=True)
            + " QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        self._manage_menu.setStyleSheet(menu_stylesheet(theme_name=tok.name))
        self.btn_browse.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self._rebuild_list()


class ImportDestinationPanel(QFrame):
    """Right ~308 px inspector with simple everyday controls, live folder tree & collapsible Pro drawer."""

    options_changed = Signal()
    import_requested = Signal()
    cancel_requested = Signal()
    preview_folder_clicked = Signal(str)  # rel_path

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._applied_theme_name: str | None = None
        self._dest_root: Path = self._load_dest_root()
        self._backup_root: Path | None = self._load_backup_root()
        self._is_mtp_source: bool = False
        self._is_phone_link_source: bool = False
        self._transferring: bool = False
        self._newest_first: bool = True
        self._last_total_bytes: int = 0
        self._last_folder_summary: list[dict[str, Any]] = []
        self._custom_folder_templates: list[dict[str, str]] = self._load_custom_templates("import/custom_folder_templates")
        self._custom_filename_templates: list[dict[str, str]] = self._load_custom_templates("import/custom_filename_templates")
        self.setMinimumWidth(292)
        self.setMaximumWidth(390)
        self.resize(328, 600)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(self.scroll)
        self._body = body
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(10)

        self.lbl_heading = QLabel("Destination", body)
        self.lbl_heading.setStyleSheet("font-weight: 600; font-size: 10.5pt;")
        lay.addWidget(self.lbl_heading)

        # Import To
        lay.addWidget(self._make_section_label("Import To:", body))
        dest_row = QHBoxLayout()
        dest_row.setSpacing(6)
        self.dest_path_box = QFrame(body)
        self.dest_path_box.setObjectName("ImportPathBox")
        self.dest_path_box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dest_path_box.customContextMenuRequested.connect(self._show_dest_path_context_menu)
        dp_lay = QHBoxLayout(self.dest_path_box)
        dp_lay.setContentsMargins(8, 4, 8, 4)
        dp_lay.setSpacing(6)
        self._lbl_dest_folder_icon = QLabel(self.dest_path_box)
        self._lbl_dest_folder_icon.setFixedSize(14, 14)
        self._lbl_dest_folder_icon.setPixmap(make_wlpg_icon("folder", 14).pixmap(QSize(14, 14)))
        dp_lay.addWidget(self._lbl_dest_folder_icon)
        self.lbl_dest_path = QLabel(self._format_elided_path(self._dest_root), self.dest_path_box)
        self.lbl_dest_path.setToolTip(str(self._dest_root))
        self.lbl_dest_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_dest_path.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.lbl_dest_path.customContextMenuRequested.connect(
            lambda pos: self._show_dest_path_context_menu(
                self.dest_path_box.mapFromGlobal(self.lbl_dest_path.mapToGlobal(pos))
            )
        )
        dp_lay.addWidget(self.lbl_dest_path, 1)
        dest_row.addWidget(self.dest_path_box, 1)
        self.btn_browse_dest = QPushButton("Browse…", body)
        self.btn_browse_dest.clicked.connect(self._on_browse_dest)
        dest_row.addWidget(self.btn_browse_dest)
        lay.addLayout(dest_row)

        # Folder Organisation
        lay.addWidget(self._make_section_label("Folder Organisation:", body))
        folder_cmb_row = QHBoxLayout()
        folder_cmb_row.setSpacing(4)
        self.cmb_folder_tpl = QComboBox(body)
        self.cmb_folder_tpl.currentIndexChanged.connect(self._on_folder_tpl_changed)
        folder_cmb_row.addWidget(self.cmb_folder_tpl, 1)
        self.btn_delete_folder_tpl = QPushButton("×", body)
        self.btn_delete_folder_tpl.setFixedSize(24, 24)
        self.btn_delete_folder_tpl.setToolTip("Delete saved preset")
        self.btn_delete_folder_tpl.setVisible(False)
        self.btn_delete_folder_tpl.clicked.connect(self._on_delete_folder_tpl_clicked)
        folder_cmb_row.addWidget(self.btn_delete_folder_tpl)
        lay.addLayout(folder_cmb_row)

        self.folder_custom_row = QWidget(body)
        fcr_lay = QHBoxLayout(self.folder_custom_row)
        fcr_lay.setContentsMargins(0, 0, 0, 0)
        fcr_lay.setSpacing(4)
        self.txt_folder_custom = QLineEdit(self.folder_custom_row)
        self.txt_folder_custom.setPlaceholderText("{YY}_{MM} or {YYYY}/{YYYY}-{MM}-{DD}{_event}")
        self.txt_folder_custom.setToolTip("Tokens: {YYYY} {YY} {MM} {DD} {MMM} {MMMM} {event} {_event} {location} {event_or_location} {camera}")
        self.txt_folder_custom.setText(self._load_str_setting("import/custom_folder_template_text", ""))
        self.txt_folder_custom.textChanged.connect(self._on_folder_custom_changed)
        fcr_lay.addWidget(self.txt_folder_custom, 1)
        self.btn_save_folder_tpl = QPushButton("Save", self.folder_custom_row)
        self.btn_save_folder_tpl.setToolTip("Save custom folder template as a preset")
        self.btn_save_folder_tpl.clicked.connect(self._on_save_folder_tpl_clicked)
        fcr_lay.addWidget(self.btn_save_folder_tpl)
        self.folder_custom_row.setVisible(False)
        lay.addWidget(self.folder_custom_row)
        self._rebuild_folder_template_combo(select_key=self._load_str_setting("import/folder_template", "ym"))

        # File Naming (paired directly under Folder Organisation)
        lay.addWidget(self._make_section_label("File Naming:", body))
        file_cmb_row = QHBoxLayout()
        file_cmb_row.setSpacing(4)
        self.cmb_file_tpl = QComboBox(body)
        self.cmb_file_tpl.currentIndexChanged.connect(self._on_file_tpl_changed)
        file_cmb_row.addWidget(self.cmb_file_tpl, 1)
        self.btn_delete_file_tpl = QPushButton("×", body)
        self.btn_delete_file_tpl.setFixedSize(24, 24)
        self.btn_delete_file_tpl.setToolTip("Delete saved preset")
        self.btn_delete_file_tpl.setVisible(False)
        self.btn_delete_file_tpl.clicked.connect(self._on_delete_file_tpl_clicked)
        file_cmb_row.addWidget(self.btn_delete_file_tpl)
        lay.addLayout(file_cmb_row)

        self.file_custom_row = QWidget(body)
        flr_lay = QHBoxLayout(self.file_custom_row)
        flr_lay.setContentsMargins(0, 0, 0, 0)
        flr_lay.setSpacing(4)
        self.txt_file_custom = QLineEdit(self.file_custom_row)
        self.txt_file_custom.setPlaceholderText("{YYYY}-{MM}-{DD}_{seq}")
        self.txt_file_custom.setToolTip("Tokens: {YYYY} {YY} {MM} {DD} {MMM} {MMMM} {HH} {mm} {ss} {event} {orig} {seq}")
        self.txt_file_custom.setText(self._load_str_setting("import/custom_filename_template_text", ""))
        self.txt_file_custom.textChanged.connect(self._on_file_custom_changed)
        flr_lay.addWidget(self.txt_file_custom, 1)
        self.btn_save_file_tpl = QPushButton("Save", self.file_custom_row)
        self.btn_save_file_tpl.setToolTip("Save custom filename template as a preset")
        self.btn_save_file_tpl.clicked.connect(self._on_save_file_tpl_clicked)
        flr_lay.addWidget(self.btn_save_file_tpl)
        self.file_custom_row.setVisible(False)
        lay.addWidget(self.file_custom_row)
        self._rebuild_filename_template_combo(select_key=self._load_str_setting("import/filename_template", "original"))

        # Transfer Mode (Option A: single Copy vs Move control covering folders & USB MTP)
        lay.addWidget(self._make_section_label("Transfer Mode:", body))
        self.cmb_transfer_mode = QComboBox(body)
        self.cmb_transfer_mode.addItem("Copy files (keep originals)", "copy")
        self.cmb_transfer_mode.addItem("Move files (delete originals after verified import)", "move")
        default_move = self._load_bool_setting("import/delete_after_import", False)
        self.cmb_transfer_mode.setCurrentIndex(1 if default_move else 0)
        self.cmb_transfer_mode.currentIndexChanged.connect(self._on_transfer_mode_changed)
        lay.addWidget(self.cmb_transfer_mode)

        self.lbl_move_note = QLabel("Originals will be removed after verified import.", body)
        self.lbl_move_note.setWordWrap(True)
        self.lbl_move_note.setVisible(default_move)
        lay.addWidget(self.lbl_move_note)

        # Live Destination Tree Preview (scrollable, fills available vertical space)
        self.lbl_preview_header = self._make_section_label("Destination Preview:", body)
        lay.addWidget(self.lbl_preview_header)
        self.preview_scroll = QScrollArea(body)
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.preview_scroll.setMinimumHeight(150)
        self.preview_box = QFrame(self.preview_scroll)
        self.preview_box.setObjectName("ImportPreviewBox")
        self._preview_lay = QVBoxLayout(self.preview_box)
        self._preview_lay.setContentsMargins(6, 6, 6, 6)
        self._preview_lay.setSpacing(2)
        self._lbl_preview_empty = QLabel("Select items to preview folders.", self.preview_box)
        self._preview_lay.addWidget(self._lbl_preview_empty)
        self.preview_scroll.setWidget(self.preview_box)
        lay.addWidget(self.preview_scroll, 1)

        # Collapsible Apply on Import Drawer (expanded by default, state persisted)
        apply_expanded = self._load_bool_setting("import/apply_drawer_expanded", True)
        self.btn_apply_drawer = QPushButton("Apply on Import", body)
        self.btn_apply_drawer.setCheckable(True)
        self.btn_apply_drawer.setChecked(apply_expanded)
        self.btn_apply_drawer.setIconSize(QSize(12, 12))
        self.btn_apply_drawer.setIcon(make_chevron_icon(expanded=apply_expanded, color=self._tokens.text_secondary, size=12))
        self.btn_apply_drawer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_drawer.clicked.connect(self._toggle_apply_drawer)
        lay.addWidget(self.btn_apply_drawer)

        self.apply_drawer = QWidget(body)
        self.apply_drawer.setVisible(apply_expanded)
        alay = QVBoxLayout(self.apply_drawer)
        alay.setContentsMargins(2, 4, 2, 4)
        alay.setSpacing(6)

        alay.addWidget(self._make_section_label("Tags:", self.apply_drawer))
        self.txt_apply_tags = QLineEdit(self.apply_drawer)
        self.txt_apply_tags.setPlaceholderText("e.g. Holiday, Family")
        self.txt_apply_tags.textChanged.connect(lambda _t: self._refresh_drawer_headers())
        self._tag_completer = CommaTagCompleter(self.txt_apply_tags)
        self._tag_completer.attach_to_line_edit(self.txt_apply_tags)
        alay.addWidget(self.txt_apply_tags)

        alay.addWidget(self._make_section_label("Add to Album:", self.apply_drawer))
        self.cmb_apply_album = QComboBox(self.apply_drawer)
        self.cmb_apply_album.addItem("None (Don't add)", None)
        self.cmb_apply_album.addItem("+ New Album…", "__new__")
        self.cmb_apply_album.currentIndexChanged.connect(self._on_apply_album_changed)
        alay.addWidget(self.cmb_apply_album)

        self.txt_new_album_name = QLineEdit(self.apply_drawer)
        self.txt_new_album_name.setPlaceholderText("New album name…")
        self.txt_new_album_name.setVisible(False)
        self.txt_new_album_name.textChanged.connect(lambda _t: self._refresh_drawer_headers())
        alay.addWidget(self.txt_new_album_name)

        alay.addWidget(self._make_section_label("Author / Copyright:", self.apply_drawer))
        self.txt_apply_author = QLineEdit(self.apply_drawer)
        self.txt_apply_author.setPlaceholderText("Optional author name")
        self.txt_apply_author.setText(self._load_default_author())
        self.txt_apply_author.textChanged.connect(self._save_default_author)
        alay.addWidget(self.txt_apply_author)

        alay.addWidget(self._make_section_label("Look / Preset (Non-destructive):", self.apply_drawer))
        self.cmb_apply_preset = QComboBox(self.apply_drawer)
        self._populate_apply_presets()
        self.cmb_apply_preset.currentIndexChanged.connect(lambda _i: self._refresh_drawer_headers())
        alay.addWidget(self.cmb_apply_preset)

        clear_row = QHBoxLayout()
        clear_row.setContentsMargins(0, 2, 0, 0)
        clear_row.addStretch(1)
        self.btn_clear_apply = QPushButton("Clear", self.apply_drawer)
        self.btn_clear_apply.setToolTip("Clear tags, album, and look/preset for this import (keeps default author)")
        self.btn_clear_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_apply.clicked.connect(self.clear_apply_on_import)
        clear_row.addWidget(self.btn_clear_apply)
        alay.addLayout(clear_row)

        lay.addWidget(self.apply_drawer)

        # Gallery inclusion & optional backup (no redundant More Options drawer)
        self.chk_add_to_gallery = QCheckBox("Include destination folder in gallery", body)
        self.chk_add_to_gallery.setChecked(self._load_bool_setting("import/add_to_gallery", True))
        self.chk_add_to_gallery.setToolTip(
            "Adds new destination folders to your gallery automatically. "
            "Subfolders of folders already in your gallery are always included under their parent."
        )
        self.chk_add_to_gallery.toggled.connect(self._on_add_to_gallery_toggled)
        lay.addWidget(self.chk_add_to_gallery)

        self.chk_backup = QCheckBox("Also back up copies to:", body)
        self.chk_backup.toggled.connect(self._on_backup_toggled)
        lay.addWidget(self.chk_backup)

        self.backup_path_row = QWidget(body)
        bak_row = QHBoxLayout(self.backup_path_row)
        bak_row.setContentsMargins(0, 0, 0, 0)
        bak_row.setSpacing(6)
        self.lbl_backup_path = QLabel(self._format_elided_path(self._backup_root) if self._backup_root else "Not selected", self.backup_path_row)
        self.lbl_backup_path.setObjectName("ImportBackupPathBox")
        self.lbl_backup_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bak_row.addWidget(self.lbl_backup_path, 1)
        self.btn_browse_backup = QPushButton("Browse…", self.backup_path_row)
        self.btn_browse_backup.clicked.connect(self._on_browse_backup)
        bak_row.addWidget(self.btn_browse_backup)
        self.backup_path_row.setVisible(False)
        lay.addWidget(self.backup_path_row)

        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)

        # Pinned Action Footer
        self.footer = QFrame(self)
        flay = QVBoxLayout(self.footer)
        flay.setContentsMargins(12, 10, 12, 12)
        flay.setSpacing(6)

        self.lbl_progress = QLabel("", self.footer)
        self.lbl_progress.setWordWrap(True)
        self.lbl_progress.setVisible(False)
        flay.addWidget(self.lbl_progress)

        self.progress_bar = QProgressBar(self.footer)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        flay.addWidget(self.progress_bar)

        self.lbl_disk_space = QLabel("", self.footer)
        self.lbl_disk_space.setWordWrap(True)
        flay.addWidget(self.lbl_disk_space)

        self.lbl_backup_space = QLabel("", self.footer)
        self.lbl_backup_space.setWordWrap(True)
        self.lbl_backup_space.setVisible(False)
        flay.addWidget(self.lbl_backup_space)

        self.btn_import = QPushButton("Import 0 Items", self.footer)
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self.import_requested.emit)
        flay.addWidget(self.btn_import)

        self.btn_cancel = QPushButton("Cancel Import", self.footer)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)
        flay.addWidget(self.btn_cancel)

        outer.addWidget(self.footer)
        self._sync_backup_controls()
        self._refresh_drawer_headers()
        self.apply_theme_mode(self._tokens.name)
        self.update_disk_space(0)

    def _make_section_label(self, text: str, parent: QWidget) -> QLabel:
        lbl = QLabel(text, parent)
        lbl.setProperty("role", "section_label")
        return lbl

    def _load_dest_root(self) -> Path:
        try:
            saved = str(get_app_settings().value("import/dest_root", "") or "").strip()
            if saved:
                return Path(saved)
        except Exception:
            pass
        return get_user_pictures_dir()

    def _load_backup_root(self) -> Path | None:
        try:
            saved = str(get_app_settings().value("import/backup_root", "") or "").strip()
            if saved:
                return Path(saved)
        except Exception:
            pass
        return None

    def _format_elided_path(self, p: Path | None, label: QLabel | None = None) -> str:
        if p is None:
            return "Not selected"
        s = str(p)
        if label is not None and label.width() > 24:
            avail_w = label.width() - 4
        else:
            avail_w = max(120, self.width() - 150)
        fm = QFontMetrics(label.font() if label is not None else self.font())
        if fm.horizontalAdvance(s) <= avail_w:
            return s

        sep = "\\" if "\\" in s else "/"
        anchor = p.anchor
        parts = [part for part in p.parts if part not in (anchor, "", "\\", "/")]
        if not parts:
            return fm.elidedText(s, Qt.TextElideMode.ElideRight, avail_w)

        leaf = parts[-1]
        prefix = f"{anchor.rstrip('\\/')}{sep}…{sep}" if anchor else f"…{sep}"
        if len(parts) >= 2:
            parent_leaf = f"{prefix}{parts[-2]}{sep}{leaf}"
            if fm.horizontalAdvance(parent_leaf) <= avail_w:
                return parent_leaf
        only_leaf = f"{prefix}{leaf}"
        if fm.horizontalAdvance(only_leaf) <= avail_w:
            return only_leaf
        short_leaf = f"…{sep}{leaf}"
        if fm.horizontalAdvance(short_leaf) <= avail_w:
            return short_leaf
        return fm.elidedText(leaf, Qt.TextElideMode.ElideRight, max(24, avail_w))

    def _show_dest_path_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self.dest_path_box)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        act_open = menu.addAction("Open in File Explorer")
        act_open.triggered.connect(
            lambda _c=False: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._dest_root)))
        )
        act_copy = menu.addAction("Copy path")
        act_copy.triggered.connect(
            lambda _c=False: QApplication.clipboard().setText(str(self._dest_root))
        )
        menu.exec(self.dest_path_box.mapToGlobal(pos))

    def _refresh_path_labels(self) -> None:
        if hasattr(self, "lbl_dest_path"):
            self.lbl_dest_path.setText(self._format_elided_path(self._dest_root, self.lbl_dest_path))
            self.lbl_dest_path.setToolTip(str(self._dest_root))
        if hasattr(self, "lbl_backup_path"):
            self.lbl_backup_path.setText(
                self._format_elided_path(self._backup_root, self.lbl_backup_path)
                if self._backup_root
                else "Not selected"
            )
            self.lbl_backup_path.setToolTip(str(self._backup_root) if self._backup_root else "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_path_labels()

    def dest_root(self) -> Path:
        return self._dest_root

    def _load_bool_setting(self, key: str, default: bool = False) -> bool:
        try:
            raw = get_app_settings().value(key, default)
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() in ("true", "1", "yes")
        except Exception:
            return default

    def reload_settings(self) -> None:
        """Reload destination folder, naming presets, and default transfer flags from app settings."""
        self._dest_root = self._load_dest_root()
        self._refresh_path_labels()
        self._custom_folder_templates = self._load_custom_templates("import/custom_folder_templates")
        self._custom_filename_templates = self._load_custom_templates("import/custom_filename_templates")
        self.txt_folder_custom.blockSignals(True)
        self.txt_folder_custom.setText(self._load_str_setting("import/custom_folder_template_text", ""))
        self.txt_folder_custom.blockSignals(False)
        self.txt_file_custom.blockSignals(True)
        self.txt_file_custom.setText(self._load_str_setting("import/custom_filename_template_text", ""))
        self.txt_file_custom.blockSignals(False)
        self._rebuild_folder_template_combo(select_key=self._load_str_setting("import/folder_template", "ym"))
        self._rebuild_filename_template_combo(select_key=self._load_str_setting("import/filename_template", "original"))
        default_move = self._load_bool_setting("import/delete_after_import", False)
        self.cmb_transfer_mode.blockSignals(True)
        self.cmb_transfer_mode.setCurrentIndex(1 if default_move else 0)
        self.cmb_transfer_mode.blockSignals(False)
        self.lbl_move_note.setVisible(default_move)
        if hasattr(self, "chk_add_to_gallery"):
            self.chk_add_to_gallery.blockSignals(True)
            self.chk_add_to_gallery.setChecked(self._load_bool_setting("import/add_to_gallery", True))
            self.chk_add_to_gallery.blockSignals(False)
        self.update_disk_space()
        self._refresh_drawer_headers()
        self.options_changed.emit()

    def backup_root(self) -> Path | None:
        if self.chk_backup.isChecked() and self._backup_root is not None:
            return self._backup_root
        return None

    def _load_str_setting(self, key: str, default: str = "") -> str:
        try:
            val = str(get_app_settings().value(key, default) or "").strip()
            return val or default
        except Exception:
            return default

    def _save_str_setting(self, key: str, value: str) -> None:
        try:
            get_app_settings().setValue(key, str(value))
        except Exception:
            pass

    def _load_custom_templates(self, key: str) -> list[dict[str, str]]:
        try:
            raw = get_app_settings().value(key, "")
            if isinstance(raw, str) and raw.strip():
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [
                        {"name": str(x.get("name") or x.get("template") or "").strip(), "template": str(x.get("template") or "").strip()}
                        for x in parsed
                        if isinstance(x, dict) and str(x.get("template") or "").strip()
                    ]
        except Exception:
            pass
        return []

    def _save_custom_templates(self, key: str, items: list[dict[str, str]]) -> None:
        try:
            get_app_settings().setValue(key, json.dumps(items))
        except Exception:
            pass

    def _rebuild_folder_template_combo(self, *, select_key: str | None = None) -> None:
        cur = select_key if select_key is not None else str(self.cmb_folder_tpl.currentData() or "ym")
        self.cmb_folder_tpl.blockSignals(True)
        self.cmb_folder_tpl.clear()
        for key, lbl in _FOLDER_PRESET_LABELS[:-1]:
            self.cmb_folder_tpl.addItem(lbl, key)
        for entry in self._custom_folder_templates:
            tpl = entry["template"]
            name = entry["name"] or tpl
            self.cmb_folder_tpl.addItem(f"★ {name}", f"{_CUSTOM_DATA_PREFIX}{tpl}")
        self.cmb_folder_tpl.addItem(_FOLDER_PRESET_LABELS[-1][1], "custom")
        idx = self.cmb_folder_tpl.findData(cur)
        self.cmb_folder_tpl.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_folder_tpl.blockSignals(False)
        self._sync_folder_tpl_controls()

    def _rebuild_filename_template_combo(self, *, select_key: str | None = None) -> None:
        cur = select_key if select_key is not None else str(self.cmb_file_tpl.currentData() or "original")
        self.cmb_file_tpl.blockSignals(True)
        self.cmb_file_tpl.clear()
        for key, lbl in _FILENAME_PRESET_LABELS[:-1]:
            self.cmb_file_tpl.addItem(lbl, key)
        for entry in self._custom_filename_templates:
            tpl = entry["template"]
            name = entry["name"] or tpl
            self.cmb_file_tpl.addItem(f"★ {name}", f"{_CUSTOM_DATA_PREFIX}{tpl}")
        self.cmb_file_tpl.addItem(_FILENAME_PRESET_LABELS[-1][1], "custom")
        idx = self.cmb_file_tpl.findData(cur)
        self.cmb_file_tpl.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_file_tpl.blockSignals(False)
        self._sync_file_tpl_controls()

    def save_custom_folder_template(self, template: str, name: str | None = None) -> bool:
        tpl = template.strip()
        if not tpl:
            return False
        label = (name or tpl).strip() or tpl
        self._custom_folder_templates = [e for e in self._custom_folder_templates if e["template"] != tpl]
        self._custom_folder_templates.append({"name": label, "template": tpl})
        self._save_custom_templates("import/custom_folder_templates", self._custom_folder_templates)
        key = f"{_CUSTOM_DATA_PREFIX}{tpl}"
        self._save_str_setting("import/folder_template", key)
        self._rebuild_folder_template_combo(select_key=key)
        self.options_changed.emit()
        return True

    def delete_custom_folder_template(self, template: str) -> None:
        tpl = template.strip()
        self._custom_folder_templates = [e for e in self._custom_folder_templates if e["template"] != tpl]
        self._save_custom_templates("import/custom_folder_templates", self._custom_folder_templates)
        self._save_str_setting("import/folder_template", "ym")
        self._rebuild_folder_template_combo(select_key="ym")
        self.options_changed.emit()

    def save_custom_filename_template(self, template: str, name: str | None = None) -> bool:
        tpl = template.strip()
        if not tpl:
            return False
        label = (name or tpl).strip() or tpl
        self._custom_filename_templates = [e for e in self._custom_filename_templates if e["template"] != tpl]
        self._custom_filename_templates.append({"name": label, "template": tpl})
        self._save_custom_templates("import/custom_filename_templates", self._custom_filename_templates)
        key = f"{_CUSTOM_DATA_PREFIX}{tpl}"
        self._save_str_setting("import/filename_template", key)
        self._rebuild_filename_template_combo(select_key=key)
        self.options_changed.emit()
        return True

    def delete_custom_filename_template(self, template: str) -> None:
        tpl = template.strip()
        self._custom_filename_templates = [e for e in self._custom_filename_templates if e["template"] != tpl]
        self._save_custom_templates("import/custom_filename_templates", self._custom_filename_templates)
        self._save_str_setting("import/filename_template", "original")
        self._rebuild_filename_template_combo(select_key="original")
        self.options_changed.emit()

    def _on_save_folder_tpl_clicked(self) -> None:
        tpl = self.txt_folder_custom.text().strip()
        if not tpl:
            return
        name, ok = QInputDialog.getText(self, "Save Folder Preset", "Preset name:", text=tpl)
        if ok:
            self.save_custom_folder_template(tpl, name.strip() or tpl)

    def _on_delete_folder_tpl_clicked(self) -> None:
        data = str(self.cmb_folder_tpl.currentData() or "")
        if data.startswith(_CUSTOM_DATA_PREFIX):
            self.delete_custom_folder_template(data[len(_CUSTOM_DATA_PREFIX) :])

    def _on_save_file_tpl_clicked(self) -> None:
        tpl = self.txt_file_custom.text().strip()
        if not tpl:
            return
        name, ok = QInputDialog.getText(self, "Save Filename Preset", "Preset name:", text=tpl)
        if ok:
            self.save_custom_filename_template(tpl, name.strip() or tpl)

    def _on_delete_file_tpl_clicked(self) -> None:
        data = str(self.cmb_file_tpl.currentData() or "")
        if data.startswith(_CUSTOM_DATA_PREFIX):
            self.delete_custom_filename_template(data[len(_CUSTOM_DATA_PREFIX) :])

    def _sync_folder_tpl_controls(self) -> None:
        data = str(self.cmb_folder_tpl.currentData() or "")
        self.folder_custom_row.setVisible(data == "custom")
        self.btn_delete_folder_tpl.setVisible(data.startswith(_CUSTOM_DATA_PREFIX))

    def _sync_file_tpl_controls(self) -> None:
        data = str(self.cmb_file_tpl.currentData() or "")
        self.file_custom_row.setVisible(data == "custom")
        self.btn_delete_file_tpl.setVisible(data.startswith(_CUSTOM_DATA_PREFIX))

    def folder_template(self) -> str:
        key = str(self.cmb_folder_tpl.currentData() or "ym")
        if key == "custom":
            return self.txt_folder_custom.text().strip() or FOLDER_TEMPLATE_PRESETS["ym"]
        if key.startswith(_CUSTOM_DATA_PREFIX):
            return key[len(_CUSTOM_DATA_PREFIX) :]
        return key

    def filename_template(self) -> str:
        key = str(self.cmb_file_tpl.currentData() or "original")
        if key == "custom":
            return self.txt_file_custom.text().strip() or "original"
        if key.startswith(_CUSTOM_DATA_PREFIX):
            return key[len(_CUSTOM_DATA_PREFIX) :]
        return key

    def transfer_mode(self) -> str:
        return str(self.cmb_transfer_mode.currentData() or "copy")

    def delete_source_after(self) -> bool:
        return self.transfer_mode() == "move"

    def add_to_gallery(self) -> bool:
        return bool(self.chk_add_to_gallery.isChecked())

    def set_is_mtp_source(self, is_mtp: bool) -> None:
        self._is_mtp_source = bool(is_mtp)
        self._on_transfer_mode_changed()

    def set_is_phone_link_source(self, is_phone_link: bool) -> None:
        self._is_phone_link_source = bool(is_phone_link)
        self._on_transfer_mode_changed()

    def update_folder_preview(self, folder_summary: Sequence[dict[str, Any]], *, newest_first: bool | None = None) -> None:
        if newest_first is not None:
            self._newest_first = bool(newest_first)
        self._last_folder_summary = list(folder_summary)
        while self._preview_lay.count() > 0:
            it = self._preview_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        tok = self._tokens
        if not folder_summary:
            self.lbl_preview_header.setText("Destination Preview:")
            self.lbl_preview_header.setToolTip("")
            lbl = QLabel("Select items to preview folders.", self.preview_box)
            lbl.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
            self._preview_lay.addWidget(lbl)
            return

        n_folders = len(folder_summary)
        n_new = sum(1 for m in folder_summary if not m.get("exists"))
        n_exists = n_folders - n_new
        self.lbl_preview_header.setText(f"Destination Preview ({n_folders} {'folder' if n_folders == 1 else 'folders'})")
        self.lbl_preview_header.setToolTip(f"{n_new} new folder{'s' if n_new != 1 else ''}, {n_exists} existing")

        # Match the active grid sort order (newest-first by default)
        ordered = sorted(folder_summary, key=lambda m: str(m.get("rel_path") or "").lower(), reverse=self._newest_first)
        folder_pm = make_wlpg_icon("folder", 14).pixmap(QSize(14, 14))
        for meta in ordered:
            rel_txt = str(meta.get("rel_path") or ".")
            cnt = int(meta.get("file_count") or 0)
            exists = bool(meta.get("exists"))
            abs_txt = str(meta.get("abs_path") or rel_txt)

            row = _PreviewFolderRow(rel_txt, self.preview_box)
            row.setToolTip(f"{abs_txt}\nClick to jump to these items in the grid.")
            row.clicked.connect(self.preview_folder_clicked.emit)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(6, 4, 6, 4)
            rlay.setSpacing(6)

            # Column 1: Folder icon + folder path (no count appended)
            ico_lbl = QLabel(row)
            ico_lbl.setPixmap(folder_pm)
            ico_lbl.setFixedSize(14, 14)
            rlay.addWidget(ico_lbl)

            p_lbl = QLabel(rel_txt, row)
            p_lbl.setToolTip(abs_txt)
            p_lbl.setStyleSheet(f"color: {tok.text_primary}; font-size: 8.5pt;")
            p_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            rlay.addWidget(p_lbl, 1)

            # Column 2: Distinct item count
            cnt_lbl = QLabel(f"{cnt:,} item{'s' if cnt != 1 else ''}", row)
            cnt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cnt_lbl.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
            rlay.addWidget(cnt_lbl)

            # Column 3: Borderless status label
            if exists:
                badge = QLabel("Exists ✓", row)
                badge.setToolTip("This folder already exists — imported files will be added here.")
                badge.setStyleSheet(
                    f"background: transparent; border: none; color: {tok.success}; "
                    f"font-size: 8pt; font-weight: 700;"
                )
            else:
                badge = QLabel("New", row)
                badge.setToolTip("This folder does not exist yet and will be created during import.")
                badge.setStyleSheet(
                    f"background: transparent; border: none; color: {tok.text_secondary}; "
                    f"font-size: 8pt; font-weight: 600;"
                )
            badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            badge.setFixedWidth(52)
            rlay.addWidget(badge)
            self._preview_lay.addWidget(row)
        self._preview_lay.addStretch(1)

    def _probe_disk_usage(self, path: Path) -> tuple[int, int] | None:
        probe = path
        try:
            while not probe.exists():
                parent = probe.parent
                if parent == probe:
                    break
                probe = parent
            usage = shutil.disk_usage(str(probe))
            return int(usage.free), int(usage.total)
        except OSError:
            return None

    def update_disk_space(self, total_bytes: int | None = None) -> None:
        if total_bytes is not None:
            self._last_total_bytes = max(0, int(total_bytes))
        needed = self._last_total_bytes
        tok = self._tokens
        usage = self._probe_disk_usage(self._dest_root)
        if usage is None:
            self.lbl_disk_space.setText("")
            self.lbl_disk_space.setVisible(False)
            return
        free_bytes, _total_disk = usage
        drive_lbl = self._dest_root.drive or str(self._dest_root.anchor or self._dest_root)
        self.lbl_disk_space.setVisible(True)
        danger_fg = "#FCA5A5" if tok.is_dark else "#B91C1C"
        if needed > free_bytes:
            self.lbl_disk_space.setText(
                f"Not enough free space on {drive_lbl} "
                f"({_format_byte_size(needed)} needed, {_format_byte_size(free_bytes)} free)"
            )
            self.lbl_disk_space.setStyleSheet(
                f"color: {danger_fg}; font-size: 8.5pt; font-weight: 600; background: transparent;"
            )
        elif needed > 0:
            self.lbl_disk_space.setText(
                f"{_format_byte_size(needed)} selected · {_format_byte_size(free_bytes)} free on {drive_lbl}"
            )
            self.lbl_disk_space.setStyleSheet(
                f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;"
            )
        else:
            self.lbl_disk_space.setText(f"{_format_byte_size(free_bytes)} free on {drive_lbl}")
            self.lbl_disk_space.setStyleSheet(
                f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;"
            )
        self._update_backup_disk_space(needed)

    def _update_backup_disk_space(self, needed: int) -> None:
        if not hasattr(self, "lbl_backup_space"):
            return
        if not self.chk_backup.isChecked():
            self.lbl_backup_space.setVisible(False)
            self.lbl_backup_space.setText("")
            return
        tok = self._tokens
        danger_fg = "#FCA5A5" if tok.is_dark else "#B91C1C"
        self.lbl_backup_space.setVisible(True)
        if self._backup_root is None:
            self.lbl_backup_space.setText("Backup: select a backup folder")
            self.lbl_backup_space.setStyleSheet(
                f"color: {tok.warning}; font-size: 8.5pt; font-weight: 600; background: transparent;"
            )
            return
        usage = self._probe_disk_usage(self._backup_root)
        if usage is None:
            self.lbl_backup_space.setText("Backup drive unavailable")
            self.lbl_backup_space.setStyleSheet(
                f"color: {danger_fg}; font-size: 8.5pt; font-weight: 600; background: transparent;"
            )
            return
        bak_free, _bak_total = usage
        bak_drive = self._backup_root.drive or str(self._backup_root.anchor or self._backup_root)
        if needed > bak_free:
            self.lbl_backup_space.setText(
                f"Not enough backup space on {bak_drive} "
                f"({_format_byte_size(needed)} needed, {_format_byte_size(bak_free)} free)"
            )
            self.lbl_backup_space.setStyleSheet(
                f"color: {danger_fg}; font-size: 8.5pt; font-weight: 600; background: transparent;"
            )
        else:
            self.lbl_backup_space.setText(f"Backup: {_format_byte_size(bak_free)} free on {bak_drive}")
            self.lbl_backup_space.setStyleSheet(
                f"color: {tok.text_secondary}; font-size: 8.5pt; background: transparent;"
            )

    def update_import_button(self, count: int, total_bytes: int) -> None:
        self.update_disk_space(total_bytes)
        if self._transferring:
            return
        self.btn_import.setEnabled(count > 0)
        if count <= 0:
            self.btn_import.setText("Import 0 Items")
            return
        size_txt = _format_byte_size(total_bytes)
        noun = "Item" if count == 1 else "Items"
        self.btn_import.setText(f"Import {count:,} {noun} ({size_txt})")

    def set_transfer_progress(self, active: bool, done: int = 0, total: int = 0, message: str = "") -> None:
        self._transferring = bool(active)
        self.progress_bar.setVisible(active)
        self.lbl_progress.setVisible(active and bool(message))
        self.btn_cancel.setVisible(active)
        self.btn_import.setVisible(not active)
        if active:
            self.progress_bar.setRange(0, max(1, total))
            self.progress_bar.setValue(min(max(0, done), max(1, total)))
            self.lbl_progress.setText(message)

    def _on_browse_dest(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Import Destination Folder", str(self._dest_root))
        if chosen:
            self._dest_root = Path(chosen)
            self._refresh_path_labels()
            try:
                get_app_settings().setValue("import/dest_root", str(self._dest_root))
            except Exception:
                pass
            self.update_disk_space()
            self.options_changed.emit()

    def _on_browse_backup(self) -> None:
        start = str(self._backup_root or self._dest_root)
        chosen = QFileDialog.getExistingDirectory(self, "Choose Backup Folder", start)
        if chosen:
            self._backup_root = Path(chosen)
            self._refresh_path_labels()
            try:
                get_app_settings().setValue("import/backup_root", str(self._backup_root))
            except Exception:
                pass
            self.update_disk_space()
            self.options_changed.emit()

    def _on_folder_tpl_changed(self) -> None:
        data = str(self.cmb_folder_tpl.currentData() or "ym")
        self._sync_folder_tpl_controls()
        self._save_str_setting("import/folder_template", data)
        self.options_changed.emit()

    def _on_folder_custom_changed(self, text: str) -> None:
        self._save_str_setting("import/custom_folder_template_text", text.strip())
        self.options_changed.emit()

    def _on_file_tpl_changed(self) -> None:
        data = str(self.cmb_file_tpl.currentData() or "original")
        self._sync_file_tpl_controls()
        self._save_str_setting("import/filename_template", data)
        self._refresh_drawer_headers()
        self.options_changed.emit()

    def _on_file_custom_changed(self, text: str) -> None:
        self._save_str_setting("import/custom_filename_template_text", text.strip())
        self.options_changed.emit()

    def _on_transfer_mode_changed(self) -> None:
        is_move = self.transfer_mode() == "move"
        if hasattr(self, "lbl_move_note"):
            if is_move and self._is_phone_link_source:
                self.lbl_move_note.setText("Moving from Phone Link deletes photos from your phone")
            else:
                self.lbl_move_note.setText("Originals will be removed after verified import.")
            self.lbl_move_note.setVisible(is_move)
        self.options_changed.emit()

    def _on_add_to_gallery_toggled(self, checked: bool) -> None:
        try:
            get_app_settings().setValue("import/add_to_gallery", bool(checked))
        except Exception:
            pass
        self.options_changed.emit()

    def _on_backup_toggled(self) -> None:
        self._sync_backup_controls()
        self.update_disk_space()
        self.options_changed.emit()

    def _sync_backup_controls(self) -> None:
        en = self.chk_backup.isChecked()
        if hasattr(self, "backup_path_row"):
            self.backup_path_row.setVisible(en)
        self.lbl_backup_path.setEnabled(en)
        self.btn_browse_backup.setEnabled(en)

    def _load_default_author(self) -> str:
        try:
            return str(get_app_settings().value("import/default_author", "") or "")
        except Exception:
            return ""

    def _save_default_author(self, text: str) -> None:
        try:
            get_app_settings().setValue("import/default_author", text.strip())
        except Exception:
            pass
        self._refresh_drawer_headers()

    def _populate_apply_presets(self) -> None:
        self.cmb_apply_preset.clear()
        self.cmb_apply_preset.addItem("None (As Shot)", None)
        try:
            from src.core.edit_presets import load_user_presets
            for p in load_user_presets():
                self.cmb_apply_preset.addItem(f"★ {p.name}", ("user", p.id))
        except Exception:
            pass
        try:
            from src.imaging.look_catalog import BUILTIN_LOOKS
            for spec in BUILTIN_LOOKS:
                if spec.id and spec.id != "none":
                    self.cmb_apply_preset.addItem(spec.name, ("look", spec.id))
        except Exception:
            pass

    def refresh_albums_list(self, catalog_repo: Any) -> None:
        cur_data = self.cmb_apply_album.currentData()
        self.cmb_apply_album.blockSignals(True)
        self.cmb_apply_album.clear()
        self.cmb_apply_album.addItem("None (Don't add)", None)
        self.cmb_apply_album.addItem("+ New Album…", "__new__")
        if catalog_repo is not None and hasattr(catalog_repo, "get_albums_with_counts"):
            try:
                for alb in catalog_repo.get_albums_with_counts():
                    self.cmb_apply_album.addItem(str(alb.get("name") or ""), int(alb["id"]))
            except Exception:
                pass
        idx = self.cmb_apply_album.findData(cur_data)
        self.cmb_apply_album.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_apply_album.blockSignals(False)
        self._on_apply_album_changed()

    def refresh_tags_list(self, catalog_repo: Any) -> None:
        all_tags: list[str] = []
        recent_tags: list[str] = []
        if catalog_repo is not None:
            if hasattr(catalog_repo, "get_tag_tree"):
                try:
                    for row in catalog_repo.get_tag_tree():
                        fp = str(row.get("full_path") or row.get("name") or "").strip()
                        if fp:
                            all_tags.append(fp)
                except Exception:
                    pass
            elif hasattr(catalog_repo, "get_all_tags"):
                try:
                    for row in catalog_repo.get_all_tags():
                        if isinstance(row, dict):
                            fp = str(row.get("full_path") or row.get("name") or "").strip()
                        else:
                            fp = str(row or "").strip()
                        if fp:
                            all_tags.append(fp)
                except Exception:
                    pass
            if hasattr(catalog_repo, "get_recent_tags"):
                try:
                    recent_tags = [str(t).strip() for t in catalog_repo.get_recent_tags(limit=25) if str(t or "").strip()]
                except Exception:
                    pass
        if hasattr(self, "_tag_completer"):
            self._tag_completer.set_tags(all_tags, recent_tags)

    def apply_on_import_options(self) -> dict[str, Any]:
        tags_raw = self.txt_apply_tags.text().strip()
        tags = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else []
        album_data = self.cmb_apply_album.currentData()
        new_album_name = self.txt_new_album_name.text().strip() if album_data == "__new__" else ""
        album_id = int(album_data) if isinstance(album_data, int) else None
        return {
            "tags": tags,
            "album_id": album_id,
            "new_album_name": new_album_name,
            "author": self.txt_apply_author.text().strip(),
            "preset": self.cmb_apply_preset.currentData(),
        }

    def _on_apply_album_changed(self) -> None:
        is_new = self.cmb_apply_album.currentData() == "__new__"
        self.txt_new_album_name.setVisible(is_new)
        self._refresh_drawer_headers()

    def clear_apply_on_import(self) -> None:
        """Clears per-import tags, album, and look/preset while keeping the default author."""
        self.txt_apply_tags.clear()
        self.cmb_apply_album.setCurrentIndex(0)
        self.txt_new_album_name.clear()
        self.cmb_apply_preset.setCurrentIndex(0)
        self._refresh_drawer_headers()

    def _refresh_drawer_headers(self) -> None:
        if not hasattr(self, "btn_apply_drawer"):
            return
        apply_parts: list[str] = []
        apply_tips: list[str] = []
        tags = [t.strip() for t in self.txt_apply_tags.text().split(",") if t.strip()]
        if tags:
            apply_parts.append(f"{len(tags)} {'tag' if len(tags) == 1 else 'tags'}")
            apply_tips.append(f"Tags: {', '.join(tags)}")
        album_data = self.cmb_apply_album.currentData()
        if isinstance(album_data, int):
            apply_parts.append("Album")
            apply_tips.append(f"Album: {self.cmb_apply_album.currentText()}")
        elif album_data == "__new__" and self.txt_new_album_name.text().strip():
            apply_parts.append("New album")
            apply_tips.append(f"New album: {self.txt_new_album_name.text().strip()}")
        author = self.txt_apply_author.text().strip()
        if author:
            apply_parts.append("Author")
            apply_tips.append(f"Author: {author}")
        preset_data = self.cmb_apply_preset.currentData()
        if preset_data is not None:
            apply_parts.append("Preset")
            apply_tips.append(f"Preset: {self.cmb_apply_preset.currentText()}")

        if apply_parts:
            self.btn_apply_drawer.setText(f"Apply on Import · {', '.join(apply_parts)}")
            self.btn_apply_drawer.setToolTip("\n".join(apply_tips))
        else:
            self.btn_apply_drawer.setText("Apply on Import")
            self.btn_apply_drawer.setToolTip("Set tags, album, author, or look/preset to apply on import")

        if hasattr(self, "btn_clear_apply"):
            self.btn_clear_apply.setEnabled(bool(tags or isinstance(album_data, int) or (album_data == "__new__" and self.txt_new_album_name.text().strip()) or preset_data is not None))

    def _toggle_apply_drawer(self, checked: bool) -> None:
        self.apply_drawer.setVisible(checked)
        self.btn_apply_drawer.setIcon(
            make_chevron_icon(expanded=bool(checked), color=self._tokens.text_secondary, size=12)
        )
        try:
            get_app_settings().setValue("import/apply_drawer_expanded", bool(checked))
        except Exception:
            pass

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        if self._applied_theme_name == tok.name:
            return
        self._applied_theme_name = tok.name
        self._tokens = tok
        heading_fg = "#60A5FA" if tok.is_dark else "#1B5E9E"
        danger_fg = "#FCA5A5" if tok.is_dark else "#B91C1C"
        self.setStyleSheet(
            f"ImportDestinationPanel {{ background: {tok.bg_elevated}; "
            f"border-left: 1px solid {tok.border_subtle}; }}"
            f"QLabel {{ color: {tok.text_primary}; background: transparent; }}"
            f"QLabel[role='section_label'] {{ color: {tok.text_secondary}; font-size: 9pt; font-weight: 700; }}"
            f"QCheckBox {{ color: {tok.text_primary}; font-size: 9pt; }}"
            f"QLineEdit {{ background: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; padding: 4px 6px; font-size: 9pt; }}"
        )
        self.lbl_heading.setStyleSheet(
            f"color: {heading_fg}; font-family: 'Segoe UI'; font-size: 10.5pt; font-weight: 600; background: transparent;"
        )
        self.dest_path_box.setStyleSheet(
            f"QFrame#ImportPathBox {{ background: {tok.bg_input}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; }}"
        )
        self.lbl_dest_path.setStyleSheet(f"color: {tok.text_primary}; font-size: 9pt; background: transparent; border: none;")
        self._lbl_dest_folder_icon.setPixmap(make_wlpg_icon("folder", 14).pixmap(QSize(14, 14)))
        self.lbl_backup_path.setStyleSheet(
            f"QLabel#ImportBackupPathBox {{ background: {tok.bg_input}; color: {tok.text_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_sm}px; padding: 4px 8px; font-size: 9pt; }}"
            f"QLabel#ImportBackupPathBox:disabled {{ color: {tok.text_secondary}; }}"
        )
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }" + scrollbar_qss(theme_name=tok.name)
        )
        self._body.setStyleSheet("background: transparent;")
        self.preview_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }" + scrollbar_qss(theme_name=tok.name)
        )
        self.preview_box.setStyleSheet(
            f"QFrame#ImportPreviewBox {{ background: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: {tok.radius_md}px; }}"
            f"QFrame#ImportPreviewBox QWidget {{ border: none; background: transparent; }}"
            f"QFrame#ImportPreviewRow {{ border-radius: {tok.radius_sm}px; background: transparent; }}"
            f"QFrame#ImportPreviewRow:hover {{ background: {tok.bg_hover}; }}"
        )
        self.footer.setStyleSheet(
            f"QFrame {{ background: {tok.bg_header or tok.bg_elevated}; border-top: 1px solid {tok.border_subtle}; }}"
        )
        cmb_qss = build_combobox_qss(tok.is_dark, compact=False) + " QComboBox { font-size: 9pt; }"
        for cmb in (self.cmb_folder_tpl, self.cmb_file_tpl, self.cmb_transfer_mode, self.cmb_apply_album, self.cmb_apply_preset):
            cmb.setStyleSheet(cmb_qss)
        for btn in (self.btn_browse_dest, self.btn_browse_backup, self.btn_cancel):
            btn.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        for btn in (self.btn_save_folder_tpl, self.btn_delete_folder_tpl, self.btn_save_file_tpl, self.btn_delete_file_tpl, self.btn_clear_apply):
            btn.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))
        accordion_qss = (
            f"QPushButton {{ background: transparent; color: {tok.text_primary}; "
            f"border: none; border-top: 1px solid {tok.border_subtle}; border-radius: 0px; "
            f"text-align: left; padding: 8px 4px 6px 2px; font-weight: 700; font-size: 9pt; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; }}"
        )
        self.btn_apply_drawer.setStyleSheet(accordion_qss)
        self.btn_apply_drawer.setIcon(
            make_chevron_icon(expanded=self.btn_apply_drawer.isChecked(), color=tok.text_secondary, size=12)
        )
        self.btn_import.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.lbl_move_note.setStyleSheet(f"color: {danger_fg}; font-size: 8.5pt; font-weight: 600;")
        self.lbl_progress.setStyleSheet(f"color: {tok.text_secondary}; font-size: 8.5pt;")
        self.progress_bar.setStyleSheet(
            f"QProgressBar {{ background: {tok.bg_input}; border: 1px solid {tok.border_subtle}; "
            f"border-radius: 4px; height: 8px; text-align: center; font-size: 7pt; }}"
            f"QProgressBar::chunk {{ background: {tok.accent}; border-radius: 3px; }}"
        )
        self._refresh_path_labels()
        self.update_disk_space()
        if self._last_folder_summary:
            self.update_folder_preview(self._last_folder_summary)
