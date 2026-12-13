"""
Ranked people autocomplete engine and QCompleter wrapper.

Ranks person suggestions by match tier (exact -> prefix -> word-boundary prefix
-> substring), breaking ties by photo count descending, then name ascending.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QCompleter, QLineEdit, QWidget

_WORD_SPLIT_RE = re.compile(r"[\s()\[\]\-_,./]+")


def _match_tier(query_low: str, name_low: str) -> int | None:
    """Return 0..3 match tier for non-empty lowercased query, or None if no match."""
    if name_low == query_low:
        return 0
    if name_low.startswith(query_low):
        return 1
    if re.search(r"(?:^|[\s()\[\]\-_,./])" + re.escape(query_low), name_low):
        return 2
    if query_low in name_low:
        return 3
    return None


def rank_people_suggestions(
    query: str,
    people_with_counts: Sequence[tuple[str, int]],
) -> list[str]:
    """
    Rank people names for autocomplete.

    - Deduplicates case-insensitively, keeping the highest photo count.
    - Empty query: sorts by photo_count DESC, then name.casefold() ASC.
    - Non-empty query: sorts by match tier (0 exact, 1 prefix, 2 word-boundary
      prefix, 3 substring), then photo_count DESC, then name.casefold() ASC.
    """
    deduped: dict[str, tuple[str, int]] = {}
    for raw_name, raw_count in people_with_counts:
        name = str(raw_name).strip()
        if not name:
            continue
        count = int(raw_count or 0)
        key = name.casefold()
        existing = deduped.get(key)
        if existing is None or count > existing[1]:
            deduped[key] = (name, count)

    q = str(query or "").strip().casefold()
    if not q:
        ordered = sorted(deduped.values(), key=lambda item: (-item[1], item[0].casefold()))
        return [name for name, _count in ordered]

    scored: list[tuple[int, int, str, str]] = []
    for key, (name, count) in deduped.items():
        tier = _match_tier(q, key)
        if tier is not None:
            scored.append((tier, -count, key, name))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored]


def rank_people_dicts(
    query: str,
    people: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Filter and rank person dict records using the same tier/count rules."""
    q = str(query or "").strip().casefold()
    if not q:
        return sorted(
            [dict(p) for p in people if str(p.get("name", "")).strip()],
            key=lambda p: (
                -int(p.get("media_count") or p.get("confirmed_count") or 0),
                str(p.get("name", "")).strip().casefold(),
            ),
        )

    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for p in people:
        name = str(p.get("name", "")).strip()
        if not name:
            continue
        key = name.casefold()
        tier = _match_tier(q, key)
        if tier is None:
            continue
        count = int(p.get("media_count") or p.get("confirmed_count") or 0)
        scored.append((tier, -count, key, dict(p)))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored]


class RankedPeopleCompleter(QCompleter):
    """QCompleter backed by a QStringListModel re-ranked live on textEdited."""

    def __init__(self, parent: QWidget | None = None) -> None:
        self._ranked_model = QStringListModel(parent)
        super().__init__(self._ranked_model, parent)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._people_with_counts: list[tuple[str, int]] = []
        self._bound_edit: QLineEdit | None = None

    def set_people_with_counts(self, people_with_counts: Sequence[tuple[str, int]]) -> None:
        self._people_with_counts = [
            (str(name).strip(), int(count or 0))
            for name, count in people_with_counts
            if str(name).strip()
        ]
        current_q = self._bound_edit.text() if self._bound_edit is not None else ""
        self.update_for_query(current_q)

    def attach_to_line_edit(self, line_edit: QLineEdit) -> None:
        if self._bound_edit is line_edit:
            return
        self._bound_edit = line_edit
        line_edit.setCompleter(self)
        line_edit.textEdited.connect(self.update_for_query)

    def update_for_query(self, query: str) -> None:
        ranked = rank_people_suggestions(query, self._people_with_counts)
        self._ranked_model.setStringList(ranked)
        if self.completionPrefix():
            self.setCompletionPrefix("")
