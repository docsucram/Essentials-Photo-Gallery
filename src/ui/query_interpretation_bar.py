"""
Ephemeral Hybrid Search Disambiguation Strip & Async Two-Stage Controller (v0.25.0).

Embedded cleanly inside the bottom of SearchScopeBar below a subtle 1 px hairline divider
when smart parsing or semantic matching is active. Preserves the user's Group by setting by
default unless the explicit 'Best match' toggle is enabled.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import replace as _dc_replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QWidget,
)

from src.core.query_parser import (
    CatalogEntityIndex,
    ParsedSearchQuery,
    ParsedToken,
    build_catalog_entity_index,
    merge_parsed_query_into_spec,
    parse_hybrid_query,
)
from src.core.screenshot_detector import attach_doc_screenshot_boost
from src.core.semantic_engine import (
    DEFAULT_HYBRID_VISUAL_THRESHOLD,
    fuse_semantic_and_fts_scores,
    get_active_installed_model_id,
    get_model_threshold_bounds,
)
from src.ui.icon_provider import get_icon
from src.ui.theme_tokens import (
    ThemeTokens,
    get_theme_tokens,
    popup_chrome_qss,
    resolve_chevron_svg_url,
)

if TYPE_CHECKING:
    from src.db.repository import CatalogRepository, FilterQuerySpec

logger = logging.getLogger(__name__)

_FLOOR_THRESHOLD = 0.16

_TOKEN_ICONS: dict[str, str] = {
    "person": "👤",
    "place": "📍",
    "folder": "📁",
    "tag": "🏷",
    "rating": "★",
    "flag": "⚑",
    "favourites": "♥",
    "best_shots": "✨",
    "media_type": "🎞",
    "orientation": "▭",
    "faces": "👤",
    "visual": "✨",
    "year": "📅",
    "month": "📅",
    "month_year": "📅",
    "date_range": "📅",
    "month_day_range": "📅",
    "day_of_week": "📅",
    "file_size": "💾",
    "lens_model": "🔭",
    "film_mode": "🎞",
    "camera_model": "📷",
    "iso": "📷",
    "aperture": "📷",
    "focal_length": "🔭",
    "megapixels": "🖼",
    "quoted_phrase": '""',
    "visual_exclude": "✕",
    "literal": "Aa",
}

_ALT_LABELS: dict[str, str] = {
    "person": "Person",
    "place": "Place",
    "folder": "Folder",
    "tag": "Tag only",
    "smart": "Smart search",
    "visual": "Visual search",
    "faces": "Has faces",
    "orientation": "Orientation",
    "month": "Month",
    "month_year": "Date",
    "date_range": "Date",
    "month_day_range": "Date",
    "day_of_week": "Day",
    "lens_model": "Lens",
    "film_mode": "Film / Profile",
    "camera_model": "Camera",
    "best_shots": "Best shots",
    "literal": "Literal text",
    "dismissed": "Ignore token",
}


def format_match_count(count: int, *, capped: bool = False, cap: int = 2000, parens: bool = False) -> str:
    """Formats concise AI hit counter ('AI: 142' or '(142)' when parens=True)."""
    n = max(0, int(count))
    val_str = f"{int(cap):,}+" if (capped or n >= int(cap)) else f"{n:,}"
    return f"({val_str})" if parens else f"AI: {val_str}"


class _SemanticEncodeSignals(QObject):
    finished = Signal(int, str, object, object, float)  # (generation, visual_query, encoded_vec | None, floor_scored | None, floor_threshold)


class _SemanticEncodeRunnable(QRunnable):
    """Encodes natural-language visual residual phrase (including OR / NOT) off the GUI thread."""

    def __init__(
        self,
        generation: int,
        visual_query: str,
        semantic_engine: Any,
        *,
        semantic_repo: Any = None,
        get_scope_ids: Any = None,
        run_floor_query: bool = False,
        visual_or_groups: tuple[tuple[str, ...], ...] = (),
        exclude_visual_queries: tuple[str, ...] = (),
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.visual_query = str(visual_query)
        self.semantic_engine = semantic_engine
        self.semantic_repo = semantic_repo
        self.get_scope_ids = get_scope_ids
        self.run_floor_query = bool(run_floor_query)
        self.visual_or_groups = tuple(visual_or_groups or ())
        self.exclude_visual_queries = tuple(exclude_visual_queries or ())
        self.signals = _SemanticEncodeSignals()

    def _encode_phrase(self, phrase: str) -> Any:
        if hasattr(self.semantic_engine, "encode_text_ensemble"):
            return self.semantic_engine.encode_text_ensemble(phrase)
        return self.semantic_engine.encode_text(phrase)

    def run(self) -> None:
        vec = None
        floor_scored: list[tuple[int, float]] | None = None
        min_t = _FLOOR_THRESHOLD
        try:
            if self.semantic_engine is not None and self.semantic_engine.is_available():
                pos_or_vecs: list[list[Any]] = []
                if self.visual_or_groups:
                    for grp in self.visual_or_groups:
                        gvecs = [v for b in grp if (v := self._encode_phrase(b)) is not None]
                        if gvecs:
                            pos_or_vecs.append(gvecs)
                    if pos_or_vecs and pos_or_vecs[0]:
                        vec = pos_or_vecs[0][0]
                elif self.visual_query.strip():
                    vec = self._encode_phrase(self.visual_query)
                    if vec is not None:
                        pos_or_vecs = [[vec]]

                neg_vecs = [
                    v for nq in self.exclude_visual_queries
                    if nq.strip() and (v := self._encode_phrase(nq)) is not None
                ]
                if vec is None and neg_vecs:
                    # Pure-negative visual query sentinel so Stage 2 runs
                    vec = neg_vecs[0]

                if (pos_or_vecs or neg_vecs) and self.run_floor_query and self.semantic_repo is not None:
                    mid = (
                        self.semantic_engine.active_model_id()
                        if hasattr(self.semantic_engine, "active_model_id")
                        else get_active_installed_model_id()
                    )
                    min_t, _def_t, _max_t = get_model_threshold_bounds(mid)
                    scope_ids = self.get_scope_ids() if callable(self.get_scope_ids) else None
                    if (self.visual_or_groups or neg_vecs) and hasattr(self.semantic_engine, "query_boolean_vectors"):
                        floor_scored = self.semantic_engine.query_boolean_vectors(
                            self.semantic_repo,
                            pos_or_vecs or None,
                            neg_vectors=neg_vecs or None,
                            threshold=min_t,
                            neg_floor=min_t,
                            limit=50000 if not pos_or_vecs else 2000,
                            scope_ids=scope_ids,
                        )
                    elif vec is not None:
                        floor_scored = self.semantic_engine.query_by_vector(
                            self.semantic_repo,
                            vec,
                            threshold=min_t,
                            limit=2000,
                            scope_ids=scope_ids,
                        )
        except Exception as exc:
            logger.debug("Async CLIP encode_text failed: %s", exc)
        finally:
            if threading.current_thread() is not threading.main_thread():
                eng = getattr(self.semantic_repo, "engine", None)
                if eng is not None and hasattr(eng, "close_thread_connections"):
                    try:
                        eng.close_thread_connections()
                    except Exception:
                        pass
        try:
            self.signals.finished.emit(self.generation, self.visual_query, vec, floor_scored, float(min_t))
        except RuntimeError:
            pass


def _run_hybrid_sql_pipeline(
    catalog_repo: CatalogRepository,
    base_spec: FilterQuerySpec,
    parsed: ParsedSearchQuery | None,
    *,
    visual_evaluated: bool,
    floor_scored_all: list[tuple[int, float]] | None,
    sensitivity: float,
    best_match: bool,
) -> tuple[list[Any], dict[int, Any], list[tuple[int, float]], list[Any], list[Any], int, bool]:
    """
    Thread-safe pure DB/Python execution of Stage 1 SQL/FTS5 + optional cached Stage 2 union.
    Must never access any Qt widget state.
    """
    if parsed is None or not parsed.raw_text.strip():
        recs = catalog_repo.query_media_records(base_spec)
        return [], {}, [], [], recs, 0, False

    if parsed.text_only or not visual_evaluated or floor_scored_all is None:
        stage1_spec = merge_parsed_query_into_spec(base_spec, parsed, stage1_text=True)
        recs = catalog_repo.query_media_records(stage1_spec)
        return recs, {}, [], [], recs, 0, False

    stage1_spec = merge_parsed_query_into_spec(base_spec, parsed, stage1_text=True)
    stage1_records = catalog_repo.query_media_records(stage1_spec)

    # Pure-negative visual query (e.g. "2025 NOT people"): filter Stage 1 by non-excluded IDs
    if not parsed.visual_query.strip() and parsed.exclude_visual_queries:
        allowed_neg_ids = {int(mid) for mid, _sc in floor_scored_all}
        filtered = [r for r in stage1_records if int(r.id) in allowed_neg_ids]
        return stage1_records, {}, floor_scored_all, filtered, filtered, len(filtered), False

    struct_spec = merge_parsed_query_into_spec(base_spec, parsed, stage1_text=False)
    pool_records = catalog_repo.query_media_records(_dc_replace(struct_spec, group_by="none"))
    pool_map = {int(r.id): r for r in pool_records}
    scoped_floor_hits = [
        (int(mid), float(sc))
        for mid, sc in floor_scored_all
        if int(mid) in pool_map
    ]
    floor_ids = list(
        dict.fromkeys(
            [int(r.id) for r in stage1_records]
            + [mid for mid, _sc in scoped_floor_hits]
        )
    )
    if floor_ids:
        union_grouped = catalog_repo.query_media_records(
            _dc_replace(struct_spec, media_ids=tuple(floor_ids))
        )
    else:
        union_grouped = []

    scoped_sem_hits = [(mid, sc) for mid, sc in scoped_floor_hits if sc >= sensitivity]
    scoped_count = len(scoped_sem_hits)
    if not scoped_sem_hits:
        return stage1_records, pool_map, scoped_floor_hits, union_grouped, list(stage1_records), scoped_count, False

    fts_ids = [int(r.id) for r in stage1_records]
    if best_match:
        fused_ids = fuse_semantic_and_fts_scores(fts_ids, scoped_sem_hits)
        rec_by_id = {int(r.id): r for r in stage1_records}
        rec_by_id.update(pool_map)
        ranked = [rec_by_id[mid] for mid in fused_ids if mid in rec_by_id]
        return stage1_records, pool_map, scoped_floor_hits, union_grouped, ranked, scoped_count, True

    allowed_ids = set(fts_ids) | {mid for mid, _sc in scoped_sem_hits}
    final_grouped = [r for r in union_grouped if int(r.id) in allowed_ids]
    return stage1_records, pool_map, scoped_floor_hits, union_grouped, final_grouped, scoped_count, False


class _Stage1QuerySignals(QObject):
    finished = Signal(int, object, object)  # (generation, context_dict, result_tuple)


class _Stage1QueryRunnable(QRunnable):
    """Executes Stage 1 catalog SQL/FTS5 off the GUI thread using thread-local WAL connections."""

    def __init__(
        self,
        generation: int,
        catalog_repo: CatalogRepository,
        context: dict[str, Any],
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.generation = int(generation)
        self.catalog_repo = catalog_repo
        self.context = context
        self.signals = _Stage1QuerySignals()

    def run(self) -> None:
        res: Any = None
        try:
            ctx = self.context
            res = _run_hybrid_sql_pipeline(
                self.catalog_repo,
                ctx["base_spec"],
                ctx["parsed"],
                visual_evaluated=ctx["visual_evaluated"],
                floor_scored_all=ctx["floor_scored_all"],
                sensitivity=ctx["sensitivity"],
                best_match=ctx["best_match"],
            )
        except Exception as exc:
            logger.warning("Async Stage 1 query failed: %s", exc)
        finally:
            if threading.current_thread() is not threading.main_thread():
                eng = getattr(self.catalog_repo, "engine", None)
                if eng is not None and hasattr(eng, "close_thread_connections"):
                    try:
                        eng.close_thread_connections()
                    except Exception:
                        pass
        try:
            self.signals.finished.emit(self.generation, self.context, res)
        except RuntimeError:
            pass


class QueryInterpretationBar(QFrame):
    """Compact theme-aware query interpretation pills + AI slider controls."""

    override_changed = Signal(str, str)     # (token_key, override_kind)
    sensitivity_changed = Signal(float)     # threshold in [0.10, 0.28]
    visibility_changed = Signal()
    save_as_smart_album_requested = Signal()
    save_smart_album_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QueryInterpretationBar")
        self._theme_name: str = "wlpg_aero"
        self._tokens: ThemeTokens = get_theme_tokens("wlpg_aero")
        self._last_parsed: ParsedSearchQuery | None = None
        self._semantic_installed: bool = False
        self._stage1_busy: bool = False
        self._visual_busy: bool = False
        self._visual_count: int = 0
        self._visual_capped: bool = False
        self._visual_evaluated: bool = False
        min_t, def_t, max_t = get_model_threshold_bounds()
        self._min_sensitivity: float = min_t
        self._max_sensitivity: float = max_t
        self._sensitivity: float = def_t
        self._last_pill_sig: tuple[Any, ...] | None = None
        self._embedded_in_scope_bar: bool = False

        self._sens_timer = QTimer(self)
        self._sens_timer.setSingleShot(True)
        self._sens_timer.setInterval(30)
        self._sens_timer.timeout.connect(self._emit_sensitivity)

        self._build_ui()
        self.apply_theme_mode("wlpg_aero")
        self.hide()

    def _build_ui(self) -> None:
        self.setFixedHeight(26)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(5)
        self._outer_layout = outer

        self.pills_host = QWidget(self)
        self.pills_host.setStyleSheet("background: transparent;")
        self.pills_layout = QHBoxLayout(self.pills_host)
        self.pills_layout.setContentsMargins(0, 0, 0, 0)
        self.pills_layout.setSpacing(5)
        outer.addWidget(self.pills_host, 0)

        self._standalone_spacer = outer.addStretch(1)

        # Right-aligned controls cluster (pinned right on Row 2): AI Match slider + divider + Save Smart Album icon
        self.right_controls_host = QWidget(self)
        self.right_controls_host.setStyleSheet("background: transparent;")
        rlay = QHBoxLayout(self.right_controls_host)
        rlay.setContentsMargins(4, 0, 0, 0)
        rlay.setSpacing(6)

        self.visual_slider_host = QWidget(self.right_controls_host)
        self.visual_slider_host.setStyleSheet("background: transparent;")
        vlay = QHBoxLayout(self.visual_slider_host)
        vlay.setContentsMargins(0, 0, 0, 0)
        vlay.setSpacing(4)

        _slider_tip = "Visual match strictness — slide left for broader results, right for stricter matches"

        self.lbl_ai_broad = QLabel("Broad", self.visual_slider_host)
        self.lbl_ai_broad.setToolTip(_slider_tip)
        vlay.addWidget(self.lbl_ai_broad)

        min_i = int(round(self._min_sensitivity * 100))
        def_i = int(round(self._sensitivity * 100))
        max_i = int(round(self._max_sensitivity * 100))
        self.slider_sensitivity = QSlider(Qt.Horizontal, self.visual_slider_host)
        self.slider_sensitivity.setRange(min_i, max_i)
        self.slider_sensitivity.setValue(def_i)
        self.slider_sensitivity.setFixedWidth(78)
        self.slider_sensitivity.setFixedHeight(16)
        self.slider_sensitivity.setCursor(Qt.PointingHandCursor)
        self.slider_sensitivity.setToolTip(_slider_tip)
        self.slider_sensitivity.valueChanged.connect(self._on_slider_moved)
        self.slider_sensitivity.sliderReleased.connect(self._emit_sensitivity)
        vlay.addWidget(self.slider_sensitivity)

        self.lbl_ai_strict = QLabel("Strict", self.visual_slider_host)
        self.lbl_ai_strict.setToolTip(_slider_tip)
        vlay.addWidget(self.lbl_ai_strict)

        self.lbl_visual_status = QLabel("", self.visual_slider_host)
        vlay.addWidget(self.lbl_visual_status)

        self.visual_slider_host.setVisible(False)
        rlay.addWidget(self.visual_slider_host, 0)

        self._smart_album_vsep = QFrame(self.right_controls_host)
        self._smart_album_vsep.setFrameShape(QFrame.NoFrame)
        self._smart_album_vsep.setFixedSize(1, 16)
        self._smart_album_vsep.setVisible(False)
        rlay.addWidget(self._smart_album_vsep, 0, Qt.AlignVCenter)

        self.btn_save_smart_album = QToolButton(self.right_controls_host)
        self.btn_save_smart_album.setObjectName("BtnSaveSmartAlbum")
        self.btn_save_smart_album.setFixedSize(26, 24)
        self.btn_save_smart_album.setIcon(get_icon("save_smart_album", 16))
        self.btn_save_smart_album.setIconSize(QSize(16, 16))
        self.btn_save_smart_album.setCursor(Qt.PointingHandCursor)
        self.btn_save_smart_album.setToolTip("Save current search as Smart Album…")
        self.btn_save_smart_album.clicked.connect(self._on_save_smart_album_clicked)
        self.btn_save_smart_album.setVisible(False)
        rlay.addWidget(self.btn_save_smart_album, 0, Qt.AlignVCenter)

        self.right_controls_host.setVisible(False)
        outer.addWidget(self.right_controls_host, 0)

    def sync_sensitivity_bounds(self, model_id: str | None = None) -> None:
        """Sync slider range & default threshold to active SemanticEngine model specs."""
        min_t, def_t, max_t = get_model_threshold_bounds(model_id)
        self._min_sensitivity = min_t
        self._max_sensitivity = max_t
        self._sensitivity = max(min_t, min(max_t, def_t))
        lo_i = int(round(min_t * 100))
        hi_i = int(round(max_t * 100))
        def_i = int(round(self._sensitivity * 100))
        self.slider_sensitivity.blockSignals(True)
        self.slider_sensitivity.setRange(lo_i, hi_i)
        self.slider_sensitivity.setValue(def_i)
        self.slider_sensitivity.blockSignals(False)

    def mark_embedded_in_scope_bar(self) -> None:
        """Compact internal layout when folded directly onto Row 2 of SearchScopeBar."""
        self._embedded_in_scope_bar = True
        self._outer_layout.removeItem(self._standalone_spacer)

    def _on_slider_moved(self, val: int) -> None:
        self._sensitivity = max(self._min_sensitivity, min(self._max_sensitivity, float(val) / 100.0))
        self._sens_timer.start()

    def _emit_sensitivity(self) -> None:
        if self._sens_timer.isActive():
            self._sens_timer.stop()
        self.sensitivity_changed.emit(self._sensitivity)

    def _on_save_smart_album_clicked(self) -> None:
        self.save_as_smart_album_requested.emit()
        self.save_smart_album_requested.emit()

    def set_compact_slider_labels(self, compact: bool) -> None:
        """Hide Broad/Strict text labels on very narrow widths to avoid clipping."""
        vis = not bool(compact)
        if hasattr(self, "lbl_ai_broad"):
            self.lbl_ai_broad.setVisible(vis)
        if hasattr(self, "lbl_ai_strict"):
            self.lbl_ai_strict.setVisible(vis)

    def _sync_right_controls_visibility(self) -> None:
        vis_slider = not self.visual_slider_host.isHidden()
        vis_save = not self.btn_save_smart_album.isHidden()
        if hasattr(self, "_smart_album_vsep"):
            self._smart_album_vsep.setVisible(vis_slider and vis_save)
        if hasattr(self, "right_controls_host"):
            self.right_controls_host.setVisible(vis_slider or vis_save)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if not self._embedded_in_scope_bar:
            self.set_compact_slider_labels(self.width() < 380)

    def apply_theme_mode(self, theme_name: str) -> None:
        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        self._tokens = tok

        self.setStyleSheet("QFrame#QueryInterpretationBar { background: transparent; border: none; }")
        self.lbl_ai_broad.setStyleSheet(f"color: {tok.text_secondary}; font-family: 'Segoe UI'; font-size: 11px; background: transparent;")
        self.lbl_ai_strict.setStyleSheet(f"color: {tok.text_secondary}; font-family: 'Segoe UI'; font-size: 11px; background: transparent;")
        self.lbl_visual_status.setStyleSheet(f"color: {tok.text_primary}; font-family: 'Segoe UI'; font-size: 11px; background: transparent;")
        self._smart_album_vsep.setStyleSheet(f"background: {tok.border_subtle}; border: none;")
        self.slider_sensitivity.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 4px; background: {tok.border_subtle}; border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {tok.accent}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ width: 11px; height: 11px; margin: -4px 0; "
            f"border-radius: 5px; background: {tok.bg_elevated}; border: 2px solid {tok.accent}; }}"
        )
        self.btn_save_smart_album.setIcon(get_icon("save_smart_album", 16))
        self.btn_save_smart_album.setStyleSheet(
            f"QToolButton#BtnSaveSmartAlbum {{"
            f" background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0px;"
            f"}}"
            f"QToolButton#BtnSaveSmartAlbum:hover {{"
            f" background: {tok.bg_hover}; border-color: {tok.accent};"
            f"}}"
            f"QToolButton#BtnSaveSmartAlbum:pressed {{"
            f" background: {tok.selection_bg}; border-color: {tok.accent};"
            f"}}"
        )
        if self._last_parsed is not None:
            self._last_pill_sig = None
            self._rebuild_pills()

    def _pill_stylesheet(
        self,
        *,
        is_visual: bool = False,
        is_literal: bool = False,
        is_negated: bool = False,
        has_dropdown: bool = False,
    ) -> str:
        tok = self._tokens
        if is_negated:
            bg = "#3B181C" if tok.is_dark else "#FEE2E2"
            fg = "#FCA5A5" if tok.is_dark else "#991B1B"
            brd = "#991B1B" if tok.is_dark else "#FCA5A5"
        elif is_literal:
            bg, fg, brd = tok.bg_elevated, tok.text_secondary, tok.border_subtle
        elif is_visual:
            bg = "#1E293B" if tok.is_dark else "#E8F1FE"
            fg = "#93C5FD" if tok.is_dark else "#1E40AF"
            pad = "2px 19px 2px 9px" if has_dropdown else "2px 9px"
            if has_dropdown:
                chev = resolve_chevron_svg_url(tok.is_dark)
                ind_css = (
                    f"QToolButton::menu-indicator {{"
                    f" image: url({chev});"
                    f" subcontrol-origin: padding;"
                    f" subcontrol-position: center right;"
                    f" right: 6px;"
                    f" width: 9px;"
                    f" height: 9px;"
                    f"}}"
                )
            else:
                ind_css = "QToolButton::menu-indicator { image: none; width: 0px; }"
            return (
                f"QToolButton {{"
                f" background: {bg}; color: {fg}; border: none;"
                f" border-radius: 9px; padding: {pad}; font-family: 'Segoe UI'; font-size: 11px; font-style: italic;"
                f"}}"
                f"QToolButton:hover {{ background: {tok.bg_hover}; color: {tok.text_primary}; }}"
                f"{ind_css}"
            )
        else:
            bg = tok.selection_bg
            fg = tok.selection_text
            brd = tok.accent if tok.is_dark else tok.border_strong
        pad = "1px 19px 1px 8px" if has_dropdown else "1px 8px"
        if has_dropdown:
            chev = resolve_chevron_svg_url(tok.is_dark)
            ind_css = (
                f"QToolButton::menu-indicator {{"
                f" image: url({chev});"
                f" subcontrol-origin: padding;"
                f" subcontrol-position: center right;"
                f" right: 6px;"
                f" width: 9px;"
                f" height: 9px;"
                f"}}"
            )
        else:
            ind_css = "QToolButton::menu-indicator { image: none; width: 0px; }"
        return (
            f"QToolButton {{"
            f" background: {bg}; color: {fg}; border: 1px solid {brd};"
            f" border-radius: 10px; padding: {pad}; font-family: 'Segoe UI'; font-size: 11px;"
            f"}}"
            f"QToolButton:hover {{ border-color: {tok.accent}; }}"
            f"{ind_css}"
        )

    def _clear_pills(self) -> None:
        self._last_pill_sig = None
        while self.pills_layout.count():
            item = self.pills_layout.takeAt(0)
            if item.widget() is not None:
                w = item.widget()
                w.setParent(None)
                w.deleteLater()

    def _compute_pill_sig(self, parsed: ParsedSearchQuery, show_vis: bool, vq: str) -> tuple[Any, ...]:
        tok_sig = tuple(
            (t.key, t.kind, t.display, t.ambiguous, t.alternatives, t.negated)
            for t in parsed.tokens
            if t.kind != "dismissed"
        )
        return (
            self._theme_name,
            tok_sig,
            tuple(getattr(parsed, "or_after_keys", ()) or ()),
            tuple(getattr(parsed, "visual_or_groups", ()) or ()) if show_vis else (),
            bool(show_vis),
            vq if show_vis else "",
            parsed.visual_tag_matches if show_vis else (),
        )

    def _sync_visual_host(self, show_vis: bool) -> None:
        self.visual_slider_host.setVisible(bool(show_vis))
        self.set_visual_feedback(
            stage1_busy=self._stage1_busy,
            visual_busy=self._visual_busy,
            visual_count=self._visual_count,
            visual_capped=self._visual_capped,
            visual_evaluated=self._visual_evaluated,
        )

    def has_content(self) -> bool:
        return not self.isHidden()

    def _is_alt_checked(self, tok_item: ParsedToken, alt_kind: str) -> bool:
        if tok_item.kind == alt_kind:
            return True
        if ":" in alt_kind:
            base_k, val_s = alt_kind.split(":", 1)
            if isinstance(tok_item.value, tuple) and len(tok_item.value) >= 1:
                return tok_item.kind == base_k and str(tok_item.value[0]) == val_s
            return tok_item.kind == base_k and str(tok_item.value) == val_s
        return False

    def _set_visible_state(self, visible: bool) -> None:
        was_hidden = self.isHidden()
        self.setVisible(bool(visible))
        if was_hidden != self.isHidden():
            self.visibility_changed.emit()

    def set_state(
        self,
        parsed: ParsedSearchQuery | None,
        *,
        semantic_installed: bool = False,
        stage1_busy: bool = False,
        visual_busy: bool = False,
        visual_count: int = 0,
        visual_capped: bool = False,
        visual_evaluated: bool = False,
        visual_eligible: bool = False,
        best_match: bool = False,
    ) -> None:
        self._last_parsed = parsed
        self._semantic_installed = bool(semantic_installed)
        self._stage1_busy = bool(stage1_busy)
        self._visual_busy = bool(visual_busy)
        self._visual_count = int(visual_count)
        self._visual_capped = bool(visual_capped)
        self._visual_evaluated = bool(visual_evaluated)
        self._visual_eligible = bool(visual_eligible)
        del best_match

        if parsed is None or parsed.text_only or not parsed.raw_text.strip():
            self._clear_pills()
            self.visual_slider_host.setVisible(False)
            self.btn_save_smart_album.setVisible(False)
            self._sync_right_controls_visibility()
            self._set_visible_state(False)
            return

        has_tokens = any(t.kind != "dismissed" for t in parsed.tokens)
        vq = parsed.visual_query.strip()
        has_visual = bool(
            semantic_installed
            and len(vq) >= 2
            and (visual_busy or stage1_busy or visual_evaluated or visual_eligible)
        )
        if not (has_tokens or has_visual):
            self._clear_pills()
            self.visual_slider_host.setVisible(False)
            self.btn_save_smart_album.setVisible(False)
            self._sync_right_controls_visibility()
            self._set_visible_state(False)
            return

        self.btn_save_smart_album.setVisible(bool(parsed.has_structured_tokens or has_visual))
        sig = self._compute_pill_sig(parsed, has_visual, vq)
        if sig != self._last_pill_sig:
            self._rebuild_pills()
        self._sync_visual_host(has_visual)
        self._sync_right_controls_visibility()
        self._set_visible_state(True)

    def set_visual_feedback(
        self,
        *,
        stage1_busy: bool | None = None,
        visual_busy: bool | None = None,
        visual_count: int | None = None,
        visual_capped: bool | None = None,
        visual_evaluated: bool | None = None,
    ) -> None:
        """Lightweight label update without tearing down token widgets."""
        if stage1_busy is not None:
            self._stage1_busy = bool(stage1_busy)
        if visual_busy is not None:
            self._visual_busy = bool(visual_busy)
        if visual_count is not None:
            self._visual_count = int(visual_count)
        if visual_capped is not None:
            self._visual_capped = bool(visual_capped)
        if visual_evaluated is not None:
            self._visual_evaluated = bool(visual_evaluated)

        parsed = self._last_parsed
        vq = parsed.visual_query.strip() if parsed is not None else ""
        has_vis = bool(
            parsed is not None
            and not parsed.text_only
            and self._semantic_installed
            and len(vq) >= 2
            and (self._visual_busy or self._stage1_busy or self._visual_evaluated)
        )
        if not has_vis:
            self.lbl_visual_status.setText("")
            self.visual_slider_host.setVisible(False)
            self._sync_right_controls_visibility()
            return

        self.visual_slider_host.setVisible(True)
        if self._stage1_busy or self._visual_busy:
            self.lbl_visual_status.setText("Searching…")
        elif self._visual_evaluated:
            self.lbl_visual_status.setText(format_match_count(self._visual_count, capped=self._visual_capped, parens=True))
        else:
            self.lbl_visual_status.setText("")
        self._sync_right_controls_visibility()

    def _rebuild_pills(self) -> None:
        self._clear_pills()
        parsed = self._last_parsed
        if parsed is None:
            return

        menu_qss = popup_chrome_qss(self._tokens)
        or_after = set(getattr(parsed, "or_after_keys", ()) or ())
        for tok_item in parsed.tokens:
            if tok_item.kind == "dismissed":
                continue
            is_neg = bool(getattr(tok_item, "negated", False))
            if is_neg:
                icon = "✕"
            elif tok_item.kind == "orientation" and tok_item.value == "portrait":
                icon = "▯"
            elif tok_item.kind == "orientation":
                icon = "▭"
            else:
                icon = _TOKEN_ICONS.get(tok_item.kind, "•")
            disp_txt = tok_item.display
            if not is_neg and icon and disp_txt.startswith(f"{icon} "):
                disp_txt = disp_txt[len(icon) + 1 :]
            lbl_core = f"NOT {tok_item.display}" if is_neg else disp_txt
            if tok_item.ambiguous and tok_item.alternatives:
                btn = QToolButton(self.pills_host)
                btn.setText(f"{icon} {lbl_core}")
                btn.setPopupMode(QToolButton.InstantPopup)
                btn.setFixedHeight(22)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(
                    self._pill_stylesheet(
                        is_visual=(tok_item.kind == "visual"),
                        is_literal=(tok_item.kind == "literal"),
                        is_negated=is_neg,
                        has_dropdown=True,
                    )
                )
                menu = QMenu(btn)
                menu.setStyleSheet(menu_qss)
                vq_ctx = parsed.visual_query.strip()
                other_words = ""
                if tok_item.kind == "visual" and not is_neg and vq_ctx:
                    other_words = re.sub(rf"\b{re.escape(tok_item.raw_text)}\b", "", vq_ctx, flags=re.IGNORECASE).strip()
                for alt_kind, alt_label in tok_item.alternatives:
                    base_k = alt_kind.split(":", 1)[0]
                    prefix = _ALT_LABELS.get(base_k, base_k.title())
                    if base_k in ("literal", "smart", "visual"):
                        act_txt = f'{prefix}: "{alt_label}"'
                    elif base_k == "faces":
                        act_txt = f'{alt_label} + "{other_words}"' if other_words else alt_label
                    elif base_k == "orientation" and other_words:
                        act_txt = f'{prefix}: {alt_label} + "{other_words}"'
                    else:
                        act_txt = f"{prefix}: {alt_label}"
                    act = menu.addAction(act_txt)
                    act.setCheckable(True)
                    act.setChecked(self._is_alt_checked(tok_item, alt_kind))
                    act.triggered.connect(
                        lambda _c=False, k=tok_item.key, ak=alt_kind: self.override_changed.emit(k, ak)
                    )
                menu.addSeparator()
                act_drop = menu.addAction("Ignore token")
                act_drop.triggered.connect(
                    lambda _c=False, k=tok_item.key: self.override_changed.emit(k, "dismissed")
                )
                btn.setMenu(menu)
                self.pills_layout.addWidget(btn)
            else:
                btn = QToolButton(self.pills_host)
                dismiss_target = (
                    "literal"
                    if tok_item.kind in ("person", "place", "folder", "tag", "month", "month_year", "day_of_week", "date_range")
                    else "dismissed"
                )
                btn.setText(f"{icon} {lbl_core} ×")
                btn.setFixedHeight(22)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(
                    f"Revert '{tok_item.raw_text}' to literal text"
                    if dismiss_target == "literal"
                    else f"Dismiss '{tok_item.raw_text}' constraint"
                )
                btn.setStyleSheet(
                    self._pill_stylesheet(is_literal=(tok_item.kind == "literal"), is_negated=is_neg)
                )
                btn.clicked.connect(
                    lambda _c=False, k=tok_item.key, t=dismiss_target: self.override_changed.emit(k, t)
                )
                self.pills_layout.addWidget(btn)
            if tok_item.key in or_after:
                or_lbl = QLabel("OR", self.pills_host)
                or_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                or_lbl.setStyleSheet(f"color: {self._tokens.text_secondary}; background: transparent; padding: 0 2px;")
                self.pills_layout.addWidget(or_lbl)

        vq = parsed.visual_query.strip()
        vis_covered_by_token = any(
            not t.negated
            and (
                (t.kind == "visual" and (str(t.value).lower() == vq.lower() or t.key in vq.lower()))
                or (t.kind == "literal" and str(t.raw_text).lower() == vq.lower())
            )
            for t in parsed.tokens
        )
        show_vis = bool(
            self._semantic_installed
            and not parsed.text_only
            and len(vq) >= 2
            and (self._visual_busy or self._stage1_busy or self._visual_evaluated or getattr(self, "_visual_eligible", False))
        )
        if show_vis and not vis_covered_by_token:
            vis_or_groups = tuple(getattr(parsed, "visual_or_groups", ()) or ())
            if vis_or_groups and len(vis_or_groups[0]) >= 2:
                branches = vis_or_groups[0]
                for bi, branch in enumerate(branches):
                    if bi > 0:
                        or_lbl = QLabel("OR", self.pills_host)
                        or_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                        or_lbl.setStyleSheet(
                            f"color: {self._tokens.text_secondary}; background: transparent; padding: 0 2px;"
                        )
                        self.pills_layout.addWidget(or_lbl)
                    bpill = QToolButton(self.pills_host)
                    bpill.setText(f'✨ "{branch}"')
                    bpill.setFixedHeight(22)
                    bpill.setCursor(Qt.PointingHandCursor)
                    bpill.setToolTip("AI visual OR branch")
                    bpill.setStyleSheet(self._pill_stylesheet(is_visual=True))
                    self.pills_layout.addWidget(bpill)
            else:
                vpill = QToolButton(self.pills_host)
                vpill.setText(f'✨ "{vq}"')
                vpill.setFixedHeight(22)
                vpill.setCursor(Qt.PointingHandCursor)
                v_tags = tuple(getattr(parsed, "visual_tag_matches", ()) or ())
                if v_tags:
                    vpill.setPopupMode(QToolButton.InstantPopup)
                    vpill.setToolTip("Smart search phrase — choose Tag only or Literal text")
                    vpill.setStyleSheet(self._pill_stylesheet(is_visual=True, has_dropdown=True))
                    vmenu = QMenu(vpill)
                    vmenu.setStyleSheet(menu_qss)
                    act_smart = vmenu.addAction(f'✨ Smart search: "{vq}"')
                    act_smart.setCheckable(True)
                    act_smart.setChecked(True)
                    for _tid, tname in v_tags:
                        act_t = vmenu.addAction(f"🏷 Tag only: {tname}")
                        act_t.triggered.connect(
                            lambda _c=False, tk=tname.lower(): self.override_changed.emit(tk, "tag")
                        )
                    vmenu.addSeparator()
                    act_lit = vmenu.addAction(f'Aa Literal text only: "{vq}"')
                    act_lit.triggered.connect(
                        lambda _c=False, lk=vq.lower(): self.override_changed.emit(lk, "literal")
                    )
                    vpill.setMenu(vmenu)
                else:
                    vpill.setToolTip("AI visual phrase — click to search as literal text")
                    vpill.setStyleSheet(self._pill_stylesheet(is_visual=True))
                    vpill.clicked.connect(lambda _c=False, k=vq.lower(): self.override_changed.emit(k, "literal"))
                self.pills_layout.addWidget(vpill)

        if not self._embedded_in_scope_bar:
            self.pills_layout.addStretch(1)
        self._last_pill_sig = self._compute_pill_sig(parsed, show_vis, vq)
        self._sync_visual_host(show_vis)


class HybridSearchController(QObject):
    """
    Coordinates self-contained two-stage hybrid natural-language search:
      Stage 1: deterministic structured peeling + SQL/FTS5 (250 ms debounce)
      Stage 2: async off-thread MobileCLIP2-S2 encoding (1000 ms debounce or immediate on Enter)
               with zero-cost in-memory sensitivity slider scrubbing.
    """

    query_updated = Signal()
    best_match_changed = Signal(bool)
    ai_visual_active_changed = Signal(bool)
    stage1_results_ready = Signal(object, object, bool, bool, object)  # (spec, records, visual_ranked, preserve_sel, prev_ids)
    search_progress_changed = Signal(bool, str)  # (in_progress, status_message)

    def __init__(
        self,
        *,
        catalog_repo: CatalogRepository,
        interp_bar: QueryInterpretationBar,
        get_semantic_engine: Any,
        get_semantic_repo: Any,
        get_scope_ids: Any,
        get_group_by: Any = None,
        get_thumb_repo: Any = None,
        smart_enabled: bool = True,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._catalog_repo = catalog_repo
        self._bar = interp_bar
        self._get_semantic_engine = get_semantic_engine
        self._get_semantic_repo = get_semantic_repo
        self._get_scope_ids = get_scope_ids
        self._get_group_by = get_group_by
        self._get_thumb_repo = get_thumb_repo

        self._entity_index: CatalogEntityIndex | None = None
        self._raw_text: str = ""
        self._overrides: dict[str, str] = {}
        self._text_only: bool = not bool(smart_enabled)
        self._best_match: bool = False
        self._user_picked_sort_this_query: bool = False
        min_t, def_t, max_t = get_model_threshold_bounds()
        self._floor_threshold: float = min_t
        self._sensitivity: float = def_t
        self._bar._sensitivity = def_t
        self._parsed: ParsedSearchQuery | None = None

        self._gen: int = 0
        self._stage1_gen: int = 0
        self._stage1_busy: bool = False
        self._stage1_pool = QThreadPool(self)
        self._stage1_pool.setMaxThreadCount(1)
        self._inflight_stage1_runnables: set[QRunnable] = set()
        self._inflight_encode_runnables: set[QRunnable] = set()

        self._encoded_vec: Any = None
        self._encoded_query: str = ""
        self._visual_evaluated: bool = False
        self._visual_busy: bool = False

        # In-memory Stage 2 caches for zero-SQL, zero-CLIP 30 ms slider scrubbing
        self._floor_scored_all: list[tuple[int, float]] | None = None
        self._cache_scope_key: Any = None
        self._cached_stage1_records: list[Any] = []
        self._cached_pool_map: dict[int, Any] = {}
        self._cached_scoped_floor_hits: list[tuple[int, float]] = []
        self._cached_union_grouped: list[Any] | None = None
        self._last_scoped_count: int = 0
        self._ai_hits_capped: bool = False

        self._stage2_timer = QTimer(self)
        self._stage2_timer.setSingleShot(True)
        self._stage2_timer.setInterval(1000)
        self._stage2_timer.timeout.connect(self.trigger_visual_now)

        self._bar.override_changed.connect(self._on_override_changed)
        self._bar.sensitivity_changed.connect(self._on_sensitivity_changed)
        self._last_ai_eligible: bool = False
        self._last_emitted_progress: tuple[bool, str] = (False, "Searching…")

    def is_search_in_progress(self) -> bool:
        """True while Stage 1 SQL or Stage 2 semantic search is pending for the current query."""
        if not self._raw_text.strip() or self._parsed is None:
            return False
        if self._stage1_busy or self._visual_busy:
            return True
        return bool(self._stage2_timer.isActive() and self._is_ai_visual_eligible())

    def searching_status_message(self) -> str:
        """Return a concise status message matching the active search stage."""
        if self._stage1_busy:
            return "Searching…"
        if self._visual_busy or (self._stage2_timer.isActive() and self._is_ai_visual_eligible()):
            return "Searching visually…"
        return "Searching…"

    def _emit_search_progress(self) -> None:
        state = (self.is_search_in_progress(), self.searching_status_message())
        if state != self._last_emitted_progress:
            self._last_emitted_progress = state
            self.search_progress_changed.emit(state[0], state[1])

    def build_smart_album_payload(self) -> tuple[str, dict[str, Any]]:
        """Convert the current parsed query into `(name, rules_dict)` for SmartAlbumDialog."""
        from src.core.smart_search_to_album import parsed_query_to_smart_album_rules

        if self._parsed is None:
            return "Smart Search Album", {"match_mode": "all", "rules": []}
        return parsed_query_to_smart_album_rules(self._parsed, self._parsed.raw_text)

    def invalidate_entity_index(self) -> None:
        self._entity_index = None
        self._cache_scope_key = None

    def _get_entity_index(self) -> CatalogEntityIndex:
        if self._entity_index is None:
            self._entity_index = build_catalog_entity_index(self._catalog_repo)
        return self._entity_index

    def _is_semantic_installed(self) -> bool:
        eng = self._get_semantic_engine()
        rep = self._get_semantic_repo()
        return bool(eng is not None and rep is not None and eng.is_available())

    def current_parsed(self) -> ParsedSearchQuery | None:
        return self._parsed

    def is_best_match(self) -> bool:
        return self._best_match

    def mark_user_picked_sort(self) -> None:
        """Record that user explicitly picked a non-relevance sort for the current query."""
        self._user_picked_sort_this_query = True

    def sync_model_bounds(self) -> None:
        """Refresh calibrated slider bounds & default threshold after model install/reload."""
        eng = self._get_semantic_engine()
        mid = eng.active_model_id() if eng is not None and hasattr(eng, "active_model_id") else get_active_installed_model_id()
        min_t, def_t, _max_t = get_model_threshold_bounds(mid)
        self._floor_threshold = min_t
        self._sensitivity = def_t
        self._bar.sync_sensitivity_bounds(mid)
        self._clear_visual_cache()

    def _is_ai_visual_eligible(self) -> bool:
        if self._parsed is None or self._parsed.text_only or not self._is_semantic_installed():
            return False
        vq = self._parsed.visual_query.strip()
        if len(vq) < 2:
            return False
        if self._overrides.get(vq.lower()) == "literal":
            return False
        return True

    def set_relevance_sort(self, active: bool) -> None:
        new_val = bool(active)
        if self._best_match == new_val:
            return
        self._best_match = new_val
        self.best_match_changed.emit(self._best_match)

    def set_smart_enabled(self, enabled: bool) -> None:
        new_text_only = not bool(enabled)
        if self._text_only == new_text_only:
            return
        self._text_only = new_text_only
        self._stage2_timer.stop()
        self._gen += 1
        self._visual_busy = False
        if self._text_only:
            self._clear_visual_cache()
            if self._best_match:
                self._best_match = False
                self.best_match_changed.emit(False)
        if self._raw_text.strip():
            self._reparse_stage1()
            self.query_updated.emit()
            if self._should_run_stage2():
                self._stage2_timer.start()
                self._sync_bar()
        else:
            self._sync_bar()

    def on_typing(self, raw_text: str) -> None:
        """Immediately cancel in-flight Stage 1/2 work while the user is typing/backspacing."""
        cleaned = str(raw_text or "").strip()
        if cleaned and cleaned == self._raw_text.strip() and self._stage1_busy:
            return
        self._stage1_gen += 1
        self._stage2_timer.stop()
        has_text = bool(cleaned)
        self._stage1_busy = has_text
        if has_text and not self._bar.isHidden():
            self._bar.set_visual_feedback(stage1_busy=True)
        elif not has_text:
            self._stage1_busy = False
            self._emit_ai_eligibility(False)
        self._emit_search_progress()

    def cancel_pending_stage1(self) -> None:
        self._stage1_gen += 1
        self._stage1_busy = False
        self._emit_search_progress()

    def on_search_text_changed(self, raw_text: str) -> None:
        txt = str(raw_text or "")
        # Cancel any pending Stage 2 semantic encoding immediately while typing
        self._stage2_timer.stop()
        if not txt.strip():
            self.reset()
            return
        txt_lower = txt.lower()
        if self._overrides:
            self._overrides = {k: v for k, v in self._overrides.items() if k in txt_lower}
        self._raw_text = txt
        self._user_picked_sort_this_query = False
        self._reparse_stage1()
        if self._should_run_stage2():
            self._stage2_timer.start()
            self._sync_bar()
        else:
            self._clear_visual_cache()
            self._sync_bar()

    def _clear_visual_cache(self) -> None:
        self._encoded_vec = None
        self._encoded_query = ""
        self._floor_scored_all = None
        self._cache_scope_key = None
        self._cached_stage1_records = []
        self._cached_pool_map = {}
        self._cached_scoped_floor_hits = []
        self._cached_union_grouped = None
        self._visual_evaluated = False
        self._visual_busy = False
        self._last_scoped_count = 0
        self._ai_hits_capped = False

    def reset(self) -> None:
        self._stage2_timer.stop()
        self._gen += 1
        self._stage1_gen += 1
        self._stage1_busy = False
        self._raw_text = ""
        self._overrides.clear()
        self._parsed = None
        self._user_picked_sort_this_query = False
        was_best = self._best_match
        self._best_match = False
        self._clear_visual_cache()
        self._bar.set_state(None)
        self._emit_ai_eligibility(False)
        if was_best:
            self.best_match_changed.emit(False)
        self._emit_search_progress()

    def _emit_ai_eligibility(self, eligible: bool) -> None:
        val = bool(eligible)
        if val != self._last_ai_eligible:
            self._last_ai_eligible = val
            self.ai_visual_active_changed.emit(val)
        if not val and self._best_match:
            self._best_match = False
            self.best_match_changed.emit(False)

    def _reparse_stage1(self) -> None:
        self._parsed = parse_hybrid_query(
            self._raw_text,
            entity_index=self._get_entity_index(),
            overrides=self._overrides,
            text_only=self._text_only,
            semantic_available=self._is_semantic_installed(),
        )
        self._cache_scope_key = None
        if self._parsed.visual_query.strip() != self._encoded_query:
            self._clear_visual_cache()
        self._emit_ai_eligibility(self._is_ai_visual_eligible())
        self._sync_bar()

    def _sync_bar(self) -> None:
        eligible = self._is_ai_visual_eligible()
        self._emit_ai_eligibility(eligible)
        pending_vis = bool(self._visual_busy or (eligible and (self._stage2_timer.isActive() or self._stage1_busy)))
        self._bar.set_state(
            self._parsed,
            semantic_installed=self._is_semantic_installed(),
            stage1_busy=self._stage1_busy,
            visual_busy=pending_vis,
            visual_count=self._last_scoped_count,
            visual_capped=self._ai_hits_capped,
            visual_evaluated=self._visual_evaluated,
            visual_eligible=eligible,
        )
        self._emit_search_progress()

    def _should_run_stage2(self) -> bool:
        if self._parsed is None or self._parsed.text_only:
            return False
        vq = self._parsed.visual_query.strip()
        has_neg_vis = bool(getattr(self._parsed, "exclude_visual_queries", ()))
        if (len(vq) < 2 and not has_neg_vis) or not self._is_semantic_installed():
            return False
        if vq and self._overrides.get(vq.lower()) == "literal":
            return False
        return "PYTEST_CURRENT_TEST" not in os.environ

    def trigger_visual_now(self) -> None:
        self._stage2_timer.stop()
        if self._parsed is None or self._parsed.text_only:
            return
        vq = self._parsed.visual_query.strip()
        vis_or = tuple(getattr(self._parsed, "visual_or_groups", ()) or ())
        neg_vis = tuple(getattr(self._parsed, "exclude_visual_queries", ()) or ())
        if (len(vq) < 2 and not neg_vis) or not self._is_semantic_installed():
            return
        if vq and self._overrides.get(vq.lower()) == "literal":
            return
        cache_key = f"{vq}|{vis_or}|{neg_vis}"
        if self._encoded_query == cache_key and self._encoded_vec is not None:
            self._score_floor_vectors()
            self.query_updated.emit()
            return

        self._gen += 1
        gen = self._gen
        self._visual_busy = True
        self._sync_bar()
        cat_path = str(getattr(getattr(self._catalog_repo, "engine", None), "catalog_path", ":memory:") or ":memory:")
        rep = self._get_semantic_repo()
        run_floor_async = bool(cat_path != ":memory:" and rep is not None)
        runnable = _SemanticEncodeRunnable(
            gen,
            vq,
            self._get_semantic_engine(),
            semantic_repo=rep,
            get_scope_ids=self._get_scope_ids,
            run_floor_query=run_floor_async,
            visual_or_groups=vis_or,
            exclude_visual_queries=neg_vis,
        )
        self._inflight_encode_runnables.add(runnable)
        runnable.signals.finished.connect(
            lambda gen, vq_s, vec, fl, ft, _r=runnable: (
                self._inflight_encode_runnables.discard(_r),
                self._on_encode_finished(gen, vq_s, vec, fl, ft),
            ),
            Qt.ConnectionType.QueuedConnection,
        )
        QThreadPool.globalInstance().start(runnable)

    def _on_encode_finished(
        self,
        generation: int,
        vq: str,
        vec: Any,
        floor_scored: Any = None,
        floor_threshold: float = _FLOOR_THRESHOLD,
    ) -> None:
        if generation != self._gen:
            return
        self._visual_busy = False
        if self._parsed is None or self._parsed.text_only or self._parsed.visual_query.strip() != vq:
            self._sync_bar()
            return
        if vec is None:
            self._clear_visual_cache()
            self._sync_bar()
            return
        vis_or = tuple(getattr(self._parsed, "visual_or_groups", ()) or ())
        neg_vis = tuple(getattr(self._parsed, "exclude_visual_queries", ()) or ())
        self._encoded_query = f"{vq}|{vis_or}|{neg_vis}"
        self._encoded_vec = vec
        if floor_scored is not None:
            self._floor_threshold = float(floor_threshold)
            self._floor_scored_all = list(floor_scored)
            self._cache_scope_key = None
            self._visual_evaluated = True
        else:
            self._score_floor_vectors()
        if (
            self._floor_scored_all
            and callable(self._get_group_by)
            and str(self._get_group_by() or "").lower() == "none"
            and not self._user_picked_sort_this_query
            and not self._best_match
        ):
            self.set_relevance_sort(True)
        self.query_updated.emit()

    def _score_floor_vectors(self) -> None:
        eng = self._get_semantic_engine()
        rep = self._get_semantic_repo()
        if eng is None or rep is None or self._encoded_vec is None:
            self._floor_scored_all = None
            self._visual_evaluated = False
            self._ai_hits_capped = False
            return
        mid = eng.active_model_id() if hasattr(eng, "active_model_id") else get_active_installed_model_id()
        min_t, _def_t, _max_t = get_model_threshold_bounds(mid)
        self._floor_threshold = min_t
        scope_ids = self._get_scope_ids()
        self._floor_scored_all = eng.query_by_vector(
            rep,
            self._encoded_vec,
            threshold=self._floor_threshold,
            limit=2000,
            scope_ids=scope_ids,
        )
        self._cache_scope_key = None
        self._visual_evaluated = True

    def _on_override_changed(self, key: str, ov_kind: str) -> None:
        norm_k = key.lower().strip()
        if ov_kind == "smart":
            self._overrides[norm_k] = "smart"
        else:
            self._overrides[norm_k] = ov_kind
        self._reparse_stage1()
        self.query_updated.emit()
        if self._should_run_stage2():
            self._stage2_timer.start()
            self._sync_bar()

    def _on_sensitivity_changed(self, threshold: float) -> None:
        self._sensitivity = float(threshold)
        if self._floor_scored_all is not None and self._parsed is not None and not self._parsed.text_only:
            # Slider scrub uses purely cached in-memory candidates (zero SQL, zero CLIP)
            self.query_updated.emit()
        elif self._should_run_stage2():
            self.trigger_visual_now()

    def can_run_async_stage1(self, base_spec: FilterQuerySpec) -> bool:
        """True when Stage 1 SQL should run off the GUI thread (file-backed DB, not an in-memory slider scrub)."""
        if not self._raw_text.strip() or self._parsed is None:
            return False
        cat_path = str(getattr(getattr(self._catalog_repo, "engine", None), "catalog_path", ":memory:") or ":memory:")
        if cat_path == ":memory:":
            return False
        parsed = self._parsed
        if not parsed.text_only and self._visual_evaluated and self._floor_scored_all is not None:
            scope_key = self._make_scope_key(base_spec)
            if self._cache_scope_key == scope_key:
                return False
        return True

    def _make_scope_key(self, base_spec: FilterQuerySpec) -> Any:
        n_floor = len(self._floor_scored_all) if self._floor_scored_all is not None else -1
        return (
            self._raw_text,
            tuple(sorted(self._overrides.items())),
            self._encoded_query,
            n_floor,
            _dc_replace(base_spec, search_text=""),
        )

    def _attach_screenshot_boost(self, base_spec: FilterQuerySpec) -> FilterQuerySpec:
        """Attach Layer 2 pixel heuristics & Layer 3 split CLIP IDs when docs/screenshots filtering or hiding is active."""
        target = base_spec
        if (
            self._parsed is not None
            and self._parsed.media_type in ("docs_screenshots", "documents", "screenshots")
            and target.media_type != self._parsed.media_type
        ):
            target = _dc_replace(target, media_type=self._parsed.media_type, hide_docs_screenshots=False)
        enriched = attach_doc_screenshot_boost(
            target,
            thumb_repo=self._get_thumb_repo() if callable(self._get_thumb_repo) else None,
            sem_engine=self._get_semantic_engine(),
            sem_repo=self._get_semantic_repo(),
        )
        if enriched is not target:
            updates: dict[str, Any] = {}
            for fld in ("screenshot_pixel_ids", "doc_boost_ids", "screenshot_only_boost_ids", "screenshot_boost_ids"):
                val = getattr(enriched, fld, ())
                if val:
                    updates[fld] = val
            if updates:
                return _dc_replace(base_spec, **updates)
        return base_spec

    def start_async_stage1(
        self,
        base_spec: FilterQuerySpec,
        *,
        preserve_selection: bool = True,
        prev_ids: list[int] | None = None,
    ) -> int:
        """Launch single-thread WAL Stage 1 query guarded by monotonic generation counter."""
        base_spec = self._attach_screenshot_boost(base_spec)
        self._stage1_gen += 1
        gen = self._stage1_gen
        self._stage1_busy = True
        self._sync_bar()
        ctx: dict[str, Any] = {
            "base_spec": base_spec,
            "parsed": self._parsed,
            "raw_text": self._raw_text,
            "overrides": dict(self._overrides),
            "encoded_query": self._encoded_query,
            "visual_evaluated": self._visual_evaluated,
            "floor_scored_all": list(self._floor_scored_all) if self._floor_scored_all is not None else None,
            "sensitivity": self._sensitivity,
            "best_match": self._best_match,
            "scope_key": self._make_scope_key(base_spec),
            "preserve_selection": bool(preserve_selection),
            "prev_ids": tuple(prev_ids) if prev_ids else None,
        }
        runnable = _Stage1QueryRunnable(gen, self._catalog_repo, ctx)
        ctx["_runnable"] = runnable
        self._inflight_stage1_runnables.add(runnable)
        runnable.signals.finished.connect(
            self._on_stage1_finished, Qt.ConnectionType.QueuedConnection
        )
        self._stage1_pool.start(runnable)
        return gen

    def _on_stage1_finished(self, generation: int, context: dict[str, Any], result: Any) -> None:
        runnable = context.pop("_runnable", None)
        if runnable is not None:
            self._inflight_stage1_runnables.discard(runnable)
        if generation != self._stage1_gen:
            return
        self._stage1_busy = False
        if result is None:
            self._sync_bar()
            self.stage1_results_ready.emit(
                context["base_spec"],
                [],
                False,
                bool(context["preserve_selection"]),
                list(context["prev_ids"]) if context["prev_ids"] else None,
            )
            return
        s1_recs, pool_map, scoped_floor, union_grp, final_recs, scoped_cnt, visual_ranked = result
        if context.get("visual_evaluated") and context.get("floor_scored_all") is not None:
            self._cached_stage1_records = s1_recs
            self._cached_pool_map = pool_map
            self._cached_scoped_floor_hits = scoped_floor
            self._cached_union_grouped = union_grp
            self._cache_scope_key = context.get("scope_key")
            self._last_scoped_count = int(scoped_cnt)
            raw_all = context.get("floor_scored_all") or []
            sens = float(context.get("sensitivity", self._sensitivity))
            self._ai_hits_capped = bool(len(raw_all) >= 2000 and raw_all[-1][1] >= sens)
        self._sync_bar()
        self.stage1_results_ready.emit(
            context["base_spec"],
            final_recs,
            bool(visual_ranked),
            bool(context["preserve_selection"]),
            list(context["prev_ids"]) if context["prev_ids"] else None,
        )

    def execute_hybrid_query(
        self,
        base_spec: FilterQuerySpec,
    ) -> tuple[list[Any], bool]:
        """
        Execute Stage 1 SQL/FTS5 + structured search and union scoped Stage 2 CLIP hits
        without ever dropping Stage 1 matches or re-running SQL on slider scrubs.
        Returns `(records, best_match_active)`.
        """
        base_spec = self._attach_screenshot_boost(base_spec)
        if not self._raw_text.strip() or self._parsed is None:
            return self._catalog_repo.query_media_records(base_spec), False

        parsed = self._parsed
        if parsed.text_only or not self._visual_evaluated or self._floor_scored_all is None:
            stage1_spec = merge_parsed_query_into_spec(base_spec, parsed, stage1_text=True)
            return self._catalog_repo.query_media_records(stage1_spec), False

        scope_key = self._make_scope_key(base_spec)
        if self._cache_scope_key != scope_key:
            (
                self._cached_stage1_records,
                self._cached_pool_map,
                self._cached_scoped_floor_hits,
                self._cached_union_grouped,
                _final_recs,
                _cnt,
                _vr,
            ) = _run_hybrid_sql_pipeline(
                self._catalog_repo,
                base_spec,
                parsed,
                visual_evaluated=True,
                floor_scored_all=self._floor_scored_all,
                sensitivity=self._sensitivity,
                best_match=self._best_match,
            )
            self._cache_scope_key = scope_key

        scoped_sem_hits = [
            (mid, sc) for mid, sc in self._cached_scoped_floor_hits if sc >= self._sensitivity
        ]
        self._last_scoped_count = len(scoped_sem_hits)
        raw_all = self._floor_scored_all or []
        self._ai_hits_capped = bool(len(raw_all) >= 2000 and raw_all[-1][1] >= self._sensitivity)
        self._sync_bar()

        if not scoped_sem_hits:
            return list(self._cached_stage1_records), False

        fts_ids = [int(r.id) for r in self._cached_stage1_records]
        if self._best_match:
            fused_ids = fuse_semantic_and_fts_scores(fts_ids, scoped_sem_hits)
            rec_by_id = {int(r.id): r for r in self._cached_stage1_records}
            rec_by_id.update(self._cached_pool_map)
            return [rec_by_id[mid] for mid in fused_ids if mid in rec_by_id], True

        # Preserve Group by & union Stage 1 ∪ Scoped CLIP purely from the cached grouped list
        allowed_ids = set(fts_ids) | {mid for mid, _sc in scoped_sem_hits}
        union_grouped = [r for r in (self._cached_union_grouped or ()) if int(r.id) in allowed_ids]
        return union_grouped, False
