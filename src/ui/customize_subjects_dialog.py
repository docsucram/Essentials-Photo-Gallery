"""Grouped checklist dialog for choosing visible Subjects & adding custom AI topics."""
from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.subject_catalog import (
    DEFAULT_PINNED_SUBJECT_KEYS,
    SubjectPreset,
    make_custom_subject_key,
)


class CustomizeSubjectsDialog(QDialog):
    """Lets the user toggle which of the ~64 built-in & custom Subjects appear in Nav & Find."""

    def __init__(
        self,
        all_presets: Sequence[SubjectPreset],
        pinned_keys: Sequence[str],
        counts: dict[str, int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Customize Subjects")
        self.resize(460, 540)

        self._presets: list[SubjectPreset] = list(all_presets)
        self._checked_keys: set[str] = {str(k) for k in pinned_keys}
        self._counts: dict[str, int] = dict(counts or {})
        self._items_by_key: dict[str, QTreeWidgetItem] = {}
        self._cat_items: dict[str, QTreeWidgetItem] = {}

        self._build_ui()
        self._populate_tree()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        from src.ui.theme_tokens import get_theme_tokens
        from src.ui.win32_frame import apply_windows_dark_titlebar

        p = self.parent()
        theme_name = getattr(p, "current_theme", None) if p is not None else None
        apply_windows_dark_titlebar(self, get_theme_tokens(theme_name).is_dark)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        lbl_intro = QLabel(
            "Choose which AI Subjects appear in the Navigation Pane, Quick Filter, and Find menu. "
            "All vectors are computed locally by MobileCLIP2-S2.",
            self,
        )
        lbl_intro.setWordWrap(True)
        lbl_intro.setStyleSheet("color: #475569; font-size: 9pt;")
        lay.addWidget(lbl_intro)

        self.txt_filter = QLineEdit(self)
        self.txt_filter.setPlaceholderText("Filter subjects (e.g. beach, wedding, receipt)...")
        self.txt_filter.setClearButtonEnabled(True)
        self.txt_filter.textChanged.connect(self._apply_text_filter)
        lay.addWidget(self.txt_filter)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(18)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_tree_context_menu)
        self.tree.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.tree, 1)

        # Inline "+ Custom Subject" bar
        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        self.txt_custom_label = QLineEdit(self)
        self.txt_custom_label.setPlaceholderText("Add custom topic (e.g. Classic cars)...")
        self.txt_custom_label.returnPressed.connect(self._add_custom_topic)
        custom_row.addWidget(self.txt_custom_label, 1)

        self.btn_add_custom = QPushButton("+ Add", self)
        self.btn_add_custom.setAutoDefault(False)
        self.btn_add_custom.setDefault(False)
        self.btn_add_custom.clicked.connect(self._add_custom_topic)
        custom_row.addWidget(self.btn_add_custom)
        lay.addLayout(custom_row)

        footer = QHBoxLayout()
        btn_defaults = QPushButton("Reset Defaults (12)", self)
        btn_defaults.setAutoDefault(False)
        btn_defaults.setDefault(False)
        btn_defaults.clicked.connect(self._reset_defaults)
        footer.addWidget(btn_defaults)

        btn_none = QPushButton("Clear All", self)
        btn_none.setAutoDefault(False)
        btn_none.setDefault(False)
        btn_none.clicked.connect(self._clear_all)
        footer.addWidget(btn_none)

        footer.addStretch(1)
        btn_cancel = QPushButton("Cancel", self)
        btn_cancel.setAutoDefault(False)
        btn_cancel.setDefault(False)
        btn_cancel.clicked.connect(self.reject)
        footer.addWidget(btn_cancel)

        self.btn_save = QPushButton("Save", self)
        self.btn_save.setAutoDefault(False)
        self.btn_save.setDefault(False)
        self.btn_save.clicked.connect(self.accept)
        footer.addWidget(self.btn_save)
        lay.addLayout(footer)

    def _populate_tree(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items_by_key.clear()
        self._cat_items.clear()

        cat_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        for p in self._presets:
            cat = p.category or "Other"
            cat_item = self._cat_items.get(cat)
            if cat_item is None:
                cat_item = QTreeWidgetItem(self.tree, [cat])
                cat_item.setFont(0, cat_font)
                cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                cat_item.setExpanded(True)
                self._cat_items[cat] = cat_item
            cnt = self._counts.get(p.key)
            disp = f"{p.label} ({cnt:,})" if cnt is not None else p.label
            it = QTreeWidgetItem(cat_item, [disp])
            it.setData(0, Qt.ItemDataRole.UserRole, p.key)
            it.setToolTip(0, ", ".join(p.prompts))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(
                0,
                Qt.CheckState.Checked if p.key in self._checked_keys else Qt.CheckState.Unchecked,
            )
            self._items_by_key[p.key] = it
        self.tree.blockSignals(False)

    def _on_item_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if not key:
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked_keys.add(str(key))
        else:
            self._checked_keys.discard(str(key))

    def _apply_text_filter(self, text: str) -> None:
        q = text.strip().lower()
        for cat_item in self._cat_items.values():
            any_vis = False
            for idx in range(cat_item.childCount()):
                ch = cat_item.child(idx)
                vis = (not q) or (q in ch.text(0).lower()) or (q in (ch.toolTip(0) or "").lower())
                ch.setHidden(not vis)
                if vis:
                    any_vis = True
            cat_item.setHidden(not any_vis)

    def _add_custom_topic(self) -> None:
        label = self.txt_custom_label.text().strip()
        if not label:
            return
        existing = {p.key for p in self._presets}
        key = make_custom_subject_key(label, existing)
        preset = SubjectPreset(
            key=key,
            label=label,
            category="Custom",
            prompts=(label,),
            threshold=0.15,
            is_custom=True,
        )
        self._presets.append(preset)
        self._checked_keys.add(key)
        self.txt_custom_label.clear()
        self._populate_tree()
        self._apply_text_filter(self.txt_filter.text())
        cat_custom = self._cat_items.get("Custom")
        if cat_custom is not None:
            cat_custom.setExpanded(True)
        added_item = self._items_by_key.get(key)
        if added_item is not None:
            self.tree.scrollToItem(added_item)
        self.txt_custom_label.setFocus()

    def _on_tree_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        key = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        preset = next((p for p in self._presets if p.key == key), None)
        if preset is None or not preset.is_custom:
            return
        menu = QMenu(self.tree)
        act_del = menu.addAction(f"Delete '{preset.label}'")
        act_del.triggered.connect(lambda _c=False, k=preset.key: self._delete_custom_topic(k))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _delete_custom_topic(self, key: str) -> None:
        self._presets = [p for p in self._presets if p.key != key]
        self._checked_keys.discard(key)
        self._populate_tree()
        self._apply_text_filter(self.txt_filter.text())

    def _reset_defaults(self) -> None:
        self._checked_keys = set(DEFAULT_PINNED_SUBJECT_KEYS)
        self._populate_tree()

    def _clear_all(self) -> None:
        self._checked_keys.clear()
        self._populate_tree()

    def selected_pinned_keys(self) -> list[str]:
        return [p.key for p in self._presets if p.key in self._checked_keys]

    def custom_subjects(self) -> list[SubjectPreset]:
        return [p for p in self._presets if p.is_custom]
