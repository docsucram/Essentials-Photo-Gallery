"""Lightweight helpers for MainWindow navigation dirty-tracking, watcher scope checks, and non-blocking monitor polls."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal


def watcher_delta_affects_current_scope(
    win: Any,
    folders: list[str],
    *,
    modify_only: bool = False,
) -> bool:
    """Returns False when a folder-watcher delta cannot affect the user's currently visible scope."""
    if not folders:
        return True
    norm_changed = [os.path.normcase(os.path.normpath(f)) for f in folders if f]
    if not norm_changed:
        return True
    dock = getattr(win, "left_nav_dock", None)
    state = dock.current_filter_state() if (dock is not None and hasattr(dock, "current_filter_state")) else {}
    fids = list(state.get("folder_ids") or ())
    if not fids and state.get("folder_id") is not None:
        fids = [int(state["folder_id"])]
    if fids:
        inc_sub = bool(state.get("include_subfolders", True))
        f_items = getattr(win.left_nav_dock, "_folder_items", {}) or {}
        active_paths = [
            os.path.normcase(os.path.normpath(str(f_items[fid].toolTip(0) or "")))
            for fid in fids
            if fid in f_items and f_items[fid].toolTip(0)
        ]
        if active_paths:
            sep = os.sep
            return any(
                cp == ap or (inc_sub and (cp.startswith(ap + sep) or ap.startswith(cp + sep)))
                for cp in norm_changed
                for ap in active_paths
            )
    if state.get("person_ids") and modify_only:
        cur_dirs = {
            os.path.normcase(os.path.normpath(r.folder_path))
            for r in getattr(win.catalog_model, "_records", ())
            if getattr(r, "folder_path", "")
        }
        return any(cp in cur_dirs for cp in norm_changed)
    return True


def mark_nav_dirty(win: Any, sections: set[str] | None = None) -> None:
    """Marks specific navigation sections (or 'all') as needing refresh on next dock restore."""
    dirty = getattr(win, "_nav_dirty_sections", None)
    if dirty is None:
        dirty = set()
        win._nav_dirty_sections = dirty
    if sections is None:
        dirty.add("all")
        win._deferred_nav_refresh_pending = True
    else:
        dirty.update(sections)
    if sections is None or "dates" in sections:
        tv = getattr(win, "_timeline_view", None)
        if tv is not None:
            tv.mark_dirty()


def flush_nav_dirty_if_needed(win: Any) -> bool:
    """Flushes only dirty navigation sections; returns False immediately if clean (0 ms pure view switches)."""
    dirty = getattr(win, "_nav_dirty_sections", None)
    legacy = bool(getattr(win, "_deferred_nav_refresh_pending", False))
    if not dirty and not legacy:
        return False
    sec_set = set(dirty) if dirty else {"all"}
    if (
        sec_set == {"people"}
        and getattr(win, "_face_worker", None) is not None
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        return False
    if dirty is not None:
        dirty.clear()
    win._deferred_nav_refresh_pending = False
    if "all" in sec_set:
        win.refresh_navigation_and_autocomplete()
    elif sec_set == {"people"}:
        win.refresh_people_navigation_and_autocomplete()
    else:
        win.refresh_navigation_and_autocomplete(sec_set)
    return True


class _DirtyCountSig(QObject):
    ready = Signal(int)


class _DirtyCountWorker(QRunnable):
    def __init__(self, repo: Any, sig: _DirtyCountSig) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._repo = repo
        self._sig = sig

    def run(self) -> None:
        try:
            cnt = int(self._repo.count_dirty_media())
        except Exception:
            cnt = 0
        finally:
            if threading.current_thread() is not threading.main_thread():
                eng = getattr(self._repo, "engine", None)
                if eng is not None and hasattr(eng, "close_thread_connections"):
                    try:
                        eng.close_thread_connections()
                    except Exception:
                        pass
        try:
            self._sig.ready.emit(cnt)
        except RuntimeError:
            pass


def get_cached_dirty_media_count(
    win: Any,
    *,
    refresh_dirty: bool = False,
    ttl_seconds: float = 10.0,
) -> int:
    """
    Returns cached count_dirty_media() with a TTL and non-blocking background refresh
    so _update_worker_monitor() never stalls the GUI thread under SQLite WAL contention.
    """
    now = time.monotonic()
    cached = getattr(win, "_cached_dirty_media_count", None)
    last_ts = float(getattr(win, "_cached_dirty_media_ts", 0.0) or 0.0)
    is_flushing = bool(getattr(getattr(win, "xmp_daemon", None), "_is_flushing", False))

    if cached is not None and not refresh_dirty and (now - last_ts) < ttl_seconds:
        return int(cached)
    if is_flushing:
        return int(cached or 0)

    if refresh_dirty or "PYTEST_CURRENT_TEST" in os.environ:
        try:
            val = int(win.catalog_repo.count_dirty_media())
        except Exception:
            val = 0
        win._cached_dirty_media_count = val
        win._cached_dirty_media_ts = now
        return val

    # Production periodic poll: schedule async off-thread refresh and return cached count immediately
    if not getattr(win, "_dirty_count_inflight", False):
        win._dirty_count_inflight = True
        sig = _DirtyCountSig(win)
        worker = _DirtyCountWorker(win.catalog_repo, sig)
        inflight = getattr(win, "_dirty_count_workers", None)
        if inflight is None:
            inflight = set()
            win._dirty_count_workers = inflight
        inflight.add(worker)

        def _on_ready(cnt: int, _w: Any = worker, _s: Any = sig) -> None:
            win._dirty_count_inflight = False
            inflight.discard(_w)
            _s.deleteLater()
            win._cached_dirty_media_count = int(cnt)
            win._cached_dirty_media_ts = time.monotonic()

        sig.ready.connect(_on_ready, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(worker)
    return int(cached or 0)


class _DbStatsSig(QObject):
    ready = Signal(int, str)


class _DbStatsWorker(QRunnable):
    def __init__(self, engine: Any, c_path: Any, t_path: Any, gen: int, sig: _DbStatsSig) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._engine = engine
        self._c_path = c_path
        self._t_path = t_path
        self._gen = gen
        self._sig = sig

    def run(self) -> None:
        try:
            sem_path = self._c_path.parent / "semantic_vectors.db"
            cat_mb = self._c_path.stat().st_size / (1024 * 1024) if self._c_path.exists() else 0.0
            thumb_mb = self._t_path.stat().st_size / (1024 * 1024) if self._t_path.exists() else 0.0
            sem_txt = (
                f"  •  semantic_vectors.db ({sem_path.stat().st_size / (1024 * 1024):.1f} MB)"
                if sem_path.is_file()
                else ""
            )
            conn = self._engine.catalog_conn()
            from src.db.repository import CatalogRepository

            media_cnt = int(conn.execute("SELECT COUNT(*) FROM media;").fetchone()[0])
            folder_cnt = int(conn.execute("SELECT COUNT(*) FROM folders;").fetchone()[0])
            people_cnt = int(conn.execute("SELECT COUNT(*) FROM people;").fetchone()[0])
            dirty_cnt = int(CatalogRepository(self._engine).count_dirty_media())
            text = (
                f"Indexed Media: {media_cnt:,} items across {folder_cnt:,} folders  •  "
                f"People: {people_cnt:,}  •  Pending file writes: {dirty_cnt:,}\n"
                f"Storage: catalog.db ({cat_mb:.1f} MB)  •  thumbnails.db ({thumb_mb:.1f} MB){sem_txt}"
            )
        except Exception:
            text = "Database statistics ready."
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self._engine.close_thread_connections()
                except Exception:
                    pass
        try:
            self._sig.ready.emit(self._gen, text)
        except RuntimeError:
            pass


def start_async_db_stats_refresh(dialog: Any) -> None:
    """Runs AppSettingsDialog database stats COUNT(*) queries off the GUI thread."""
    from pathlib import Path
    from PySide6.QtCore import QTimer

    cat_path = Path(dialog.engine.catalog_path)
    thumb_path = Path(dialog.engine.thumbnails_path)
    if hasattr(dialog, "txt_db_location"):
        dialog.txt_db_location.setText(str(cat_path.parent))
        QTimer.singleShot(0, lambda: dialog.txt_db_location.setCursorPosition(0))
    dialog.lbl_db_stats.setText("Calculating database statistics...")
    gen = int(getattr(dialog, "_db_stats_gen", 0)) + 1
    dialog._db_stats_gen = gen

    sig = _DbStatsSig(dialog)
    worker = _DbStatsWorker(dialog.engine, cat_path, thumb_path, gen, sig)
    inflight = getattr(dialog, "_db_stats_workers", None)
    if inflight is None:
        inflight = set()
        dialog._db_stats_workers = inflight
    inflight.add(worker)

    def _on_ready(g: int, txt: str, _w: Any = worker, _s: Any = sig) -> None:
        inflight.discard(_w)
        _s.deleteLater()
        if g == getattr(dialog, "_db_stats_gen", -1) and hasattr(dialog, "lbl_db_stats"):
            dialog.lbl_db_stats.setText(txt)

    sig.ready.connect(_on_ready)
    QThreadPool.globalInstance().start(worker)


def clear_filters_for_people_directory(win: Any) -> None:
    """Clears active folder/album/date/place/tag/search filters silently before entering People Directory."""
    win._active_map_media_ids = None
    win._active_bbox = None
    win._active_map_location_label = None
    win._active_special_people_filter = None
    win._active_similar_order = None
    if hasattr(win, "_active_similar_scores"):
        win._active_similar_scores = {}
    if hasattr(win, "_active_similar_source_id"):
        win._active_similar_source_id = None
    dock = getattr(win, "left_nav_dock", None)
    if dock is not None and hasattr(dock, "clear_all_filters"):
        try:
            dock.clear_all_filters(emit_signal=False, select_all_default=False)
        except TypeError:
            dock.clear_all_filters(emit_signal=False)
        if hasattr(dock, "select_people_root"):
            dock.select_people_root()
    if hasattr(win, "_search_query"):
        win._search_query = ""
    sb = getattr(win, "scope_bar", None)
    if sb is not None:
        if hasattr(sb, "txt_search"):
            sb.txt_search.blockSignals(True)
            sb.txt_search.clear()
            sb.txt_search.blockSignals(False)
        if hasattr(sb, "update_active_filter_chips") and hasattr(win, "repo"):
            sb.update_active_filter_chips({}, win.repo)


def handle_hierarchical_escape(win: Any) -> bool:
    """Steps strictly upward through the UI view hierarchy on Esc without browser-history loops.

    Returns True if Esc was consumed, False if the active sub-mode should handle it or nothing applied.
    """
    cur = win.central_stack.currentWidget()

    mv = getattr(win, "_media_viewer", None)
    if mv is not None and cur == mv:
        if getattr(mv, "is_crop_mode", False):
            mv.set_crop_mode(False)
        elif getattr(mv, "is_markup_mode", False):
            return False
        elif getattr(mv, "is_retouch_mode", False) or getattr(mv, "is_red_eye_mode", False):
            mv._close_spot_fix_toolbar()
        else:
            win.show_grid_view()
        return True

    bpv = getattr(win, "_batch_people_view", None)
    if bpv is not None and cur == bpv:
        win.close_batch_people_view()
        return True

    for attr in ("_compare_view", "_duplicate_finder_view", "_albums_view", "_map_view"):
        sub = getattr(win, attr, None)
        if sub is not None and cur == sub:
            keep_view = (
                attr in ("_albums_view", "_map_view")
                and hasattr(win, "ribbon")
                and hasattr(win.ribbon, "tab_widget")
                and hasattr(win.ribbon, "tab_view")
                and win.ribbon.tab_widget.currentWidget() == win.ribbon.tab_view
            )
            win.show_grid_view(preserve_view_tab=keep_view)
            return True

    cgv = getattr(win, "_category_grid_view", None)
    if cgv is not None and cur == cgv:
        if cgv.step_up():
            return True
        keep_view = (
            hasattr(win, "ribbon")
            and hasattr(win.ribbon, "tab_widget")
            and hasattr(win.ribbon, "tab_view")
            and win.ribbon.tab_widget.currentWidget() == win.ribbon.tab_view
        )
        win.show_grid_view(preserve_view_tab=keep_view)
        return True

    pdv = getattr(win, "_people_directory_view", None)
    if pdv is not None and cur == pdv:
        keep_view = (
            hasattr(win, "ribbon")
            and hasattr(win.ribbon, "tab_widget")
            and hasattr(win.ribbon, "tab_view")
            and win.ribbon.tab_widget.currentWidget() == win.ribbon.tab_view
        )
        win.show_grid_view(preserve_view_tab=keep_view)
        win.rebuild_and_run_query()
        return True

    if cur == win.grid_view:
        if getattr(win, "_active_similar_order", None) is not None:
            win._on_clear_location_filter()
            return True
        if getattr(win, "_active_map_media_ids", None) is not None or getattr(win, "_active_bbox", None) is not None:
            win._active_map_media_ids = None
            win._active_bbox = None
            win._active_map_location_label = None
            win.show_map_view()
            return True
        if hasattr(win, "person_header_bar") and win.person_header_bar.isVisible():
            win.open_people_directory_view()
            return True

    sb = getattr(win, "scope_bar", None)
    if sb is not None and sb.isVisible() and not sb.is_pinned():
        win.hide_search_scope_bar()
        return True

    if win.isFullScreen():
        win.showNormal()
        return True

    return False


def ensure_timeline_history_wired(win: Any, tv: Any) -> None:
    """Connects TimelineView.timeline_state_changed to MainWindow history once."""
    if tv is None or getattr(tv, "_timeline_history_wired", False):
        return
    tv._timeline_history_wired = True
    tv.timeline_state_changed.connect(lambda yr: on_timeline_state_changed(win, yr))


def on_timeline_state_changed(win: Any, year: int | None) -> None:
    """Records Years <-> Months transitions onto MainWindow's Back/Forward history."""
    if getattr(win, "_is_navigating_history", False):
        return
    win._push_nav_state({"view": "timeline", "timeline_year": int(year) if year is not None else None})


def open_timeline_view_with_history(win: Any, open_fn: Any = None) -> Any:
    """Opens TimelineView via open_fn and ensures history signals are wired."""
    v = open_fn(win) if open_fn is not None else getattr(win, "_timeline_view", None)
    ensure_timeline_history_wired(win, v)
    return v


def apply_timeline_nav_state(win: Any, state: dict[str, Any], ensure_fn: Any = None) -> Any:
    """Restores a Timeline Years or Year-Months entry during Back/Forward navigation."""
    v = ensure_fn(win) if ensure_fn is not None else getattr(win, "_timeline_view", None)
    if v is None:
        return None
    ensure_timeline_history_wired(win, v)
    win._restore_docks_after_batch_people()
    win._active_map_media_ids = None
    win.grid_view.set_person_header(None)
    win.card_delegate.set_face_crop_person_id(None)
    win.central_stack.setCurrentWidget(v)
    from src.ui.batch_people_zoom_helpers import enter_timeline_zoom

    enter_timeline_zoom(win)
    yr = state.get("timeline_year", state.get("year"))
    v.set_timeline_state(int(yr) if yr is not None else None, emit_state=False)
    win.scope_bar.set_scope_label("Timeline")
    win.ribbon.set_scope_label("Timeline")
    win._update_status_counts()
    if hasattr(win, "_sync_window_title_for_current_view"):
        win._sync_window_title_for_current_view()
    win._update_nav_buttons()
    return v


def on_category_grid_state_changed(win: Any, state: dict[str, Any]) -> None:
    """Records CategoryGridView mode/drill-down transitions onto Back/Forward history."""
    if getattr(win, "_is_navigating_history", False):
        return
    win._push_nav_state({"view": "category_grid", "category_state": dict(state)})


def apply_category_grid_nav_state(win: Any, state: dict[str, Any], ensure_fn: Any = None) -> Any:
    """Restores a CategoryGridView entry during Back/Forward navigation."""
    v = ensure_fn(win) if ensure_fn is not None else getattr(win, "_category_grid_view", None)
    if v is None:
        return None
    win._restore_docks_after_batch_people()
    win._active_map_media_ids = None
    win.grid_view.set_person_header(None)
    win.card_delegate.set_face_crop_person_id(None)
    win.central_stack.setCurrentWidget(v)
    from src.ui.batch_people_zoom_helpers import enter_category_grid_zoom

    enter_category_grid_zoom(win)
    cstate = dict(state.get("category_state") or {"mode": "places"})
    v.set_view_state(cstate, emit_state=False)
    labels = {"places": "Places", "cameras": "Cameras", "subjects": "Subjects"}
    lbl = labels.get(str(cstate.get("mode") or "places"), "Browse")
    win.scope_bar.set_scope_label(lbl)
    win.ribbon.set_scope_label(lbl)
    win._update_status_counts()
    if hasattr(win, "_sync_window_title_for_current_view"):
        win._sync_window_title_for_current_view()
    win._update_nav_buttons()
    return v


def sync_map_scope_from_nav(win: Any) -> None:
    """Updates WorldMapView scope and Map ribbon toggle from the active Left Nav filter."""
    mv = getattr(win, "_map_view", None)
    if mv is None:
        return
    has_scope = bool(win._has_active_grid_scope_filter())
    win._map_scope_override = None
    if not has_scope:
        if hasattr(win, "ribbon") and hasattr(win.ribbon, "set_map_scope_ui"):
            win.ribbon.set_map_scope_ui(False, 0)
        mv.set_scope_media_ids(None, fit=True)
    else:
        matching_ids = win._get_current_view_scope_ids()
        if hasattr(win, "ribbon") and hasattr(win.ribbon, "set_map_scope_ui"):
            win.ribbon.set_map_scope_ui(True, len(matching_ids))
        mv.set_scope_media_ids(matching_ids, fit=True)



