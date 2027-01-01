"""Folder scanning, watcher delta handling, background workers, and status monitor controller for Essentials Photo Gallery."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from PySide6.QtCore import QObject, QRunnable, QSettings, QThread, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox
from src.db.repository import CatalogRepository, ThumbnailRepository
from src.ui.main_window_commands import _MotionPhotoBackfillSignals, _MotionPhotoBackfillWorker, _MoveFilesUndoCommand
from src.ui.theme_tokens import is_dark_theme as _is_dark_theme
from src.utils.runtime_helpers import CancellationFlag
from src.workers.scanner_thumb_worker import FolderSyncWorker

logger = logging.getLogger(__name__)


def _init_folder_watcher_paths(self) -> None:
    if getattr(self, "_is_shutting_down", False):
        return
    self.folder_watcher.update_watched_paths()
    from src.utils.scan_logger import record_startup_timing

    record_startup_timing("folder_watcher_init")


def _run_startup_db_housekeeping(self) -> None:
    if getattr(self, "_is_shutting_down", False):
        return
    eng = self.engine

    class _HousekeepingSig(QObject):
        done = Signal()

    class _HousekeepingWorker(QRunnable):
        def __init__(self, hk_sig: _HousekeepingSig) -> None:
            super().__init__()
            self.setAutoDelete(False)
            self._sig = hk_sig

        def run(self) -> None:
            try:
                ThumbnailRepository(eng).purge_mismatched_orientation_thumbnails()
            except Exception:
                pass
            try:
                CatalogRepository(eng).deduplicate_slash_folders()
            except Exception:
                pass
            finally:
                try:
                    eng.close_thread_connections()
                except Exception:
                    pass
                try:
                    self._sig.done.emit()
                except RuntimeError:
                    pass

    hk_sig = _HousekeepingSig(self)
    hk_worker = _HousekeepingWorker(hk_sig)
    self._retain_pool_worker(hk_worker, hk_sig)
    hk_sig.done.connect(
        lambda w=hk_worker, s=hk_sig: self._release_pool_worker(w, s),
        Qt.ConnectionType.QueuedConnection,
    )
    QThreadPool.globalInstance().start(hk_worker)


def _on_remove_folder_from_library(
    self, folder_id: int, folder_path: str, folder_name: str
) -> None:
    display_name = folder_name or Path(folder_path).name or f"Folder {folder_id}"
    reply = QMessageBox.question(
        self,
        "Remove Folder from Gallery",
        f"Are you sure you want to remove '{display_name}' and its subfolders from the gallery?\n\n"
        "This will remove the items from the Photo Gallery database and thumbnail cache.\n"
        "(Your original files and folders on disk will NOT be deleted).",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    if reply != QMessageBox.Yes:
        return

    removed_ids = self.catalog_repo.remove_folder_tree(folder_id)
    for mid in removed_ids:
        self.pixmap_cache.remove(mid)
    if removed_ids and getattr(self, "_image_basket_ctrl", None) is not None:
        self._image_basket_ctrl.remove_media_ids(removed_ids)

    # Clear left nav selection if removed folder was selected
    if self.left_nav_dock._folder_id == folder_id:
        self.left_nav_dock._folder_id = None
        self.left_nav_dock._folder_name = "All folders"

    self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query()
    self.folder_watcher.update_watched_paths()
    self.statusBar().showMessage(
        f"Removed '{display_name}' and its subfolders from gallery.", 5000
    )


def _on_folder_about_to_rename(self, old_path: str) -> None:
    """Releases QFileSystemWatcher directory handles before os.rename() on Windows."""
    if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
        self.folder_watcher.release_watched_subtree(old_path)


def _on_folder_renamed(self, old_path: str, new_path: str, new_name: str) -> None:
    """Handles inline folder renaming: updates catalog.db, watcher, and UI state."""
    self.catalog_repo.rename_folder(old_path, new_path, new_name)
    self._media_meta_lookup.clear()
    if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
        self.folder_watcher.update_watched_paths()
    if getattr(self.left_nav_dock, "_folder_name", "") == Path(old_path).name:
        self.left_nav_dock._folder_name = new_name
    self.refresh_navigation_and_autocomplete({"folders"})
    self.rebuild_and_run_query()
    self.statusBar().showMessage(f"Renamed folder to '{new_name}'.", 4000)


def _on_folder_created(self, new_dir_str: str) -> None:
    """Handles newly created folders."""
    if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
        self.folder_watcher.update_watched_paths()
    self.refresh_navigation_and_autocomplete({"folders"})
    self.statusBar().showMessage(f"Created new folder '{Path(new_dir_str).name}'.", 4000)


def _on_folder_deleted(self, folder_id: int, folder_path: str) -> None:
    """Handles folder deletion moved to Recycle Bin."""
    if folder_id:
        removed_ids = self.catalog_repo.remove_folder_tree(folder_id)
        for mid in removed_ids:
            self.pixmap_cache.remove(mid)
    self._media_meta_lookup.clear()
    if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
        self.folder_watcher.update_watched_paths()
    self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query()
    self.statusBar().showMessage("Moved folder to Recycle Bin.", 4000)


def _on_folder_dropped_on_folder(
    self,
    source_folder_id: int,
    source_folder_path: str,
    target_folder_id: int,
    target_folder_path: str,
    is_copy: bool = False,
) -> bool:
    from src.ui.folder_clipboard_ops import handle_folder_dropped_on_folder

    return handle_folder_dropped_on_folder(
        self,
        source_folder_id,
        source_folder_path,
        target_folder_id,
        target_folder_path,
        is_copy=is_copy,
    )


def _on_files_dropped_on_folder(
    self,
    target_folder_id: int,
    target_folder_path: str,
    file_paths: list[str],
    is_copy: bool = False,
) -> None:
    from src.ui.folder_clipboard_ops import handle_files_dropped_on_folder

    handle_files_dropped_on_folder(
        self,
        target_folder_id,
        target_folder_path,
        file_paths,
        is_copy=is_copy,
        move_cmd_cls=_MoveFilesUndoCommand,
    )


def scan_folder(
    self,
    folder_path: str | Path,
    include_subfolders: bool = True,
    blocking: bool = False,
) -> None:
    root_p = Path(folder_path).resolve()
    # Immediately register the root folder (and immediate subfolders) so it appears in the Navigation Pane with 0ms delay
    if root_p.exists() and root_p.is_dir():
        try:
            st = root_p.stat()
            root_fid = self.catalog_repo.upsert_folder(
                path=str(root_p),
                name=root_p.name or str(root_p),
                parent_id=None,
                mtime=int(st.st_mtime),
            )
            if include_subfolders:
                from src.workers.scanner_thumb_worker import IGNORED_DIR_NAMES
                with os.scandir(root_p) as it:
                    for entry in it:
                        if entry.is_dir(follow_symlinks=False) and entry.name.lower() not in IGNORED_DIR_NAMES:
                            try:
                                sub_st = entry.stat(follow_symlinks=False)
                                self.catalog_repo.upsert_folder(
                                    path=str(Path(entry.path)),
                                    name=entry.name,
                                    parent_id=root_fid,
                                    mtime=int(sub_st.st_mtime),
                                )
                            except OSError:
                                pass
            if include_subfolders:
                self.refresh_navigation_and_autocomplete()
        except Exception:
            pass

    self._scanner_cancel.set()
    self._scanner_cancel = CancellationFlag()
    self._scanner_status_text = "Scanning: Active"
    self._last_scanned_root = root_p
    self._update_worker_monitor()
    worker = FolderSyncWorker(
        self.engine,
        root_p,
        include_subfolders=include_subfolders,
        cancel_flag=self._scanner_cancel,
    )
    self._last_sync_worker = worker
    conn_type = Qt.ConnectionType.AutoConnection if blocking else Qt.ConnectionType.QueuedConnection
    worker.signals.progress.connect(self.on_sync_progress, conn_type)
    worker.signals.stage1_completed.connect(self._on_sync_stage1_completed, conn_type)
    worker.signals.finished.connect(self.on_sync_finished, conn_type)
    worker.signals.error.connect(self.on_worker_error, conn_type)
    if blocking:
        worker.run()
    else:
        self._retain_pool_worker(worker)
        worker.signals.finished.connect(
            lambda *_args, w=worker: self._release_pool_worker(w),
            Qt.ConnectionType.QueuedConnection,
        )
        self.scanner_pool.start(worker, -1)


def _on_sync_stage1_completed(self, discovered_count: int) -> None:
    """Refreshes navigation tree and grid immediately after fast Stage 1 os.scandir walk completes."""
    self._media_meta_lookup.clear()
    self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query()
    if hasattr(self, "folder_watcher"):
        self.folder_watcher.update_watched_paths()


def scan_ocr_for_selection(self, media_ids: Sequence[int] | None = None) -> None:
    """On-demand OCR scan for selected/active photos, even if folder scan_ocr is disabled."""
    target_ids = [int(m) for m in media_ids] if media_ids else list(self.get_active_target_ids())
    if not target_ids:
        return
    from src.core.ocr_engine import has_configured_ocr_engine
    from src.ui.dialogs import prompt_and_download_rapidocr_addon

    if not has_configured_ocr_engine():
        self._pending_ocr_media_ids = list(target_ids)
        if not prompt_and_download_rapidocr_addon(self, engine=self.engine):
            if self.get_active_addon_download("rapidocr") is None:
                self._pending_ocr_media_ids = None
            return
        self._pending_ocr_media_ids = None
    self._start_ocr_worker(media_ids=target_ids)


def _start_ocr_worker(
    self,
    folder_id: int | None = None,
    media_ids: Sequence[int] | None = None,
) -> None:
    """Launch background OCR indexing for unread photos (or forced on-demand media_ids)."""
    if getattr(self, "_workers_paused", False) and not media_ids:
        return
    if not media_ids:
        from src.core.ocr_engine import OcrEngine

        if OcrEngine.peek_available_backend() in ("stub", "windows_media_ocr"):
            return
    from src.workers.ocr_worker import OcrScanWorker

    if getattr(self, "_active_ocr_worker", None) is not None:
        self._active_ocr_worker.cancel()
    worker = OcrScanWorker(self.engine, folder_id=folder_id, media_ids=media_ids)
    self._ocr_status_text = "OCR: Starting..."
    self._update_worker_monitor()

    def _on_ocr_progressed(cur: int, total: int) -> None:
        if getattr(self, "_active_ocr_worker", None) is worker:
            self._ocr_status_text = f"OCR: {cur:,} / {total:,}"
            self._update_worker_monitor()

    def _on_ocr_media_updated(mid: int) -> None:
        self._media_meta_lookup.pop(int(mid), None)
        active_ids = self.get_active_target_ids()
        if active_ids and int(active_ids[0]) == int(mid) and hasattr(self, "right_tag_dock"):
            summary = self.catalog_repo.get_selection_summary([int(mid)])
            self.right_tag_dock.bind_selection([int(mid)], summary)

    def _on_ocr_finished(count: int) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        if getattr(self, "_active_ocr_worker", None) is worker:
            self._active_ocr_worker = None
            self._ocr_status_text = "OCR: Idle"
            self._update_worker_monitor()
        if count > 0:
            self.statusBar().showMessage(
                f"✓ OCR text indexing finished ({count:,} photo(s) indexed).", 4000
            )

    def _on_ocr_error(_err: str) -> None:
        if getattr(self, "_active_ocr_worker", None) is worker:
            self._active_ocr_worker = None
            self._ocr_status_text = "OCR: Idle"
            self._update_worker_monitor()

    worker.signals.status_message.connect(
        lambda msg: self.statusBar().showMessage(msg, 4000),
        Qt.ConnectionType.QueuedConnection,
    )
    worker.signals.progressed.connect(_on_ocr_progressed, Qt.ConnectionType.QueuedConnection)
    worker.signals.media_updated.connect(_on_ocr_media_updated, Qt.ConnectionType.QueuedConnection)
    worker.signals.finished.connect(_on_ocr_finished, Qt.ConnectionType.QueuedConnection)
    worker.signals.error.connect(_on_ocr_error, Qt.ConnectionType.QueuedConnection)
    self._active_ocr_worker = worker
    self._retain_pool_worker(worker)
    worker.signals.finished.connect(
        lambda *_args, w=worker: self._release_pool_worker(w),
        Qt.ConnectionType.QueuedConnection,
    )
    QThreadPool.globalInstance().start(worker)


def _visible_non_private_media_ids(self) -> set[int] | None:
    """
    Return all non-missing, non-private media IDs when Private Mode is locked and private
    folders exist; return None when no privacy restriction is active.
    """
    try:
        if bool(getattr(self.catalog_repo, "include_private", False)):
            return None
        if not self.catalog_repo.has_private_folders():
            return None
        rows = self.engine.catalog_conn().execute(
            """
            SELECT m.id
            FROM media m
            JOIN folders f ON f.id = m.folder_id
            WHERE m.is_missing = 0 AND f.is_private = 0;
            """
        ).fetchall()
        return {int(r[0]) for r in rows}
    except Exception:
        return None


def start_background_semantic_download(self, *, upgrading: bool = False) -> Any:
    """Start or return an active non-blocking background MobileCLIP2-S2 download thread."""
    existing = getattr(self, "_semantic_dl_thread", None)
    if existing is not None and existing.isRunning():
        return existing
    from src.workers.semantic_worker import SemanticDownloadThread

    dl = SemanticDownloadThread(self, upgrading=bool(upgrading))
    dl.finished.connect(dl.deleteLater)
    self._semantic_dl_thread = dl
    self._semantic_status_text = "Semantic AI: Connecting..."
    self._update_worker_monitor()

    def _on_prog(d: int, tot: int) -> None:
        if tot > 0:
            pct = int(min(99, (d * 100) // tot))
            mb_d, mb_t = d / (1024 * 1024), tot / (1024 * 1024)
            self._semantic_status_text = f"Semantic AI: Downloading {pct}% ({mb_d:.1f}/{mb_t:.0f} MB)"
        else:
            self._semantic_status_text = f"Semantic AI: Downloading ({d / (1024 * 1024):.1f} MB)"
        self._update_worker_monitor()

    def _on_status(msg: str) -> None:
        self._semantic_status_text = f"Semantic AI: {msg}"
        self._update_worker_monitor()

    def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
        self._semantic_dl_thread = None
        if getattr(self, "_is_shutting_down", False):
            return
        if ok:
            self._semantic_status_text = "Semantic AI: Ready — starting index..."
            self._update_worker_monitor()
            self._on_semantic_addon_updated()
            self.show_status_message("✓ MobileCLIP2-S2 installed — indexing thumbnails in background", 5000)
        elif cancelled:
            self._semantic_status_text = "Semantic AI: Idle"
            self._update_worker_monitor()
            self.show_status_message("MobileCLIP2-S2 download paused (partial files kept to resume later)", 4500)
        else:
            self._semantic_status_text = "Semantic AI: Idle"
            self._update_worker_monitor()
            detail = f"\n\nDetails: {err_msg}" if err_msg else ""
            QMessageBox.warning(
                self,
                "MobileCLIP2-S2 Download Failed",
                "Could not finish downloading MobileCLIP2-S2 models.\n"
                "Any already-downloaded files are preserved and will resume on retry."
                + detail,
            )

    dl.progress.connect(_on_prog, Qt.ConnectionType.QueuedConnection)
    dl.status_changed.connect(_on_status, Qt.ConnectionType.QueuedConnection)
    dl.finished_result.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    dl.finished.connect(dl.deleteLater)
    dl.start()
    return dl


def get_active_addon_download(self, addon_id: str) -> Any | None:
    threads = getattr(self, "_addon_dl_threads", None)
    if not isinstance(threads, dict):
        return None
    w = threads.get(str(addon_id).strip().lower())
    return w if (w is not None and w.isRunning()) else None


def start_background_addon_download(self, addon_id: str, *, force_reinstall: bool = False) -> Any:
    """Start or return an active non-blocking background download thread for an add-on."""
    key = str(addon_id).strip().lower()
    existing = self.get_active_addon_download(key)
    if existing is not None:
        return existing
    from src.workers.addon_download_worker import ADDON_DISPLAY_NAMES, AddonDownloadThread

    threads = getattr(self, "_addon_dl_threads", None)
    if not isinstance(threads, dict):
        threads = {}
        self._addon_dl_threads = threads

    label = ADDON_DISPLAY_NAMES.get(key, key)
    dl = AddonDownloadThread(key, self, force_reinstall=bool(force_reinstall))
    dl.finished.connect(dl.deleteLater)
    threads[key] = dl
    self._addon_dl_status_text = f"{label}: Connecting..."
    self._update_worker_monitor()
    self.show_status_message(f"Downloading {label} in the background — you can keep browsing", 4500)

    def _on_prog(d: int, tot: int) -> None:
        if tot > 0:
            pct = int(min(99, (d * 100) // tot))
            mb_d, mb_t = d / (1024 * 1024), tot / (1024 * 1024)
            self._addon_dl_status_text = f"{label}: {pct}% ({mb_d:.1f}/{mb_t:.0f} MB)"
        else:
            self._addon_dl_status_text = f"{label}: {d / (1024 * 1024):.1f} MB"
        self._update_worker_monitor()

    def _on_status(msg: str) -> None:
        self._addon_dl_status_text = f"{label}: {msg}"
        self._update_worker_monitor()

    def _on_done(ok: bool, cancelled: bool, err_msg: str) -> None:
        threads.pop(key, None)
        if not threads:
            self._addon_dl_status_text = ""
        self._update_worker_monitor()
        if getattr(self, "_is_shutting_down", False):
            return
        if ok:
            if key == "lama":
                mv = getattr(self, "_media_viewer", None)
                if mv is not None and hasattr(mv, "_refresh_lama_model_button"):
                    mv._refresh_lama_model_button()
                self.show_status_message("AI Object Eraser (LaMa) installed and ready.", 5000)
            elif key == "depth":
                dock = getattr(self, "right_tag_dock", None)
                if dock is not None and hasattr(dock, "refresh_depth_addon_hint"):
                    dock.refresh_depth_addon_hint()
                if (
                    self._is_active_lazy_view("_media_viewer")
                    and dock is not None
                    and getattr(dock, "_current_mode", "") == "depth_light"
                ):
                    mv = getattr(self, "_media_viewer", None)
                    if mv is not None and hasattr(mv, "_apply_depth_light_preview"):
                        mv._apply_depth_light_preview()
                    elif mv is not None and hasattr(mv, "apply_current_recipe"):
                        mv.apply_current_recipe()
                self.show_status_message("AI Depth Map (Depth Anything V2) installed and ready.", 5000)
            elif key == "rapidocr":
                pending = getattr(self, "_pending_ocr_media_ids", None)
                self._pending_ocr_media_ids = None
                self.show_status_message("RapidOCR installed and ready.", 5000)
                if pending:
                    self._start_ocr_worker(media_ids=pending)
            elif key == "face":
                pv = getattr(self, "_people_directory_view", None)
                if pv is not None and hasattr(pv, "_update_face_model_banner"):
                    pv._update_face_model_banner()
                self.show_status_message("Face recognition models ready — starting background face scan.", 5000)
                self._maybe_start_startup_face_scan()
            elif key == "exiftool":
                self.show_status_message("ExifTool installed and ready.", 5000)
        elif cancelled:
            self.show_status_message(f"{label} download paused (partial files kept to resume later).", 4500)
        else:
            detail = f"\n\nDetails: {err_msg}" if err_msg else ""
            QMessageBox.warning(
                self,
                f"{label} Download Failed",
                f"Could not finish downloading {label}.\n"
                "Partial files are kept so retrying can resume from where it stopped."
                + detail,
            )

    dl.progress.connect(_on_prog, Qt.ConnectionType.QueuedConnection)
    dl.status_changed.connect(_on_status, Qt.ConnectionType.QueuedConnection)
    dl.finished_result.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    dl.finished.connect(dl.deleteLater)
    dl.start()
    return dl


def _on_semantic_addon_updated(self) -> None:
    """Reload ONNX sessions, isolate DB vector space, sync slider bounds, and re-index thumbnails cleanly."""
    eng = getattr(self, "semantic_engine", None)
    rep = getattr(self, "semantic_repo", None)
    if eng is not None and hasattr(eng, "reload"):
        eng.reload()
    if hasattr(self, "_hybrid_search") and hasattr(self._hybrid_search, "sync_model_bounds"):
        self._hybrid_search.sync_model_bounds()
    if eng is not None and rep is not None and hasattr(eng, "active_model_id"):
        active_id = eng.active_model_id()
        if active_id and hasattr(rep, "is_model_compatible") and not rep.is_model_compatible(active_id):
            rep.reset_for_model_upgrade(active_id)
    self._start_semantic_worker(force=True)
    self._refresh_subjects_nav_counts()


def stop_semantic_worker(self) -> None:
    """Cancel any active or deferred Visual Search indexing worker cleanly."""
    self._deferred_semantic_start = False
    self._pending_semantic_after_face = False
    flag = getattr(self, "_semantic_cancel", None)
    if flag is not None:
        try:
            flag.set()
        except Exception:
            pass
    self._active_semantic_worker = None
    self._semantic_status_text = "Semantic AI: Idle"
    if hasattr(self, "_update_worker_monitor"):
        try:
            self._update_worker_monitor()
        except Exception:
            pass
    if hasattr(self, "_refresh_subjects_nav_counts"):
        try:
            self._refresh_subjects_nav_counts()
        except Exception:
            pass


def _start_semantic_worker(self, *, force: bool = False) -> None:
    """Launch background MobileCLIP-S1 semantic indexing from cached thumbnails.db BLOBs."""
    if getattr(self, "_is_shutting_down", False):
        return
    if getattr(self, "_workers_paused", False) and not force:
        return
    try:
        from src.core.semantic_engine import is_semantic_enabled

        if not is_semantic_enabled():
            self._deferred_semantic_start = False
            if force:
                self.show_status_message(
                    "Visual Search & Subjects is disabled — enable it in Options → Add-ons.",
                    5000,
                )
            return
    except Exception:
        pass
    if not force and getattr(self, "_face_worker", None) is not None:
        self._deferred_semantic_start = True
        return
    if force:
        self._deferred_semantic_start = False
    if (
        getattr(self, "semantic_repo", None) is None
        or getattr(self, "semantic_engine", None) is None
        or not self.semantic_engine.is_available()
    ):
        if force:
            self.show_status_message(
                "Semantic Search add-on is not installed — install it in Options → Add-ons.",
                6000,
            )
        return
    from src.utils.runtime_helpers import CancellationFlag
    from src.workers.semantic_worker import SemanticIndexWorker

    if getattr(self, "_semantic_cancel", None) is not None:
        try:
            self._semantic_cancel.set()
        except Exception:
            pass
    dl_thread = getattr(self, "_semantic_dl_thread", None)
    if dl_thread is not None and dl_thread.isRunning():
        try:
            dl_thread.cancel()
            dl_thread.wait(2000)
        except Exception:
            pass

    flag = CancellationFlag()
    self._semantic_cancel = flag
    worker = SemanticIndexWorker(
        self.engine,
        self.semantic_repo,
        self.semantic_engine,
        candidates=None,
        cancel_flag=flag,
        is_paused_cb=lambda: bool(getattr(self, "_workers_paused", False)),
    )
    self._semantic_status_text = "Semantic AI: Starting..."
    self._update_worker_monitor()

    def _on_sem_prog(done: int, total: int, _msg: str) -> None:
        if getattr(self, "_active_semantic_worker", None) is worker:
            if total > 0:
                self._semantic_status_text = f"Semantic AI: {done:,} / {total:,}"
            else:
                self._semantic_status_text = "Semantic AI: Idle"
            self._update_worker_monitor()

    def _on_sem_finished(indexed_now: int, total_indexed: int) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        if getattr(self, "_active_semantic_worker", None) is worker:
            self._active_semantic_worker = None
            self._semantic_status_text = "Semantic AI: Idle"
            self._update_worker_monitor()
        self._refresh_subjects_nav_counts()
        if indexed_now > 0:
            self.statusBar().showMessage(
                f"✓ Semantic AI indexed {indexed_now:,} photo(s) ({total_indexed:,} total).",
                4000,
            )
        if (
            getattr(self, "_deferred_face_start", False)
            and not getattr(self, "_workers_paused", False)
            and hasattr(self, "start_face_detection")
        ):
            self._deferred_face_start = False
            QTimer.singleShot(250, self.start_face_detection)

    def _on_sem_error(_err: str) -> None:
        if getattr(self, "_active_semantic_worker", None) is worker:
            self._active_semantic_worker = None
            self._semantic_status_text = "Semantic AI: Idle"
            self._update_worker_monitor()
        if (
            getattr(self, "_deferred_face_start", False)
            and not getattr(self, "_is_shutting_down", False)
            and not getattr(self, "_workers_paused", False)
            and hasattr(self, "start_face_detection")
        ):
            self._deferred_face_start = False
            QTimer.singleShot(250, self.start_face_detection)

    worker.signals.progress.connect(_on_sem_prog, Qt.ConnectionType.QueuedConnection)
    worker.signals.finished_stats.connect(_on_sem_finished, Qt.ConnectionType.QueuedConnection)
    worker.signals.error.connect(_on_sem_error, Qt.ConnectionType.QueuedConnection)
    self._active_semantic_worker = worker
    self._retain_pool_worker(worker)
    worker.signals.finished_stats.connect(
        lambda *_args, w=worker: self._release_pool_worker(w),
        Qt.ConnectionType.QueuedConnection,
    )
    worker.signals.error.connect(
        lambda *_args, w=worker: self._release_pool_worker(w),
        Qt.ConnectionType.QueuedConnection,
    )
    self._update_worker_monitor()
    QThreadPool.globalInstance().start(worker)


def _start_signature_backfill_worker(self) -> None:
    """Start the very-low-priority visual-signature backfill worker.

    Reads only already-cached thumbnails from thumbnails.db (zero disk/OneDrive
    reads) to pre-populate `media_signatures` so Find Similar Photos is instant.
    """
    if getattr(self, "_workers_paused", False):
        return
    if getattr(self, "_active_sig_backfill_worker", None) is not None:
        return
    if not getattr(self, "engine", None):
        return
    import threading
    from src.workers.signature_backfill_worker import SignatureBackfillWorker

    if getattr(self, "_sig_backfill_cancel", None) is not None:
        try:
            self._sig_backfill_cancel.set()
        except Exception:
            pass

    flag = threading.Event()
    self._sig_backfill_cancel = flag
    self._sig_backfill_status_text = "Visual Signatures: Starting..."
    worker = SignatureBackfillWorker(
        engine=self.engine,
        cancel_flag=flag,
        is_paused_cb=lambda: bool(getattr(self, "_workers_paused", False)),
        chunk_size=50,
        chunk_sleep_sec=0.06,
    )

    def _on_sig_prog(done: int, total: int) -> None:
        if getattr(self, "_active_sig_backfill_worker", None) is worker:
            if total > 0:
                self._sig_backfill_status_text = f"Visual Signatures: {done:,}/{total:,}"
            else:
                self._sig_backfill_status_text = "Visual Signatures: Idle"
            self._update_worker_monitor()

    def _on_sig_finished(_computed: int) -> None:
        if getattr(self, "_active_sig_backfill_worker", None) is worker:
            self._active_sig_backfill_worker = None
            self._sig_backfill_status_text = "Visual Signatures: Idle"
            self._update_worker_monitor()

    def _on_sig_error(_err: str) -> None:
        if getattr(self, "_active_sig_backfill_worker", None) is worker:
            self._active_sig_backfill_worker = None
            self._sig_backfill_status_text = "Visual Signatures: Idle"
            self._update_worker_monitor()

    worker.signals.progress.connect(_on_sig_prog, Qt.ConnectionType.QueuedConnection)
    worker.signals.finished_stats.connect(_on_sig_finished, Qt.ConnectionType.QueuedConnection)
    worker.signals.error.connect(_on_sig_error, Qt.ConnectionType.QueuedConnection)
    self._active_sig_backfill_worker = worker
    self._retain_pool_worker(worker)
    worker.signals.finished_stats.connect(
        lambda *_args, w=worker: self._release_pool_worker(w),
        Qt.ConnectionType.QueuedConnection,
    )
    worker.signals.error.connect(
        lambda *_args, w=worker: self._release_pool_worker(w),
        Qt.ConnectionType.QueuedConnection,
    )
    self._update_worker_monitor()
    QThreadPool.globalInstance().start(worker)


def _start_focal35_backfill_worker(self) -> None:
    """Start low-priority zero-decode EXIF backfill for `focal_length_35mm`."""
    if getattr(self, "_workers_paused", False) or getattr(self, "_active_focal35_backfill_worker", None) is not None:
        return
    if not getattr(self, "engine", None):
        return
    import threading
    from src.workers.focal35_backfill_worker import Focal35BackfillWorker

    flag = threading.Event()
    self._focal35_backfill_cancel = flag
    self._focal35_status_text = "Focal 35mm: Starting..."
    worker = Focal35BackfillWorker(self.engine, flag, lambda: bool(getattr(self, "_workers_paused", False)))

    def _on_f35_prog(done: int, total: int, w=worker) -> None:
        if getattr(self, "_active_focal35_backfill_worker", None) is w:
            self._focal35_status_text = f"Focal 35mm: {done:,}/{total:,}" if total > 0 else "Focal 35mm: Idle"
            self._update_worker_monitor()

    def _on_f35_done(updated: int = 0, w=worker) -> None:
        if getattr(self, "_is_shutting_down", False):
            self._release_pool_worker(w)
            return
        if getattr(self, "_active_focal35_backfill_worker", None) is w:
            self._active_focal35_backfill_worker = None
            self._focal35_status_text = "Focal 35mm: Idle"
            self._update_worker_monitor()
        self._release_pool_worker(w)
        if updated > 0:
            self._media_meta_lookup.clear()
            if hasattr(self, "left_nav_dock"):
                self.left_nav_dock.refresh_albums_only(self.catalog_repo)
            if getattr(self, "central_stack", None) is not None and self.central_stack.currentWidget() is getattr(self, "_albums_view", None) and getattr(self, "_albums_view", None) is not None:
                self._albums_view.refresh()
            st = self.left_nav_dock.current_filter_state() if hasattr(self, "left_nav_dock") else {}
            if getattr(self, "_group_by", "") in ("focal_length", "focal") or st.get("focal_bucket") or st.get("smart_album_rules"):
                self.rebuild_and_run_query()

    worker.signals.progress.connect(_on_f35_prog, Qt.ConnectionType.QueuedConnection)
    worker.signals.finished_stats.connect(_on_f35_done, Qt.ConnectionType.QueuedConnection)
    worker.signals.error.connect(
        lambda *_a, w=worker: _on_f35_done(0, w), Qt.ConnectionType.QueuedConnection
    )
    self._active_focal35_backfill_worker = worker
    self._retain_pool_worker(worker)
    QThreadPool.globalInstance().start(worker)


def on_sync_progress(self, count: int, folder_name: str) -> None:
    self._scanner_status_text = f"Scanning: {count:,} files"
    self._update_worker_monitor()


def on_sync_finished(self, upserted_count: int, was_completed: bool) -> None:
    self._scanner_status_text = "Scanning: Idle"
    self._update_worker_monitor()
    if upserted_count > 0:
        self.statusBar().showMessage(f"✓ Synced {upserted_count:,} items", 4000)
    elif not was_completed:
        self.statusBar().showMessage("Scan cancelled", 3000)
    if upserted_count > 0 or was_completed:
        self._media_meta_lookup.clear()
        self._media_subtype_presence_cache = None
    if was_completed and upserted_count > 0:
        from src.ui.main_window_stacks import auto_stack_for_folder_paths

        scanned_root = getattr(self, "_last_scanned_root", None)
        auto_stack_for_folder_paths(
            self,
            [scanned_root] if scanned_root is not None else None,
            include_subtrees=(scanned_root is not None),
        )
    self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query()
    if upserted_count > 0 or was_completed:
        QTimer.singleShot(400, self._start_async_avatar_backfill)
    if hasattr(self, "folder_watcher"):
        self.folder_watcher.update_watched_paths()
    if was_completed and getattr(self, "_last_scanned_root", None) is not None:
        _rp = self._last_scanned_root
        _lw = getattr(self, "_last_sync_worker", None)
        _dirs = list(_lw.discovered_picasa_dirs) if _lw is not None else []
        self._last_scanned_root = None
        self._last_sync_worker = None
        if _dirs:
            QTimer.singleShot(250, lambda p=_rp, d=_dirs: self._maybe_prompt_picasa_import(p, discovered_dirs=d))
    if (
        was_completed
        and upserted_count > 0
        and getattr(self, "find_people_enabled", True)
        and self._are_face_models_installed()
    ):
        self.start_face_detection()
    if was_completed and upserted_count > 0:
        self._start_ocr_worker()
        self._start_semantic_worker()
        self._start_signature_backfill_worker()
        self._start_focal35_backfill_worker()
        from src.ui.exiftool_enrichment_helper import enqueue_new_media_exiftool_enrichment
        enqueue_new_media_exiftool_enrichment(self)


def _on_folder_watcher_delta(
    self, folder_path: str, added: int, modified: int, deleted: int, folders_changed: int = 0
) -> None:
    if added > 0 or modified > 0 or deleted > 0 or folders_changed > 0:
        self._media_meta_lookup.clear()
        pend = self._pending_watcher_delta
        pend["added"] += int(added)
        pend["modified"] += int(modified)
        pend["deleted"] += int(deleted)
        pend["folders_changed"] += int(folders_changed)
        if folder_path and folder_path not in pend["folders"]:
            pend["folders"].append(folder_path)
        if "PYTEST_CURRENT_TEST" in os.environ:
            self._watcher_delta_timer.start(1800)
            return
        import time
        now = time.monotonic()
        if self._watcher_burst_start_ts <= 0.0:
            self._watcher_burst_start_ts = now
        self.statusBar().showMessage(
            f"Syncing folder changes… (+{pend['added']:,}, -{pend['deleted']:,})", 3000
        )
        if (now - self._watcher_burst_start_ts) >= 10.0:
            self._watcher_delta_timer.start(0)
        else:
            self._watcher_delta_timer.start(2500)


def _watcher_delta_affects_current_scope(self, folders: list[str], *, modify_only: bool = False) -> bool:
    from src.ui.main_window_nav_helpers import watcher_delta_affects_current_scope
    return watcher_delta_affects_current_scope(self, folders, modify_only=modify_only)


def _partition_nav_sections_by_expansion(dock: Any) -> tuple[set[str], set[str]]:
    """Splits nav sections into (expanded_to_refresh, collapsed_to_mark_dirty)."""
    expanded: set[str] = {"folders"}
    collapsed: set[str] = set()
    root_map = (
        ("albums", "root_albums"),
        ("dates", "root_dates"),
        ("people", "root_people"),
        ("tags", "root_tags"),
        ("ratings", "root_ratings"),
        ("places", "root_places"),
        ("cameras", "root_cameras"),
        ("subjects", "root_subjects"),
    )
    for sec, attr in root_map:
        root = getattr(dock, attr, None)
        if root is not None:
            try:
                if root.isExpanded():
                    expanded.add(sec)
                else:
                    collapsed.add(sec)
            except RuntimeError:
                collapsed.add(sec)
        else:
            collapsed.add(sec)
    return expanded, collapsed


def _flush_folder_watcher_delta(self) -> None:
    if getattr(self, "_is_shutting_down", False):
        return
    # Never block an open modal dialog (e.g. Tag Hierarchy / Options) with a full nav+grid refresh
    if QApplication.activeModalWidget() is not None:
        self._watcher_delta_timer.start(1500)
        return
    # Coalesce watcher refreshes while XMP write-back daemon is actively draining batches to disk
    if getattr(getattr(self, "xmp_daemon", None), "_is_flushing", False):
        self._watcher_delta_timer.start(3000)
        return
    # Rate-limit heavy full nav+grid refreshes to at most once every 2s during sustained bursts
    import time
    now = time.monotonic()
    last_flush = getattr(self, "_last_watcher_delta_flush_ts", 0.0)
    if last_flush > 0.0 and (now - last_flush) < 2.0 and "PYTEST_CURRENT_TEST" not in os.environ:
        remaining_ms = max(600, int((2.0 - (now - last_flush)) * 1000))
        self._watcher_delta_timer.start(remaining_ms)
        return

    pend = self._pending_watcher_delta
    added = int(pend["added"])
    modified = int(pend["modified"])
    deleted = int(pend["deleted"])
    folders_changed = int(pend["folders_changed"])
    folders = list(pend["folders"])
    pend["added"] = 0
    pend["modified"] = 0
    pend["deleted"] = 0
    pend["folders_changed"] = 0
    pend["folders"].clear()

    if added <= 0 and modified <= 0 and deleted <= 0 and folders_changed <= 0:
        return

    self._last_watcher_delta_flush_ts = now
    self._watcher_burst_start_ts = 0.0
    self._media_meta_lookup.clear()
    self._media_subtype_presence_cache = None
    modify_only = (added <= 0 and deleted <= 0 and folders_changed <= 0)
    affects_scope = self._watcher_delta_affects_current_scope(folders, modify_only=modify_only)
    if not modify_only:
        dock = getattr(self, "left_nav_dock", None)
        if dock is not None and dock.isHidden():
            self._mark_nav_dirty({"folders", "dates", "albums", "tags", "people", "ratings", "places", "cameras", "subjects"})
        else:
            expanded, collapsed = _partition_nav_sections_by_expansion(dock)
            if collapsed:
                self._mark_nav_dirty(collapsed)
            self.refresh_navigation_and_autocomplete(sections=expanded)
    if added > 0:
        from src.ui.main_window_stacks import auto_stack_for_folder_paths

        auto_stack_for_folder_paths(self, folders)
    if affects_scope:
        if self.central_stack.currentWidget() is not self.grid_view:
            self._grid_query_dirty = True
        else:
            self.rebuild_and_run_query()
    if len(folders) == 1:
        fname = os.path.basename(folders[0]) or folders[0]
        target_label = f"'{fname}'"
    elif folders:
        target_label = f"{len(folders)} folders"
    else:
        target_label = "library"
    parts: list[str] = []
    if added > 0:
        parts.append(f"+{added}")
    if modified > 0:
        parts.append(f"~{modified}")
    if deleted > 0:
        parts.append(f"-{deleted}")
    if folders_changed > 0:
        parts.append(f"{folders_changed} folder(s)")
    summary = ", ".join(parts) if parts else "updated"
    self.statusBar().showMessage(f"✓ Synced {target_label}: {summary}", 4000)
    if (added > 0 or folders_changed > 0) and folders:
        def _dispatch_picasa_delta(_dirs=list(folders)) -> None:
            if "PYTEST_CURRENT_TEST" in os.environ or getattr(self, "_is_shutting_down", False):
                return
            ctrl = getattr(self, "_picasa_auto_prompt_ctrl", None)
            if ctrl is None:
                from src.ui.picasa_auto_prompt import PicasaAutoPromptController

                ctrl = PicasaAutoPromptController(self)
                self._picasa_auto_prompt_ctrl = ctrl
            ctrl.maybe_prompt_folders(_dirs)

        QTimer.singleShot(250, _dispatch_picasa_delta)
    if (
        added > 0
        and getattr(self, "find_people_enabled", True)
        and self._are_face_models_installed()
    ):
        self.start_face_detection()
    if added > 0:
        self._start_ocr_worker()
        self._start_semantic_worker()
        self._start_signature_backfill_worker()
        self._start_focal35_backfill_worker()
        from src.ui.exiftool_enrichment_helper import enqueue_new_media_exiftool_enrichment
        enqueue_new_media_exiftool_enrichment(self)


def _check_stale_scan_crash_trace(self) -> None:
    """
    Detects if a previous run died mid-decode inside a native C/C++ codec
    (recorded in active_scan_trace.json) and offers to reveal or skip the culprit file.
    """
    if "PYTEST_CURRENT_TEST" in os.environ:
        return
    from src.utils.scan_logger import clear_stale_crash_trace, read_stale_crash_trace

    trace = read_stale_crash_trace()
    if not trace:
        return
    culprit = str(trace.get("file_path") or "")
    stage = str(trace.get("stage") or "Scanner")
    clear_stale_crash_trace()
    if not culprit:
        return

    box = QMessageBox(self)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("Scan Recovery")
    box.setText(f"The previous session ended unexpectedly while decoding:\n\n{culprit}")
    box.setInformativeText(f"Stage: {stage}\n\nYou can reveal this file in Explorer or skip it during future scans.")
    btn_skip = box.addButton("Skip This File", QMessageBox.AcceptRole)
    btn_reveal = box.addButton("Reveal in Explorer", QMessageBox.ActionRole)
    box.addButton("Dismiss", QMessageBox.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked == btn_reveal:
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(Path(culprit))])
        except Exception:
            pass
    elif clicked == btn_skip:
        try:
            mid = self.catalog_repo.get_media_id_by_file_path(culprit)
            if mid is not None:
                self.catalog_repo.mark_face_scan_failed([mid])
                self._failed_thumb_ids.add(int(mid))
        except Exception:
            pass


def _maybe_start_motion_photo_backfill(
    self, folder_ids: Sequence[int] | None = None
) -> None:
    """Runs a throttled background pass to detect Motion/Live photos on pre-existing catalog rows."""
    if getattr(self, "_is_shutting_down", False) or getattr(self, "_motion_backfill_active", False):
        return
    self._motion_backfill_active = True
    signals = _MotionPhotoBackfillSignals(self)
    worker = _MotionPhotoBackfillWorker(
        self.engine,
        signals,
        folder_ids=folder_ids,
        batch_limit=1500,
    )
    self._retain_pool_worker(worker, signals)

    def _on_motion_backfill_done(found_count: int) -> None:
        self._motion_backfill_active = False
        if found_count > 0 and not getattr(self, "_is_shutting_down", False):
            self._media_subtype_presence_cache = None
            st = self.left_nav_dock.current_filter_state()
            if st.get("media_type") == "motion":
                self.rebuild_and_run_query()
                self.show_status_message(
                    f"✓ Detected {found_count:,} motion photo(s)", 3500
                )

    signals.finished.connect(_on_motion_backfill_done, Qt.ConnectionType.QueuedConnection)
    signals.finished.connect(
        lambda *_args, w=worker, s=signals: self._release_pool_worker(w, s),
        Qt.ConnectionType.QueuedConnection,
    )
    self.scanner_pool.start(worker)


def _maybe_run_scheduled_catalog_backup(self) -> None:
    """If Scheduled Automatic Catalog Backups are enabled and due, run a background snapshot."""
    if getattr(self, "_auto_backup_checked", False) or self.engine is None:
        return
    self._auto_backup_checked = True
    import os as _os
    if "PYTEST_CURRENT_TEST" in _os.environ:
        return
    from src.core.scheduled_backup import (
        AUTO_BACKUP_LAST_RUN_KEY,
        is_backup_due,
        load_scheduled_backup_config,
        resolve_backup_dir,
        run_scheduled_backup,
    )

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    cfg = load_scheduled_backup_config(settings)
    if not is_backup_due(cfg):
        return

    dest_dir = resolve_backup_dir(cfg, Path(self.engine.catalog_path))
    keep_n = cfg.keep_count
    engine_ref = self.engine

    class _AutoBackupWorker(QThread):
        done = Signal(str, str)

        def run(self) -> None:
            try:
                snap = run_scheduled_backup(engine_ref, dest_dir, keep_count=keep_n)
                try:
                    self.done.emit(str(snap), "")
                except RuntimeError:
                    pass
            except Exception as exc:
                try:
                    self.done.emit("", str(exc))
                except RuntimeError:
                    pass
            finally:
                try:
                    engine_ref.close_thread_connections()
                except Exception:
                    pass

    def _on_done(snap_path: str, err: str) -> None:
        if getattr(self, "_is_shutting_down", False):
            return
        if snap_path and not err:
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(
                AUTO_BACKUP_LAST_RUN_KEY, time.time()
            )
            if hasattr(self, "show_status_message"):
                self.show_status_message(
                    f"✓ Automatic catalog backup saved ({Path(snap_path).name})", 4500
                )

    worker = _AutoBackupWorker(self)
    self._auto_backup_worker = worker
    worker.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(worker.deleteLater)
    worker.start()


def toggle_pause_all_workers(self) -> None:
    """Toggles pause/resume state across all background tasks (scanner, faces, and write-back)."""
    self._workers_paused = not self._workers_paused
    if self._workers_paused:
        self._scanner_cancel.set()
        if getattr(self, "_map_view", None) is not None and hasattr(self._map_view, "cancel_pending_thumbnail_work"):
            self._map_view.cancel_pending_thumbnail_work()
        self.stop_face_detection()
        if getattr(self, "_active_ocr_worker", None) is not None:
            self._active_ocr_worker.cancel()
            self._active_ocr_worker = None
        self._ocr_status_text = "OCR: Idle"
        if getattr(self, "_semantic_cancel", None) is not None:
            try:
                self._semantic_cancel.set()
            except Exception:
                pass
        self._active_semantic_worker = None
        self._semantic_status_text = "Semantic AI: Idle"
        if getattr(self, "_sig_backfill_cancel", None) is not None:
            try:
                self._sig_backfill_cancel.set()
            except Exception:
                pass
        self._active_sig_backfill_worker = None
        self._sig_backfill_status_text = "Visual Signatures: Idle"
        if getattr(self, "_focal35_backfill_cancel", None) is not None:
            self._focal35_backfill_cancel.set()
        self._active_focal35_backfill_worker = None
        self._focal35_status_text = "Focal 35mm: Idle"
        self.xmp_daemon.set_paused(True)
        self.btn_pause_workers.setText("▶")
        self.btn_pause_workers.setToolTip("Resume background indexing, face detection, and file write-back")
        self._apply_worker_pause_btn_style(paused=True)
        self.statusBar().showMessage("Background workers paused", 3000)
    else:
        self._scanner_cancel.clear()
        self._face_cancel.clear()
        self.xmp_daemon.set_paused(self.write_back_paused)
        if getattr(self, "find_people_enabled", True) and self._are_face_models_installed():
            self.start_face_detection()
        self._start_ocr_worker()
        self._start_semantic_worker()
        self._start_signature_backfill_worker()
        self._start_focal35_backfill_worker()
        self.btn_pause_workers.setText("⏸")
        self.btn_pause_workers.setToolTip("Pause background indexing, face detection, and file write-back")
        self._apply_worker_pause_btn_style(paused=False)
        self.statusBar().showMessage("✓ Background workers resumed", 3000)
    self._update_worker_monitor()


def _apply_worker_pause_btn_style(self, *, paused: bool) -> None:
    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(getattr(self, "current_theme", "wlpg_aero"))
    fg = tok.warning if paused else tok.text_primary
    hover = tok.warning if paused else ("#60A5FA" if tok.is_dark else tok.accent)
    self.btn_pause_workers.setStyleSheet(
        f"QPushButton {{ font-family: 'Segoe UI Symbol', 'Segoe UI', sans-serif; "
        f"font-size: 11pt; border: none; background: transparent; color: {fg}; "
        f"padding: 0; min-width: 18px; max-width: 20px; height: 18px; }}"
        f"QPushButton:hover {{ color: {hover}; }}"
    )


def _update_worker_monitor(self, *, refresh_dirty: bool = False) -> None:
    """Updates the status bar live monitor for active background workers and safe-mode state."""
    from src.ui.main_window_nav_helpers import get_cached_dirty_media_count
    dirty_count = get_cached_dirty_media_count(self, refresh_dirty=refresh_dirty)

    is_write_paused = self.xmp_daemon.is_paused()
    if is_write_paused:
        sync_detail = f"💾 Write to files: Off ({dirty_count:,} pending)" if dirty_count > 0 else "💾 Write to files: Off"
    elif dirty_count > 0:
        sync_detail = f"💾 Write to files: Saving {dirty_count:,} pending"
    else:
        sync_detail = "💾 Write to files: Up to date"

    active_thumbs = len(getattr(self, "_active_thumb_flags", {}))
    thumb_detail = f"🖼️ Thumbnails: {active_thumbs} active" if active_thumbs > 0 else "🖼️ Thumbnails: Idle"
    is_crops = bool(getattr(self, "_face_crop_status_text", ""))
    crop_detail = f"👤 Face Crops: {self._face_crop_status_text}" if is_crops else "👤 Face Crops: Idle"

    scan_summary = self._scanner_status_text.removeprefix("Scanning: ")
    face_summary = self._face_status_text.removeprefix("Faces: ")
    ocr_summary = getattr(self, "_ocr_status_text", "OCR: Idle").removeprefix("OCR: ")
    sem_summary = getattr(self, "_semantic_status_text", "Semantic AI: Idle").removeprefix("Semantic AI: ")
    sig_summary = getattr(self, "_sig_backfill_status_text", "Visual Signatures: Idle").removeprefix("Visual Signatures: ")
    f35_summary = getattr(self, "_focal35_status_text", "Focal 35mm: Idle").removeprefix("Focal 35mm: ")
    detailed_tooltip = (
        f"📁 Indexing: {scan_summary}\n"
        f"👤 Face Detection: {face_summary}\n"
        f"📝 OCR Indexing: {ocr_summary}\n"
        f"🧠 Semantic AI: {sem_summary}\n"
        f"🔎 Visual Signatures: {sig_summary}\n"
        f"📷 Focal 35mm: {f35_summary}\n"
        f"{crop_detail}\n"
        f"{thumb_detail}\n"
        f"{sync_detail}\n\n"
        "Click for details / background options"
    )

    is_scanning = "Idle" not in self._scanner_status_text
    is_faces = (getattr(self, "_face_worker", None) is not None) or ("Idle" not in self._face_status_text)
    is_ocr = (getattr(self, "_active_ocr_worker", None) is not None) or ("Idle" not in getattr(self, "_ocr_status_text", "OCR: Idle"))
    is_semantic = (getattr(self, "_active_semantic_worker", None) is not None) or ("Idle" not in getattr(self, "_semantic_status_text", "Semantic AI: Idle"))

    if getattr(self, "_targeted_face_scan_active", False):
        # Targeted rescan in progress; keep targeted message visible
        return

    if self._workers_paused:
        summary_text = "Workers Paused"
        state_kind = "paused"
    elif is_scanning:
        summary_text = f"Indexing: {scan_summary}"
        state_kind = "active"
    elif is_faces:
        summary_text = face_summary if "Idle" not in self._face_status_text else "Finding people: Starting..."
        state_kind = "active"
    elif is_ocr:
        summary_text = f"OCR Indexing: {ocr_summary}"
        state_kind = "active"
    elif is_semantic:
        summary_text = f"Semantic AI: {sem_summary}"
        state_kind = "active"
    elif getattr(self, "_addon_dl_status_text", ""):
        summary_text = str(self._addon_dl_status_text)
        state_kind = "active"
    elif is_crops:
        summary_text = self._face_crop_status_text
        state_kind = "active"
    elif active_thumbs > 0:
        summary_text = f"Loading thumbnails ({active_thumbs})"
        state_kind = "active"
    elif not is_write_paused and dirty_count > 0:
        summary_text = f"Saving metadata: {dirty_count:,}"
        state_kind = "active"
    elif (getattr(self, "_active_focal35_backfill_worker", None) is not None) and ("Idle" not in f35_summary):
        summary_text = f"Focal 35mm: {f35_summary}"
        state_kind = "active"
    elif (getattr(self, "_active_sig_backfill_worker", None) is not None) and ("Idle" not in sig_summary):
        summary_text = f"Visual Signatures: {sig_summary}"
        state_kind = "active"
    else:
        summary_text = "No background tasks"
        state_kind = "idle"

    if hasattr(self, "lbl_worker_monitor"):
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens(getattr(self, "current_theme", "wlpg_aero"))
        if state_kind == "paused":
            fg_col, weight = tok.warning, "font-weight: bold;"
        elif state_kind == "active":
            fg_col, weight = ("#60A5FA" if tok.is_dark else tok.accent), ""
        else:
            fg_col, weight = tok.text_secondary, ""
        self.lbl_worker_monitor.setText(summary_text)
        self.lbl_worker_monitor.setToolTip(detailed_tooltip)
        self.lbl_worker_monitor.setStyleSheet(
            f"QLabel {{ color: {fg_col}; {weight} font-size: 8.5pt; padding: 1px 4px; "
            f"border-radius: {tok.radius_sm}px; background: transparent; }} "
            f"QLabel:hover {{ background: {tok.bg_hover}; }}"
        )


def _build_worker_details_menu(self) -> tuple[QMenu, dict[str, QAction]]:
    """Builds the Background Tasks popup menu and returns `(menu, actions)`."""
    from src.ui.theme_tokens import menu_stylesheet

    menu = QMenu(self)
    menu.setStyleSheet(
        menu_stylesheet(
            is_dark=_is_dark_theme(getattr(self, "current_theme", "wlpg_aero")),
            theme_name=getattr(self, "current_theme", "wlpg_aero"),
        )
    )

    header = menu.addAction("Background Tasks")
    header.setEnabled(False)
    menu.addSeparator()

    scan_state_label = self._scanner_status_text.removeprefix("Scanning: ")
    act_scan = menu.addAction(f"📁 Indexing: {scan_state_label}")
    act_scan.setEnabled(False)

    face_state_label = self._face_status_text.removeprefix("Faces: ")
    if not getattr(self, "find_people_enabled", True) and face_state_label == "Idle":
        face_state_label = "Off"
    act_face = menu.addAction(f"👤 Face Detection: {face_state_label} (Options...)")
    act_face.triggered.connect(lambda: self._open_settings_dialog(initial_tab="general"))

    ocr_state_label = getattr(self, "_ocr_status_text", "OCR: Idle").removeprefix("OCR: ")
    act_ocr = menu.addAction(f"📝 OCR Indexing: {ocr_state_label} (Options...)")
    act_ocr.triggered.connect(lambda: self._open_settings_dialog(initial_tab="addons"))

    # Visual Search (AI) row — zero heavy imports / zero slow DB scans on menu open
    sem_active = getattr(self, "_active_semantic_worker", None) is not None
    sem_waiting = bool(
        getattr(self, "_deferred_semantic_start", False)
        or getattr(self, "_pending_semantic_after_face", False)
    ) and not sem_active
    sem_raw = getattr(self, "_semantic_status_text", "Semantic AI: Idle").removeprefix("Semantic AI: ")
    if sem_active:
        sem_state_label = f"Running ({sem_raw})" if sem_raw and sem_raw != "Idle" else "Running"
    else:
        sem_installed = bool(getattr(self, "_semantic_installed_cached", False))
        if not sem_installed:
            try:
                from pathlib import Path
                from src.utils.paths import get_app_data_dir

                models_dir = Path(get_app_data_dir()) / "models"
                sem_installed = any(models_dir.glob("*/*.onnx")) if models_dir.is_dir() else False
            except Exception:
                sem_installed = False
        try:
            from src.core.semantic_engine import is_semantic_enabled

            sem_enabled = is_semantic_enabled()
        except Exception:
            sem_enabled = True
        if sem_installed and not sem_enabled:
            sem_state_label = "Disabled"
        elif sem_waiting:
            sem_state_label = "Waiting (after Face Detection)"
        elif getattr(self, "_workers_paused", False):
            sem_state_label = "Paused"
        elif sem_raw and sem_raw != "Idle":
            sem_state_label = sem_raw
        else:
            sem_state_label = "Idle" if sem_installed else "Not installed"
    act_semantic = menu.addAction(f"🧠 Visual Search (AI): {sem_state_label} (Options...)")
    if sem_state_label == "Idle":
        act_semantic.setToolTip("Indexes photos for semantic search automatically when idle")
    elif sem_state_label == "Disabled":
        act_semantic.setToolTip("Visual Search & Subjects is installed but disabled in Options → Add-ons")
    elif sem_state_label == "Waiting (after Face Detection)":
        act_semantic.setToolTip("Waits until Face Detection finishes to keep your laptop responsive")
    act_semantic.triggered.connect(lambda: self._open_settings_dialog(initial_tab="addons"))

    # Visual Signatures backfill row
    sig_active = getattr(self, "_active_sig_backfill_worker", None) is not None
    sig_raw = getattr(self, "_sig_backfill_status_text", "Visual Signatures: Idle").removeprefix(
        "Visual Signatures: "
    )
    if sig_active:
        sig_state_label = f"Running ({sig_raw})" if sig_raw and sig_raw != "Idle" else "Running"
    elif getattr(self, "_workers_paused", False):
        sig_state_label = "Paused"
    else:
        sig_state_label = "Idle"
    act_sig = menu.addAction(f"🔎 Visual Signatures: {sig_state_label}")
    act_sig.setToolTip("Indexes visual signatures for local photos automatically when idle")
    act_sig.setEnabled(False)

    # Dynamic active ExifTool / Add-on Download rows (hidden when idle)
    act_exiftool = None
    if getattr(self, "_exiftool_backfill_worker", None) is not None:
        et_raw = str(getattr(self, "_exiftool_status_text", "") or "Running").removeprefix("ExifTool: ")
        act_exiftool = menu.addAction(f"🏷 ExifTool Backfill: {et_raw}")
        act_exiftool.setEnabled(False)

    act_addon_dl = None
    has_sem_dl = getattr(self, "_semantic_dl_thread", None) is not None
    has_addon_dl = any(
        t is not None for t in (getattr(self, "_addon_dl_threads", None) or {}).values()
    )
    if has_sem_dl or has_addon_dl:
        dl_txt = str(getattr(self, "_addon_dl_status_text", "") or "").strip()
        if not dl_txt and has_sem_dl:
            dl_txt = sem_raw if sem_raw != "Idle" else "Downloading Visual Search (AI)..."
        act_addon_dl = menu.addAction(f"⬇ Add-on Download: {dl_txt or 'Downloading...'}")
        act_addon_dl.setEnabled(False)

    try:
        dirty_count = self.catalog_repo.count_dirty_media()
    except Exception:
        dirty_count = 0
    is_write_paused = self.xmp_daemon.is_paused()
    if is_write_paused:
        sync_info = "Off (Catalog-only mode)"
        sync_tooltip = (
            f"{dirty_count:,} catalog edit(s) would sync if Write to files is enabled"
            if dirty_count > 0
            else "Edits are saved to the catalog database only"
        )
    elif dirty_count > 0:
        sync_info = f"Writing changes ({dirty_count:,} pending)"
        sync_tooltip = f"{dirty_count:,} pending metadata edit(s) queued to write to files"
    else:
        sync_info = "Up to date"
        sync_tooltip = "All metadata edits are synced to files"
    act_sync = menu.addAction(f"💾 Write to files: {sync_info} (Options...)")
    act_sync.setToolTip(sync_tooltip)
    act_sync.triggered.connect(lambda: self._open_settings_dialog(initial_tab="general"))

    menu.addSeparator()

    act_toggle_wb = menu.addAction(
        "Turn On 'Write to files'" if is_write_paused else "Turn Off 'Write to files' (Catalog-only mode)"
    )
    act_toggle_wb.triggered.connect(self.toggle_pause_write_back)

    if self._workers_paused:
        act_toggle = menu.addAction("▶ Resume All Background Tasks")
        act_toggle.triggered.connect(self.toggle_pause_all_workers)
    else:
        act_toggle = menu.addAction("⏸ Pause All Background Tasks")
        act_toggle.triggered.connect(self.toggle_pause_all_workers)

    actions = {
        "scan": act_scan,
        "face": act_face,
        "ocr": act_ocr,
        "semantic": act_semantic,
        "signatures": act_sig,
        "write": act_sync,
        "toggle_write": act_toggle_wb,
        "toggle_all": act_toggle,
    }
    if act_exiftool is not None:
        actions["exiftool"] = act_exiftool
    if act_addon_dl is not None:
        actions["addon_download"] = act_addon_dl
    self._last_worker_menu = menu
    self._last_worker_menu_actions = actions
    return menu, actions


def _schedule_startup_update_check(self) -> None:
    """Quietly checks GitHub Releases 5s after startup (once per 24h) and surfaces a non-modal pill if newer."""
    import time
    from src.version import (
        APP_VERSION,
        AUTO_UPDATE_LAST_CHECK_KEY,
        fetch_latest_release,
        get_skipped_update_version,
        is_newer_version,
        should_run_auto_update_check,
    )

    if getattr(self, "_is_shutting_down", False) or not should_run_auto_update_check():
        return

    class _UpdSig(QObject):
        done = Signal(bool, object)

    class _UpdRunnable(QRunnable):
        def __init__(self, sig: _UpdSig) -> None:
            super().__init__()
            self.setAutoDelete(False)
            self._sig = sig

        def run(self) -> None:
            try:
                info = fetch_latest_release(timeout=6.0)
                try:
                    self._sig.done.emit(True, info)
                except RuntimeError:
                    pass
            except Exception:
                try:
                    self._sig.done.emit(False, None)
                except RuntimeError:
                    pass

    sig = _UpdSig(self)
    worker = _UpdRunnable(sig)
    if not hasattr(self, "_inflight_workers"):
        self._inflight_workers = set()
    self._inflight_workers.add(worker)

    def _on_done(ok: bool, info: object, w=worker, s=sig) -> None:
        self._inflight_workers.discard(w)
        s.deleteLater()
        if getattr(self, "_is_shutting_down", False):
            return
        if not ok or not isinstance(info, dict):
            return
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(AUTO_UPDATE_LAST_CHECK_KEY, int(time.time()))
        latest_ver = str(info.get("version") or "").strip().lstrip("vV")
        if not latest_ver or not is_newer_version(latest_ver, APP_VERSION):
            return
        if latest_ver == get_skipped_update_version():
            return
        self._available_update_info = info
        self._pending_update_info = info
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_update_available"):
            self.ribbon.set_update_available(latest_ver)
        if hasattr(self, "btn_update_pill"):
            self.btn_update_pill.setText(f"✨ Update v{latest_ver} available")
            self.btn_update_pill.setVisible(True)

    sig.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(worker)


def _schedule_startup_integrity_check(self) -> None:
    """Asynchronously runs PRAGMA quick_check(1) on catalog.db (and weekly on thumbnails.db)."""
    import datetime
    import os

    if "PYTEST_CURRENT_TEST" in os.environ or getattr(self, "_is_shutting_down", False):
        return
    if not hasattr(self, "engine") or self.engine is None:
        return
    if str(getattr(self.engine, "catalog_path", ":memory:")) == ":memory:":
        return

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    last_thumb_ts = int(settings.value("db/last_thumb_quick_check_ts", 0) or 0)
    check_thumbs = (now_ts - last_thumb_ts) >= (7 * 86400)

    class _IntegritySig(QObject):
        done = Signal(bool, str, bool, str, bool)

    class _IntegrityRunnable(QRunnable):
        def __init__(self, eng: Any, do_thumbs: bool, sig: _IntegritySig, win: Any = None) -> None:
            super().__init__()
            self.setAutoDelete(False)
            self._eng = eng
            self._do_thumbs = do_thumbs
            self._sig = sig
            self._win = win

        def run(self) -> None:
            c_ok, c_msg = True, "skipped"
            t_ok, t_msg = True, "skipped"
            try:
                if getattr(self, "_is_shutting_down", False) or getattr(self._win, "_is_shutting_down", False):
                    return
                c_ok, c_msg = self._eng.quick_check_catalog()
                if getattr(self, "_is_shutting_down", False) or getattr(self._win, "_is_shutting_down", False):
                    return
                if self._do_thumbs:
                    t_ok, t_msg = self._eng.quick_check_thumbnails()
            except Exception as exc:
                c_ok, c_msg = False, str(exc)
            finally:
                try:
                    self._eng.close_thread_connections()
                except Exception:
                    pass
                try:
                    self._sig.done.emit(c_ok, c_msg, t_ok, t_msg, self._do_thumbs)
                except RuntimeError:
                    pass

    sig = _IntegritySig(self)
    worker = _IntegrityRunnable(self.engine, check_thumbs, sig, self)
    self._retain_pool_worker(worker, sig)

    def _on_done(c_ok: bool, c_msg: str, t_ok: bool, t_msg: str, checked_t: bool, w=worker, s=sig) -> None:
        self._release_pool_worker(w, s)
        if getattr(self, "_is_shutting_down", False):
            return
        if checked_t and t_ok:
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("db/last_thumb_quick_check_ts", now_ts)
        if not c_ok:
            self.show_status_message(f"⚠ Catalog integrity warning: {c_msg}", 9000)
            QMessageBox.warning(
                self,
                "Catalog Integrity Warning",
                f"catalog.db reported an integrity check issue:\n{c_msg}\n\n"
                "Open File → Options → Database to back up or restore your catalog.",
            )
        elif checked_t and not t_ok:
            ans = QMessageBox.warning(
                self,
                "Thumbnail Cache Issue",
                f"thumbnails.db reported an integrity check issue:\n{t_msg}\n\n"
                "Rebuild the thumbnail cache now? (Your photos are completely safe.)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if ans == QMessageBox.Yes:
                self.rebuild_thumbnail_cache()

    sig.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(worker)


def run_deduplicate_media_people_async(mw: Any) -> None:
    """Offload phantom/duplicate person-tag cleanup onto a background QRunnable."""
    if getattr(mw, "_is_shutting_down", False):
        return
    if getattr(mw, "_dedup_media_people_running", False):
        return
    repo = getattr(mw, "catalog_repo", None)
    if repo is None:
        return
    engine = getattr(mw, "engine", None) or getattr(repo, "engine", None)

    class _DedupPeopleSignals(QObject):
        done = Signal()

    class _DedupPeopleWorker(QRunnable):
        def __init__(self, target_repo: Any, target_engine: Any, win: Any, sig: _DedupPeopleSignals) -> None:
            super().__init__()
            self.setAutoDelete(False)
            self._repo = target_repo
            self._engine = target_engine
            self._win = win
            self.signals = sig

        def run(self) -> None:
            try:
                if getattr(self._win, "_is_shutting_down", False):
                    return
                self._repo.deduplicate_media_people()
            except Exception:
                pass
            finally:
                eng = self._engine
                if eng is not None and hasattr(eng, "close_thread_connections"):
                    try:
                        eng.close_thread_connections()
                    except Exception:
                        pass
                try:
                    self.signals.done.emit()
                except RuntimeError:
                    pass

    sig = _DedupPeopleSignals(mw if isinstance(mw, QObject) else None)
    worker = _DedupPeopleWorker(repo, engine, mw, sig)
    mw._dedup_media_people_running = True
    if hasattr(mw, "_retain_pool_worker"):
        mw._retain_pool_worker(worker, sig)
    else:
        bag = getattr(mw, "_inflight_workers", None)
        if bag is None:
            bag = set()
            mw._inflight_workers = bag
        bag.add(worker)

    def _on_done(w: Any = worker, s: Any = sig) -> None:
        mw._dedup_media_people_running = False
        if hasattr(mw, "_release_pool_worker"):
            mw._release_pool_worker(w, s)
        else:
            bag = getattr(mw, "_inflight_workers", None)
            if bag is not None:
                bag.discard(w)
            try:
                s.deleteLater()
            except RuntimeError:
                pass

    sig.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(worker)
