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

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QToolButton, QWidget

from src.core.highlights_scorer import (
    ScoredCandidate,
    resolve_best_shots_limit,
    score_and_select_best_shots_candidates,
    select_by_quality_preset,
)
from src.ui.theme_tokens import ThemeTokens, get_theme_tokens

DENSITY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("strict", "Strict"),
    ("balanced", "Balanced"),
    ("broad", "Broad"),
)
DENSITY_TOOLTIPS: dict[str, str] = {
    "strict": "Strict — only standout highlights",
    "balanced": "Balanced — best keepers without filler",
    "broad": "Broad — wider set above quality floor",
}
_VALID_MODES: frozenset[str] = frozenset(
    {"strict", "balanced", "broad", "top_15", "top_20", "top_30", "top_10_pct"}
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
    stage1_ready = Signal(int, list)
    progress = Signal(int, str)
    finished = Signal(int, list)


class _BestShotsWorker(QRunnable):
    """Background worker that runs Best Shots v2 scoring off the UI thread."""

    def __init__(
        self,
        generation: int,
        repo: Any,
        media_ids: list[int],
        cancel_event: threading.Event,
        *,
        thumb_repo: Any = None,
        semantic_repo: Any = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._generation = int(generation)
        self._repo = repo
        self._media_ids = list(media_ids)
        self._cancel_event = cancel_event
        self._thumb_repo = thumb_repo
        self._semantic_repo = semantic_repo
        self.signals = _BestShotsSignals()

    def run(self) -> None:
        if self._cancel_event.is_set():
            return
        engine = getattr(self._repo, "engine", None)
        sem_repo = self._semantic_repo
        opened_sem = False
        try:
            thumb_repo = self._thumb_repo
            if thumb_repo is None and engine is not None:
                try:
                    from src.db.thumbnail_repository import ThumbnailRepository

                    thumb_repo = ThumbnailRepository(engine)
                except Exception:
                    thumb_repo = None

            if sem_repo is None and engine is not None:
                cat_path = getattr(engine, "catalog_path", None)
                if cat_path and str(cat_path) != ":memory:":
                    from pathlib import Path

                    sem_db = Path(cat_path).parent / "semantic_vectors.db"
                    if sem_db.is_file():
                        try:
                            from src.core.semantic_engine import SemanticVectorRepository

                            sem_repo = SemanticVectorRepository(sem_db)
                            opened_sem = True
                        except Exception:
                            sem_repo = None

            def _emit_stage1(stage1_cands: list[ScoredCandidate]) -> None:
                if self._cancel_event.is_set():
                    return
                try:
                    self.signals.stage1_ready.emit(self._generation, stage1_cands)
                except RuntimeError:
                    pass

            def _emit_progress(stage_text: str) -> None:
                if self._cancel_event.is_set():
                    return
                try:
                    self.signals.progress.emit(self._generation, stage_text)
                except RuntimeError:
                    pass

            ordered_cands = score_and_select_best_shots_candidates(
                self._repo,
                self._media_ids,
                exclude_docs_screenshots=True,
                max_pool_items=400,
                cancel_check=self._cancel_event.is_set,
                thumb_repo=thumb_repo,
                semantic_repo=sem_repo,
                enable_stage2=True,
                allow_text_encode=True,
                max_uncached_disk_decodes=60,
                on_stage1_ready=_emit_stage1,
                on_progress=_emit_progress,
            )
        except Exception:
            ordered_cands = []
        finally:
            if opened_sem and sem_repo is not None:
                try:
                    sem_repo.close_thread_connection()
                except Exception:
                    pass
                try:
                    sem_repo.close()
                except Exception:
                    pass
            elif sem_repo is not None and hasattr(sem_repo, "close_thread_connection"):
                try:
                    sem_repo.close_thread_connection()
                except Exception:
                    pass
            if engine is not None and hasattr(engine, "close_thread_connections"):
                try:
                    engine.close_thread_connections()
                except Exception:
                    pass
        if self._cancel_event.is_set():
            return
        try:
            self.signals.finished.emit(self._generation, ordered_cands)
        except RuntimeError:
            pass


class BestShotsScopeControls(QWidget):
    """
    Compact inline controls shown inside ``SearchScopeBar`` Row 2 when Best Shots
    mode is active: quality preset selector, animated scoring pill, and Save as Album.
    """

    density_changed = Signal(str)
    save_album_requested = Signal()
    cancel_requested = Signal()

    _ANIM_SUFFIXES: tuple[str, ...] = ("…", ".", "..", "...")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BestShotsScopeControls")
        self.setStyleSheet("background: transparent;")
        self._limit_mode = "balanced"
        self._density_buttons: dict[str, QToolButton] = {}
        self._scoring_base_text = "Scoring"
        self._anim_step = 0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(320)
        self._anim_timer.timeout.connect(self._on_anim_tick)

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
            btn.setToolTip(DENSITY_TOOLTIPS.get(mode_key, label))
            btn.clicked.connect(lambda _c=False, mk=mode_key: self._on_density_clicked(mk))
            self._density_buttons[mode_key] = btn
            hbox.addWidget(btn)

        self.lbl_scoring = QLabel("Scoring…", self)
        self.lbl_scoring.setObjectName("BestShotsScoringLabel")
        self.lbl_scoring.setFont(font)
        self.lbl_scoring.setFixedHeight(20)
        self.lbl_scoring.setVisible(False)
        hbox.addWidget(self.lbl_scoring)

        self.btn_cancel_scoring = QToolButton(self)
        self.btn_cancel_scoring.setObjectName("BestShotsCancelBtn")
        self.btn_cancel_scoring.setText("×")
        self.btn_cancel_scoring.setFont(font)
        self.btn_cancel_scoring.setFixedSize(20, 20)
        self.btn_cancel_scoring.setCursor(Qt.PointingHandCursor)
        self.btn_cancel_scoring.setToolTip("Cancel Best Shots scoring")
        self.btn_cancel_scoring.setVisible(False)
        self.btn_cancel_scoring.clicked.connect(self.cancel_requested.emit)
        hbox.addWidget(self.btn_cancel_scoring)

        self.btn_save_album = QPushButton("Save as Album…", self)
        self.btn_save_album.setObjectName("BestShotsSaveAlbumBtn")
        self.btn_save_album.setFont(font)
        self.btn_save_album.setFixedHeight(20)
        self.btn_save_album.setCursor(Qt.PointingHandCursor)
        self.btn_save_album.setToolTip("Save the displayed Best Shots as a new Static Album")
        self.btn_save_album.clicked.connect(self.save_album_requested.emit)
        hbox.addWidget(self.btn_save_album)

        self.apply_theme_tokens(get_theme_tokens("wlpg_aero"))

    def _on_anim_tick(self) -> None:
        self._anim_step = (self._anim_step + 1) % len(self._ANIM_SUFFIXES)
        self.lbl_scoring.setText(f"{self._scoring_base_text}{self._ANIM_SUFFIXES[self._anim_step]}")

    def hideEvent(self, event: Any) -> None:
        self._anim_timer.stop()
        super().hideEvent(event)

    def _on_density_clicked(self, mode_key: str) -> None:
        self.set_limit_mode(mode_key)
        self.density_changed.emit(mode_key)

    def set_limit_mode(self, mode_key: str) -> None:
        norm = str(mode_key or "balanced").strip().lower()
        if norm not in _VALID_MODES:
            norm = "balanced"
        self._limit_mode = norm
        for key, btn in self._density_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == norm)
            btn.blockSignals(False)

    def limit_mode(self) -> str:
        return self._limit_mode

    def set_scoring(
        self,
        active: bool,
        stage_text: str | None = None,
        *,
        allow_save: bool | None = None,
    ) -> None:
        is_scoring = bool(active)
        if is_scoring:
            base = (stage_text or "Scoring").rstrip(".…").strip() or "Scoring"
            self._scoring_base_text = base
            self._anim_step = 0
            self.lbl_scoring.setText(f"{base}…")
            self.lbl_scoring.setVisible(True)
            self.btn_cancel_scoring.setVisible(True)
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.btn_save_album.setEnabled(bool(allow_save) if allow_save is not None else False)
        else:
            self._anim_timer.stop()
            self.lbl_scoring.setVisible(False)
            self.btn_cancel_scoring.setVisible(False)
            self.btn_save_album.setEnabled(True)

    def apply_theme_tokens(self, tokens: ThemeTokens) -> None:
        r = int(getattr(tokens, "radius_sm", 3) or 3)
        pill_bg = tokens.banner_info_bg or tokens.selection_bg
        pill_brd = tokens.banner_info_border or tokens.border_subtle
        pill_fg = tokens.banner_info_text or tokens.selection_text
        pill_r = min(9, max(r, 4))
        btn_qss = (
            f"QToolButton {{ background: {tokens.bg_elevated}; color: {tokens.text_primary}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: {r}px; padding: 1px 6px; }}"
            f"QToolButton:hover {{ background: {tokens.bg_hover}; border-color: {tokens.accent}; }}"
            f"QToolButton:checked {{ background: {tokens.accent}; color: {tokens.text_on_accent}; "
            f"border-color: {tokens.accent}; font-weight: 600; }}"
        )
        for btn in self._density_buttons.values():
            btn.setStyleSheet(btn_qss)
        self.lbl_scoring.setStyleSheet(
            f"QLabel {{ background: {pill_bg}; color: {pill_fg}; "
            f"border: 1px solid {pill_brd}; border-radius: {pill_r}px; "
            f"padding: 1px 8px; font-weight: 600; }}"
        )
        self.btn_cancel_scoring.setStyleSheet(
            f"QToolButton {{ background: {tokens.bg_elevated}; color: {tokens.text_secondary}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: {pill_r}px; "
            f"padding: 0px; font-weight: 600; }}"
            f"QToolButton:hover {{ background: {tokens.bg_hover}; color: {tokens.text_primary}; "
            f"border-color: {tokens.accent}; }}"
        )
        self.btn_save_album.setStyleSheet(
            f"QPushButton {{ background: {tokens.bg_elevated}; color: {tokens.text_primary}; "
            f"border: 1px solid {tokens.border_subtle}; border-radius: {r}px; padding: 1px 8px; }}"
            f"QPushButton:hover {{ background: {tokens.bg_hover}; border-color: {tokens.accent}; }}"
            f"QPushButton:disabled {{ color: {tokens.text_secondary}; "
            f"border-color: {tokens.border_subtle}; background: transparent; }}"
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
        self.limit_mode: str = "balanced"
        self._group_scope_ids: list[int] | None = None
        self._group_scope_label: str = ""
        self._generation: int = 0
        self._cached_pool_ids: list[int] = []
        self._cached_pool_candidates: list[ScoredCandidate] = []
        self._total_scope_count: int = 0
        self._cached_records_by_id: dict[int, Any] = {}
        self._displayed_ids: list[int] = []
        self._active_workers: list[_BestShotsWorker] = []
        self._cancel_event: threading.Event = threading.Event()
        self._bypass_intercept: bool = False
        self._last_spec: Any = None
        self._last_preserve_selection: bool = True
        self._last_prev_ids: list[int] | None = None
        self._scoring_in_progress: bool = False
        self._stage1_rendered: bool = False
        self._scoring_stage_text: str = "Scoring…"
        self._scoring_timer = QTimer(self)
        self._scoring_timer.setSingleShot(True)
        self._scoring_timer.setInterval(120)
        self._scoring_timer.timeout.connect(self._on_scoring_timer_timeout)
        self._wire_signals()

    def _on_scoring_timer_timeout(self) -> None:
        if self._scoring_in_progress:
            self._set_scoring_indicator(
                True,
                self._scoring_stage_text,
                allow_save=self._stage1_rendered,
            )

    def _set_scoring_indicator(
        self,
        active: bool,
        stage_text: str | None = None,
        *,
        allow_save: bool | None = None,
    ) -> None:
        sb = getattr(self._mw, "scope_bar", None)
        ctrl = getattr(sb, "best_shots_controls_widget", None) if sb is not None else None
        if ctrl is not None and hasattr(ctrl, "set_scoring"):
            try:
                ctrl.set_scoring(bool(active), stage_text, allow_save=allow_save)
            except TypeError:
                ctrl.set_scoring(bool(active))

    def _sync_ribbon_checked(self, active: bool) -> None:
        ribbon = getattr(self._mw, "ribbon", None)
        if ribbon is not None and hasattr(ribbon, "set_best_shots_checked"):
            ribbon.set_best_shots_checked(bool(active))

    def _wire_signals(self) -> None:
        sb = getattr(self._mw, "scope_bar", None)
        if sb is not None:
            sb.best_shots_clear_requested.connect(self.deactivate)
            sb.best_shots_density_changed.connect(self.set_limit_mode)
            sb.best_shots_save_album_requested.connect(self.save_current_as_album)
            ctrl = getattr(sb, "best_shots_controls_widget", None)
            if ctrl is not None and hasattr(ctrl, "cancel_requested"):
                ctrl.cancel_requested.connect(self.deactivate)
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
        was_scoring = self._scoring_in_progress
        self.active = False
        self._group_scope_ids = None
        self._group_scope_label = ""
        self._generation += 1
        self._cancel_event.set()
        self._cached_pool_ids = []
        self._cached_pool_candidates = []
        self._total_scope_count = 0
        self._cached_records_by_id = {}
        self._displayed_ids = []
        self._last_spec = None
        self._scoring_in_progress = False
        self._stage1_rendered = False
        self._scoring_timer.stop()
        self._set_scoring_indicator(False)
        self._sync_scope_bar(show_bar=False)
        if was_scoring and hasattr(self._mw, "show_status_message"):
            self._mw.show_status_message("", 0)
        if refresh and was_active:
            self._mw.rebuild_and_run_query()

    def set_limit_mode(self, mode: str) -> None:
        norm = str(mode or "balanced").strip().lower()
        if norm not in _VALID_MODES:
            norm = "balanced"
        self.limit_mode = norm
        if hasattr(self._mw, "scope_bar"):
            self._mw.scope_bar.set_best_shots_controls(
                self.is_active(self._last_spec),
                limit_mode=self.limit_mode,
            )
        if (self._cached_pool_candidates or self._cached_pool_ids) and self._last_spec is not None:
            self._apply_cached_slice()

    def _sync_scope_bar(self, *, show_bar: bool) -> None:
        active = self.is_active(self._last_spec)
        self._sync_ribbon_checked(active)
        if not hasattr(self._mw, "scope_bar"):
            return
        self._mw.scope_bar.set_best_shots_controls(
            active,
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
            self._sync_ribbon_checked(False)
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

        self._total_scope_count = len(pool_records)
        self._cached_records_by_id = {int(r.id): r for r in pool_records}
        self._sync_ribbon_checked(True)
        if hasattr(self._mw, "scope_bar"):
            self._mw.scope_bar.set_best_shots_controls(True, limit_mode=self.limit_mode)
            self._mw.scope_bar.show()

        if not pool_records:
            self._scoring_in_progress = False
            self._scoring_timer.stop()
            self._set_scoring_indicator(False)
            self._cached_pool_ids = []
            self._displayed_ids = []
            self._apply_final_records([])
            return True

        self._generation += 1
        self._cancel_event.set()
        self._cancel_event = threading.Event()
        gen = self._generation
        self._scoring_in_progress = True
        self._stage1_rendered = False
        self._scoring_stage_text = "Scoring…"
        if len(pool_records) > 1000:
            self._scoring_timer.stop()
            self._set_scoring_indicator(True, "Scoring…", allow_save=False)
        else:
            self._scoring_timer.start(120)
        if hasattr(self._mw, "show_status_message"):
            self._mw.show_status_message(
                f"Scoring Best Shots ({len(pool_records):,} items)…", 0
            )
        worker = _BestShotsWorker(
            gen,
            self._mw.catalog_repo,
            [int(r.id) for r in pool_records],
            self._cancel_event,
            thumb_repo=getattr(self._mw, "thumb_repo", None),
            semantic_repo=getattr(self._mw, "semantic_repo", None),
        )
        worker.signals.progress.connect(
            self._on_worker_progress, Qt.ConnectionType.QueuedConnection
        )
        worker.signals.stage1_ready.connect(
            self._on_worker_stage1_ready, Qt.ConnectionType.QueuedConnection
        )
        worker.signals.finished.connect(
            self._on_worker_finished, Qt.ConnectionType.QueuedConnection
        )
        self._active_workers.append(worker)
        QThreadPool.globalInstance().start(worker)
        return True

    def _on_worker_progress(self, generation: int, stage_text: str) -> None:
        if generation != self._generation or not self._scoring_in_progress:
            return
        self._scoring_stage_text = stage_text or "Scoring…"
        if self._stage1_rendered or not self._scoring_timer.isActive():
            self._set_scoring_indicator(
                True,
                self._scoring_stage_text,
                allow_save=self._stage1_rendered,
            )

    def _on_worker_stage1_ready(self, generation: int, payload: list[Any]) -> None:
        if generation != self._generation or not self.is_active(self._last_spec):
            return
        if payload and isinstance(payload[0], ScoredCandidate):
            self._cached_pool_candidates = list(payload)
            self._cached_pool_ids = [int(c.media_id) for c in payload]
        else:
            self._cached_pool_candidates = []
            self._cached_pool_ids = [int(mid) for mid in payload]
        self._stage1_rendered = True
        self._scoring_stage_text = "Refining…"
        self._scoring_timer.stop()
        self._set_scoring_indicator(True, "Refining…", allow_save=True)
        self._apply_cached_slice(refining=True, skip_if_unchanged=False)

    def _on_worker_finished(self, generation: int, payload: list[Any]) -> None:
        self._active_workers = [w for w in self._active_workers if w._generation >= self._generation]
        if generation != self._generation:
            return
        was_stage1_rendered = self._stage1_rendered
        self._scoring_in_progress = False
        self._stage1_rendered = False
        self._scoring_timer.stop()
        self._set_scoring_indicator(False)
        if payload and isinstance(payload[0], ScoredCandidate):
            self._cached_pool_candidates = list(payload)
            self._cached_pool_ids = [int(c.media_id) for c in payload]
        else:
            self._cached_pool_candidates = []
            self._cached_pool_ids = [int(mid) for mid in payload]
        self._apply_cached_slice(refining=False, skip_if_unchanged=was_stage1_rendered)

    def _apply_cached_slice(
        self,
        *,
        refining: bool = False,
        skip_if_unchanged: bool = False,
    ) -> None:
        cands = getattr(self, "_cached_pool_candidates", None) or []
        scope_n = self._total_scope_count or len(self._cached_pool_ids)
        if cands:
            sliced_ids = select_by_quality_preset(cands, self.limit_mode, scope_n)
        else:
            limit = resolve_best_shots_limit(self.limit_mode, scope_n)
            sliced_ids = self._cached_pool_ids[:limit]
        prev_displayed = list(getattr(self, "_displayed_ids", ()))
        if not (skip_if_unchanged and sliced_ids == prev_displayed):
            self._displayed_ids = list(sliced_ids)
            sliced_records = [
                self._cached_records_by_id[mid]
                for mid in sliced_ids
                if mid in self._cached_records_by_id
            ]
            self._apply_final_records(sliced_records)
        preset_label = dict(DENSITY_OPTIONS).get(self.limit_mode, self.limit_mode.title())
        mw = getattr(self, "_mw", None)
        if mw is not None and hasattr(mw, "show_status_message"):
            if refining:
                mw.show_status_message(
                    f"Best Shots: {len(sliced_ids):,} of {scope_n:,} items ({preset_label}) — Refining…",
                    0,
                )
            else:
                mw.show_status_message(
                    f"Best Shots: {len(sliced_ids):,} of {scope_n:,} items ({preset_label})",
                    5000,
                )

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
