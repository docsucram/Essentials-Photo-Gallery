"""
Comma-aware live tag autocomplete for the Import Workspace (`src/ui/import_workspace/tag_completer.py`).

Completes only the trailing segment after the last comma while preserving earlier
tags, prioritizing prefix matches and recently used catalog tags.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import QCompleter, QLineEdit, QWidget


def split_tag_input(text: str) -> tuple[list[str], str]:
    """Splits a comma-separated tag line into (committed_tags, active_segment)."""
    parts = text.split(",")
    committed = [p.strip() for p in parts[:-1] if p.strip()]
    active = parts[-1].strip()
    return committed, active


def rank_tag_suggestions(
    query: str,
    all_tags: Sequence[str],
    recent_tags: Sequence[str] = (),
    exclude_tags: Sequence[str] = (),
    *,
    limit: int = 20,
) -> list[str]:
    """Ranks catalog tag suggestions for `query` (prefix > recent > substring)."""
    q = query.strip().casefold()
    excluded = {t.strip().casefold() for t in exclude_tags if t.strip()}
    recent_rank = {
        t.strip().casefold(): idx
        for idx, t in enumerate(recent_tags)
        if t.strip()
    }

    seen: set[str] = set()
    scored: list[tuple[int, int, str, str]] = []
    for raw in all_tags:
        tag = str(raw or "").strip()
        if not tag:
            continue
        key = tag.casefold()
        if key in seen or key in excluded:
            continue
        seen.add(key)

        r_idx = recent_rank.get(key, 10_000)
        if not q:
            tier = 0 if r_idx < 10_000 else 1
        elif key.startswith(q):
            tier = 0
        elif q in key:
            tier = 2
        else:
            continue
        scored.append((tier, r_idx, key, tag))

    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored[:limit]]


def apply_tag_completion(current_text: str, chosen_tag: str) -> str:
    """Replaces only the trailing comma-separated segment with `chosen_tag` + `, `."""
    chosen = chosen_tag.strip()
    if not chosen:
        return current_text
    committed, _active = split_tag_input(current_text)
    committed_keys = {t.casefold() for t in committed}
    if chosen.casefold() not in committed_keys:
        committed.append(chosen)
    return ", ".join(committed) + ", "


class CommaTagCompleter(QCompleter):
    """Comma-aware `QCompleter` attached to a `QLineEdit` for tag entry."""

    tag_inserted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        self._model = QStringListModel(parent)
        super().__init__(self._model, parent)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._all_tags: list[str] = []
        self._recent_tags: list[str] = []
        self._line_edit: QLineEdit | None = None
        self.activated[str].connect(self._on_suggestion_activated)

    def set_tags(
        self,
        all_tags: Sequence[str],
        recent_tags: Sequence[str] = (),
    ) -> None:
        self._all_tags = [str(t).strip() for t in all_tags if str(t or "").strip()]
        self._recent_tags = [str(t).strip() for t in recent_tags if str(t or "").strip()]
        if self._line_edit is not None:
            self.update_suggestions(self._line_edit.text(), show_popup=False)

    def attach_to_line_edit(self, line_edit: QLineEdit) -> None:
        if self._line_edit is line_edit:
            return
        self._line_edit = line_edit
        self.setWidget(line_edit)
        line_edit.textEdited.connect(self._on_text_edited)

    def _on_text_edited(self, text: str) -> None:
        self.update_suggestions(text, show_popup=True)

    def update_suggestions(self, text: str, *, show_popup: bool = False) -> list[str]:
        committed, active = split_tag_input(text)
        ranked = rank_tag_suggestions(
            active,
            self._all_tags,
            self._recent_tags,
            exclude_tags=committed,
        )
        self._model.setStringList(ranked)
        if self.completionPrefix():
            self.setCompletionPrefix("")
        if show_popup and self._line_edit is not None:
            if ranked and active:
                self.complete()
            else:
                popup = self.popup()
                if popup is not None:
                    popup.hide()
        return ranked

    def _on_suggestion_activated(self, chosen: str) -> None:
        if self._line_edit is None:
            return
        updated = apply_tag_completion(self._line_edit.text(), chosen)
        self._line_edit.setText(updated)
        self._line_edit.setCursorPosition(len(updated))
        self.tag_inserted.emit(chosen)
