"""
Provider-grouped Cloud Drives section with lazy-expandable folder trees
for the Import Workspace Sources sidebar (`src/ui/import_workspace/cloud_sources_tree.py`).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.import_engine import ImportSourceInfo, list_cloud_subfolders
from src.ui.icon_provider import make_wlpg_icon
from src.ui.theme_tokens import ThemeTokens, make_chevron_icon, menu_stylesheet

_LAZY_PLACEHOLDER = "__lazy_placeholder__"
_PROVIDER_ORDER = ("onedrive", "dropbox", "gdrive", "icloud", "samsung", "local")


def _provider_key_for_source(src: ImportSourceInfo) -> str:
    low = (src.source_id or "").lower()
    if "onedrive" in low:
        return "onedrive"
    if "dropbox" in low:
        return "dropbox"
    if "gdrive" in low or "google" in low:
        return "gdrive"
    if "icloud" in low:
        return "icloud"
    if "samsung" in low:
        return "samsung"
    return "local"


def _provider_display_name(provider_key: str, src: ImportSourceInfo | None = None) -> str:
    names = {
        "onedrive": "OneDrive",
        "dropbox": "Dropbox",
        "gdrive": "Google Drive",
        "icloud": "iCloud",
        "samsung": "Samsung Gallery",
        "local": "Local Pictures",
    }
    if provider_key in names:
        return names[provider_key]
    if src is not None and src.cloud_root is not None:
        return src.cloud_root.name or "Cloud Drive"
    return "Cloud Drive"


def _concise_upload_label(src: ImportSourceInfo) -> str:
    if src.path is not None and src.path.name:
        return src.path.name
    return src.label


def _make_folder_source(folder: Path, display_name: str, cloud_root: Path | None) -> ImportSourceInfo:
    norm = os.path.normcase(os.path.normpath(str(folder)))
    return ImportSourceInfo(
        source_id=f"folder:{norm}",
        label=f"{display_name}: {folder.name or str(folder)}",
        kind="folder",
        path=folder,
        has_dcim=(folder / "DCIM").is_dir(),
        cloud_root=cloud_root,
    )


class CloudProviderCard(QWidget):
    """Collapsible cloud provider header, 1-click upload folders, and lazy `QTreeWidget`."""

    source_selected = Signal(object)  # ImportSourceInfo
    browse_cloud_root_requested = Signal(object, str)  # (Path, display_name)
    pin_requested = Signal(object)  # ImportSourceInfo
    unpin_requested = Signal(object)  # ImportSourceInfo
    hide_requested = Signal(object)  # ImportSourceInfo
    context_menu_requested = Signal(object, object, object)  # (ImportSourceInfo, QPushButton, QPoint)

    def __init__(
        self,
        provider_key: str,
        display_name: str,
        root_path: Path | None,
        upload_sources: Sequence[ImportSourceInfo],
        tokens: ThemeTokens,
        *,
        expanded: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.provider_key = provider_key
        self.display_name = display_name
        self.root_path = root_path
        self.upload_sources = list(upload_sources)
        self._tokens = tokens
        self._expanded = bool(expanded)
        self._tree_loaded = False
        self.source_buttons: dict[str, QPushButton] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 4)
        lay.setSpacing(2)

        # Header row: [chevron + cloud icon + Provider Name]   [Browse…]
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(2)

        self.btn_header = QPushButton(display_name, self)
        self.btn_header.setIcon(make_chevron_icon(expanded=self._expanded, color=tokens.text_secondary, size=10))
        self.btn_header.setIconSize(QSize(11, 11))
        self.btn_header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_header.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.btn_header.setToolTip(
            f"Expand or collapse folders in {display_name}"
            + (f"\n{root_path}" if root_path is not None else "")
        )
        self.btn_header.clicked.connect(self.toggle_expanded)
        hdr.addWidget(self.btn_header, 1)

        if root_path is not None:
            self.btn_browse = QPushButton("Browse…", self)
            self.btn_browse.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_browse.setToolTip(f"Browse folders in {display_name}")
            self.btn_browse.clicked.connect(
                lambda _c=False, rp=root_path, dn=display_name: self.browse_cloud_root_requested.emit(rp, dn)
            )
            hdr.addWidget(self.btn_browse)
        else:
            self.btn_browse = None
        lay.addLayout(hdr)

        # Auto-detected upload folders (1-click access, concise names)
        for src in self.upload_sources:
            btn = QPushButton(_concise_upload_label(src), self)
            btn.setIcon(make_wlpg_icon("cloud", 14))
            btn.setIconSize(QSize(14, 14))
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            btn.setToolTip(str(src.path) if src.path is not None else src.label)
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, s=src, b=btn: self.context_menu_requested.emit(s, b, pos)
            )
            btn.clicked.connect(lambda _c=False, s=src: self.source_selected.emit(s))
            btn.setProperty("_cloud_indent", True)
            self.source_buttons[src.source_id] = btn
            lay.addWidget(btn)

        # Lazy-expandable folder tree
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("CloudFolderTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(False)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.itemExpanded.connect(self._on_item_expanded)
        self.tree.itemCollapsed.connect(lambda _it: self._sync_tree_height())
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.customContextMenuRequested.connect(self._on_tree_context_menu)
        self.tree.setVisible(self._expanded)
        lay.addWidget(self.tree)

        self.apply_tokens(tokens)
        if self._expanded:
            self._ensure_root_loaded()

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.btn_header.setIcon(
            make_chevron_icon(expanded=self._expanded, color=self._tokens.text_secondary, size=10)
        )
        if self._expanded:
            self._ensure_root_loaded()
        self.tree.setVisible(self._expanded)
        self._sync_tree_height()

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def _add_lazy_children(self, parent_item: QTreeWidgetItem | None, folder: Path) -> int:
        subfolders = list_cloud_subfolders(folder)
        if not subfolders:
            return 0
        folder_icon = make_wlpg_icon("folder", 14)
        for name, path in subfolders:
            item = QTreeWidgetItem([name])
            item.setData(0, Qt.ItemDataRole.UserRole, path)
            item.setToolTip(0, str(path))
            item.setIcon(0, folder_icon)
            placeholder = QTreeWidgetItem([""])
            placeholder.setData(0, Qt.ItemDataRole.UserRole, _LAZY_PLACEHOLDER)
            item.addChild(placeholder)
            if parent_item is None:
                self.tree.addTopLevelItem(item)
            else:
                parent_item.addChild(item)
        return len(subfolders)

    def _ensure_root_loaded(self) -> None:
        if self._tree_loaded:
            return
        self._tree_loaded = True
        self.tree.clear()
        if self.root_path is None:
            return
        count = self._add_lazy_children(None, self.root_path)
        if count == 0:
            empty_item = QTreeWidgetItem(["No subfolders"])
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(empty_item)
        self._sync_tree_height()

    def _on_item_expanded(self, item: QTreeWidgetItem) -> None:
        if item.childCount() == 1 and item.child(0).data(0, Qt.ItemDataRole.UserRole) == _LAZY_PLACEHOLDER:
            item.takeChild(0)
            path = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(path, Path):
                self._add_lazy_children(item, path)
        self._sync_tree_height()

    def _count_visible_items(self, parent: QTreeWidgetItem | None = None) -> int:
        total = 0
        if parent is None:
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                total += 1
                if it.isExpanded():
                    total += self._count_visible_items(it)
        else:
            for i in range(parent.childCount()):
                it = parent.child(i)
                if it.data(0, Qt.ItemDataRole.UserRole) == _LAZY_PLACEHOLDER:
                    continue
                total += 1
                if it.isExpanded():
                    total += self._count_visible_items(it)
        return total

    def _sync_tree_height(self) -> None:
        if not self._expanded:
            self.tree.setFixedHeight(0)
            return
        rows = max(1, self._count_visible_items())
        row_h = 24
        self.tree.setFixedHeight(min(260, rows * row_h + 4))
        self.tree.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if rows * row_h > 256 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

    def _on_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(path, Path):
            return
        src = _make_folder_source(path, self.display_name, self.root_path)
        self.source_selected.emit(src)

    def _on_tree_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(path, Path):
            return
        menu = QMenu(self.tree)
        menu.setStyleSheet(menu_stylesheet(theme_name=self._tokens.name))
        src = _make_folder_source(path, self.display_name, self.root_path)
        act_pin = menu.addAction("Pin to Sources")
        act_pin.triggered.connect(lambda _c=False, s=src: self.pin_requested.emit(s))
        act_exp = menu.addAction("Open in File Explorer")
        act_exp.triggered.connect(
            lambda _c=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        )
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def apply_tokens(self, tok: ThemeTokens) -> None:
        self._tokens = tok
        self.btn_header.setIcon(
            make_chevron_icon(expanded=self._expanded, color=tok.text_secondary, size=10)
        )
        self.btn_header.setStyleSheet(
            f"QPushButton {{ text-align: left; padding: 4px 4px; border: none; "
            f"border-radius: {tok.radius_sm}px; background: transparent; color: {tok.text_primary}; "
            f"font-size: 9pt; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {tok.bg_hover}; }}"
        )
        if self.btn_browse is not None:
            self.btn_browse.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {tok.text_secondary}; border: none; "
                f"border-radius: {tok.radius_sm}px; padding: 2px 6px; font-size: 8pt; }}"
                f"QPushButton:hover {{ background: {tok.bg_hover}; color: {tok.text_primary}; }}"
            )
        self.tree.setStyleSheet(
            f"QTreeWidget#CloudFolderTree {{ background: transparent; border: none; padding-left: 10px; "
            f"color: {tok.text_primary}; font-size: 9pt; outline: none; }}"
            f"QTreeWidget#CloudFolderTree::item {{ height: 24px; padding-left: 2px; border-radius: {tok.radius_sm}px; }}"
            f"QTreeWidget#CloudFolderTree::item:hover {{ background: {tok.bg_hover}; }}"
            f"QTreeWidget#CloudFolderTree::item:selected {{ background: {tok.selection_bg}; color: {tok.selection_text}; }}"
        )
        self._sync_tree_height()


def build_provider_entries(
    cloud_roots: Sequence[tuple[str, str, Path]],
    upload_sources: Sequence[ImportSourceInfo],
) -> list[tuple[str, str, Path | None, list[ImportSourceInfo]]]:
    """Groups cloud roots and auto-detected upload sources by provider in display order."""
    by_provider: dict[str, tuple[str, Path | None, list[ImportSourceInfo]]] = {}
    for pkey, dname, rpath in cloud_roots:
        if pkey not in by_provider:
            by_provider[pkey] = (dname, rpath, [])
    for src in upload_sources:
        pkey = _provider_key_for_source(src)
        if pkey not in by_provider:
            by_provider[pkey] = (_provider_display_name(pkey, src), src.cloud_root, [])
        by_provider[pkey][2].append(src)

    ordered: list[tuple[str, str, Path | None, list[ImportSourceInfo]]] = []
    for pkey in _PROVIDER_ORDER:
        if pkey in by_provider:
            dname, rpath, srcs = by_provider.pop(pkey)
            ordered.append((pkey, dname, rpath, srcs))
    for pkey, (dname, rpath, srcs) in by_provider.items():
        ordered.append((pkey, dname, rpath, srcs))
    return ordered
