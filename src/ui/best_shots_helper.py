"""
UI Controller, Async Scoring Worker, and Inline Scope-Bar Controls for
v0.32.0 Smart "Best Shots / Highlights" Mode.

All UI/dialog/worker logic is isolated here so ``main_window.py``,
``search_scope_bar.py``, ``grid_view.py``, and ``left_nav_dock.py`` remain
well under architectural LOC ceilings.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QToolButton, QWidget

from src.core.highlights_scorer import (
    resolve_best_shots_limit,
    score_and_select_best_shots_pool,
)
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens

DENSITY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("top_15", "Top 15"),
    ("top_30", "Top 30"),
    ("top_10_pct", "Top 10%"),
)


def build_best_shots_album_name(
    scope_label: str,
    existing_names: Sequence[str],
) -> str:
    """
    Build a clean, collision-safe Static Album name from ``scope_label``.

    Examples: ``"Cornwall — Best Shots"``, ``"2025 — Best Shots"``, or
    ``"Best Shots"`` with ``" (2)"``, ``" (3)"`` suffixing on collision.
    """
    clean_scope = str(scope_label or "").strip()
    if clean_scope.lower() in ("", "all", "all media", "all photos", "all photos and videos", "library"):
        base = "Best Shots"
    else:
        base = f"{clean_scope} — Best Shots"

    taken = {str(n or "").strip().casefold() for n in existing_names if str(n or "").strip()}
    if base.casefold() not in taken:
        return base
    idx = 2
    while f"{base} ({idx})".casefold() in taken:
        idx += 1
    return f"{base} ({idx})"


def save_best_shots_as_album(
    repo: Any,
    media_ids: Sequence[int],
    scope_label: str = "",
) -> tuple[int, str]:
    """
    Create a Static Album containing ``media_ids`` with ``cover_media_id``
    set to the top-ranked shot and collision-safe naming.
    """
    clean_ids = [int(mid) for mid in media_ids if mid is not None]
    if not clean_ids:
        raise ValueError("No Best Shots items to save")
    existing = [str(a.get("name", "")) for a in (repo.get_albums_with_counts() or ())]
    album_name = build_best_shots_album_name(scope_label, existing)
    top_cover = clean_ids[0]
    album_id = repo.create_album(
        album_name,
        description="Curated Best Shots highlights",
        cover_media_id=top_cover,
    )
    repo.add_media_to_album(album_id, clean_ids)
    repo.set_album_cover(album_id, top_cover)
    return int(album_id), album_name


class _BestShotsSignals(QObject):
    finished = Signal(int, list)


class _BestShotsWorker(QRunnable):
    """Background worker that runs offline Best Shots scoring off the UI thread."""

    def __init__(
        self,
        generation: int,
        repo: Any,
        media_ids: list[int],
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._generation = int(generation)
        self._repo = repo
        self._media_ids = list(media_ids)
        self._cancel_event = cancel_event
        self.signals = _BestShotsSignals()

    def run(self) -> None:
        if self._cancel_event.is_set():
            return
        try:
            ordered_ids = score_and_select_best_shots_pool(
                self._repo,
                self._media_ids,
                exclude_docs_screenshots=True,
                max_pool_items=150,
                cancel_check=self._cancel_event.is_set,
            )
        except Exception:
            ordered_ids = []
        if self._cancel_event.is_set():
            return
        try:
            self.signals.finished.emit(self._generation, ordered_ids)
        except RuntimeError:
            pass


class BestShotsScopeControls(QWidget):
    """
    Compact inline controls shown inside ``SearchScopeBar`` Row 2 when Best Shots
    mode is active: density selector (Top 15 | Top 30 | Top 10%) and Save as Album.
    """

    density_changed = Signal(str)
    save_album_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BestShotsScopeControls")
        self.setStyleSheet("background: transparent;")
        self._limit_mode = "top_15"
        self._density_buttons: dict[str, QToolButton] = {}

        hbox = QHBoxLayout(self)
        hbox.setContentsMargins(4, 0, 4, 0)
        hbox.setSpacing(3)

        font = QFont("Segoe UI", 8)
        for mode_key, label in DENSITY_OPTIONS:
            btn = QToolButton(self)
            btn.setText(label)
            btn.setFont(font)
            btn.setCheckable(True)
            btn.setChecked(mode_key == self._limit_mode)
            btn.setFixedHeight(20)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, mk=mode_key: self._on_density_clicked(mk))
            self._density_buttons[mode_key] = btn
            hbox.addWidget(btn)

        self.btn_save_album = QPushButton("Save as Album…", self)
        self.btn_save_album.setObjectName("BestShotsSaveAlbumBtn")
        self.btn_save_album.setFont(font)
        self.btn_save_album.setFixedHeight(20)
        self.btn_save_album.setCursor(Qt.PointingHandCursor)
        self.btn_save_album.setToolTip("Save the displayed Best Shots as a new Static Album")
        self.btn_save_album.clicked.connect(self.save_album_requested.emit)
        hbox.addWidget(self.btn_save_album)

        self.apply_theme_tokens(get_theme_tokens("wlpg_aero"))

    def _on_density_clicked(self, mode_key: str) -> None:
        self.set_limit_mode(mode_key)
        self.density_changed.emit(mode_key)

    def set_limit_mode(self, mode_key: str) -> None:
        norm = str(mode_key or "top_15").strip().lower()
        if norm not in self._density_buttons:
            norm = "top_15"
        self._limit_mode = norm
        for key, btn in self._density_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == norm)
            btn.blockSignals(False)

    def limit_mode(self) -> str:
        return self._limit_mode

    def apply_theme_tokens(self, tokens: ThemeTokens) -> None:
        r = int(getattr(tokens, "radius_sm", 3) or 3)
        btn_qss = (
            f"QToolButton {{ background: {tokens.bg_elevated}; color: {tokens.text_primary}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: {r}px; padding: 1px 6px; }}"
            f"QToolButton:hover {{ background: {tokens.bg_hover}; border-color: {tokens.accent}; }}"
            f"QToolButton:checked {{ background: {tokens.accent}; color: {tokens.text_on_accent}; "
            f"border-color: {tokens.accent}; font-weight: 600; }}"
        )
        for btn in self._density_buttons.values():
            btn.setStyleSheet(btn_qss)
        self.btn_save_album.setStyleSheet(
            f"QPushButton {{ background: {tokens.bg_elevated}; color: {tokens.text_primary}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: {r}px; padding: 1px 8px; }}"
            f"QPushButton:hover {{ background: {tokens.bg_hover}; border-color: {tokens.accent}; }}"
        )


class BestShotsController(QObject):
    """
    Coordinates Best Shots mode across ``MainWindow``, ``SearchScopeBar``,
    and ``_BestShotsWorker`` without adding bloat to ``main_window.py``.
    """

    def __init__(self, main_window: Any) -> None:
        super().__init__(main_window)
        self._mw = main_window
        self.active: bool = False
        self.limit_mode: str = "top_15"
        self._group_scope_ids: list[int] | None = None
        self._group_scope_label: str = ""
        self._generation: int = 0
        self._cached_pool_ids: list[int] = []
        self._cached_records_by_id: dict[int, Any] = {}
        self._displayed_ids: list[int] = []
        self._active_workers: list[_BestShotsWorker] = []
        self._cancel_event: threading.Event = threading.Event()
        self._bypass_intercept: bool = False
        self._last_spec: Any = None
        self._last_preserve_selection: bool = True
        self._last_prev_ids: list[int] | None = None
        self._wire_signals()

    def _wire_signals(self) -> None:
        sb = getattr(self._mw, "scope_bar", None)
        if sb is not None:
            sb.best_shots_clear_requested.connect(self.deactivate)
            sb.best_shots_density_changed.connect(self.set_limit_mode)
            sb.best_shots_save_album_requested.connect(self.save_current_as_album)
        nav = getattr(self._mw, "left_nav_dock", None)
        if nav is not None and hasattr(nav, "folder_best_shots_requested"):
            nav.folder_best_shots_requested.connect(self.activate_for_folder)

    def is_active(self, spec: Any = None) -> bool:
        return bool(self.active or (spec is not None and bool(getattr(spec, "best_shots", False))))

    def current_displayed_ids(self) -> list[int]:
        return list(self._displayed_ids)

    def activate(
        self,
        *,
        group_ids: Sequence[int] | None = None,
        group_label: str = "",
        refresh: bool = True,
    ) -> None:
        self.active = True
        self._group_scope_ids = [int(mid) for mid in group_ids] if group_ids is not None else None
        self._group_scope_label = str(group_label or "").strip()
        self._sync_scope_bar(show_bar=True)
        if refresh:
            self._mw.rebuild_and_run_query()

    def activate_for_folder(self, folder_id: int) -> None:
        self.active = True
        self._group_scope_ids = None
        self._group_scope_label = ""
        self._sync_scope_bar(show_bar=True)
        nav = getattr(self._mw, "left_nav_dock", None)
        already_selected = bool(
            nav is not None and nav.current_filter_state().get("folder_id") == int(folder_id)
        )
        self._mw._preserving_best_shots_on_nav_change = True
        try:
            if nav is not None:
                nav.select_folder(int(folder_id))
        finally:
            self._mw._preserving_best_shots_on_nav_change = False
        if already_selected:
            self._mw.rebuild_and_run_query()

    def deactivate(self, *, refresh: bool = True) -> None:
        was_active = self.active or bool(self._cached_pool_ids) or bool(self._group_scope_ids)
        self.active = False
        self._group_scope_ids = None
        self._group_scope_label = ""
        self._generation += 1
        self._cancel_event.set()
        self._cached_pool_ids = []
        self._cached_records_by_id = {}
        self._displayed_ids = []
        self._sync_scope_bar(show_bar=False)
        if refresh and was_active:
            self._mw.rebuild_and_run_query()

    def set_limit_mode(self, mode: str) -> None:
        norm = str(mode or "top_15").strip().lower()
        if norm not in ("top_15", "top_30", "top_10_pct"):
            norm = "top_15"
        self.limit_mode = norm
        if hasattr(self._mw, "scope_bar"):
            self._mw.scope_bar.set_best_shots_controls(
                self.is_active(self._last_spec),
                limit_mode=self.limit_mode,
            )
        if self._cached_pool_ids and self._last_spec is not None:
            self._apply_cached_slice()

    def _sync_scope_bar(self, *, show_bar: bool) -> None:
        if not hasattr(self._mw, "scope_bar"):
            return
        self._mw.scope_bar.set_best_shots_controls(
            self.is_active(self._last_spec),
            limit_mode=self.limit_mode,
        )
        if show_bar:
            self._mw.scope_bar.show()
        self._mw._update_scope_bar_visibility()

    def intercept_records(
        self,
        spec: Any,
        records: list[Any],
        *,
        preserve_selection: bool = True,
        prev_ids: list[int] | None = None,
    ) -> bool:
        if self._bypass_intercept:
            return False
        if not self.is_active(spec):
            if hasattr(self._mw, "scope_bar"):
                self._mw.scope_bar.set_best_shots_controls(False, limit_mode=self.limit_mode)
            return False

        self._last_spec = spec
        self._last_preserve_selection = preserve_selection
        self._last_prev_ids = prev_ids

        if self._group_scope_ids is not None:
            allowed = set(self._group_scope_ids)
            pool_records = [r for r in records if int(r.id) in allowed]
        else:
            pool_records = list(records)

        self._cached_records_by_id = {int(r.id): r for r in pool_records}
        if hasattr(self._mw, "scope_bar"):
            self._mw.scope_bar.set_best_shots_controls(True, limit_mode=self.limit_mode)
            self._mw.scope_bar.show()

        if not pool_records:
            self._cached_pool_ids = []
            self._displayed_ids = []
            self._apply_final_records([])
            return True

        self._generation += 1
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        gen = self._generation
        if len(pool_records) > 2000 and hasattr(self._mw, "show_status_message"):
            self._mw.show_status_message("Scoring Best Shots…", 5000)
        worker = _BestShotsWorker(
            gen,
            self._mw.catalog_repo,
            [int(r.id) for r in pool_records],
            self._cancel_event,
        )
        worker.signals.finished.connect(self._on_worker_finished, Qt.QueuedConnection)
        self._active_workers.append(worker)
        QThreadPool.globalInstance().start(worker)
        return True

    def _on_worker_finished(self, generation: int, ordered_ids: list[int]) -> None:
        self._active_workers = [w for w in self._active_workers if w._generation >= self._generation]
        if generation != self._generation:
            return
        self._cached_pool_ids = [int(mid) for mid in ordered_ids]
        self._apply_cached_slice()

    def _apply_cached_slice(self) -> None:
        limit = resolve_best_shots_limit(self.limit_mode, len(self._cached_pool_ids))
        sliced_ids = self._cached_pool_ids[:limit]
        self._displayed_ids = list(sliced_ids)
        sliced_records = [
            self._cached_records_by_id[mid]
            for mid in sliced_ids
            if mid in self._cached_records_by_id
        ]
        self._apply_final_records(sliced_records)

    def _apply_final_records(self, records: list[Any]) -> None:
        self._bypass_intercept = True
        try:
            self._mw._apply_query_records(
                self._last_spec,
                records,
                visual_ranked=True,
                preserve_selection=self._last_preserve_selection,
                prev_ids=self._last_prev_ids,
            )
        finally:
            self._bypass_intercept = False

    def _resolve_scope_label(self) -> str:
        if self._group_scope_label:
            return self._group_scope_label
        if hasattr(self._mw, "left_nav_dock") and hasattr(self._mw, "_active_scope_label"):
            state = self._mw.left_nav_dock.current_filter_state()
            lbl = str(self._mw._active_scope_label(state) or "").strip()
            if lbl:
                return lbl
        search_txt = str(getattr(self._mw, "_search_text", "") or "").strip()
        if search_txt:
            cleaned = search_txt
            for phrase in ("best shots", "best shot", "best photos", "best photo", "highlights", "highlight"):
                cleaned = cleaned.replace(phrase, "").replace(phrase.title(), "")
            cleaned = " ".join(cleaned.split()).strip()
            if cleaned:
                return cleaned
        return ""

    def save_current_as_album(self) -> int | None:
        ids = list(self._displayed_ids)
        if not ids:
            self._mw.show_status_message("No Best Shots items to save.", 3000)
            return None
        scope_label = self._resolve_scope_label()
        try:
            album_id, album_name = save_best_shots_as_album(
                self._mw.catalog_repo,
                ids,
                scope_label=scope_label,
            )
        except Exception as exc:
            QMessageBox.warning(self._mw, "Save as Album", f"Could not create album: {exc}")
            return None
        if hasattr(self._mw, "_mark_nav_dirty"):
            self._mw._mark_nav_dirty("albums")
        elif hasattr(self._mw, "left_nav_dock"):
            self._mw.left_nav_dock.refresh_albums()
        self._mw.show_status_message(
            f"✓ Saved album '{album_name}' with {len(ids):,} best shot(s).",
            4000,
        )
        return album_id
