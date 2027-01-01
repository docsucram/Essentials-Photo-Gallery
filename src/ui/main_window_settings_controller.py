"""Settings dialog, first-run wizard, fresh-start reset, private folders, tag cleanup, and Find Similar controller for Essentials Photo Gallery."""

from __future__ import annotations

import logging
import json
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from PySide6.QtCore import QSettings, QThread, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import QDialog, QInputDialog, QLineEdit, QMessageBox
from src.core.originals_vault import get_originals_vault_dir, resolve_db_dir_from_repo
import src.ui.icon_provider as icon_provider
from src.ui.main_window_commands import _SubjectsCountWorker
from src.ui.theme_tokens import is_dark_theme as _is_dark_theme

logger = logging.getLogger(__name__)


def open_folder_manager(self, folder_id: int | None = None) -> None:
    """Open the Picasa-style Folder Manager Dialog."""
    from src.ui.folder_manager_dialog import FolderManagerDialog

    dlg = FolderManagerDialog(
        self.repo, self, initial_folder_id=folder_id,
        is_dark=_is_dark_theme(self.current_theme), theme_name=self.current_theme,
    )

    policies_dirty = False

    def _apply_policies_changed() -> None:
        if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
            self.folder_watcher.update_watched_paths()
        self._media_meta_lookup.clear()
        self.refresh_navigation_and_autocomplete()
        self.rebuild_and_run_query()

    def _on_policies_changed() -> None:
        nonlocal policies_dirty
        policies_dirty = True

    def _on_open_ocr_options() -> None:
        self._open_settings_dialog(initial_tab="Add-ons")
        dlg._refresh_ocr_backend_label()

    def _on_add_folder_from_manager(folder_path: str) -> None:
        self.scan_folder(folder_path, include_subfolders=True)
        if hasattr(self, "folder_watcher") and self.folder_watcher is not None:
            self.folder_watcher.update_watched_paths()

    def _on_folder_removed_from_manager(removed_ids: list[int]) -> None:
        for mid in removed_ids:
            self.pixmap_cache.pop(mid, None)
            self._media_meta_lookup.pop(mid, None)

    def _on_folder_scan_ocr_requested(folder_id: int) -> None:
        from src.core.ocr_engine import has_configured_ocr_engine
        from src.ui.dialogs import prompt_and_download_rapidocr_addon

        if not has_configured_ocr_engine():
            if not prompt_and_download_rapidocr_addon(self, engine=self.engine):
                return
        self._start_ocr_worker(folder_id=folder_id)

    def _on_folder_relocated(_fid: int, old_path: str, _new_path: str) -> None:
        nonlocal policies_dirty
        if getattr(self, "folder_watcher", None) is not None and old_path:
            self.folder_watcher.release_watched_subtree(old_path)
        self._media_meta_lookup.clear()
        getattr(self, "_folder_path_cache", {}).clear()
        policies_dirty = True

    dlg.policies_changed.connect(_on_policies_changed)
    dlg.scan_ocr_requested.connect(_on_folder_scan_ocr_requested)
    dlg.open_ocr_options_requested.connect(_on_open_ocr_options)
    dlg.folder_add_requested.connect(_on_add_folder_from_manager)
    dlg.folder_removed.connect(_on_folder_removed_from_manager)
    dlg.folder_relocated.connect(_on_folder_relocated)
    dlg.exec()
    if policies_dirty:
        _apply_policies_changed()


def _update_private_menu_visibility(self) -> None:
    """Show the File menu Unlock/Hide Private Folders item only when Private Folders are in use."""
    if not hasattr(self.ribbon, "act_show_private_folders"):
        return
    from src.ui.app_state_helper import get_private_auth_mode, has_private_pin

    has_private_folder = False
    try:
        has_private_folder = bool(self.repo.has_private_folders())
    except Exception:
        has_private_folder = False
    in_use = (
        has_private_folder
        or bool(getattr(self.repo, "include_private", False))
        or has_private_pin()
        or get_private_auth_mode() != "none"
    )
    self.ribbon.act_show_private_folders.setVisible(in_use)


def set_show_private_folders(self, enabled: bool) -> None:
    """Toggle Private Mode session isolation across catalog queries, dock trees, and grid."""
    from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox
    from src.ui.folder_manager_dialog import (
        get_private_auth_mode,
        get_private_auto_lock_minutes,
        has_private_pin,
        verify_private_pin,
        verify_windows_login,
    )

    enabled = bool(enabled)
    auth_mode = get_private_auth_mode()
    if enabled:
        if auth_mode == "windows":
            if not verify_windows_login():
                enabled = False
        elif auth_mode == "pin" or has_private_pin():
            pin, ok = QInputDialog.getText(
                self,
                "Unlock Private Folders",
                "Enter Private Mode PIN / Passcode:",
                QLineEdit.Password,
            )
            if not ok or not verify_private_pin(pin):
                if ok:
                    QMessageBox.warning(self, "Incorrect PIN", "The PIN / Passcode you entered is incorrect.")
                enabled = False

    self.repo.set_include_private(enabled)
    if getattr(self, "_batch_people_view", None) is not None:
        self.batch_people_view.repo.set_include_private(enabled)
    pdv = getattr(self, "_people_directory_view", None)
    if pdv is not None:
        pdv.repo.set_include_private(enabled)
        pdv.mark_dirty()
    if getattr(self, "_timeline_view", None) is not None: self._timeline_view.mark_dirty()
    if hasattr(self, "left_nav_dock"):
        self.left_nav_dock.set_private_mode_state(enabled)
    if hasattr(self.ribbon, "set_private_folders_unlocked"):
        self.ribbon.set_private_folders_unlocked(enabled)
    elif hasattr(self.ribbon, "act_show_private_folders"):
        act = self.ribbon.act_show_private_folders
        act.blockSignals(True)
        act.setChecked(enabled)
        act.setText("Lock private folders" if enabled else "Unlock private folders")
        act.blockSignals(False)

    if getattr(self, "_private_auto_lock_timer", None) is None:
        self._private_auto_lock_timer = QTimer(self)
        self._private_auto_lock_timer.setSingleShot(True)
        self._private_auto_lock_timer.timeout.connect(lambda: self.set_show_private_folders(False))

    auto_mins = get_private_auto_lock_minutes()
    if enabled and auto_mins > 0:
        self._private_auto_lock_timer.start(auto_mins * 60_000)
    else:
        self._private_auto_lock_timer.stop()

    if self.catalog_repo.has_private_folders():
        self._media_meta_lookup.clear()
        self._media_subtype_presence_cache = None
        if not enabled and getattr(self, "_image_basket_ctrl", None) is not None:
            self._image_basket_ctrl.prune_missing_or_private()
        self.refresh_navigation_and_autocomplete()
        self.rebuild_and_run_query()
        self._refresh_subjects_nav_counts()
        if getattr(self, "_batch_people_view", None) is not None:
            if self._is_active_lazy_view("_batch_people_view"):
                self.batch_people_view.refresh_suggestions()
            else:
                self.batch_people_view._needs_external_refresh = True
        if pdv is not None and self.central_stack.currentWidget() == pdv:
            pdv.refresh_directory(force=True)
    try:
        persist_priv = bool(enabled) if (auth_mode == "none" and not has_private_pin()) else False
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/show_private_folders", persist_priv)
    except Exception:
        pass
    self.statusBar().showMessage(
        "Private Folders unlocked (🔒) for this session." if enabled else "Private Folders locked and hidden.",
        4000,
    )


def _prewarm_semantic_matrix_async(self) -> None:
    """Pre-loads the semantic vector matrix on a background thread so first search is sub-5ms."""
    if (
        getattr(self, "_is_shutting_down", False)
        or getattr(self, "semantic_repo", None) is None
        or getattr(self, "_semantic_matrix_prewarmed", False)
    ):
        return
    self._semantic_matrix_prewarmed = True
    repo = self.semantic_repo

    def _worker() -> None:
        try:
            repo.load_matrix()
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True, name="SemanticMatrixWarmup").start()


def _refresh_subjects_nav_counts(self) -> None:
    if (
        getattr(self, "_is_shutting_down", False)
        or getattr(self, "semantic_repo", None) is None
        or getattr(self, "semantic_engine", None) is None
        or not hasattr(self, "left_nav_dock")
    ):
        return
    try:
        show_subj = bool(
            getattr(self, "nav_show_subjects", False)
            or getattr(self.left_nav_dock, "_show_subjects", False)
            or self.semantic_repo.count_indexed() > 0
        )
        if not show_subj:
            self._sync_subjects_menus()
            return
        if getattr(self, "_active_semantic_worker", None) is not None:
            now_ts = time.monotonic()
            if (now_ts - getattr(self, "_last_subjects_count_ts", 0.0)) < 5.0 and getattr(
                self.left_nav_dock, "_subject_counts", None
            ):
                return
            self._last_subjects_count_ts = now_ts
        subj_vecs = self.semantic_repo.get_subject_vectors()
        has_indexed = self.semantic_repo.count_indexed() > 0
        if not subj_vecs and not has_indexed:
            if self.semantic_engine.is_available() and getattr(self, "_active_semantic_worker", None) is None:
                self._start_semantic_worker()
            return
        if not subj_vecs and not self.semantic_engine.is_available():
            return

        engine = getattr(self, "engine", None)
        if engine is not None and "PYTEST_CURRENT_TEST" not in os.environ:
            if getattr(self, "_subjects_count_inflight", False):
                self._subjects_count_dirty = True
                return
            self._subjects_count_inflight = True
            self._subjects_count_dirty = False
            include_private = bool(
                getattr(getattr(self, "catalog_repo", None), "include_private", False)
            )
            worker = _SubjectsCountWorker(
                engine,
                self.semantic_repo,
                self.semantic_engine,
                subj_vecs,
                include_private=include_private,
            )
            self._active_subjects_worker = worker

            def _on_counts(counts: dict[str, int]) -> None:
                if getattr(self, "_is_shutting_down", False):
                    return
                try:
                    if hasattr(self, "left_nav_dock"):
                        self.left_nav_dock.refresh_subjects(counts)
                    self._sync_subjects_menus(counts)
                except Exception:
                    pass

            def _on_done() -> None:
                self._subjects_count_inflight = False
                if getattr(self, "_active_subjects_worker", None) is worker:
                    self._active_subjects_worker = None
                if getattr(self, "_subjects_count_dirty", False) and not getattr(
                    self, "_is_shutting_down", False
                ):
                    self._subjects_count_dirty = False
                    QTimer.singleShot(0, self._refresh_subjects_nav_counts)

            self._retain_pool_worker(worker)
            worker.signals.counts_ready.connect(_on_counts, Qt.ConnectionType.QueuedConnection)
            worker.signals.finished.connect(_on_done, Qt.ConnectionType.QueuedConnection)
            worker.signals.finished.connect(
                lambda *_args, w=worker: self._release_pool_worker(w),
                Qt.ConnectionType.QueuedConnection,
            )
            pool = getattr(self, "_subjects_count_pool", None)
            if pool is None:
                pool = QThreadPool(self)
                pool.setMaxThreadCount(1)
                self._subjects_count_pool = pool
            pool.start(worker)
            return

        scope_ids = self._visible_non_private_media_ids()
        counts = self.semantic_engine.compute_subject_counts(
            self.semantic_repo, subj_vecs, scope_ids=scope_ids
        )
        self.left_nav_dock.refresh_subjects(counts)
        self._sync_subjects_menus(counts)
    except Exception:
        pass


def _ensure_semantic_addon_with_prompt(self) -> bool:
    """
    Ensure MobileCLIP2-S2 ONNX add-on is installed; if missing, prompt the user
    to start a background download (~162 MB) or open Options -> Add-ons.
    """
    if getattr(self, "semantic_engine", None) is not None and self.semantic_engine.is_available():
        return True
    from src.ui.dialogs import prompt_and_download_semantic_addon

    ok = prompt_and_download_semantic_addon(
        self,
        on_more_options=lambda: self._open_settings_dialog(initial_tab="addons"),
    )
    if ok:
        self._start_semantic_worker(force=True)
        self._refresh_subjects_nav_counts()
        self.show_status_message(
            "✓ MobileCLIP2-S2 installed — indexing photos for Subjects...",
            4500,
        )
        return True
    return False


def _on_subjects_selected(self, subjects: Sequence[tuple[str, str]]) -> None:
    """Filters gallery by one or more selected AI Subject presets (union ranked by best match)."""
    subj_list = [(str(k), str(l)) for k, l in subjects if k]
    if not subj_list:
        return
    if getattr(self, "semantic_repo", None) is None or getattr(self, "semantic_engine", None) is None:
        return
    from src.core.subject_catalog import get_preset_by_key

    joined_label = " + ".join(l for _, l in subj_list)
    single = len(subj_list) == 1
    nouns = "Subject" if single else "Subjects"
    if not self.semantic_engine.is_available():
        if self._ensure_semantic_addon_with_prompt():
            self.show_status_message(
                f"✓ MobileCLIP-S1 installed — indexing photos for '{joined_label}'...",
                4500,
            )
        return

    if self.semantic_repo.count_indexed() == 0:
        self._start_semantic_worker(force=True)
        self._active_subject_ids = []
        self._active_subject_label = joined_label
        self._update_scope_bar_visibility()
        self.rebuild_and_run_query()
        self.show_status_message(
            f"Indexing photos for AI {nouns} '{joined_label}' in the background...",
            4500,
        )
        return

    subj_vecs = self.semantic_repo.get_subject_vectors()
    scope_ids = self._visible_non_private_media_ids()
    best_scores: dict[int, float] = {}
    for subject_key, _lbl in subj_list:
        preset = get_preset_by_key(subject_key)
        qvec = subj_vecs.get(subject_key)
        if qvec is None and preset is not None and self.semantic_engine.is_available():
            vecs = [self.semantic_engine.encode_text(p) for p in preset.prompts]
            valid_v = [v for v in vecs if v is not None]
            if valid_v:
                qvec = sum(valid_v) / float(len(valid_v))
                self.semantic_repo.put_subject_vectors({subject_key: qvec})
        if qvec is None:
            continue
        thr = preset.threshold if preset is not None else 0.24
        hits = self.semantic_engine.query_by_vector(
            self.semantic_repo, qvec, threshold=thr, limit=2000, scope_ids=scope_ids
        )
        for mid, sc in hits:
            m_int = int(mid)
            if m_int not in best_scores or float(sc) > best_scores[m_int]:
                best_scores[m_int] = float(sc)

    ordered = [mid for mid, _sc in sorted(best_scores.items(), key=lambda kv: -kv[1])]
    self._active_subject_ids = ordered
    self._active_subject_label = joined_label
    if self.central_stack.currentWidget() != self.grid_view:
        self.show_grid_view()
    if not self._is_navigating_history:
        self._push_nav_state({
            "view": "grid_subject",
            "media_ids": list(ordered),
            "label": joined_label,
            "subject_keys": [k for k, _ in subj_list],
        })
    self._update_scope_bar_visibility()
    self.rebuild_and_run_query()
    if ordered and (not getattr(self.left_nav_dock, "_subject_counts", None) or (
        single and int(self.left_nav_dock._subject_counts.get(subj_list[0][0], 0)) == 0
    )):
        self._refresh_subjects_nav_counts()
    self.show_status_message(f"✓ {nouns} '{joined_label}': {len(ordered):,} match(es)", 3500)


def open_customize_subjects_dialog(self) -> None:
    """Opens Customize Subjects dialog to pin/hide built-in topics or add custom AI subject queries."""
    from src.core.subject_catalog import get_all_subject_presets, load_pinned_subject_keys, save_custom_subjects, save_pinned_subject_keys
    from src.ui.customize_subjects_dialog import CustomizeSubjectsDialog
    dlg = CustomizeSubjectsDialog(
        get_all_subject_presets(), load_pinned_subject_keys(), counts=getattr(self.left_nav_dock, "_subject_counts", {}) or {}, parent=self
    )
    if dlg.exec() != QDialog.Accepted:
        return
    new_custom, new_pinned = dlg.custom_subjects(), dlg.selected_pinned_keys()
    save_custom_subjects(new_custom)
    save_pinned_subject_keys(new_pinned)
    if getattr(self, "semantic_engine", None) is not None and getattr(self, "semantic_repo", None) is not None and self.semantic_engine.is_available():
        self.semantic_engine.ensure_subject_vectors(self.semantic_repo, keys=new_pinned)
    self.left_nav_dock.refresh_subjects()
    self._refresh_subjects_nav_counts()
    self._sync_subjects_menus()
    cgv = getattr(self, "_category_grid_view", None)
    if cgv is not None and cgv.current_mode() == "subjects":
        cgv.reload()
    self.show_status_message(f"✓ Subjects updated ({len(new_pinned)} pinned topic(s))", 3000)


def _open_settings_dialog(self, initial_tab: str | None = None) -> None:
    from src.ui.dialogs import AppSettingsDialog

    dlg = AppSettingsDialog(
        retention_days=self.retention_days,
        current_theme=self.current_theme,
        show_dates=getattr(self.left_nav_dock, "_show_dates", True),
        show_tags=getattr(self.left_nav_dock, "_show_tags", True),
        show_people=getattr(self.left_nav_dock, "_show_people", True),
        show_ratings=getattr(self.left_nav_dock, "_show_ratings", True),
        show_places=getattr(self.left_nav_dock, "_show_places", True),
        show_albums=getattr(self.left_nav_dock, "_show_albums", True),
        show_cameras=getattr(self.left_nav_dock, "_show_cameras", False),
        show_subjects=getattr(self.left_nav_dock, "_show_subjects", False),
        find_people_enabled=getattr(self, "find_people_enabled", True),
        tooltip_previews=getattr(self, "tooltip_previews", True),
        jpeg_quality=getattr(self, "jpeg_quality", 90),
        originals_dir=str(get_originals_vault_dir(resolve_db_dir_from_repo(self.catalog_repo))),
        pause_write_back=self.write_back_paused,
        icon_theme=getattr(self, "current_icon_theme", icon_provider.get_icon_theme()),
        engine=self.engine,
        initial_tab=initial_tab,
        parent=self,
    )
    def _apply_dlg_settings() -> None:
        self.retention_days = dlg.retention_days()
        new_theme = dlg.selected_theme()
        new_icon_theme = dlg.selected_icon_theme()
        theme_or_icons_changed = (new_theme != self.current_theme)
        if new_theme != self.current_theme:
            self.apply_theme(new_theme)

        if self.current_icon_theme != new_icon_theme or icon_provider.get_icon_theme() != new_icon_theme:
            self.current_icon_theme = new_icon_theme
            icon_provider.set_icon_theme(new_icon_theme)
            theme_or_icons_changed = True

        self._on_icon_theme_changed(new_icon_theme)
        if theme_or_icons_changed:
            self.refresh_navigation_and_autocomplete()
        elif hasattr(self, "left_nav_dock") and self.left_nav_dock is not None:
            self.left_nav_dock.refresh_icons()

        raw_sc = dlg.write_raw_sidecars_enabled()
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("metadata/write_raw_sidecars", raw_sc)
        if hasattr(self, "xmp_daemon"):
            self.xmp_daemon.set_write_raw_sidecars(raw_sc)
        self._cached_dirty_media_ts = 0.0
        self.toggle_pause_write_back(dlg.pause_write_back_enabled())

        # Update Navigation Pane Sections
        self.nav_show_dates = dlg.show_dates()
        self.nav_show_tags = dlg.show_tags()
        self.nav_show_people = dlg.show_people()
        self.nav_show_ratings = dlg.show_ratings()
        self.nav_show_places = dlg.show_places()
        self.nav_show_albums = dlg.show_albums()
        self.nav_show_cameras = dlg.show_cameras()
        old_show_subjects = bool(getattr(self, "nav_show_subjects", False))
        self.nav_show_subjects = dlg.show_subjects()
        self.left_nav_dock.set_navigation_sections_visibility(
            show_dates=self.nav_show_dates,
            show_tags=self.nav_show_tags,
            show_people=self.nav_show_people,
            show_ratings=self.nav_show_ratings,
            show_places=self.nav_show_places,
            show_albums=self.nav_show_albums,
            show_cameras=self.nav_show_cameras,
            show_subjects=self.nav_show_subjects,
        )
        if self.nav_show_subjects:
            if (
                not old_show_subjects
                and not getattr(dlg, "_semantic_prompted_in_dialog", False)
                and getattr(self, "semantic_engine", None) is not None
                and not self.semantic_engine.is_available()
            ):
                dlg._semantic_prompted_in_dialog = True
                self._ensure_semantic_addon_with_prompt()
            self._refresh_subjects_nav_counts()
            if (
                getattr(self, "semantic_engine", None) is not None
                and getattr(self, "semantic_repo", None) is not None
                and self.semantic_engine.is_available()
            ):
                self._start_semantic_worker()

        old_find_people = getattr(self, "find_people_enabled", True)
        self.find_people_enabled = dlg.find_people_enabled()
        if self.find_people_enabled and not old_find_people:
            self.start_face_detection()
        elif not self.find_people_enabled and old_find_people:
            self.stop_face_detection()

        self.tooltip_previews = dlg.tooltip_previews_enabled()
        self.jpeg_quality = dlg.jpeg_quality()

        # Save to QSettings
        settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        settings.setValue("theme", self.current_theme)
        settings.setValue("icon_theme", getattr(self, "current_icon_theme", "wlpg_aero"))
        settings.setValue("nav_show_dates", self.nav_show_dates)
        settings.setValue("nav_show_tags", self.nav_show_tags)
        settings.setValue("nav_show_people", self.nav_show_people)
        settings.setValue("nav_show_ratings", self.nav_show_ratings)
        settings.setValue("nav_show_places", self.nav_show_places)
        settings.setValue("nav_show_albums", self.nav_show_albums)
        settings.setValue("nav_show_cameras", self.nav_show_cameras)
        settings.setValue("nav_show_subjects", self.nav_show_subjects)
        settings.setValue("find_people_enabled", self.find_people_enabled)
        settings.setValue("tooltip_previews", self.tooltip_previews)
        settings.setValue("jpeg_quality", self.jpeg_quality)
        settings.setValue("retention_days", self.retention_days)
        settings.setValue("save_copy_location", dlg.save_copy_location())
        settings.setValue("save_copy_custom_folder", dlg.save_copy_custom_folder())
        settings.setValue("save_copy_naming_pattern", dlg.save_copy_naming_pattern())
        settings.setValue("save_copy_switch_view", dlg.save_copy_switch_view())
        settings.setValue("unsaved_edits_action", dlg.unsaved_edits_action())
        from src.version import AUTO_UPDATE_CHECK_KEY, AUTO_UPDATE_FREQ_KEY
        settings.setValue(AUTO_UPDATE_CHECK_KEY, dlg.auto_check_updates())
        settings.setValue(AUTO_UPDATE_FREQ_KEY, dlg.update_check_frequency())

    dlg.settings_applied.connect(_apply_dlg_settings)
    dlg.picasa_import_requested.connect(self.open_picasa_import_dialog)
    dlg.picasa_folders_requested.connect(self.open_picasa_folders_dialog)
    dlg.semantic_addon_downloaded.connect(self._on_semantic_addon_updated)
    if dlg.exec() == AppSettingsDialog.Accepted:
        _apply_dlg_settings()

        if dlg.compact_requested:
            self.engine.compact_catalog()
            self.engine.compact_thumbnails()

        if getattr(dlg, "rebuild_thumbs_requested", False):
            self.rebuild_thumbnail_cache()

        if dlg.prune_backups_requested:
            expired = self.catalog_repo.prune_expired_backups(self.retention_days)
            for p in expired:
                try:
                    Path(p).unlink(missing_ok=True)
                except OSError:
                    pass

        if dlg.backup_requested:
            QTimer.singleShot(100, self.backup_catalog_dialog)

        if dlg.heal_faces_requested:
            count = self.catalog_repo.reparse_and_heal_face_regions_from_files()
            self.statusBar().showMessage(
                f"Re-parsed and queued face healing for {count} photos.", 5000
            )
            self.start_face_detection()

    if getattr(dlg, "purge_rescan_requested", False) or getattr(dlg, "rescan_unscanned_requested", False):
        if getattr(self, "_batch_people_view", None) is not None:
            self.batch_people_view.refresh_suggestions()
        pdv = getattr(self, "_people_directory_view", None)
        if pdv is not None:
            pdv.mark_dirty()
            if self.central_stack.currentWidget() == pdv:
                pdv.reload_directory()
        self.start_face_detection(prompt_if_missing=True)
    if getattr(dlg, "fast_rematch_requested", False):
        if getattr(self, "_batch_people_view", None) is not None:
            self.batch_people_view.refresh_suggestions()
        pdv = getattr(self, "_people_directory_view", None)
        if pdv is not None:
            pdv.mark_dirty()
            if self.central_stack.currentWidget() == pdv:
                pdv.reload_directory()
    if getattr(dlg, "rescan_ocr_requested", False):
        self._handle_rescan_ocr_request()
    if getattr(dlg, "fresh_start_requested", False):
        self.perform_fresh_start_reset()
        QTimer.singleShot(120, lambda: self.open_first_run_setup_wizard(force=True))
    elif getattr(dlg, "rerun_setup_requested", False):
        QTimer.singleShot(80, lambda: self.open_first_run_setup_wizard(force=True, is_rerun=True))


def open_first_run_setup_wizard(self, force: bool = True, *, is_rerun: bool = False) -> bool:
    """Opens the 3-step First-Run Setup Wizard and applies the chosen defaults."""
    from src.ui.dialogs import FirstRunSetupWizard

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    existing_folders = self._get_included_root_folder_paths()

    prev_theme = self.current_theme
    prev_icon_theme = getattr(self, "current_icon_theme", "wlpg_aero")
    dlg = FirstRunSetupWizard(
        current_theme=self.current_theme,
        initial_folders=existing_folders,
        write_to_files=not bool(getattr(self, "write_back_paused", True)),
        find_people_enabled=bool(getattr(self, "find_people_enabled", True)),
        face_models_installed=self._are_face_models_installed(),
        parent=self,
        is_rerun=is_rerun,
    )
    dlg.theme_preview_changed.connect(self.apply_theme)
    accepted = dlg.exec() == QDialog.DialogCode.Accepted
    settings.setValue("first_run_setup_completed", True)
    if not accepted:
        if self.current_theme != prev_theme:
            self.apply_theme(prev_theme)
        if getattr(self, "current_icon_theme", None) != prev_icon_theme:
            self.current_icon_theme = prev_icon_theme
            icon_provider.set_icon_theme(prev_icon_theme)
            if hasattr(self, "ribbon"):
                self.ribbon.refresh_icons()
        return False

    # 1. Theme & paired icon style (Aero colourful for Light Aero / Dark Studio; Fluent for Light / Dark Modern)
    new_theme = dlg.selected_theme()
    if new_theme != self.current_theme:
        self.apply_theme(new_theme)
    settings.setValue("theme", self.current_theme)
    settings.setValue("icon_theme", getattr(self, "current_icon_theme", "wlpg_aero"))

    # 2. Metadata write-to-files
    self.toggle_pause_write_back(not dlg.write_to_files_enabled())

    # 3. Face recognition & optional offline add-on enabled states / downloads
    self.find_people_enabled = dlg.find_people_enabled()
    settings.setValue("find_people_enabled", self.find_people_enabled)
    if not self.find_people_enabled:
        self.stop_face_detection()
    elif dlg.download_face_models_requested():
        self._download_face_models_in_background()
    elif self._are_face_models_installed():
        self.start_face_detection()

    from src.core.exiftool_service import set_exiftool_enabled
    from src.core.semantic_engine import set_semantic_enabled
    from src.imaging.relight_presets import set_depth_model_enabled

    if bool(getattr(dlg, "_semantic_models_installed", False)):
        sem_on = dlg.semantic_enabled()
        set_semantic_enabled(sem_on)
        if not sem_on:
            try:
                from src.ui.main_window_workers_controller import stop_semantic_worker

                stop_semantic_worker(self)
            except Exception:
                pass
        else:
            if hasattr(self, "_refresh_subjects_nav_counts"):
                try:
                    self._refresh_subjects_nav_counts()
                except Exception:
                    pass
            if hasattr(self, "_start_semantic_worker"):
                try:
                    self._start_semantic_worker(force=False)
                except Exception:
                    pass
    elif dlg.download_semantic_models_requested() and hasattr(self, "start_background_semantic_download"):
        set_semantic_enabled(True)
        self.start_background_semantic_download(upgrading=False)

    if bool(getattr(dlg, "_lama_model_installed", False)):
        settings.setValue("ai/lama_enabled", dlg.lama_enabled())
    elif dlg.download_lama_model_requested() and hasattr(self, "start_background_addon_download"):
        settings.setValue("ai/lama_enabled", True)
        self.start_background_addon_download("lama")

    if bool(getattr(dlg, "_depth_model_installed", False)):
        set_depth_model_enabled(dlg.depth_enabled())
    elif dlg.download_depth_model_requested() and hasattr(self, "start_background_addon_download"):
        set_depth_model_enabled(True)
        self.start_background_addon_download("depth")

    if bool(getattr(dlg, "_exiftool_installed", False)):
        set_exiftool_enabled(dlg.exiftool_enabled())
    elif dlg.download_exiftool_requested() and hasattr(self, "start_background_addon_download"):
        set_exiftool_enabled(True)
        self.start_background_addon_download("exiftool")

    if hasattr(self, "_update_worker_monitor"):
        try:
            self._update_worker_monitor()
        except Exception:
            pass

    # 4. Initial watched folders
    existing_lower = {p.lower() for p in existing_folders}
    for folder_path in dlg.selected_folders():
        if folder_path and folder_path.lower() not in existing_lower and Path(folder_path).is_dir():
            self.scan_folder(Path(folder_path), include_subfolders=True, blocking=False)

    self.show_status_message("Setup preferences saved.", 4000)
    return True


def perform_fresh_start_reset(self) -> None:
    """Stops background workers, wipes catalog.db & thumbnails.db, and resets the app to a Fresh Start state."""
    if hasattr(self, "_scanner_cancel"):
        self._scanner_cancel.set()
    for flag in list(getattr(self, "_active_thumb_flags", {}).values()):
        try:
            flag.set()
        except Exception:
            pass
    if hasattr(self, "_active_thumb_flags"):
        self._active_thumb_flags.clear()
    if getattr(self, "_map_view", None) is not None and hasattr(self._map_view, "cancel_pending_thumbnail_work"):
        self._map_view.cancel_pending_thumbnail_work()
    if hasattr(self, "stop_face_detection"):
        try:
            self.stop_face_detection()
        except Exception:
            pass
    if getattr(self, "_active_ocr_worker", None) is not None:
        try:
            self._active_ocr_worker.cancel()
        except Exception:
            pass
        self._active_ocr_worker = None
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
    if hasattr(self, "xmp_daemon"):
        try:
            self.xmp_daemon.set_paused(True)
        except Exception:
            pass
    if hasattr(self, "thumb_write_coalescer"):
        try:
            self.thumb_write_coalescer.flush()
        except Exception:
            pass
    for pool_name in ("scanner_pool", "thumb_cache_pool", "thumbnail_pool", "face_pool", "priority_face_pool", "ocr_pool"):
        pool = getattr(self, pool_name, None)
        if pool is not None:
            try:
                pool.clear()
                pool.waitForDone(2000)
            except Exception:
                pass

    self.pixmap_cache.clear()
    self._media_meta_lookup.clear()
    if hasattr(self, "_failed_thumb_ids"):
        self._failed_thumb_ids.clear()
    if hasattr(self, "_pending_visible_media_ids"):
        self._pending_visible_media_ids.clear()
    if hasattr(self, "_pending_disk_decode_ids"):
        self._pending_disk_decode_ids.clear()
    self._selected_ids = []
    self._lead_selected_id = None
    self._stop_similar_search()
    self._active_map_media_ids = None
    self._active_similar_order = None
    self._active_similar_scored = None
    self._active_similar_label = None
    self._active_similar_seed_id = None
    self._active_subject_ids = None
    self._active_subject_label = ""
    self._active_bbox = None
    self._active_date_range = None
    self._active_date_label = None
    self._active_date_audit_filter = None

    from src.ui.options_dialog import run_fresh_start_extra_cleanup

    run_fresh_start_extra_cleanup(self)
    if hasattr(self, "_scanner_cancel") and not getattr(self, "_workers_paused", False):
        self._scanner_cancel.clear()
    if hasattr(self, "xmp_daemon"):
        try:
            self.xmp_daemon.set_paused(
                bool(getattr(self, "write_back_paused", True))
                or bool(getattr(self, "_workers_paused", False))
            )
        except Exception:
            pass

    if hasattr(self, "left_nav_dock"):
        self.left_nav_dock.clear_all_filters()
    if hasattr(self, "scope_bar"):
        self.scope_bar.set_similarity_controls(False)
        self.scope_bar.hide()
    if self.central_stack.currentWidget() != self.grid_view:
        self.show_grid_view()

    self.refresh_navigation_and_autocomplete()
    self.rebuild_and_run_query(preserve_selection=False)
    if hasattr(self, "folder_watcher"):
        self.folder_watcher.update_watched_paths()
    self.statusBar().showMessage("Catalog reset. Welcome to a Fresh Start!", 5000)


def toggle_pause_write_back(self, paused: bool | None = None) -> None:
    """Toggles or sets the Pause Background File Write-Back (Catalog-Only Mode) setting."""
    if paused is None:
        self.write_back_paused = not self.write_back_paused
    else:
        self.write_back_paused = bool(paused)

    self.xmp_daemon.set_paused(self.write_back_paused or getattr(self, "_workers_paused", False))
    self.ribbon.set_write_back_paused(self.write_back_paused)
    if paused is None:
        self.show_status_message(
            "Background file write-back paused (Catalog-only mode)"
            if self.write_back_paused
            else "Background file write-back resumed",
            2800,
        )

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    settings.setValue("write_back_paused", self.write_back_paused)

    try:
        from src.utils.paths import get_app_data_dir
        settings_json_path = get_app_data_dir() / "settings.json"
        pref_data = {}
        if settings_json_path.exists():
            try:
                with open(settings_json_path, "r", encoding="utf-8") as f:
                    pref_data = json.load(f)
            except Exception:
                pref_data = {}
        pref_data["write_back_paused"] = bool(self.write_back_paused)
        with open(settings_json_path, "w", encoding="utf-8") as f:
            json.dump(pref_data, f, indent=2)
    except Exception:
        pass

    self._update_worker_monitor()

    if not self.write_back_paused:
        self.statusBar().showMessage("✓ Write to files turned on (Writing changes to files)", 3000)
        self.xmp_daemon.notify_dirty()
    else:
        dirty = self.catalog_repo.count_dirty_media()
        pending_txt = f" ({dirty:,} pending)" if dirty > 0 else ""
        self.statusBar().showMessage(f"Write to files turned off (Catalog-only mode{pending_txt})", 3000)


def open_find_similar_for_media(self, media_id: int, similarity_threshold: float = 0.81) -> None:
    """
    Non-blocking progressive Find Similar:
    1. Immediately shows results from already-cached visual/semantic signatures (<200ms).
    2. Streams progressive matches while indexing any remaining uncached photos in the
       background with a slim inline progress bar + Stop button in the Scope Bar.
    """
    from PySide6.QtCore import QThread, Signal
    from src.core.duplicate_finder import DuplicateDetectionEngine

    # Cancel any prior background Find Similar run
    self._stop_similar_search()
    run_seq = int(getattr(self, "_similar_search_seq", 0)) + 1
    self._similar_search_seq = run_seq

    target_mid = int(media_id)
    thresh = max(0.55, min(0.99, float(similarity_threshold)))
    pct = int(round(thresh * 100))

    if self.central_stack.currentWidget() != self.grid_view:
        self.show_grid_view()

    detail = self.catalog_repo.get_media_detail(target_mid)
    seed_name = str(detail["filename"]) if detail and detail.get("filename") else f"Photo #{target_mid}"

    # Enter Similar Photos scope immediately (non-blocking)
    self._active_similar_seed_id = target_mid
    self._active_similar_seed_name = seed_name
    self._active_similar_pct = pct
    self._active_similar_scored = [(target_mid, 1.0)]
    self._active_similar_order = [target_mid]
    self._active_similar_label = f"Similar to '{seed_name}' (searching…)"
    self._active_map_media_ids = [target_mid]
    self.scope_bar.set_similarity_controls(True, pct)
    self.scope_bar.set_similar_scan_progress(True, 0, 0, "Searching cached signatures…")
    self._update_scope_bar_visibility()
    self.rebuild_and_run_query(preserve_selection=False)
    self.grid_view.select_media_id(target_mid)

    engine = DuplicateDetectionEngine(
        self.catalog_repo,
        self.thumb_repo,
        semantic_repo=getattr(self, "semantic_repo", None),
        semantic_engine=getattr(self, "semantic_engine", None),
    )
    self._similar_search_engine = engine

    eng_ref = self.engine

    class _SimilarWorker(QThread):
        partial_sig = Signal(object, int, int)
        done_sig = Signal(object, str)

        def run(self) -> None:
            try:
                grp = engine.find_similar_to_photo(
                    seed_media_id=target_mid,
                    similarity_threshold=min(0.70, thresh),
                    media_records=None,
                    max_results=200,
                    partial_cb=lambda g, d, t: self._safe_emit_partial(g, int(d), int(t)),
                )
                try:
                    self.done_sig.emit(grp, "")
                except RuntimeError:
                    pass
            except Exception as exc:
                logger.exception("Find Similar failed for media_id=%s", target_mid)
                try:
                    self.done_sig.emit(None, str(exc))
                except RuntimeError:
                    pass
            finally:
                try:
                    eng_ref.close_thread_connections()
                except Exception:
                    pass

        def _safe_emit_partial(self, g: Any, d: int, t: int) -> None:
            try:
                self.partial_sig.emit(g, d, t)
            except RuntimeError:
                pass

    worker = _SimilarWorker(self)
    self._similar_search_worker = worker

    def _apply_similar_group(grp: Any, *, force_refresh: bool = False) -> None:
        if getattr(self, "_similar_search_seq", 0) != run_seq:
            return
        if getattr(self, "_active_similar_seed_id", None) != target_mid:
            return
        cur_pct = int(getattr(self, "_active_similar_pct", pct))
        cur_thresh = cur_pct / 100.0
        if grp is None or len(getattr(grp, "items", [])) <= 1:
            scored_pairs: list[tuple[int, float]] = [(target_mid, 1.0)]
            ordered_ids = [target_mid]
            match_cnt = 0
        else:
            scored_pairs = [
                (int(it.media_id), float(getattr(it, "similarity_score", 1.0 if int(it.media_id) == target_mid else cur_thresh)))
                for it in grp.items
            ]
            ordered_ids = [
                mid for mid, sc in scored_pairs
                if mid == target_mid or sc >= cur_thresh
            ][:60]
            if not ordered_ids:
                ordered_ids = [target_mid]
            match_cnt = max(0, len(ordered_ids) - 1)

        prev_order = list(getattr(self, "_active_similar_order", []))
        self._active_similar_scored = scored_pairs
        self._active_similar_order = ordered_ids
        self._active_similar_label = (
            f"Similar to '{seed_name}' ({match_cnt} matches ≥ {cur_pct}%)"
        )
        self._active_map_media_ids = ordered_ids
        self._update_scope_bar_visibility()
        if force_refresh or ordered_ids != prev_order:
            recs = self.rebuild_and_run_query(preserve_selection=False)
            actual_matches = max(0, len(recs) - 1)
            if actual_matches != match_cnt:
                self._active_similar_label = (
                    f"Similar to '{seed_name}' ({actual_matches} matches ≥ {cur_pct}%)"
                )
                self._update_scope_bar_visibility()
            self.grid_view.select_media_id(target_mid)
            self._update_status_counts()

    def _on_partial(grp: Any, done_cnt: int, total_uncached: int) -> None:
        if getattr(self, "_similar_search_seq", 0) != run_seq:
            return
        if total_uncached > 0 and done_cnt < total_uncached:
            pct_done = int(round((done_cnt / float(total_uncached)) * 100.0))
            self.scope_bar.set_similar_scan_progress(
                True,
                done_cnt,
                total_uncached,
                f"{pct_done}% · {done_cnt:,}/{total_uncached:,}",
            )
        else:
            self.scope_bar.set_similar_scan_progress(False)
        _apply_similar_group(grp, force_refresh=(done_cnt == 0))

    def _on_done(grp: Any, err_msg: str = "") -> None:
        if getattr(self, "_similar_search_seq", 0) != run_seq:
            return
        self.scope_bar.set_similar_scan_progress(False)
        if err_msg and not engine._is_cancelled:
            QMessageBox.warning(self, "Find Similar Photos", f"Could not search for similar photos:\n{err_msg}")
            return
        _apply_similar_group(grp, force_refresh=False)

    worker.partial_sig.connect(_on_partial, Qt.ConnectionType.QueuedConnection)
    worker.done_sig.connect(_on_done, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(worker.deleteLater)
    worker.start()


def _on_similar_threshold_changed(self, pct: int) -> None:
    """Live-updates the Find Similar Photos gallery filter when the Scope Bar slider changes."""
    seed_id = getattr(self, "_active_similar_seed_id", None)
    if seed_id is None:
        return
    pct_i = max(70, min(98, int(pct)))
    thresh = pct_i / 100.0
    self._active_similar_pct = pct_i
    seed_name = getattr(self, "_active_similar_seed_name", f"Photo #{seed_id}")

    cached_scored = getattr(self, "_active_similar_scored", None)
    if cached_scored is not None:
        ordered_ids = [
            mid for mid, sc in cached_scored
            if mid == int(seed_id) or sc >= thresh
        ][:60]
        if not ordered_ids:
            ordered_ids = [int(seed_id)]
        match_cnt = max(0, len(ordered_ids) - 1)
    else:
        from src.core.duplicate_finder import DuplicateDetectionEngine

        engine = DuplicateDetectionEngine(
            self.catalog_repo,
            self.thumb_repo,
            semantic_repo=getattr(self, "semantic_repo", None),
            semantic_engine=getattr(self, "semantic_engine", None),
        )
        grp = engine.find_similar_to_photo(
            seed_media_id=int(seed_id),
            similarity_threshold=thresh,
            media_records=None,
            max_results=60,
        )
        if grp is None or len(getattr(grp, "items", [])) <= 1:
            ordered_ids = [int(seed_id)]
            match_cnt = 0
        else:
            ordered_ids = [int(it.media_id) for it in grp.items]
            match_cnt = len(ordered_ids) - 1
    self._active_similar_order = ordered_ids
    self._active_similar_label = f"Similar to '{seed_name}' ({match_cnt} matches ≥ {pct_i}%)"
    self._active_map_media_ids = ordered_ids
    self._update_scope_bar_visibility()
    recs = self.rebuild_and_run_query(preserve_selection=False)
    actual_matches = max(0, len(recs) - 1)
    if actual_matches != match_cnt:
        self._active_similar_label = f"Similar to '{seed_name}' ({actual_matches} matches ≥ {pct_i}%)"
        self._update_scope_bar_visibility()
    self.grid_view.select_media_id(int(seed_id))
    self._update_status_counts()


def clean_up_orphan_tags(self) -> None:
    """Finds any orphan root tags that duplicate existing hierarchical tags, prompts the user, and merges them."""
    conn = self.catalog_repo.engine.catalog_conn()
    rows = conn.execute(
        """
        SELECT root_t.id AS root_id, hier_t.id AS hier_id, root_t.name AS root_name, hier_t.full_path AS hier_path
        FROM tags root_t
        JOIN tags hier_t ON LOWER(hier_t.name) = LOWER(root_t.name) AND hier_t.parent_id IS NOT NULL
        WHERE root_t.parent_id IS NULL;
        """
    ).fetchall()
    if not rows:
        QMessageBox.information(
            self,
            "Clean Up Duplicate Tags",
            "No duplicate root tags found. All tags are properly organized in the hierarchy.",
        )
        return

    distinct_pairs: dict[int, tuple[int, str, str]] = {}
    for r in rows:
        rid = int(r["root_id"])
        if rid not in distinct_pairs:
            distinct_pairs[rid] = (int(r["hier_id"]), str(r["root_name"]), str(r["hier_path"]))

    lines = [f"  • {name} ➔ {path}" for _, (_, name, path) in distinct_pairs.items()]
    msg = (
        "Clean up duplicate root tags consolidates loose top-level tags into your existing category hierarchy.\n\n"
        "What this does:\n"
        "• Photos tagged with the loose root tag will be reassigned to the matching hierarchical tag.\n"
        "• The redundant top-level tag will be removed from your catalog.\n"
        "• You can restore these tags anytime via the Descriptive tag menu.\n\n"
        f"Found {len(distinct_pairs)} duplicate root tag(s) to merge:\n\n"
        + "\n".join(lines[:12])
        + ("\n  ..." if len(lines) > 12 else "")
        + "\n\nWould you like to proceed with merging these tags?"
    )
    reply = QMessageBox.question(
        self,
        "Clean Up Duplicate Root Tags",
        msg,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply == QMessageBox.StandardButton.Yes:
        merged_count = 0
        self._last_tag_cleanup_backup = []
        for rid, (hid, rname, _) in distinct_pairs.items():
            m_rows = conn.execute("SELECT media_id FROM media_tags WHERE tag_id = ?;", (rid,)).fetchall()
            self._last_tag_cleanup_backup.append((rname, hid, [int(mr["media_id"]) for mr in m_rows]))
            self.catalog_repo.merge_tags(rid, hid)
            merged_count += 1
        self.refresh_navigation_and_autocomplete({"tags", "albums"})
        self.statusBar().showMessage(
            f"✓ Merged {merged_count} duplicate root tag(s) into hierarchy. (Restore available from Descriptive tag menu)",
            6000,
        )


def restore_last_tag_cleanup(self) -> None:
    """Restores the previous duplicate root tags merge operation."""
    backup = getattr(self, "_last_tag_cleanup_backup", None)
    if not backup:
        QMessageBox.information(
            self,
            "Restore Tags",
            "No recent tag cleanup history available to restore in this session.",
        )
        return

    reply = QMessageBox.question(
        self,
        "Restore Cleaned Tags",
        f"Would you like to restore {len(backup)} previously merged root tag(s) and reassign their photos?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    restored = 0
    for root_name, hier_id, media_ids in backup:
        new_root_id = self.catalog_repo.create_tag(root_name)
        if media_ids:
            self.catalog_repo.assign_tag(media_ids, new_root_id)
        restored += 1

    self._last_tag_cleanup_backup = []
    self.refresh_navigation_and_autocomplete({"tags", "albums"})
    self.statusBar().showMessage(f"✓ Restored {restored} root tag(s) and photo assignments", 5000)
    QMessageBox.information(
        self,
        "Restore Tags",
        f"Successfully restored {restored} root tag(s) and re-assigned their photos.",
    )


def rebuild_thumbnail_cache(self) -> None:
    """Clear cached thumbnail blobs and regenerate visible thumbnails at HiDPI/panorama quality."""
    try:
        with self.engine.thumb_transaction() as conn:
            conn.execute("DELETE FROM thumbnails;")
    except Exception:
        try:
            conn = self.engine.thumb_conn()
            conn.execute("DELETE FROM thumbnails;")
            conn.commit()
        except Exception:
            pass
    try:
        self.pixmap_cache.clear()
    except Exception:
        pass
    if hasattr(self, "card_delegate") and hasattr(self.card_delegate, "_scaled_pixmap_cache"):
        self.card_delegate._scaled_pixmap_cache.clear()
    if hasattr(self, "grid_view") and self.grid_view is not None:
        self.grid_view.viewport().update()
        self.enqueue_visible_thumbnails(self.grid_view.visible_media_ids(buffer_rows=2))
    self.show_status_message("✓ Thumbnail cache cleared — rebuilding visible thumbnails at HiDPI quality...", 4000)
