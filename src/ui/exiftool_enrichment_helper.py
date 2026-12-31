"""
150 ms debounced off-thread ExifTool enthusiast metadata enrichment helper.

Keeps rapid Left/Right arrowing at zero ExifTool cost by cancelling pending
timers via a monotonic generation token before waking the lazy `-stay_open`
daemon.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository
from src.utils.paths import is_cloud_only_stat


def _exiftool_api():
    from src.core.exiftool_service import (
        ExifToolService,
        get_exiftool_service,
        update_exiftool_enrichment_db,
    )

    return ExifToolService, get_exiftool_service, update_exiftool_enrichment_db

_VIDEO_ENRICH_EXTS = frozenset({".mp4", ".mov", ".m4v"})
_BACKFILL_SKIP_EXTS = frozenset({".png", ".bmp", ".gif"})
_AUTO_RAW_ENRICH_EXTS = frozenset({".raf", ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".pef"})
_ALL_RAW_EXTS = _AUTO_RAW_ENRICH_EXTS | frozenset({".srw", ".3fr", ".iiq", ".kdc", ".mrw", ".nrw", ".sr2", ".srf", ".x3f", ".crw", ".ori", ".rwl", ".gpr"})


class _ReleaseWorkerReceiver(QObject):
    """GUI-thread QObject receiver releasing a completed QRunnable from MainWindow."""

    def __init__(self, mw: Any, worker: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mw = mw
        self._worker = worker

    @Slot()
    def release(self) -> None:
        if hasattr(self._mw, "_release_pool_worker"):
            self._mw._release_pool_worker(self._worker)
        self.deleteLater()


def _make_release_worker_slot(mw: Any, worker: Any):
    receiver = _ReleaseWorkerReceiver(mw, worker, parent=mw if isinstance(mw, QObject) else None)
    worker._release_receiver = receiver
    return receiver.release


class _BackfillProgressReceiver(QObject):
    """GUI-thread QObject receiver refreshing selected photo info during ExifTool backfill."""

    def __init__(self, mw: Any, parent: QObject | None = None) -> None:
        super().__init__(parent if isinstance(parent, QObject) else None)
        self._mw = mw

    @Slot(int, int, int)
    def on_progress(self, _d: int, _t: int, mid: int) -> None:
        _refresh_selected_info_if_matches(self._mw, mid)


class _EnrichSignals(QObject):
    ready = Signal(int, int, dict)  # generation, media_id, enriched_dict
    finished = Signal()


class _ExifToolEnrichWorker(QRunnable):
    """Single-item background worker that reads enthusiast tags and caches them in SQLite."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        media_id: int,
        filepath: Path,
        generation: int,
        is_current_fn: Any,
        *,
        is_video: bool = False,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.media_id = int(media_id)
        self.filepath = Path(filepath)
        self.generation = int(generation)
        self._is_current_fn = is_current_fn
        self.is_video = bool(is_video)
        self.signals = _EnrichSignals()

    @Slot()
    def run(self) -> None:
        try:
            if not self._is_current_fn(self.generation):
                return
            _, get_exiftool_service, update_exiftool_enrichment_db = _exiftool_api()
            svc = get_exiftool_service()
            if self.is_video:
                vmeta = svc.read_video_metadata(self.filepath)
                if not self._is_current_fn(self.generation) or vmeta is None:
                    return
                loc_fields: dict[str, Any] = {}
                lat, lon = vmeta.get("lat"), vmeta.get("lon")
                if lat is not None and lon is not None:
                    try:
                        from src.core.geotag_resolver import reverse_geocode

                        rev = reverse_geocode(float(lat), float(lon))
                        if rev:
                            loc_fields["location_name"] = rev.get("formatted_address") or rev.get("city")
                            loc_fields["location_country"] = rev.get("country")
                            loc_fields["location_state"] = rev.get("state")
                            loc_fields["location_city"] = rev.get("city")
                    except Exception:
                        pass
                update_exiftool_enrichment_db(
                    self.engine,
                    self.media_id,
                    date_taken=vmeta.get("date_taken"),
                    lat=lat,
                    lon=lon,
                    camera_make=vmeta.get("camera_make"),
                    camera_model=vmeta.get("camera_model"),
                    **loc_fields,
                )
                self.signals.ready.emit(self.generation, self.media_id, {**vmeta, **loc_fields})
            else:
                summary = svc.read_enthusiast_summary(self.filepath)
                if not self._is_current_fn(self.generation):
                    return
                if summary is not None:
                    update_exiftool_enrichment_db(
                        self.engine,
                        self.media_id,
                        lens_model=summary.get("lens_model"),
                        focal_length_35mm=summary.get("focal_length_35mm"),
                        film_mode=summary.get("film_mode"),
                        shutter_count=summary.get("shutter_count"),
                    )
                    self.signals.ready.emit(self.generation, self.media_id, summary)
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


def cancel_exiftool_enrichment(mw: Any) -> None:
    """Invalidate any pending 150 ms timer or in-flight ExifTool enrichment."""
    mw._exiftool_enrich_gen = getattr(mw, "_exiftool_enrich_gen", 0) + 1
    timer = getattr(mw, "_exiftool_enrich_timer", None)
    if timer is not None and timer.isActive():
        timer.stop()


def schedule_exiftool_enrichment(
    mw: Any,
    media_id: int | None,
    summary: dict[str, Any] | None = None,
) -> None:
    """
    Schedule 150 ms debounced off-thread ExifTool enrichment for a single photo.
    Cancels immediately for empty/multi selections, videos, already-enriched rows,
    or when ExifTool is not installed.
    """
    cancel_exiftool_enrichment(mw)
    if media_id is None:
        return
    ExifToolService, _, _ = _exiftool_api()
    if not ExifToolService.is_available():
        return
    if getattr(mw, "_is_shutting_down", False):
        return

    if summary is None:
        try:
            summary = mw.catalog_repo.get_media_detail(int(media_id))
        except Exception:
            return

    is_vid = bool(summary.get("is_video")) if summary else False
    if not summary:
        return
    if int(summary.get("exiftool_enriched") or 0) != 0:
        return
    folder_path = summary.get("folder_path")
    filename = summary.get("filename")
    if not folder_path or not filename:
        return

    filepath = Path(str(folder_path)) / str(filename)
    if is_vid and filepath.suffix.lower() not in _VIDEO_ENRICH_EXTS:
        return
    gen = getattr(mw, "_exiftool_enrich_gen", 0)

    timer = getattr(mw, "_exiftool_enrich_timer", None)
    if timer is None:
        timer = QTimer(mw)
        timer.setSingleShot(True)
        timer.setInterval(150)
        mw._exiftool_enrich_timer = timer
    else:
        try:
            timer.timeout.disconnect()
        except Exception:
            pass

    def _on_timeout(mid: int = int(media_id), fp: Path = filepath, g: int = gen) -> None:
        if g != getattr(mw, "_exiftool_enrich_gen", 0) or getattr(mw, "_is_shutting_down", False):
            return
        pool = getattr(mw, "_exiftool_pool", None)
        if pool is None:
            pool = QThreadPool(mw)
            pool.setMaxThreadCount(1)
            mw._exiftool_pool = pool

        worker = _ExifToolEnrichWorker(
            mw.engine,
            mid,
            fp,
            g,
            lambda expected_gen: expected_gen == getattr(mw, "_exiftool_enrich_gen", 0),
            is_video=is_vid,
        )
        if hasattr(mw, "_retain_pool_worker"):
            mw._retain_pool_worker(worker)

        def _on_ready(rg: int, rmid: int, enriched: dict[str, Any]) -> None:
            if rg != getattr(mw, "_exiftool_enrich_gen", 0) or getattr(mw, "_is_shutting_down", False):
                return
            dock = getattr(mw, "right_tag_dock", None)
            if dock is not None and hasattr(dock, "update_enthusiast_fields"):
                dock.update_enthusiast_fields(rmid, enriched)
            if (enriched.get("lens_model") or enriched.get("film_mode")) and getattr(mw, "_hybrid_search", None) is not None:
                mw._hybrid_search.invalidate_entity_index()
            if enriched.get("film_mode") and getattr(mw, "catalog_repo", None) is not None and hasattr(mw.catalog_repo, "invalidate_film_mode_cache"):
                mw.catalog_repo.invalidate_film_mode_cache()

        worker.signals.ready.connect(_on_ready)
        if hasattr(mw, "_release_pool_worker"):
            worker.signals.finished.connect(
                _make_release_worker_slot(mw, worker),
                Qt.ConnectionType.QueuedConnection,
            )
        pool.start(worker)

    timer.timeout.connect(_on_timeout)
    timer.start(150)


def shutdown_exiftool_enrichment(mw: Any) -> None:
    """Wait for the ExifTool enrichment pool and shut down the `-stay_open` daemon."""
    stop_library_exiftool_backfill(mw)
    cancel_new_import_exiftool_enrichment(mw)
    et_pool = getattr(mw, "_exiftool_pool", None)
    if et_pool is not None:
        et_pool.clear()
        et_pool.waitForDone(1000)
    if "src.core.exiftool_service" in sys.modules:
        try:
            _, get_exiftool_service, _ = _exiftool_api()
            get_exiftool_service().shutdown()
        except Exception:
            pass


class _LibraryBackfillSignals(QObject):
    progress = Signal(int, int, int)  # done, total, last_media_id
    finished = Signal(int, bool)  # enriched_count, cancelled


class LibraryExifToolBackfillWorker(QRunnable):
    """
    Low-priority cancellable worker that enriches `exiftool_enriched = 0`
    local/online media across the library (or newly imported RAWs & videos),
    committing in batches of 20 with brief yields and Pause Background Tasks support.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        folder_id: int | None = None,
        cancel_event: threading.Event | None = None,
        *,
        new_imports_only: bool = False,
        is_paused_cb: Any = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.folder_id = int(folder_id) if folder_id is not None else None
        self.cancel_event = cancel_event or threading.Event()
        self.new_imports_only = bool(new_imports_only)
        self.is_paused_cb = is_paused_cb
        self.signals = _LibraryBackfillSignals()

    def _wait_if_paused(self) -> bool:
        while callable(self.is_paused_cb) and self.is_paused_cb():
            if self.cancel_event.is_set():
                return False
            time.sleep(0.2)
        return not self.cancel_event.is_set()

    @Slot()
    def run(self) -> None:
        enriched = 0
        try:
            ExifToolService, get_exiftool_service, update_exiftool_enrichment_db = _exiftool_api()
            if not ExifToolService.is_available():
                return
            conn = self.engine.catalog_conn()
            folder_clause = "AND m.folder_id = ?" if self.folder_id is not None else ""
            params: tuple[Any, ...] = (self.folder_id,) if self.folder_id is not None else ()

            if self.new_imports_only:
                auto_exts_sql = ",".join(f"'{e.lstrip('.')}'" for e in sorted(_AUTO_RAW_ENRICH_EXTS | _VIDEO_ENRICH_EXTS))
                scope_sql = f"AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN ({auto_exts_sql})"
            else:
                raw_exts_sql = ",".join(f"'{e.lstrip('.')}'" for e in sorted(_ALL_RAW_EXTS))
                scope_sql = (
                    f"AND (COALESCE(m.is_video, 0) = 1 "
                    f"OR LOWER(LTRIM(COALESCE(m.ext, ''), '.')) IN ({raw_exts_sql}) "
                    f"OR (m.camera_model IS NOT NULL AND TRIM(m.camera_model) != ''))"
                )

            rows = conn.execute(
                f"""
                SELECT m.id, m.filename, m.ext, m.is_video, f.path AS folder_path
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE COALESCE(m.is_missing, 0) = 0
                  AND COALESCE(f.volume_offline, 0) = 0
                  AND COALESCE(m.exiftool_enriched, 0) = 0
                  AND LOWER(LTRIM(COALESCE(m.ext, ''), '.')) NOT IN ('png', 'bmp', 'gif')
                  {folder_clause}
                  {scope_sql}
                ORDER BY m.id DESC;
                """,
                params,
            ).fetchall()

            candidates = []
            for r in rows:
                suffix = Path(str(r["filename"])).suffix.lower()
                if suffix in _BACKFILL_SKIP_EXTS:
                    continue
                if bool(r["is_video"]) and suffix not in _VIDEO_ENRICH_EXTS:
                    continue
                fp = Path(str(r["folder_path"])) / str(r["filename"])
                try:
                    st = os.stat(fp, follow_symlinks=False)
                except OSError:
                    continue
                if is_cloud_only_stat(st) or not fp.is_file():
                    continue
                candidates.append((int(r["id"]), fp, bool(r["is_video"])))

            total = len(candidates)
            svc = get_exiftool_service()
            for idx, (mid, fp, is_vid) in enumerate(candidates, start=1):
                if not self._wait_if_paused():
                    break
                if is_vid:
                    vmeta = svc.read_video_metadata(fp)
                    if vmeta is not None:
                        loc_fields: dict[str, Any] = {}
                        lat, lon = vmeta.get("lat"), vmeta.get("lon")
                        if lat is not None and lon is not None:
                            try:
                                from src.core.geotag_resolver import reverse_geocode

                                rev = reverse_geocode(float(lat), float(lon))
                                if rev:
                                    loc_fields["location_name"] = rev.get("formatted_address") or rev.get("city")
                                    loc_fields["location_country"] = rev.get("country")
                                    loc_fields["location_state"] = rev.get("state")
                                    loc_fields["location_city"] = rev.get("city")
                            except Exception:
                                pass
                        update_exiftool_enrichment_db(
                            self.engine,
                            mid,
                            date_taken=vmeta.get("date_taken"),
                            lat=lat,
                            lon=lon,
                            camera_make=vmeta.get("camera_make"),
                            camera_model=vmeta.get("camera_model"),
                            **loc_fields,
                        )
                        enriched += 1
                else:
                    summary = svc.read_enthusiast_summary(fp)
                    if summary is not None:
                        update_exiftool_enrichment_db(
                            self.engine,
                            mid,
                            lens_model=summary.get("lens_model"),
                            focal_length_35mm=summary.get("focal_length_35mm"),
                            film_mode=summary.get("film_mode"),
                            shutter_count=summary.get("shutter_count"),
                        )
                        enriched += 1
                if idx % 20 == 0 or idx == total:
                    try:
                        self.signals.progress.emit(idx, total, mid)
                    except RuntimeError:
                        pass
                    time.sleep(0.025)
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit(enriched, self.cancel_event.is_set())
            except RuntimeError:
                pass


def _get_exiftool_pool(mw: Any) -> QThreadPool:
    pool = getattr(mw, "_exiftool_pool", None)
    if pool is None:
        pool = QThreadPool(mw)
        pool.setMaxThreadCount(1)
        mw._exiftool_pool = pool
    return pool


def _refresh_selected_info_if_matches(mw: Any, mid: int) -> None:
    sel = getattr(mw, "_selected_ids", [])
    if sel == [mid] and hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
        try:
            summary = mw.catalog_repo.get_selection_summary([mid])
            mw.right_tag_dock.bind_selection([mid], summary)
        except Exception:
            pass


def cancel_new_import_exiftool_enrichment(mw: Any) -> None:
    ev = getattr(mw, "_exiftool_new_import_cancel", None)
    if ev is not None:
        ev.set()


def enqueue_new_media_exiftool_enrichment(mw: Any) -> None:
    """Quietly enrich newly imported un-enriched RAWs & videos off the GUI thread."""
    if getattr(mw, "_is_shutting_down", False):
        return
    ExifToolService, _, _ = _exiftool_api()
    if not ExifToolService.is_available():
        return
    if getattr(mw, "_exiftool_new_import_active", False):
        return
    ev = threading.Event()
    mw._exiftool_new_import_cancel = ev
    mw._exiftool_new_import_active = True

    worker = LibraryExifToolBackfillWorker(
        mw.engine,
        folder_id=None,
        cancel_event=ev,
        new_imports_only=True,
        is_paused_cb=lambda: bool(getattr(mw, "_workers_paused", False)),
    )
    if hasattr(mw, "_retain_pool_worker"):
        mw._retain_pool_worker(worker)

    _prog_receiver = _BackfillProgressReceiver(mw, parent=mw)
    worker.signals.progress.connect(_prog_receiver.on_progress, Qt.ConnectionType.QueuedConnection)

    def _on_done(count: int, _cancelled: bool) -> None:
        mw._exiftool_new_import_active = False
        if count > 0 and getattr(mw, "_hybrid_search", None) is not None:
            mw._hybrid_search.invalidate_entity_index()
        if count > 0 and getattr(mw, "catalog_repo", None) is not None and hasattr(mw.catalog_repo, "invalidate_film_mode_cache"):
            mw.catalog_repo.invalidate_film_mode_cache()
        if hasattr(mw, "_release_pool_worker"):
            mw._release_pool_worker(worker)

    worker.signals.finished.connect(_on_done)
    _get_exiftool_pool(mw).start(worker)


def is_library_exiftool_backfill_running(mw: Any) -> bool:
    return bool(getattr(mw, "_exiftool_lib_backfill_active", False))


def get_library_exiftool_backfill_status(mw: Any) -> str:
    return str(getattr(mw, "_exiftool_lib_backfill_status", "") or "")


def stop_library_exiftool_backfill(mw: Any) -> None:
    ev = getattr(mw, "_exiftool_backfill_cancel", None)
    if ev is not None:
        ev.set()


def start_library_exiftool_backfill(
    mw: Any,
    *,
    on_progress: Any = None,
    on_finished: Any = None,
) -> None:
    if getattr(mw, "_is_shutting_down", False):
        return
    ExifToolService, _, _ = _exiftool_api()
    if not ExifToolService.is_available():
        return
    if is_library_exiftool_backfill_running(mw):
        return

    ev = threading.Event()
    mw._exiftool_backfill_cancel = ev
    mw._exiftool_lib_backfill_active = True
    mw._exiftool_lib_backfill_status = "Scanning extended metadata: preparing..."

    worker = LibraryExifToolBackfillWorker(
        mw.engine,
        folder_id=None,
        cancel_event=ev,
        new_imports_only=False,
        is_paused_cb=lambda: bool(getattr(mw, "_workers_paused", False)),
    )
    if hasattr(mw, "_retain_pool_worker"):
        mw._retain_pool_worker(worker)

    def _on_prog(done: int, total: int, mid: int) -> None:
        msg = f"Scanning extended metadata: {done:,} / {total:,}..."
        mw._exiftool_lib_backfill_status = msg
        if hasattr(mw, "show_status_message"):
            mw.show_status_message(msg, 2500)
        _refresh_selected_info_if_matches(mw, mid)
        if callable(on_progress):
            try:
                on_progress(msg)
            except Exception:
                pass

    def _on_done(count: int, cancelled: bool) -> None:
        mw._exiftool_lib_backfill_active = False
        mw._exiftool_lib_backfill_status = ""
        if count > 0 and getattr(mw, "_hybrid_search", None) is not None:
            mw._hybrid_search.invalidate_entity_index()
        if count > 0 and getattr(mw, "catalog_repo", None) is not None and hasattr(mw.catalog_repo, "invalidate_film_mode_cache"):
            mw.catalog_repo.invalidate_film_mode_cache()
        if hasattr(mw, "_release_pool_worker"):
            mw._release_pool_worker(worker)
        if hasattr(mw, "show_status_message"):
            msg = "Extended metadata scan stopped." if cancelled else f"✓ Extended metadata scanned for {count:,} item(s)"
            mw.show_status_message(msg, 4000)
        if callable(on_finished):
            try:
                on_finished(count, cancelled)
            except Exception:
                pass

    worker.signals.progress.connect(_on_prog)
    worker.signals.finished.connect(_on_done)
    _get_exiftool_pool(mw).start(worker)


def open_properties_dialog(mw: Any, fpath: Path, detail: dict[str, Any]) -> bool:
    """Open the two-tab PropertiesDialog for a media item."""
    from src.ui.properties_dialog import PropertiesDialog

    dlg = PropertiesDialog(
        fpath,
        detail,
        theme_name=getattr(mw, "current_theme", "wlpg_aero"),
        parent=mw,
    )

    def _open_addons() -> None:
        dlg.accept()
        if hasattr(mw, "_open_settings_dialog"):
            mw._open_settings_dialog(initial_tab="Add-ons")

    dlg.open_addons_requested.connect(_open_addons)
    dlg.exec()
    return True


def apply_right_dock_pivot_filter(mw: Any, kind: str, value: str) -> None:
    """Switch to Gallery Grid and filter by clicked Camera / Lens / Film link."""
    val = str(value or "").strip()
    if not val:
        return
    if hasattr(mw, "central_stack") and hasattr(mw, "grid_view") and mw.central_stack.currentWidget() != mw.grid_view:
        mw.show_grid_view()
    if hasattr(mw, "scope_bar") and (mw.scope_bar.search_text() or "").strip():
        mw.scope_bar.clear_search_input()
    nav = mw.left_nav_dock
    if hasattr(nav, "clear_folder_filter"):
        nav.clear_folder_filter(emit_signal=False)
    if kind == "camera":
        st = nav.current_filter_state()
        if tuple(st.get("camera_models") or ()) != (val,):
            nav.set_camera_filter(val)
        else:
            mw.rebuild_and_run_query()
    elif kind == "lens":
        nav.set_lens_filter(val, toggle=False)
    elif kind == "film_mode":
        nav.set_film_mode_filter(val, toggle=False)


def wire_exif_scope_and_pivot_signals(mw: Any) -> None:
    """Connect EXIF scope-chip clear signals, facet providers, and Right Info Pane pivot links."""
    sb, nav, rib = mw.scope_bar, mw.left_nav_dock, mw.ribbon
    sb.camera_clear_requested.connect(lambda: nav.clear_camera_filter())
    sb.exif_iso_clear_requested.connect(lambda: nav.set_iso_bucket(None))
    sb.exif_focal_clear_requested.connect(lambda: nav.set_focal_bucket(None))
    sb.exif_aperture_clear_requested.connect(lambda: nav.set_aperture_bucket(None))
    sb.exif_lens_clear_requested.connect(lambda: nav.set_lens_filter(None))
    sb.exif_film_mode_clear_requested.connect(lambda: nav.set_film_mode_filter(None))
    sb.color_clear_requested.connect(lambda cid: nav.remove_color_filter(cid))
    if hasattr(rib, "set_find_camera_models_provider"):
        rib.set_find_camera_models_provider(mw.catalog_repo.get_camera_models)
    if hasattr(rib, "set_find_exif_facet_providers"):
        rib.set_find_exif_facet_providers(mw.catalog_repo.query_lens_counts, mw.catalog_repo.query_film_mode_counts)
    if hasattr(sb, "set_has_film_modes_provider"):
        sb.set_has_film_modes_provider(mw.catalog_repo.has_any_film_mode)
    dock = mw.right_tag_dock
    dock.camera_filter_requested.connect(lambda v: apply_right_dock_pivot_filter(mw, "camera", v))
    dock.lens_filter_requested.connect(lambda v: apply_right_dock_pivot_filter(mw, "lens", v))
    dock.film_mode_filter_requested.connect(lambda v: apply_right_dock_pivot_filter(mw, "film_mode", v))
