"""
Live portable-drive plug-in, safe-eject, and auto-relink controller for Essentials Photo Gallery.
Receives MainWindow as `mw: Any` (zero imports from `src.ui.main_window`).
"""

from __future__ import annotations

import time
from PySide6.QtWidgets import QFileDialog

import logging
import os
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal

logger = logging.getLogger(__name__)


def _normalize_drive(drv: str) -> str:
    d = str(drv or "").strip().rstrip("\\/").upper()
    if len(d) == 1 and d.isalpha():
        return f"{d}:"
    return d


def _matches_drive(path: str, drives_set: set[str]) -> bool:
    if not path or not drives_set:
        return False
    drv, _ = os.path.splitdrive(str(path))
    return drv.upper() in drives_set


def handle_volume_eject_requested(mw: Any, drives: Sequence[str]) -> int:
    """
    Synchronously releases watched subtrees and any active video source on the ejecting drive(s)
    so Windows Safe Eject succeeds without 'device in use'.
    """
    drives_set = {_normalize_drive(d) for d in drives if _normalize_drive(d)}
    if not drives_set:
        return 0
    released = 0
    watcher = getattr(mw, "folder_watcher", None)
    if watcher is not None and hasattr(watcher, "release_watched_subtree"):
        for drv in sorted(drives_set):
            try:
                removed = watcher.release_watched_subtree(f"{drv}\\")
                released += len(removed) if isinstance(removed, list) else 0
            except Exception as exc:
                logger.debug("release_watched_subtree(%s) error: %s", drv, exc)

    viewer = getattr(mw, "_media_viewer", None)
    if viewer is not None and hasattr(viewer, "release_video_source"):
        cur_p = str(getattr(viewer, "current_media_path", "") or getattr(viewer, "_current_path", "") or "")
        if _matches_drive(cur_p, drives_set):
            try:
                viewer.release_video_source()
                released += 1
            except Exception as exc:
                logger.debug("release_video_source error during eject: %s", exc)
    return released


def handle_volumes_removed(mw: Any, drives: Sequence[str]) -> int:
    """
    Marks monitored roots & descendants on removed drive(s) volume_offline = 1 without deleting
    catalog rows or popping blocking modals.
    """
    drives_set = {_normalize_drive(d) for d in drives if _normalize_drive(d)}
    if not drives_set:
        return 0

    handle_volume_eject_requested(mw, sorted(drives_set))

    engine = getattr(mw, "engine", None)
    if engine is None:
        return 0

    from src.db.folder_tree_ops import collect_descendant_folder_ids

    conn = engine.catalog_conn()
    all_rows = [
        {"id": int(r["id"]), "parent_id": r["parent_id"], "path": str(r["path"])}
        for r in conn.execute("SELECT id, parent_id, path FROM folders;").fetchall()
    ]
    matched_roots = [
        int(r["id"])
        for r in all_rows
        if r.get("parent_id") is None and _matches_drive(r["path"], drives_set)
    ]
    if not matched_roots:
        return 0

    offline_ids = collect_descendant_folder_ids(all_rows, matched_roots, include_base=True)
    if offline_ids:
        with engine.write_lock:
            for i in range(0, len(offline_ids), 500):
                chunk = offline_ids[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                conn.execute(
                    f"UPDATE folders SET volume_offline = 1 WHERE id IN ({ph}) AND COALESCE(volume_offline, 0) = 0;",
                    chunk,
                )
            conn.commit()

    if hasattr(mw, "_media_meta_lookup"):
        mw._media_meta_lookup.clear()
    if hasattr(mw, "left_nav_dock"):
        if hasattr(mw, "_mark_nav_dirty"):
            mw._mark_nav_dirty({"folders", "albums"})
        if hasattr(mw.left_nav_dock, "refresh_folders_only"):
            mw.left_nav_dock.refresh_folders_only()
        elif hasattr(mw, "refresh_navigation_and_autocomplete"):
            mw.refresh_navigation_and_autocomplete()

    label_str = ", ".join(sorted(drives_set))
    if hasattr(mw, "statusBar") and mw.statusBar() is not None:
        mw.statusBar().showMessage(
            f"Drive {label_str} disconnected — cached thumbnails remain browsable", 5000
        )
    return len(offline_ids)


def _format_reconnected_toast(events: Sequence[dict[str, Any]]) -> str:
    if not events:
        return ""
    if len(events) == 1:
        ev = events[0]
        label = str(ev.get("volume_label") or os.path.basename(str(ev.get("new_path") or "").rstrip("\\/")) or "drive")
        old_d = str(ev.get("old_drive") or "").upper()
        new_d = str(ev.get("new_drive") or "").upper()
        if old_d and new_d and old_d != new_d:
            return f"✓ Reconnected '{label}' ({old_d} → {new_d})"
        if new_d:
            return f"✓ Reconnected '{label}' ({new_d})"
        return f"✓ Reconnected '{label}'"
    return f"✓ Reconnected {len(events):,} library folders"


def apply_volumes_reconnected(mw: Any, events: Sequence[dict[str, Any]]) -> None:
    """Applies GUI-thread refresh after roots auto-relink or reconnect at their original path."""
    if not events:
        return
    watcher = getattr(mw, "folder_watcher", None)
    if watcher is not None and hasattr(watcher, "update_watched_paths"):
        try:
            watcher.update_watched_paths()
        except Exception:
            pass
    if hasattr(mw, "_media_meta_lookup"):
        mw._media_meta_lookup.clear()
    fpc = getattr(mw, "_folder_path_cache", None)
    if isinstance(fpc, dict):
        fpc.clear()

    # Clear resolved offline roots from LibraryAlertBanner if present
    banner = getattr(mw, "_library_alert_banner", None)
    if banner is not None and hasattr(banner, "current_offline_roots"):
        resolved_ids = {int(ev.get("id", 0) or 0) for ev in events}
        remaining = [r for r in banner.current_offline_roots() if int(r.get("id", 0) or 0) not in resolved_ids]
        banner.dismiss_offline()
        if remaining:
            banner.show_offline_roots(remaining)

    if hasattr(mw, "refresh_navigation_and_autocomplete"):
        try:
            mw.refresh_navigation_and_autocomplete()
        except Exception:
            pass
    if hasattr(mw, "rebuild_and_run_query"):
        try:
            mw.rebuild_and_run_query()
        except Exception:
            pass

    xmp_daemon = getattr(mw, "xmp_daemon", None)
    if xmp_daemon is not None and hasattr(xmp_daemon, "notify_dirty"):
        try:
            xmp_daemon.notify_dirty()
        except Exception:
            pass

    toast = _format_reconnected_toast(events)
    if toast and hasattr(mw, "statusBar") and mw.statusBar() is not None:
        mw.statusBar().showMessage(toast, 5000)


class _VolumeArrivalSignals(QObject):
    done = Signal(list)


class _VolumeArrivalWorker(QRunnable):
    """Off-thread reconnect/auto-relink scan for newly arrived drives."""

    def __init__(self, engine: Any, mounted_volumes: Sequence[Any] | None = None) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self._mounted_volumes = mounted_volumes
        self.signals = _VolumeArrivalSignals()

    def run(self) -> None:
        events: list[dict[str, Any]] = []
        try:
            from src.db.folder_tree_ops import auto_relink_offline_roots_by_volume, collect_descendant_folder_ids

            events.extend(
                auto_relink_offline_roots_by_volume(self.engine, mounted_volumes=self._mounted_volumes)
            )
            relinked_ids = {int(ev.get("id", 0) or 0) for ev in events}

            # Also clear volume_offline = 0 for offline roots whose original path is back online
            conn = self.engine.catalog_conn()
            offline_roots = conn.execute(
                """
                SELECT id, path, name, volume_label
                FROM folders
                WHERE parent_id IS NULL AND COALESCE(volume_offline, 0) = 1;
                """
            ).fetchall()
            all_rows: list[dict[str, Any]] | None = None
            for r in offline_roots:
                fid = int(r["id"])
                fpath = str(r["path"])
                if fid in relinked_ids or not os.path.isdir(fpath):
                    continue
                if all_rows is None:
                    all_rows = [
                        {"id": int(fr["id"]), "parent_id": fr["parent_id"], "path": str(fr["path"])}
                        for fr in conn.execute("SELECT id, parent_id, path FROM folders;").fetchall()
                    ]
                subtree = collect_descendant_folder_ids(all_rows, [fid], include_base=True)
                with self.engine.write_lock:
                    for i in range(0, len(subtree), 500):
                        chunk = subtree[i : i + 500]
                        ph = ",".join("?" for _ in chunk)
                        conn.execute(
                            f"UPDATE folders SET volume_offline = 0 WHERE id IN ({ph}) AND COALESCE(volume_offline, 0) = 1;",
                            chunk,
                        )
                    conn.commit()
                drv, _ = os.path.splitdrive(fpath)
                events.append(
                    {
                        "id": fid,
                        "old_path": fpath,
                        "new_path": fpath,
                        "old_drive": drv.upper(),
                        "new_drive": drv.upper(),
                        "volume_label": str(r["volume_label"] or r["name"] or ""),
                        "updated_folders": len(subtree),
                    }
                )
        except Exception as exc:
            logger.debug("Volume arrival reconciliation failed: %s", exc)
        finally:
            try:
                self.engine.close_thread_connections()
            except Exception:
                pass
            try:
                self.signals.done.emit(events)
            except RuntimeError:
                pass


def run_volumes_arrived_sync(
    mw: Any,
    mounted_volumes: Sequence[Any] | None = None,
) -> list[dict[str, Any]]:
    """Direct synchronous reconnect helper (useful for deterministic unit tests)."""
    engine = getattr(mw, "engine", None)
    if engine is None:
        return []
    captured: list[dict[str, Any]] = []
    worker = _VolumeArrivalWorker(engine, mounted_volumes=mounted_volumes)
    worker.signals.done.connect(captured.extend)
    worker.run()
    if captured:
        apply_volumes_reconnected(mw, captured)
    return captured


def handle_volumes_arrived(mw: Any, drives: Sequence[str], *, debounce_ms: int = 1200) -> None:
    """Debounces newly arrived drives and dispatches an off-thread auto-relink scan."""
    _ = drives
    engine = getattr(mw, "engine", None)
    if engine is None:
        return

    def _start() -> None:
        if getattr(mw, "_is_shutting_down", False):
            return
        active = getattr(mw, "_volume_arrival_workers", None)
        if active is None:
            active = set()
            mw._volume_arrival_workers = active
        worker = _VolumeArrivalWorker(engine)
        worker.setAutoDelete(False)
        worker.signals.setParent(mw if isinstance(mw, QObject) else None)
        active.add(worker)

        def _on_done(events: list[dict[str, Any]]) -> None:
            active.discard(worker)
            try:
                worker.signals.deleteLater()
            except RuntimeError:
                pass
            if events and not getattr(mw, "_is_shutting_down", False):
                apply_volumes_reconnected(mw, events)

        worker.signals.done.connect(_on_done, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(worker)

    timer = getattr(mw, "_volume_arrival_timer", None)
    if timer is None:
        timer = QTimer(mw if isinstance(mw, QObject) else None)
        timer.setSingleShot(True)
        timer.timeout.connect(_start)
        mw._volume_arrival_timer = timer
    timer.start(int(debounce_ms))

# Consolidated reconciliation, alert banner & volume event handlers

def _on_startup_reconciliation_completed(
    self, added: int, modified: int, deleted: int, folders_changed: int
) -> None:
    import time

    media_changed = (added > 0 or modified > 0 or deleted > 0)
    if media_changed or folders_changed > 0:
        self._media_meta_lookup.clear()
        modify_only = (added <= 0 and deleted <= 0 and folders_changed <= 0)
        affects_scope = self._watcher_delta_affects_current_scope([], modify_only=modify_only)
        if media_changed and not modify_only:
            # Stagger scoped nav updates across event-loop ticks so startup never stalls the GUI
            self.refresh_navigation_and_autocomplete({"folders", "dates", "albums"})
            QTimer.singleShot(
                250,
                lambda: self.refresh_navigation_and_autocomplete({"tags", "people", "ratings"}),
            )
            QTimer.singleShot(
                600,
                lambda: self.refresh_navigation_and_autocomplete({"places", "cameras"}),
            )
        elif folders_changed > 0:
            # Only folder metadata changed (0 added/deleted media): refresh folders only
            self.refresh_navigation_and_autocomplete({"folders"})
        if affects_scope and (added > 0 or deleted > 0):
            self.rebuild_and_run_query()
        self._last_watcher_delta_flush_ts = time.monotonic()
        if hasattr(self, "_pending_watcher_delta"):
            pend = self._pending_watcher_delta
            pend["added"] = 0
            pend["modified"] = 0
            pend["deleted"] = 0
            pend["folders_changed"] = 0
            pend["folders"].clear()
        if hasattr(self, "_watcher_delta_timer") and self._watcher_delta_timer.isActive():
            self._watcher_delta_timer.stop()
        parts: list[str] = []
        if added > 0:
            parts.append(f"+{added} item(s)")
        if modified > 0:
            parts.append(f"~{modified} item(s)")
        if deleted > 0:
            parts.append(f"-{deleted} item(s)")
        if folders_changed > 0:
            parts.append(f"{folders_changed} folder(s)")
        self.statusBar().showMessage(f"✓ Startup sync: {', '.join(parts)}", 4000)
        if (
            added > 0
            and getattr(self, "find_people_enabled", True)
            and self._are_face_models_installed()
        ):
            self.start_face_detection()
    QTimer.singleShot(3500, self._start_ocr_worker)
    QTimer.singleShot(4500, self._start_semantic_worker)
    QTimer.singleShot(9500, self._maybe_start_startup_face_scan)
    QTimer.singleShot(10000, self._start_signature_backfill_worker)
    QTimer.singleShot(14000, self._start_focal35_backfill_worker)


def _ensure_library_alert_banner(self) -> Any:
    banner = getattr(self, "_library_alert_banner", None)
    if banner is not None:
        return banner
    from PySide6.QtWidgets import QToolBar
    from src.ui.library_status_banners import LibraryAlertBanner

    banner = LibraryAlertBanner(self, theme_name=getattr(self, "current_theme", "wlpg_aero"))
    banner.locate_folder_requested.connect(self._on_alert_locate_folder)
    banner.folder_manager_requested.connect(lambda fid: self.open_folder_manager(fid or None))
    banner.review_offline_missing_requested.connect(self._on_alert_review_offline_missing)
    self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
    tb = QToolBar("Library Status Alerts", self)
    tb.setObjectName("LibraryAlertToolBar")
    tb.setMovable(False)
    tb.setFloatable(False)
    tb.setContentsMargins(0, 0, 0, 0)
    tb.setStyleSheet("QToolBar#LibraryAlertToolBar { border: none; spacing: 0; padding: 0; margin: 0; }")
    tb.addWidget(banner)
    self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
    self._library_alert_banner = banner
    self._library_alert_toolbar = tb
    return banner


def _on_alert_locate_folder(self, folder_id: int, folder_path: str) -> None:
    chosen = QFileDialog.getExistingDirectory(
        self,
        f"Locate Missing Folder ({os.path.basename(folder_path) or folder_path})",
        os.path.dirname(folder_path) if os.path.dirname(folder_path) else "",
    )
    if chosen and os.path.isdir(chosen):
        self.catalog_repo.relocate_folder_tree(int(folder_id), chosen)
        self.folder_watcher.update_watched_paths()
        self.scan_folder(chosen, include_subfolders=True)
        self.statusBar().showMessage(f"Relocated library folder to {chosen}", 4000)
        if self._library_alert_banner is not None:
            self._library_alert_banner.dismiss_offline()
        self._media_meta_lookup.clear()
        self.refresh_navigation_and_autocomplete()


def _on_alert_review_offline_missing(self) -> None:
    from src.ui.main_window_albums import activate_builtin_smart_album
    activate_builtin_smart_album(self, "maintenance:offline_missing")


def _on_missing_root_folders_detected(self, missing_roots: list[dict[str, object]]) -> None:
    """Shows one non-blocking banner summarizing newly detected offline root folders."""
    if not missing_roots:
        return
    from src.ui.library_status_banners import load_quiet_offline_root_paths, normalize_root_path

    quiet = load_quiet_offline_root_paths()
    new_roots: list[dict[str, object]] = []
    for item in missing_roots:
        fid = int(item.get("id", 0) or 0)
        f_path = str(item.get("path", "") or "")
        if not fid or fid in self._missing_roots_prompted:
            continue
        if normalize_root_path(f_path) in quiet:
            continue
        self._missing_roots_prompted.add(fid)
        new_roots.append(dict(item))
    if new_roots:
        self._ensure_library_alert_banner().show_offline_roots(new_roots)


def _on_mass_missing_detected(self, items: list[dict[str, object]]) -> None:
    """Shows a non-blocking banner when the mass-disappearance safety brake trips."""
    if items:
        self._ensure_library_alert_banner().show_mass_missing(items)


def _on_volumes_reconnected(self, events: list[dict[str, object]]) -> None:
    from src.ui.portable_drive_controller import apply_volumes_reconnected
    apply_volumes_reconnected(self, events)


def _on_win32_volume_event(self, event_kind: str, drives: list[str]) -> None:
    from src.ui import portable_drive_controller as pdc
    if event_kind == "query_remove":
        pdc.handle_volume_eject_requested(self, drives)
    elif event_kind == "removed":
        pdc.handle_volumes_removed(self, drives)
    elif event_kind == "arrived":
        pdc.handle_volumes_arrived(self, drives)
