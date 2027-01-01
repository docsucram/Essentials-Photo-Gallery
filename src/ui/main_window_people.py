"""
People, Face Detection, Face Crop, and Batch People handlers extracted from
src/ui/main_window.py for Essentials Photo Gallery.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from src.utils.runtime_helpers import CancellationFlag


def _are_face_models_installed(mw: Any) -> bool:
    """Returns True when InsightFace and its ONNX model files exist locally without importing onnxruntime or cv2."""
    import importlib.util
    from pathlib import Path

    try:
        if importlib.util.find_spec("insightface") is None:
            return False
        models_root = Path.home() / ".insightface" / "models"
        for candidate in ("buffalo_l", "buffalo_s"):
            model_dir = models_root / candidate
            if model_dir.is_dir() and any(model_dir.glob("*.onnx")):
                return True
        return False
    except Exception:
        return False


def _maybe_start_startup_face_scan(mw: Any) -> None:
    """Starts background face scanning shortly after startup only when models are already installed."""
    if mw._is_shutting_down or getattr(mw, "_workers_paused", False):
        return
    if not getattr(mw, "find_people_enabled", True):
        return
    if "PYTEST_CURRENT_TEST" in os.environ:
        return
    if mw._are_face_models_installed():
        mw.start_face_detection()


def start_face_detection(
    mw, force_rescan: bool = False, prompt_if_missing: bool = False
) -> None:
    """Launches background FaceDetectionWorker on self.face_pool if not already running."""
    if mw._is_shutting_down:
        return
    if mw._face_worker is not None:
        return
    if not force_rescan and not prompt_if_missing and getattr(mw, "_active_semantic_worker", None) is not None:
        mw._deferred_face_start = True
        return
    allow_download = False
    if not mw._are_face_models_installed():
        if not prompt_if_missing:
            return
        try:
            from src.core.face_engine import FaceEngine

            probe = FaceEngine.probe_status()
            if not probe.get("insightface_installed"):
                mw.show_status_message(
                    "Face recognition backend (InsightFace) is not installed in this build.",
                    6000,
                )
                if not getattr(mw, "_warned_insightface_missing", False):
                    mw._warned_insightface_missing = True
                    QMessageBox.information(
                        mw,
                        "InsightFace Not Installed",
                        "Automatic face detection requires InsightFace, which is not installed in this build.\n\n"
                        "You can still tag people manually, or install InsightFace to enable automatic face detection and scanning.",
                    )
                return
        except Exception:
            return
        reply = QMessageBox.question(
            mw,
            "Download Face Recognition Models",
            "AI face recognition models (~280 MB) are not downloaded yet.\n\n"
            "Download them now to scan and group people?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return
        allow_download = True
    mw._face_cancel.clear()
    cpu_count = os.cpu_count() or 4
    batch_size = 25 if cpu_count <= 4 else 50
    throttle_ms = 65 if cpu_count <= 4 else 25
    from src.workers.face_worker import FaceDetectionWorker

    worker = FaceDetectionWorker(
        engine=mw.engine,
        cancel_flag=mw._face_cancel,
        batch_size=batch_size,
        throttle_ms=throttle_ms,
        force_rescan=force_rescan,
        allow_model_download=allow_download,
    )
    worker.signals.status_message.connect(mw.on_face_status_message)
    worker.signals.batch_progressed.connect(mw.on_face_batch_progressed)
    worker.signals.suggestions_updated.connect(mw.on_face_suggestions_updated)
    worker.signals.worker_finished.connect(mw.on_face_worker_finished)
    mw._face_worker = worker
    mw._face_phase = "init"
    mw._face_status_text = "Faces: Starting face scan..."
    mw._update_worker_monitor()
    mw._retain_pool_worker(worker)
    worker.signals.worker_finished.connect(
        lambda *_args, w=worker: mw._release_pool_worker(w)
    )
    mw.face_pool.start(worker)


def stop_face_detection(mw: Any) -> None:
    """Requests cancellation of background FaceDetectionWorker."""
    mw._face_cancel.set()


def on_face_status_message(mw: Any, message: str) -> None:
    """Updates status text when FaceDetectionWorker transitions between stages."""
    if mw._face_worker is not None:
        clean_msg = message
        if "Downloading" in message:
            mw._face_phase = "download"
            clean_msg = message
            mw.show_status_message(message, 6000)
        elif "Loading" in message:
            mw._face_phase = "load"
            clean_msg = message
            mw.show_status_message(message, 3500)
        elif "Stage 1" in message:
            mw._face_phase = "verify"
            clean_msg = "Verifying face tags (1/2)..."
        elif "Stage 2" in message or "Scanning" in message:
            mw._face_phase = "scan"
            clean_msg = "Finding people (2/2)..."
        elif "Stage 3:" in message:
            mw._face_phase = "match"
            clean_msg = "Computing face clusters..."
        elif "Stage 4:" in message:
            mw._face_phase = "match"
            clean_msg = "Grouping face suggestions..."
        mw._face_status_text = f"Faces: {clean_msg}"
        mw._update_worker_monitor()


def on_face_batch_progressed(mw: Any, current: int, total: int) -> None:
    """Updates status bar and BatchPeopleView when face scanning makes progress."""
    phase = getattr(mw, "_face_phase", "scan")
    phase_label = "Verifying face tags (1/2)" if phase == "verify" else "Finding people (2/2)"
    if total > 0 and current <= total:
        pct = int((current / total) * 100)
        mw._face_status_text = f"Faces: {phase_label}: {current:,}/{total:,} ({pct}%)"
    elif total > 0:
        mw._face_status_text = f"Faces: {phase_label}: {current:,}/{total:,}"
    elif mw._face_worker is not None:
        mw._face_status_text = f"Faces: {phase_label}..."
    else:
        mw._face_status_text = "Faces: Idle"
    if getattr(mw, "_batch_people_view", None) is not None:
        mw._batch_people_view.set_scan_progress(current, total)
    mw._update_worker_monitor()


def on_face_suggestions_updated(mw: Any) -> None:
    """Debounced refresh of People tree, carousel, and BatchPeopleView when new face suggestions arrive."""
    timer = getattr(mw, "_face_suggestions_debounce_timer", None)
    if timer is None:
        timer = QTimer(mw)
        timer.setSingleShot(True)
        timer.timeout.connect(mw._flush_face_suggestions_updated)
        mw._face_suggestions_debounce_timer = timer
    timer.start(600)


def _flush_face_suggestions_updated(mw: Any) -> None:
    if getattr(mw, "_is_shutting_down", False):
        return
    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock.isHidden():
        mw._mark_nav_dirty({"people"})
    elif (
        getattr(mw, "_face_worker", None) is not None
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        # Defer full synchronous People tree rebuild while background face scan is active;
        # on_face_worker_finished() will perform a single clean refresh once done.
        mw._mark_nav_dirty({"people"})
    elif hasattr(mw.left_nav_dock, "refresh_people_only"):
        import time
        mw._last_face_nav_refresh_ts = time.monotonic()
        people = mw.left_nav_dock.refresh_people_only(mw.catalog_repo)
        mw.ribbon.populate_face_carousel(people)
    else:
        import time
        mw._last_face_nav_refresh_ts = time.monotonic()
        mw.refresh_navigation_and_autocomplete({"people", "albums"})
    bpv = getattr(mw, "_batch_people_view", None)
    if bpv is not None and mw.central_stack.currentWidget() == bpv:
        bpv.refresh_suggestions(debounce=True)


def on_face_worker_finished(mw: Any, total_faces: int) -> None:
    """Cleans up active worker reference and updates status bar and BatchPeopleView."""
    mw._face_worker = None
    mw._face_phase = "idle"
    mw._face_status_text = "Faces: Idle"
    mw._update_worker_monitor()
    bpv = getattr(mw, "_batch_people_view", None)
    if bpv is not None:
        bpv.set_scan_progress(0, 0)
        if mw.central_stack.currentWidget() == bpv:
            bpv.refresh_suggestions(debounce=True)
    dirty_sections = getattr(mw, "_nav_dirty_sections", None)
    people_dirty = bool(dirty_sections and "people" in dirty_sections)
    if total_faces > 0 or people_dirty:
        if dirty_sections is not None:
            dirty_sections.discard("people")
        if total_faces > 0:
            mw.statusBar().showMessage(f"✓ Face scan complete: {total_faces:,} face(s) found", 4000)
        mw.refresh_people_navigation_and_autocomplete()
    if (
        getattr(mw, "_deferred_semantic_start", False)
        and not getattr(mw, "_is_shutting_down", False)
        and not getattr(mw, "_workers_paused", False)
        and hasattr(mw, "_start_semantic_worker")
    ):
        mw._deferred_semantic_start = False
        QTimer.singleShot(250, mw._start_semantic_worker)


def _restore_docks_after_batch_people(mw: Any) -> None:
    """Restores left navigation and right tag docks when leaving BatchPeopleView."""
    if getattr(mw, "_batch_people_view", None) is not None:
        mw.batch_people_view.set_use_ribbon_mode(False)
    if hasattr(mw, "_prev_ribbon_tab"):
        delattr(mw, "_prev_ribbon_tab")
    is_nav_vis = getattr(mw, "_nav_dock_was_visible", True)
    mw.left_nav_dock.setVisible(is_nav_vis)
    if is_nav_vis:
        mw.left_nav_dock.show()
        mw.left_nav_dock.setMinimumWidth(190)
        mw.resizeDocks([mw.left_nav_dock], [230], Qt.Horizontal)
        mw._flush_nav_dirty_if_needed()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "btn_toggle_nav_pane"):
        mw.ribbon.btn_toggle_nav_pane.setChecked(is_nav_vis)
    mw.right_tag_dock.show()
    mw.right_tag_dock.setVisible(True)
    mw.right_tag_dock.set_view_mode("grid")


def open_people_directory_view(mw: Any) -> None:
    """Opens Immich / Google Photos inspired People Directory grid."""
    from src.ui.main_window_nav_helpers import clear_filters_for_people_directory

    mw._restore_docks_after_batch_people()
    clear_filters_for_people_directory(mw)
    mw.grid_view.set_person_header(None)
    mw.card_delegate.set_face_crop_person_id(None)
    pdv = mw.people_directory_view
    mw.central_stack.setCurrentWidget(pdv)
    mw.ribbon.set_active_mode("people")
    from src.ui.batch_people_zoom_helpers import enter_people_directory_zoom; enter_people_directory_zoom(mw)
    pdv.refresh_directory()
    mw.scope_bar.set_scope_label("People directory")
    mw.ribbon.set_scope_label("People")
    mw._update_status_counts()
    mw._push_nav_state({"view": "people_directory"})


def _on_directory_person_selected(mw: Any, person_id: int) -> None:
    """Navigates from People Directory into a single person's photo timeline."""
    mw._active_map_media_ids = None
    if hasattr(mw, "left_nav_dock"):
        mw.left_nav_dock.select_person(person_id)


def _on_directory_unnamed_selected(mw: Any, face_ids: list[int], thumb_blob: bytes | None) -> None:
    """Navigates from People Directory to view photos containing this unnamed person."""
    if not face_ids:
        return

    # Clear any prior person/folder/tag/rating/search filters so the unnamed person's photos are not filtered out
    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock is not None:
        mw.left_nav_dock.clear_all_filters(emit_signal=False)
    mw._search_text = ""
    mw._active_bbox = None
    if hasattr(mw, "scope_bar"):
        mw.scope_bar.clear_search_input()
    if hasattr(mw, "_hybrid_search"):
        mw._hybrid_search.reset()

    conn = mw.engine.catalog_conn()
    mids: list[int] = []
    for i in range(0, len(face_ids), 500):
        chunk = face_ids[i : i + 500]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT DISTINCT media_id FROM media_people WHERE id IN ({placeholders});",
            chunk,
        ).fetchall()
        mids.extend(r[0] for r in rows)
    mids = list(dict.fromkeys(mids))

    mw._active_map_media_ids = set(mids)
    mw._active_map_location_label = None
    mw._active_special_people_filter = "unnamed_person"
    mw._active_special_people_label = "Unnamed person"
    mw.central_stack.setCurrentWidget(mw.grid_view)
    mw.ribbon.set_active_mode("grid")
    mw.person_header_bar.load_unnamed_person(face_ids, thumb_blob, photo_count=len(mids))
    mw.grid_view.person_header_bar.show()
    mw.grid_view._update_top_bars_geometry()
    mw._update_scope_bar_visibility()
    mw.rebuild_and_run_query()
    mw.scope_bar.set_scope_label("People to Name")
    mw.ribbon.set_scope_label("People")
    mw._push_nav_state({
        "view": "unnamed_person",
        "face_ids": list(face_ids),
        "thumb_blob": thumb_blob,
        "media_ids": mids,
    })


def _on_unnamed_person_named(mw: Any, name: str, face_ids: list[int]) -> None:
    """Assigns a name to an unnamed person group directly from the Person Header Bar."""
    mw.people_directory_view._on_name_cluster(name, face_ids)
    conn = mw.engine.catalog_conn()
    p = conn.execute("SELECT id FROM people WHERE name = ? COLLATE NOCASE;", (name.strip(),)).fetchone()
    if p:
        mw._active_map_media_ids = None
        mw.left_nav_dock.select_person(int(p[0]))


def _on_person_view_mode_changed(mw: Any, mode: str) -> None:
    """Toggles between full photos and face crops in the grid view."""
    mw._face_crop_cancel.set()
    mw.card_delegate._scaled_pixmap_cache.clear()
    if mode == "crops":
        selected_pids = mw.left_nav_dock.current_filter_state().get("person_ids", ())
        pid = selected_pids[0] if selected_pids else None
        mw.card_delegate.set_face_crop_person_id(pid)
        if pid is not None:
            mw._face_crop_cancel = CancellationFlag()
            from src.ui.main_window_commands import _FaceCropPreloadSignals, _FaceCropPreloadWorker
            signals = _FaceCropPreloadSignals(mw)
            signals.crop_ready.connect(mw._on_face_crop_ready)
            signals.progress.connect(mw._on_face_crop_progress)
            signals.finished.connect(mw._on_face_crop_finished)
            worker = _FaceCropPreloadWorker(mw.engine, pid, signals, mw._face_crop_cancel)
            mw._retain_pool_worker(worker, signals)
            signals.finished.connect(
                lambda *_args, w=worker, s=signals: mw._release_pool_worker(w, s)
            )
            mw.thumbnail_pool.start(worker)
    else:
        mw._face_crop_status_text = ""
        mw.card_delegate.set_face_crop_person_id(None)
        mw._update_worker_monitor()
    mw.grid_view._sync_metrics_and_scrollbar()
    mw._prefetch_visible_thumbnails()


def _on_face_crop_ready(mw: Any, media_id: int, person_id: int, webp_blob: bytes) -> None:
    """Stores preloaded face crop pixmap into delegate cache and refreshes view."""
    if webp_blob and getattr(mw.card_delegate, "face_crop_person_id", None) == person_id:
        pm = QPixmap()
        if pm.loadFromData(webp_blob):
            mw.card_delegate._face_crop_cache[(media_id, person_id)] = pm
            mw.grid_view.viewport().update()


def _on_face_crop_progress(mw: Any, current: int, total: int) -> None:
    """Updates worker monitor status while face crops are generating."""
    if total > 0 and current <= total:
        mw._face_crop_status_text = f"Generating face crops: {current}/{total}"
    else:
        mw._face_crop_status_text = ""
    mw._update_worker_monitor()


def _on_face_crop_finished(mw: Any) -> None:
    """Clears face crop status text when preload worker completes."""
    mw._face_crop_status_text = ""
    mw._update_worker_monitor()
    mw.grid_view.viewport().update()


def invalidate_face_crop_ui(
    mw, media_id: int | None = None, person_ids: Sequence[int] = ()
) -> None:
    """
    Invalidates in-memory face crop caches, refreshes active person header avatar/counts,
    and marks grid view dirty when face regions are modified in Single Image View or Grid View.
    """
    if mw.central_stack.currentWidget() == getattr(mw, "_media_viewer", None):
        mw._viewer_faces_dirty = True

    if hasattr(mw, "card_delegate"):
        if media_id is not None:
            mw.card_delegate.invalidate_face_crops(media_id=int(media_id))
        for pid in person_ids:
            if pid and int(pid) > 0:
                mw.card_delegate.invalidate_face_crops(person_id=int(pid))
        if media_id is None and not person_ids:
            mw.card_delegate.invalidate_face_crops()

    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        cur_pid = getattr(mw.person_header_bar, "current_person_id", None)
        if cur_pid is not None and int(cur_pid) > 0:
            if not person_ids or int(cur_pid) in {int(p) for p in person_ids if p}:
                mw.person_header_bar.load_person(int(cur_pid), preserve_view_mode=True)

    active_crop_pid = getattr(mw.card_delegate, "face_crop_person_id", None)
    if active_crop_pid is not None and mw.central_stack.currentWidget() == mw.grid_view:
        mw._face_crop_cancel.set()
        mw._face_crop_cancel = CancellationFlag()
        from src.ui.main_window_commands import _FaceCropPreloadSignals, _FaceCropPreloadWorker
        signals = _FaceCropPreloadSignals(mw)
        signals.crop_ready.connect(mw._on_face_crop_ready)
        signals.progress.connect(mw._on_face_crop_progress)
        signals.finished.connect(mw._on_face_crop_finished)
        worker = _FaceCropPreloadWorker(
            mw.engine, int(active_crop_pid), signals, mw._face_crop_cancel
        )
        mw._retain_pool_worker(worker, signals)
        signals.finished.connect(
            lambda *_args, w=worker, s=signals: mw._release_pool_worker(w, s)
        )
        mw.thumbnail_pool.start(worker)
    if hasattr(mw, "grid_view"):
        mw.grid_view.viewport().update()


def _on_people_special_filter(mw: Any, filter_kind: str) -> None:
    """Filters catalog media by WLPG special people criteria: all_people, detected_untagged, untagged."""
    conn = mw.engine.catalog_conn()
    if filter_kind == "all_people":
        rows = conn.execute(
            "SELECT DISTINCT media_id FROM media_people WHERE state IN (0, 1);"
        ).fetchall()
        label = "All tagged or detected"
    elif filter_kind == "detected_untagged":
        rows = conn.execute(
            "SELECT DISTINCT media_id FROM media_people WHERE state = 0;"
        ).fetchall()
        label = "All detected but not tagged"
    elif filter_kind == "untagged":
        rows = conn.execute(
            "SELECT id FROM media WHERE id NOT IN (SELECT DISTINCT media_id FROM media_people WHERE state IN (0, 1));"
        ).fetchall()
        label = "Not tagged or detected"
    else:
        return

    mids = {int(r[0]) for r in rows}
    mw._active_special_people_filter = filter_kind
    mw._active_special_people_label = label
    mw._active_map_media_ids = mids
    if mw.central_stack.currentWidget() != mw.grid_view:
        mw.central_stack.setCurrentWidget(mw.grid_view)
        mw.ribbon.set_active_mode("grid")
    mw.grid_view.set_person_header(None)
    mw.card_delegate.set_face_crop_person_id(None)
    folder_name = mw.left_nav_dock.selected_folder_name()
    mw.scope_bar.set_scope_label(f"Folder: {folder_name}" if folder_name else None)
    mw.ribbon.set_scope_label(label)
    mw._update_scope_bar_visibility()
    mw._push_nav_state({
        "view": "grid_special_people",
        "special_filter": filter_kind,
        "media_ids": list(mids),
    })
    mw.rebuild_and_run_query()


def _on_clear_special_people_filter(mw: Any) -> None:
    """Removes the special people filter chip and restores the normal folder/global view."""
    mw._active_special_people_filter = None
    mw._active_special_people_label = None
    mw._active_map_media_ids = None
    mw.grid_view.set_person_header(None)
    folder_name = mw.left_nav_dock.selected_folder_name()
    mw.scope_bar.set_scope_label(f"Folder: {folder_name}" if folder_name else None)
    mw.ribbon.set_scope_label(folder_name or "All photos and videos")
    mw._update_scope_bar_visibility()
    mw.rebuild_and_run_query()


def _on_face_crop_batch_ready(
    mw, token: int, person_id: int, decoded_items: list[tuple[int, QImage]]
) -> None:
    if mw._is_shutting_down or token != mw._face_crop_token:
        return
    if not hasattr(mw, "card_delegate") or mw.card_delegate.face_crop_person_id != person_id:
        return
    for mid, qimg in decoded_items:
        if not qimg.isNull():
            mw.card_delegate._face_crop_cache[(int(mid), int(person_id))] = QPixmap.fromImage(qimg)
            mw.catalog_model.notify_pixmap_ready(int(mid))


def on_selection_person_added(mw: Any, person_name: str) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if not target_ids or not person_name.strip():
        return
    pids_added: list[int] = []
    for mid in target_ids:
        pid = mw.catalog_repo.assign_person(mid, person_name.strip())
        pids_added.append(int(pid))
        mw.invalidate_face_crop_ui(media_id=int(mid), person_ids=[int(pid)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    summary = mw.catalog_repo.get_selection_summary(target_ids)
    mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    mw.show_status_message(f"✓ Tagged '{person_name.strip()}' in {len(target_ids)} item(s)", 3000)


def on_selection_person_removed(mw: Any, person_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if not target_ids:
        return
    for mid in target_ids:
        mw.catalog_repo.remove_person_tag(mid, person_id)
        mw.invalidate_face_crop_ui(media_id=int(mid), person_ids=[int(person_id)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    summary = mw.catalog_repo.get_selection_summary(target_ids)
    mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))


def on_locate_person_face_requested(mw: Any, person_id: int, person_name: str) -> None:
    """Enters interactive face positioning on the open photo for the specified person with auto-snap."""
    if not mw._is_active_lazy_view("_media_viewer"):
        sel = mw.get_active_target_ids()
        if not sel:
            return
        mw.open_single_viewer(sel[0])
    if getattr(mw, "_media_viewer", None) is not None:
        mid = mw.media_viewer.current_media_id
        best_rect = None
        if mid is not None:
            untagged = mw.catalog_repo.get_untagged_faces_for_media(int(mid))
            if untagged:
                best_u = untagged[0]
                conn = mw.engine.catalog_conn()
                p_row = conn.execute("SELECT centroid_embedding FROM people WHERE id = ?;", (int(person_id),)).fetchone()
                if p_row and p_row["centroid_embedding"]:
                    import numpy as np
                    from src.core.face_matcher import deserialize_embedding
                    p_vec = deserialize_embedding(bytes(p_row["centroid_embedding"]))
                    if p_vec.ndim > 1:
                        p_vec = p_vec[0]
                    best_sim = -1.0
                    for u in untagged:
                        if u.get("embedding"):
                            u_vec = deserialize_embedding(bytes(u["embedding"]))
                            if u_vec.ndim > 1:
                                u_vec = u_vec[0]
                            sim = float(np.dot(p_vec, u_vec))
                            if sim > best_sim:
                                best_sim = sim
                                best_u = u
                best_rect = (
                    float(best_u.get("rect_x") or 0.38),
                    float(best_u.get("rect_y") or 0.30),
                    float(best_u.get("rect_w") or 0.22),
                    float(best_u.get("rect_h") or 0.22),
                )
        mw.media_viewer.start_face_tag_mode_for_person(int(person_id), str(person_name), initial_rect=best_rect)


def on_link_person_face_requested(mw: Any, person_id: int, face_id: int) -> None:
    """Links a boxless person tag directly to a detected face box."""
    mw.catalog_repo.assign_face_to_person(int(face_id), int(person_id))
    mw.invalidate_face_crop_ui(person_ids=[int(person_id)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        mw.media_viewer.reload_faces(highlight_new=True)
    curr_sel = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else (mw.grid_view.selected_media_ids() or list(mw._selected_ids))
    )
    if curr_sel and hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
        summary = mw.catalog_repo.get_selection_summary(curr_sel)
        mw.right_tag_dock.bind_selection(curr_sel, summary)
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    pname = "person"
    try:
        row = mw.catalog_repo.engine.catalog_conn().execute(
            "SELECT name FROM people WHERE id = ?", (int(person_id),)
        ).fetchone()
        if row and row[0]:
            pname = str(row[0]).strip() or "person"
    except Exception:
        pass
    mw.show_status_message(f"✓ Linked face box to '{pname}'", 3500)


def _on_dock_person_hovered(mw: Any, person_id: int, is_hovered: bool) -> None:
    if mw._is_active_lazy_view("_media_viewer"):
        mw.media_viewer.highlight_person_face(person_id if is_hovered else None)


def _on_dock_person_search_requested(mw: Any, person_id: int, person_name: str = "") -> None:
    if mw.central_stack.currentWidget() != mw.grid_view:
        mw.show_grid_view()
    mw.left_nav_dock.show()
    mw.left_nav_dock.select_person(person_id)
    mw.rebuild_and_run_query()


def _on_dock_person_view_suggestions_requested(mw: Any, person_id: int, *args: Any) -> None:
    mw.open_batch_people_view(person_id=person_id)


def _on_dock_person_tag_as_other_requested(mw: Any, person_id: int, old_name: str = "") -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if not target_ids:
        return
    from src.ui.tag_someone_dialog import TagSomeoneDialog

    people_rows = mw.catalog_repo.get_people_list()
    new_name, new_pid = TagSomeoneDialog.prompt(people_rows, mw, title="Tag someone")
    if not new_name or not new_name.strip():
        return
    new_name_clean = new_name.strip()
    if new_pid is None or new_pid < 0:
        new_pid = mw.catalog_repo.upsert_person(new_name_clean)
    for mid in target_ids:
        detail = mw.catalog_repo.get_media_detail(mid)
        existing_rect = None
        for p in detail.get("people", []):
            if p.get("person_id") == person_id or (old_name and p.get("name") == old_name):
                if p.get("rect_x") is not None:
                    existing_rect = (
                        float(p["rect_x"]),
                        float(p["rect_y"]),
                        float(p["rect_w"]),
                        float(p["rect_h"]),
                    )
                break
        mw.catalog_repo.remove_person_tag(mid, person_id)
        assigned_pid = mw.catalog_repo.assign_person(mid, new_name_clean, existing_rect)
        mw.invalidate_face_crop_ui(
            media_id=int(mid),
            person_ids=[p for p in (int(person_id), int(assigned_pid)) if p > 0],
        )
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    summary = mw.catalog_repo.get_selection_summary(target_ids)
    mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    mw.show_status_message(f"✓ Tagged '{new_name_clean}' in {len(target_ids)} item(s)", 3000)


def _find_pending_face_for_person(conn: Any, target_ids: list[int], person_id: int) -> int:
    for i in range(0, len(target_ids), 500):
        chunk = target_ids[i : i + 500]
        placeholders = ",".join("?" for _ in chunk)
        row = conn.execute(
            f"""
            SELECT id FROM media_people
            WHERE media_id IN ({placeholders}) AND (person_id = ? OR suggested_person_id = ?) AND state = 0
            LIMIT 1;
            """,
            [*chunk, person_id, person_id],
        ).fetchone()
        if row:
            return int(row["id"])
    return 0


def _on_dock_person_confirm_requested(mw: Any, person_id: int, face_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if face_id <= 0 and target_ids and person_id > 0:
        found = _find_pending_face_for_person(mw.catalog_repo.engine.catalog_conn(), target_ids, person_id)
        if found:
            face_id = found
    if face_id > 0 and person_id > 0:
        mw.catalog_repo.confirm_faces(face_id, person_id)
        mw._notify_batch_people_face_changed([face_id])
    person_name = "person"
    if person_id > 0:
        p_row = mw.catalog_repo.engine.catalog_conn().execute(
            "SELECT name FROM people WHERE id = ?;", (person_id,)
        ).fetchone()
        if p_row and p_row["name"]:
            person_name = str(p_row["name"])
    if hasattr(mw, "left_nav_dock") and mw.left_nav_dock.isHidden():
        mw._mark_nav_dirty({"people"})
    else:
        mw.refresh_people_navigation_and_autocomplete()
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        if getattr(mw.person_header_bar, "current_person_id", None) == person_id:
            mw.person_header_bar.load_person(person_id)
    mw.grid_view.viewport().update()
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    mw.show_status_message(f"✓ Confirmed '{person_name.strip()}'", 3500)


def _on_dock_person_reject_suggestion_requested(mw: Any, person_id: int, face_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if face_id <= 0 and target_ids and person_id > 0:
        found = _find_pending_face_for_person(mw.catalog_repo.engine.catalog_conn(), target_ids, person_id)
        if found:
            face_id = found
    if face_id > 0:
        mw.catalog_repo.reject_face_suggestion(face_id, person_id if person_id > 0 else None)
        mw._notify_batch_people_face_changed([face_id])
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        if getattr(mw.person_header_bar, "current_person_id", None) == person_id:
            mw.person_header_bar.load_person(person_id)
    mw.grid_view.viewport().update()
    mw.show_status_message("Face suggestion dismissed", 3000)


def _on_dock_face_region_hovered(mw: Any, region_id: int | None) -> None:
    if mw._is_active_lazy_view("_media_viewer"):
        mw.media_viewer.highlight_face_region(region_id)


def _on_assign_face_requested(mw: Any, face_id: int, person_name: str) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    mw.catalog_repo.assign_face_to_person(int(face_id), person_name)
    mw._notify_batch_people_face_changed([int(face_id)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("face_regions") or detail.get("people", []))
    mw.grid_view.viewport().update()
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    mw.show_status_message(f"✓ Tagged '{person_name.strip()}' in {len(target_ids)} item(s)", 3000)


def _on_dismiss_face_requested(mw: Any, face_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    mw.catalog_repo.dismiss_face_region(int(face_id))
    mw._notify_batch_people_face_changed([int(face_id)])
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("face_regions") or detail.get("people", []))
    mw.grid_view.viewport().update()
    mw.show_status_message("Dismissed face box", 3000)


def _on_remove_face_requested(mw: Any, face_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    mw.catalog_repo.remove_face_assignment(int(face_id))
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("face_regions") or detail.get("people", []))
    mw.grid_view.viewport().update()
    mw.show_status_message("Removed person from face", 3000)


def _on_face_crop_set_display_pic(
    mw, media_id: int, person_id: int, face_id: int | None = None
) -> None:
    """Sets cover face / display picture for person_id."""
    if face_id is not None and face_id > 0:
        ok = mw.catalog_repo.set_person_display_picture_from_face(person_id, face_id)
    else:
        ok = mw.catalog_repo.set_person_display_picture(person_id, media_id)
    if ok:
        if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
            if getattr(mw.person_header_bar, "current_person_id", None) == person_id:
                mw.person_header_bar.load_person(person_id)
        mw.refresh_navigation_and_autocomplete({"people", "albums"})
        target_ids = [media_id]
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
        mw.show_status_message("✓ Updated display picture", 3500)


def _on_face_crop_not_this_person(mw: Any, media_ids: list[int], person_id: int) -> None:
    """Removes person tag from specified media and records negative rejection memory."""
    if not media_ids or person_id <= 0:
        return
    conn = mw.catalog_repo.engine.catalog_conn()
    rows = []
    for i in range(0, len(media_ids), 500):
        chunk = media_ids[i : i + 500]
        placeholders = ",".join("?" for _ in chunk)
        rows.extend(
            conn.execute(
                f"""
                SELECT id, media_id FROM media_people
                WHERE media_id IN ({placeholders}) AND person_id = ?;
                """,
                [*chunk, person_id],
            ).fetchall()
        )
    for r in rows:
        mp_id = int(r["id"])
        mid = int(r["media_id"])
        mw.catalog_repo.add_face_rejection(mp_id, person_id)
        mw.catalog_repo.remove_person_tag(mid, person_id)
    for mid in media_ids:
        mw.invalidate_face_crop_ui(media_id=int(mid), person_ids=[int(person_id)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    mw.rebuild_and_run_query(preserve_selection=False)
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        if getattr(mw.person_header_bar, "current_person_id", None) == person_id:
            mw.person_header_bar.load_person(person_id)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    mw.show_status_message(f"✓ Removed person tag from {len(media_ids)} item(s)", 3500)


def _on_face_crop_not_a_face(
    mw,
    media_ids: list[int],
    person_id: int | None = None,
    face_ids: list[int] | None = None,
) -> None:
    """Marks face regions as 'Not a face / Delete region' (state = -1)."""
    target_face_ids = list(face_ids or [])
    if not target_face_ids and media_ids:
        conn = mw.catalog_repo.engine.catalog_conn()
        for i in range(0, len(media_ids), 500):
            chunk = list(media_ids[i : i + 500])
            placeholders = ",".join("?" for _ in chunk)
            if person_id is not None and person_id > 0:
                rows = conn.execute(
                    f"SELECT id FROM media_people WHERE media_id IN ({placeholders}) AND person_id = ?;",
                    [*chunk, person_id],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT id FROM media_people WHERE media_id IN ({placeholders});",
                    chunk,
                ).fetchall()
            target_face_ids.extend(int(r["id"]) for r in rows)
    if target_face_ids:
        mw.catalog_repo.mark_not_a_face(target_face_ids)
        if person_id is not None and person_id > 0:
            with mw.catalog_repo.engine.write_lock:
                conn = mw.catalog_repo.engine.catalog_conn()
                conn.execute(
                    """
                    UPDATE people
                    SET confirmed_count = (
                        SELECT COUNT(*) FROM media_people WHERE person_id = people.id AND state = 1
                    )
                    WHERE id = ?;
                    """,
                    (person_id,),
                )
                conn.commit()
    for mid in media_ids:
        mw.invalidate_face_crop_ui(
            media_id=int(mid),
            person_ids=[int(person_id)] if person_id and person_id > 0 else [],
        )
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    mw.rebuild_and_run_query(preserve_selection=False)
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        if person_id and getattr(mw.person_header_bar, "current_person_id", None) == person_id:
            mw.person_header_bar.load_person(person_id)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    mw.show_status_message(f"✓ Marked {len(target_face_ids)} face region(s) as 'Not a face'", 3500)


def _on_face_crop_tag_as_someone_else(mw: Any, media_ids: list[int], person_id: int) -> None:
    """Prompts to tag selected faces to another person contact."""
    if not media_ids:
        return
    from src.ui.tag_someone_dialog import TagSomeoneDialog

    people_rows = mw.catalog_repo.get_people_list()
    new_name, new_pid = TagSomeoneDialog.prompt(people_rows, mw, title="Tag someone")
    if not new_name or not new_name.strip():
        return
    new_name_clean = new_name.strip()
    if new_pid is None or new_pid < 0:
        new_pid = mw.catalog_repo.upsert_person(new_name_clean)
    for mid in media_ids:
        detail = mw.catalog_repo.get_media_detail(mid)
        existing_rect = None
        for p in detail.get("people", []):
            if p.get("person_id") == person_id:
                if p.get("rect_x") is not None:
                    existing_rect = (
                        float(p["rect_x"]),
                        float(p["rect_y"]),
                        float(p["rect_w"]),
                        float(p["rect_h"]),
                    )
                break
        mw.catalog_repo.remove_person_tag(mid, person_id)
        assigned_pid = mw.catalog_repo.assign_person(mid, new_name_clean, existing_rect)
        mw.invalidate_face_crop_ui(
            media_id=int(mid),
            person_ids=[p for p in (int(person_id), int(assigned_pid)) if p > 0],
        )
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    mw.rebuild_and_run_query(preserve_selection=False)
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible():
        if getattr(mw.person_header_bar, "current_person_id", None) == person_id:
            mw.person_header_bar.load_person(person_id)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    mw.show_status_message(f"✓ Retagged {len(media_ids)} item(s) to '{new_name_clean}'", 3500)


def _on_dock_person_set_display_pic_requested(mw: Any, person_id: int) -> None:
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if not target_ids:
        return
    mid = target_ids[0]
    mw._on_face_crop_set_display_pic(mid, person_id)


def _on_dock_person_merge_requested(mw: Any, source_person_id: int, source_name: str) -> None:
    people_rows = mw.catalog_repo.get_people_list()
    candidates = [
        dict(r)
        for r in people_rows
        if int(r["id"]) != int(source_person_id)
    ]
    if not candidates:
        QMessageBox.information(
            mw,
            "Merge People",
            "There are no other people contacts in the catalog to merge with.",
        )
        return

    src_row = next((r for r in people_rows if int(r["id"]) == int(source_person_id)), None)
    src_thumb = src_row.get("thumbnail_blob") if src_row else None
    src_cnt = src_row.get("confirmed_count", 0) if src_row else 0

    from src.ui.people_directory_view import MergePeopleDialog
    dlg = MergePeopleDialog(
        source_person_name=source_name,
        candidates=candidates,
        source_person_id=source_person_id,
        source_photo_count=src_cnt,
        source_thumb_blob=src_thumb,
        parent=mw,
    )
    if dlg.exec() != QDialog.Accepted:
        return

    if dlg.is_rename():
        target_name = dlg.target_person_name()
        target_id = mw.catalog_repo.rename_person(source_person_id, target_name)
    else:
        target_id = dlg.target_person_id()
        target_name = dlg.target_person_name()
        if target_id is None:
            return
        mw.catalog_repo.merge_people(source_person_id, target_id)

    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    pdv = getattr(mw, "_people_directory_view", None)
    if pdv is not None:
        pdv.mark_dirty()
        if mw.central_stack.currentWidget() == pdv:
            pdv.refresh_directory()
    if hasattr(mw, "left_nav_dock"):
        curr_pids = mw.left_nav_dock.current_filter_state().get("person_ids", ())
        if source_person_id in curr_pids:
            mw.left_nav_dock.select_person(target_id)
    if hasattr(mw, "person_header_bar") and mw.person_header_bar.current_person_id == source_person_id:
        mw.person_header_bar.load_person(target_id)
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    mw.show_status_message(f"✓ Merged '{source_name}' into '{target_name}'", 3500)


def _on_dock_person_rename_requested(mw: Any, person_id: int, old_name: str) -> None:
    new_name, ok = QInputDialog.getText(
        mw,
        "Rename Contact",
        "Enter new name for contact:",
        text=old_name,
    )
    if not ok or not new_name.strip() or new_name.strip() == old_name:
        return
    actual_id = mw.catalog_repo.rename_person(person_id, new_name.strip())
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    if actual_id != person_id:
        if hasattr(mw, "left_nav_dock"):
            curr_pids = mw.left_nav_dock.current_filter_state().get("person_ids", ())
            if person_id in curr_pids:
                mw.left_nav_dock.select_person(actual_id)
        if hasattr(mw, "person_header_bar") and mw.person_header_bar.current_person_id == person_id:
            mw.person_header_bar.load_person(actual_id)
    target_ids = (
        [mw.media_viewer.current_media_id]
        if mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
        else list(mw._selected_ids)
    )
    if target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if (
        mw._is_active_lazy_view("_media_viewer")
        and mw.media_viewer.current_media_id is not None
    ):
        detail = mw.catalog_repo.get_media_detail(mw.media_viewer.current_media_id)
        mw.media_viewer.render_face_regions(detail.get("people", []))
    mw.show_status_message(f"✓ Renamed '{old_name}' to '{new_name.strip()}'", 3500)


def _on_dock_person_tag_mode_requested(mw: Any) -> None:
    """Triggered when user clicks 'Add people tags' in Right Dock or 'People tag' on Ribbon."""
    if not mw._is_active_lazy_view("_media_viewer"):
        sel = mw.grid_view.selected_media_ids() or list(mw._selected_ids)
        if not sel:
            return
        if not mw.open_single_viewer(sel[0]):
            return
    mw.media_viewer.start_face_tagging_mode()


def _on_viewer_face_region_tagged(
    mw,
    media_id: int,
    person_name: str,
    rx: float,
    ry: float,
    rw: float,
    rh: float,
) -> None:
    pid = mw.catalog_repo.assign_person(media_id, person_name, (rx, ry, rw, rh))
    mw._notify_batch_people_face_changed()
    mw.invalidate_face_crop_ui(media_id=int(media_id), person_ids=[int(pid)])
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
    detail = mw.catalog_repo.get_media_detail(media_id)
    mw.media_viewer.render_face_regions(detail.get("people", []))
    target_ids = (
        [media_id]
        if mw._is_active_lazy_view("_media_viewer")
        else list(mw._selected_ids)
    )
    if media_id in target_ids:
        summary = mw.catalog_repo.get_selection_summary(target_ids)
        mw.right_tag_dock.bind_selection(target_ids, summary)
    if getattr(mw, "find_people_enabled", True):
        mw.start_face_detection()
    mw.show_status_message(f"✓ Tagged '{person_name.strip()}' in {len(target_ids)} item(s)", 3000)


def open_batch_people_view(mw: Any, person_id: int | None = None) -> None:
    """Toggles between standard grid view and BatchPeopleView."""
    if hasattr(mw, "_best_shots_ctrl"):
        mw._best_shots_ctrl.deactivate(refresh=False)
    if mw._is_active_lazy_view("_batch_people_view") and person_id is None:
        mw.close_batch_people_view()
        return
    cur_w = mw.central_stack.currentWidget()
    if cur_w not in (mw.batch_people_view, getattr(mw, "_media_viewer", None)):
        mw._nav_dock_was_visible = (not mw.left_nav_dock.isHidden()) if mw.isVisible() else True
        if cur_w == getattr(mw, "_people_directory_view", None):
            mw._batch_people_return_target = "people_directory"
        elif cur_w == mw.grid_view and (
            (hasattr(mw, "person_header_bar") and mw.person_header_bar.isVisible())
            or person_id is not None
        ):
            mw._batch_people_return_target = "person_grid"
        else:
            mw._batch_people_return_target = "grid"
    mw._batch_people_modified = False
    bpv = mw.batch_people_view
    mw.central_stack.setCurrentWidget(bpv)
    if hasattr(mw, "ribbon"):
        mw.ribbon.set_active_mode("batch_people")
    bpv.set_use_ribbon_mode(True)
    from src.ui.batch_people_zoom_helpers import enter_batch_people_zoom; enter_batch_people_zoom(mw)
    # Ensure face detection worker runs if enabled or if no unassigned faces exist yet
    if getattr(mw, "find_people_enabled", True) and "PYTEST_CURRENT_TEST" not in os.environ:
        has_pending = bool(mw.engine.catalog_conn().execute(
            "SELECT 1 FROM media_people WHERE state = 0 LIMIT 1;"
        ).fetchone())
        force_rescan = (
            not has_pending
            and not getattr(mw, "_auto_face_rescan_triggered", False)
        )
        if force_rescan:
            mw._auto_face_rescan_triggered = True
        mw.start_face_detection(force_rescan=force_rescan, prompt_if_missing=True)
    if person_id is not None:
        bpv.filter_to_person(person_id)
    else:
        bpv.refresh_suggestions()
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "update_batch_action_labels"):
        mw.ribbon.update_batch_action_labels(getattr(bpv, "_current_view_mode", "suggestions"))
    mw.left_nav_dock.hide()
    mw.right_tag_dock.hide()
    if hasattr(mw, "bottom_dock") and mw.bottom_dock is not None:
        mw.bottom_dock.hide()
    if not mw._is_navigating_history:
        mw._push_nav_state({"view": "batch_people", "person_id": person_id})


def close_batch_people_view(mw: Any) -> None:
    """Returns to parent view (Person Grid, People Directory, or Grid View) from BatchPeopleView."""
    from src.ui.batch_people_zoom_helpers import restore_gallery_zoom_slider; restore_gallery_zoom_slider(mw)
    was_modified = bool(getattr(mw, "_batch_people_modified", False))
    if was_modified:
        dirty = getattr(mw, "_nav_dirty_sections", None)
        if dirty is not None:
            dirty.discard("people")
    if (
        getattr(mw, "_batch_people_return_target", "grid") == "people_directory"
        and getattr(mw, "_people_directory_view", None) is not None
    ):
        mw._batch_people_modified = False
        if was_modified:
            mw.refresh_people_navigation_and_autocomplete()
        mw.open_people_directory_view()
        if was_modified and getattr(mw, "find_people_enabled", True) and mw._are_face_models_installed():
            mw.start_face_detection()
        return
    mw.central_stack.setCurrentWidget(mw.grid_view)
    if hasattr(mw, "ribbon"):
        mw.ribbon.set_active_mode("grid")
    mw._restore_docks_after_batch_people()
    if was_modified:
        mw._batch_people_modified = False
        mw.refresh_people_navigation_and_autocomplete()
        mw.rebuild_and_run_query()
        if getattr(mw, "find_people_enabled", True) and mw._are_face_models_installed():
            mw.start_face_detection()
    if not mw._is_navigating_history:
        filt = mw.current_filter.to_dict() if hasattr(mw, "current_filter") and mw.current_filter else {}
        mw._push_nav_state({"view": "grid", "filter": filt})


def _notify_batch_people_face_changed(mw: Any, face_ids: list[int] | None = None) -> None:
    """Immediately syncs external face confirmations/dismissals into BatchPeopleView."""
    pdv = getattr(mw, "_people_directory_view", None)
    if pdv is not None:
        pdv.mark_dirty()
    bpv = getattr(mw, "_batch_people_view", None)
    if bpv is None:
        return
    if hasattr(bpv, "sync_external_face_change"):
        bpv.sync_external_face_change(face_ids)
    if mw.central_stack.currentWidget() == bpv:
        bpv._needs_external_refresh = False
        bpv.refresh_suggestions(debounce=True)


def _on_batch_faces_confirmed(mw: Any, face_ids: list[int], person_id: int) -> None:
    """Slot called when faces are confirmed in BatchPeopleView."""
    mw._batch_people_modified = True
    (mw._mark_nav_dirty({"people"}) if (mw.central_stack.currentWidget() == getattr(mw, "_batch_people_view", None) and hasattr(mw, "left_nav_dock") and mw.left_nav_dock.isHidden()) else mw.refresh_people_navigation_and_autocomplete())
    pdv = getattr(mw, "_people_directory_view", None)
    if pdv is not None and mw.central_stack.currentWidget() == pdv:
        pdv.refresh_directory()
    if hasattr(mw, "grid_view") and getattr(mw.grid_view, "person_header_bar", None) is not None:
        if mw.grid_view.person_header_bar.isVisible() and mw.grid_view.person_header_bar.current_person_id == person_id:
            mw.grid_view.person_header_bar.load_person(person_id)
    mw.show_status_message(f"✓ Confirmed {len(face_ids)} face(s)", 3500)
    if getattr(mw, "find_people_enabled", True) and not mw._is_active_lazy_view("_batch_people_view"):
        mw.start_face_detection()


def _on_batch_faces_rejected(mw: Any, face_ids: list[int]) -> None:
    """Slot called when faces are rejected in BatchPeopleView."""
    mw._batch_people_modified = True
    pdv = getattr(mw, "_people_directory_view", None)
    if pdv is not None:
        pdv.mark_dirty()
    mw.show_status_message(f"Rejected {len(face_ids)} face suggestion(s)", 3500)


def _on_batch_faces_ignored(mw: Any, face_ids: list[int]) -> None:
    """Slot called when faces are hidden/ignored in BatchPeopleView."""
    mw._batch_people_modified = True
    pdv = getattr(mw, "_people_directory_view", None)
    if pdv is not None:
        pdv.mark_dirty()


def _on_batch_person_renamed(mw: Any, person_id: int, new_name: str) -> None:
    """Slot called when a person is renamed or merged in BatchPeopleView."""
    mw._batch_people_modified = True
    mw.refresh_people_navigation_and_autocomplete()


def _on_batch_person_filter_changed(mw: Any, person_id: int | None) -> None:
    """Keeps the current batch_people history entry synced when the active person filter changes."""
    if getattr(mw, "_is_navigating_history", False):
        return
    if (
        0 <= getattr(mw, "_nav_index", -1) < len(getattr(mw, "_nav_history", []))
        and mw._nav_history[mw._nav_index].get("view") == "batch_people"
    ):
        mw._nav_history[mw._nav_index]["person_id"] = person_id


def _on_batch_view_person_photos(mw: Any, person_id: int) -> None:
    """Exits BatchPeopleView and opens the filtered gallery view for the given person_id."""
    mw.central_stack.setCurrentWidget(mw.grid_view)
    if hasattr(mw, "ribbon"):
        mw.ribbon.set_active_mode("grid")
    if getattr(mw, "_batch_people_modified", False):
        dirty = getattr(mw, "_nav_dirty_sections", None)
        if dirty is not None:
            dirty.discard("people")
    mw._restore_docks_after_batch_people()
    if getattr(mw, "_batch_people_modified", False):
        mw._batch_people_modified = False
        mw.refresh_people_navigation_and_autocomplete()
    mw.left_nav_dock.select_person(int(person_id))


def _on_batch_card_selection_changed(mw: Any, mode: str, swap_name: str | None, person_name: str | None) -> None:
    """Updates ribbon batch actions dynamically when card selection or mode changes."""
    if hasattr(mw, "ribbon") and hasattr(mw.ribbon, "update_batch_action_labels"):
        mw.ribbon.update_batch_action_labels(mode, swap_name, person_name)


def rescan_faces_for_selection(mw: Any, media_ids: Sequence[int] | None = None) -> None:
    """Rescans face detection for selected media files with high-speed targeted worker."""
    if media_ids is None:
        media_ids = (
            [mw.media_viewer.current_media_id]
            if mw._is_active_lazy_view("_media_viewer")
            and mw.media_viewer.current_media_id is not None
            else (mw.grid_view.selected_media_ids() or list(mw._selected_ids))
        )
    if not media_ids:
        return
    mids = [int(m) for m in media_ids if m is not None]
    if not mids:
        return
    try:
        from src.core.face_engine import FaceEngine

        probe = FaceEngine.probe_status()
        if not probe.get("insightface_installed"):
            mw.show_status_message(
                "Face recognition backend (InsightFace) is not installed in this build.",
                6000,
            )
            QMessageBox.information(
                mw,
                "InsightFace Not Installed",
                "Cannot rescan for faces because InsightFace is not installed in this build.\n\n"
                "You can still tag people manually, or install InsightFace to enable automatic face detection.",
            )
            return
        if not probe.get("available"):
            mw.show_status_message(
                "Face recognition models are not downloaded yet. Open Options → Face Recognition to download them.",
                6000,
            )
            QMessageBox.information(
                mw,
                "Face Models Not Downloaded",
                "Cannot rescan for faces because the InsightFace models have not been downloaded yet.\n\n"
                "Open Options → Face Recognition to download them.",
            )
            return
    except Exception:
        pass
    mw._targeted_face_scan_active = True
    mw.catalog_repo.reset_face_scan_for_media(mids)
    mw.show_status_message(f"Rescanning {len(mids)} photo(s) for faces...", 0)

    from src.workers.face_worker import FaceDetectionWorker

    worker = FaceDetectionWorker(
        engine=mw.engine,
        target_media_ids=mids,
        batch_size=len(mids),
    )
    mw._retain_pool_worker(worker)
    worker.signals.media_faces_ready.connect(mw._on_targeted_face_scan_ready)
    worker.signals.worker_finished.connect(
        lambda total_faces: mw._on_targeted_face_scan_finished(len(mids), total_faces)
    )
    worker.signals.worker_finished.connect(
        lambda *_args, w=worker: mw._release_pool_worker(w)
    )
    mw.priority_face_pool.start(worker)


def _on_targeted_face_scan_ready(mw: Any, mid: int) -> None:
    """Called immediately as each targeted photo completes face scanning."""
    if mw._is_active_lazy_view("_media_viewer") and mw.media_viewer.current_media_id == mid:
        mw.media_viewer.reload_faces(highlight_new=True)
    if hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
        curr_sel = (
            [mw.media_viewer.current_media_id]
            if mw._is_active_lazy_view("_media_viewer") and mw.media_viewer.current_media_id is not None
            else (mw.grid_view.selected_media_ids() or list(mw._selected_ids))
        )
        if mid in curr_sel:
            try:
                summary = mw.catalog_repo.get_selection_summary(curr_sel)
                mw.right_tag_dock.bind_selection(curr_sel, summary)
            except Exception:
                pass
    if hasattr(mw, "grid_view") and mw.grid_view is not None:
        mw.grid_view.viewport().update()


def _on_targeted_face_scan_finished(mw: Any, count: int, total_faces: int) -> None:
    """Called when all targeted photos complete face scanning."""
    mw._targeted_face_scan_active = False
    face_txt = f"{total_faces} face(s) found" if total_faces > 0 else "no faces found"
    mw.show_status_message(f"✓ Face rescan complete ({face_txt})", 4500)
    if mw._is_active_lazy_view("_media_viewer") and mw.media_viewer.current_media_id is not None:
        mw.media_viewer.reload_faces(highlight_new=True)
        if hasattr(mw, "right_tag_dock") and mw.right_tag_dock is not None:
            try:
                summary = mw.catalog_repo.get_selection_summary([mw.media_viewer.current_media_id])
                mw.right_tag_dock.bind_selection([mw.media_viewer.current_media_id], summary)
            except Exception:
                pass
    mw.refresh_navigation_and_autocomplete({"people", "albums"})
