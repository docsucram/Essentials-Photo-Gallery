"""
Shared ThemeTokens-styled metadata token menu & numeric input widgets used by
Batch Rename and Export dialogs in Essentials Photo Gallery.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QLineEdit, QMenu, QWidget

from src.core.filename_template import METADATA_TOKEN_GROUPS
from src.ui.theme_tokens import menu_stylesheet


def insert_token_at_cursor(edit: QLineEdit, token: str) -> None:
    """Insert ``token`` at the current cursor position (replacing any active selection)."""
    edit.insert(token)
    edit.setFocus()


def build_metadata_token_menu(
    parent: QWidget | None,
    on_insert_token: Callable[[str], None],
    *,
    include_export_tokens: bool = False,
    is_dark: bool = False,
    theme_name: str | None = None,
) -> QMenu:
    """
    Build a categorized ``QMenu`` of metadata tokens (**File & Sequence**, **Date & Time**,
    **Camera & EXIF**, **Location & Context**) styled via ``ThemeTokens``.
    """
    qss = menu_stylesheet(is_dark=is_dark, theme_name=theme_name)
    menu = QMenu(parent)
    menu.setStyleSheet(qss)

    for group_title, entries in METADATA_TOKEN_GROUPS:
        filtered = [e for e in entries if include_export_tokens or not e[2]]
        if not filtered:
            continue
        sub = menu.addMenu(group_title)
        sub.setStyleSheet(qss)
        for label, token, _export_only in filtered:
            # Show friendly label alongside exact token syntax.
            act = sub.addAction(f"{label}\t{token}")
            act.setData(token)
            act.triggered.connect(lambda _checked=False, tok=token: on_insert_token(tok))

    return menu


class CompactIntLineEdit(QLineEdit):
    """
    Clean integer ``QLineEdit`` with ``QSpinBox``-compatible ``value()`` / ``setValue()`` /
    ``valueChanged`` API, avoiding Qt6 QSS ``QSpinBox`` arrow rendering glitches.
    """

    valueChanged = Signal(int)

    def __init__(
        self,
        min_val: int = 0,
        max_val: int = 999999,
        initial: int = 1,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min_val = int(min_val)
        self._max_val = int(max_val)
        self._value = self._clamp(initial)
        self._validator = QIntValidator(self._min_val, self._max_val, self)
        self.setValidator(self._validator)
        self.setText(str(self._value))
        self.textEdited.connect(self._on_text_edited)
        self.editingFinished.connect(self._commit_text)

    def _clamp(self, val: int) -> int:
        return max(self._min_val, min(self._max_val, int(val)))

    def setRange(self, lo: int, hi: int) -> None:
        self._min_val = int(lo)
        self._max_val = int(hi)
        self._validator.setRange(self._min_val, self._max_val)
        self.setValue(self._value)

    def value(self) -> int:
        raw = self.text().strip()
        if raw:
            try:
                return self._clamp(int(raw))
            except ValueError:
                pass
        return self._value

    def setValue(self, val: int) -> None:
        clamped = self._clamp(val)
        changed = clamped != self._value
        self._value = clamped
        self.setText(str(clamped))
        if changed and not self.signalsBlocked():
            self.valueChanged.emit(clamped)

    def _on_text_edited(self, text: str) -> None:
        raw = text.strip()
        if not raw:
            return
        try:
            parsed = int(raw)
        except ValueError:
            return
        if self._min_val <= parsed <= self._max_val and parsed != self._value:
            self._value = parsed
            self.valueChanged.emit(parsed)

    def _commit_text(self) -> None:
        self.setValue(self.value())
