"""
Virtualized table model and formatting helpers for the unified Google Picasa import dialog.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from src.core.picasa_importer import LibraryPicasaFolderRow, PicasaImportPlan

STATUS_PENDING = "Not imported"
STATUS_UPDATED = "Updated"
STATUS_IMPORTING = "Importing…"
STATUS_IMPORTED = "✓ Imported"

_STATUS_SORT_ORDER: dict[str, int] = {
    STATUS_PENDING: 0,
    STATUS_UPDATED: 1,
    STATUS_IMPORTING: 2,
    STATUS_IMPORTED: 3,
}


def plural(n: int, singular: str, plural_form: str | None = None) -> str:
    """Return e.g. `'1 photo'` or `'3 photos'`."""
    val = int(n)
    word = singular if val == 1 else (plural_form or f"{singular}s")
    return f"{val:,} {word}"


def format_plan_metadata(plan: PicasaImportPlan | None) -> str:
    """Format concise singular/plural metadata summary for a single folder plan."""
    if plan is None:
        return "—"
    parts: list[str] = []
    photo_cnt = len(plan.entries)
    if photo_cnt:
        parts.append(plural(photo_cnt, "photo"))
    if plan.faces_count:
        parts.append(plural(plan.faces_count, "face"))
    elif plan.unresolved_faces_count:
        parts.append(plural(plan.unresolved_faces_count, "unresolved face"))
    if plan.stars_count:
        parts.append(f"{plan.stars_count:,} starred")
    if plan.captions_count and not (plan.faces_count or plan.stars_count):
        parts.append(plural(plan.captions_count, "caption"))
    if plan.tags_count:
        parts.append(plural(plan.tags_count, "tag"))
    if plan.albums:
        parts.append(plural(len(plan.albums), "album"))
    return " · ".join(parts) if parts else "No metadata"


def status_label_for_code(code: str) -> str:
    if code == "updated":
        return STATUS_UPDATED
    if code == "imported":
        return STATUS_IMPORTED
    return STATUS_PENDING


def compute_common_root_prefix(paths: list[Path]) -> str:
    """Return the longest common directory prefix string (normalized) across `paths`, or `''`."""
    if len(paths) < 2:
        return ""
    try:
        common = os.path.commonpath([str(p.parent) for p in paths])
    except ValueError:
        return ""
    if not common or common in (os.sep, "\\", "/"):
        return ""
    # Avoid stripping a bare drive root like "C:\\"
    drive, tail = os.path.splitdrive(common)
    if drive and tail in ("", "\\", "/"):
        return ""
    return common


def display_folder_label(path: Path, common_prefix: str) -> str:
    """Return a compact, readable folder label with `common_prefix` stripped when possible."""
    raw = str(path)
    if common_prefix:
        try:
            rel = os.path.relpath(raw, common_prefix)
            if rel and rel != "." and not rel.startswith(".."):
                return rel
        except ValueError:
            pass
    parent_name = path.parent.name
    if parent_name and path.name:
        return f"{parent_name}{os.sep}{path.name}"
    return path.name or raw


@dataclass
class PicasaFolderEntry:
    norm_key: str
    folder_path: Path
    display_name: str
    plan: PicasaImportPlan | None
    metadata_text: str
    status: str
    ini_mtime: int
    checked: bool
    photos_count: int
    faces_count: int
    stars_count: int
    tags_count: int
    captions_count: int
    albums_count: int
    unresolved_faces: int


class PicasaFolderTableModel(QAbstractTableModel):
    """High-performance virtualized model for 1,000+ Picasa library folders."""

    COL_CHECK = 0
    COL_FOLDER = 1
    COL_META = 2
    COL_STATUS = 3

    _HEADERS = ("", "Folder", "Metadata", "Status")

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._all_entries: list[PicasaFolderEntry] = []
        self._visible_indices: list[int] = []
        self._key_to_all_idx: dict[str, int] = {}
        self._pending_only: bool = False
        self._filter_text: str = ""

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._visible_indices)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return 4

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self._HEADERS):
                return self._HEADERS[section]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == self.COL_CHECK:
            base |= Qt.ItemFlag.ItemIsUserCheckable
        return base

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if not (0 <= row < len(self._visible_indices)):
            return None
        entry = self._all_entries[self._visible_indices[row]]
        col = index.column()

        if col == self.COL_CHECK:
            if role == Qt.ItemDataRole.CheckStateRole:
                return Qt.CheckState.Checked if entry.checked else Qt.CheckState.Unchecked
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == self.COL_FOLDER:
                return entry.display_name
            if col == self.COL_META:
                return entry.metadata_text
            if col == self.COL_STATUS:
                return entry.status

        if role == Qt.ItemDataRole.ToolTipRole:
            if col == self.COL_FOLDER:
                return str(entry.folder_path)
            if col == self.COL_META:
                return entry.metadata_text
            if col == self.COL_STATUS:
                return entry.status

        if role == Qt.ItemDataRole.UserRole:
            return entry.norm_key

        return None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or index.column() != self.COL_CHECK:
            return False
        if role != Qt.ItemDataRole.CheckStateRole:
            return False
        row = index.row()
        if not (0 <= row < len(self._visible_indices)):
            return False
        entry = self._all_entries[self._visible_indices[row]]
        new_checked = Qt.CheckState(value) == Qt.CheckState.Checked if not isinstance(value, int) else (value == Qt.CheckState.Checked.value)
        if entry.checked != new_checked:
            entry.checked = new_checked
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True

    def set_rows(self, rows: list[LibraryPicasaFolderRow]) -> None:
        """Populate model from scanner output, stripping shared root prefix and sorting pending first."""
        common_prefix = compute_common_root_prefix([r.folder_path for r in rows])
        entries: list[PicasaFolderEntry] = []
        for r in rows:
            plan = r.plan
            status_lbl = status_label_for_code(r.status)
            is_pending = r.status in ("pending", "updated")
            entries.append(
                PicasaFolderEntry(
                    norm_key=r.norm_key,
                    folder_path=r.folder_path,
                    display_name=display_folder_label(r.folder_path, common_prefix),
                    plan=plan,
                    metadata_text=format_plan_metadata(plan),
                    status=status_lbl,
                    ini_mtime=int(r.ini_mtime or 0),
                    checked=is_pending,
                    photos_count=len(plan.entries) if plan else 0,
                    faces_count=plan.faces_count if plan else 0,
                    stars_count=plan.stars_count if plan else 0,
                    tags_count=plan.tags_count if plan else 0,
                    captions_count=plan.captions_count if plan else 0,
                    albums_count=len(plan.albums) if plan else 0,
                    unresolved_faces=plan.unresolved_faces_count if plan else 0,
                )
            )
        entries.sort(key=lambda e: (_STATUS_SORT_ORDER.get(e.status, 9), e.display_name.lower()))
        self.beginResetModel()
        self._all_entries = entries
        self._key_to_all_idx = {e.norm_key: i for i, e in enumerate(entries)}
        self._rebuild_visible_indices()
        self.endResetModel()

    def clear(self) -> None:
        self.beginResetModel()
        self._all_entries = []
        self._visible_indices = []
        self._key_to_all_idx = {}
        self.endResetModel()

    def _rebuild_visible_indices(self) -> None:
        q = self._filter_text
        if not self._pending_only and not q:
            self._visible_indices = list(range(len(self._all_entries)))
            return
        self._visible_indices = [
            i
            for i, e in enumerate(self._all_entries)
            if (not self._pending_only or e.status != STATUS_IMPORTED)
            and (not q or q in e.display_name.lower() or q in str(e.folder_path).lower())
        ]

    def set_filter_text(self, text: str) -> None:
        norm = str(text or "").strip().lower()
        if self._filter_text == norm:
            return
        self.beginResetModel()
        self._filter_text = norm
        self._rebuild_visible_indices()
        self.endResetModel()

    def set_pending_only(self, pending_only: bool) -> None:
        flag = bool(pending_only)
        if self._pending_only == flag:
            return
        self.beginResetModel()
        self._pending_only = flag
        self._rebuild_visible_indices()
        self.endResetModel()

    def select_pending(self) -> None:
        changed = False
        if self._filter_text:
            for ai in self._visible_indices:
                e = self._all_entries[ai]
                if e.status != STATUS_IMPORTED and not e.checked:
                    e.checked = True
                    changed = True
        else:
            for e in self._all_entries:
                want = e.status != STATUS_IMPORTED
                if e.checked != want:
                    e.checked = want
                    changed = True
        if changed and self._visible_indices:
            self.dataChanged.emit(
                self.index(0, self.COL_CHECK),
                self.index(len(self._visible_indices) - 1, self.COL_CHECK),
                [Qt.ItemDataRole.CheckStateRole],
            )

    def select_none(self) -> None:
        changed = False
        for e in self._all_entries:
            if e.checked:
                e.checked = False
                changed = True
        if changed and self._visible_indices:
            self.dataChanged.emit(
                self.index(0, self.COL_CHECK),
                self.index(len(self._visible_indices) - 1, self.COL_CHECK),
                [Qt.ItemDataRole.CheckStateRole],
            )

    def set_status_for_keys(self, norm_keys: list[str], status: str, *, uncheck: bool = False) -> None:
        if not norm_keys:
            return
        visible_pos: dict[int, int] | None = None
        for nk in norm_keys:
            ai = self._key_to_all_idx.get(nk)
            if ai is None:
                continue
            entry = self._all_entries[ai]
            entry.status = status
            if uncheck:
                entry.checked = False
            if visible_pos is None:
                visible_pos = {all_i: vis_r for vis_r, all_i in enumerate(self._visible_indices)}
            vr = visible_pos.get(ai)
            if vr is not None:
                self.dataChanged.emit(
                    self.index(vr, self.COL_STATUS),
                    self.index(vr, self.COL_STATUS),
                    [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole],
                )
                if uncheck:
                    self.dataChanged.emit(
                        self.index(vr, self.COL_CHECK),
                        self.index(vr, self.COL_CHECK),
                        [Qt.ItemDataRole.CheckStateRole],
                    )
        if self._pending_only and status == STATUS_IMPORTED:
            self.beginResetModel()
            self._rebuild_visible_indices()
            self.endResetModel()

    def entry_at_row(self, row: int) -> PicasaFolderEntry | None:
        if 0 <= row < len(self._visible_indices):
            return self._all_entries[self._visible_indices[row]]
        return None

    def get_entry(self, norm_key: str) -> PicasaFolderEntry | None:
        ai = self._key_to_all_idx.get(norm_key)
        if ai is not None:
            return self._all_entries[ai]
        return None

    def all_entries(self) -> list[PicasaFolderEntry]:
        return self._all_entries

    def checked_entries(self) -> list[PicasaFolderEntry]:
        return [e for e in self._all_entries if e.checked]

    def counts(self) -> tuple[int, int]:
        """Return `(total_folders, pending_folders)`."""
        total = len(self._all_entries)
        pending = sum(1 for e in self._all_entries if e.status != STATUS_IMPORTED)
        return (total, pending)

    def has_unresolved_faces_without_xml(self) -> bool:
        return any(
            e.unresolved_faces > 0 and (e.plan is None or e.plan.contacts_xml_path is None)
            for e in self._all_entries
        )

    def selected_summary(self) -> dict[str, int]:
        folders = photos = faces = stars = tags = captions = unresolved = 0
        album_tokens: set[str] = set()
        for e in self._all_entries:
            if not e.checked:
                continue
            folders += 1
            photos += e.photos_count
            faces += e.faces_count
            stars += e.stars_count
            tags += e.tags_count
            captions += e.captions_count
            unresolved += e.unresolved_faces
            if e.plan and e.plan.albums:
                album_tokens.update(e.plan.albums.keys())
        return {
            "folders": folders,
            "photos": photos,
            "faces": faces,
            "stars": stars,
            "tags": tags,
            "captions": captions,
            "albums": len(album_tokens),
            "unresolved_faces": unresolved,
        }
