"""
Non-blocking Picasa `.picasa.ini` folder scan & import prompt controller (v0.27.0).

Extracted from `PhotoGalleryMainWindow._maybe_prompt_picasa_import()` after
`freeze_traces.log` showed synchronous `os.walk` / `scan_picasa_tree` (up to 13.4s)
and `apply_picasa_import` (up to 15.1s) stalls blocking the GUI thread.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSettings, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QMessageBox

logger = logging.getLogger(__name__)


class _FnRunnable(QRunnable):
    def __init__(self, fn: Any, done_sig: Any) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._done_sig = done_sig

    @Slot()
    def run(self) -> None:
        try:
            res = self._fn()
            self._done_sig(res, None)
        except Exception as exc:
            try:
                self._done_sig(None, str(exc))
            except RuntimeError:
                pass


class PicasaAutoPromptController(QObject):
    """Deduplicated async scanner and importer for newly watched Picasa folders."""

    _scan_done = Signal(str, str, object, object)    # root_path, norm, plan, err
    _import_done = Signal(str, object, object, object)  # root_path, plan, stats, err

    def __init__(self, win: Any) -> None:
        super().__init__(win if isinstance(win, QObject) else None)
        self._win = win
        self._inflight_roots: set[str] = set()
        self._prompt_open: bool = False
        self._scan_done.connect(self._on_scan_done)
        self._import_done.connect(self._on_import_done)

    def maybe_prompt(self, root_path: str | Path) -> None:
        if getattr(self._win, "_is_shutting_down", False) or self._prompt_open:
            return
        try:
            rp = Path(root_path)
            if not rp.is_dir():
                return
            norm = os.path.normcase(os.path.normpath(str(rp)))
            if norm in self._inflight_roots:
                return
            settings = QSettings("PhotoGallery64", "PhotoGallery64")
            raw_seen = settings.value("picasa_prompted_roots", [])
            seen: list[str] = (
                list(raw_seen)
                if isinstance(raw_seen, (list, tuple))
                else ([str(raw_seen)] if raw_seen else [])
            )
            if norm in seen:
                return
            self._inflight_roots.add(norm)
        except Exception:
            logger.debug("Picasa auto-detect precheck failed for %s", root_path, exc_info=True)
            return

        def _scan() -> Any:
            from src.core.picasa_importer import scan_picasa_tree

            return scan_picasa_tree(rp)

        rp_str = str(rp)
        QThreadPool.globalInstance().start(
            _FnRunnable(
                _scan,
                lambda plan, err, s=rp_str, n=norm: self._scan_done.emit(s, n, plan, err),
            )
        )

    @Slot(str, str, object, object)
    def _on_scan_done(
        self,
        rp_str: str,
        norm: str,
        plan: Any,
        err: Any,
    ) -> None:
        self._inflight_roots.discard(norm)

        rp = Path(rp_str)
        if err or plan is None or getattr(self._win, "_is_shutting_down", False):
            return
        if getattr(plan, "ini_files", 0) == 0 or not getattr(plan, "entries", None):
            return
        if self._prompt_open:
            return

        settings = QSettings("PhotoGallery64", "PhotoGallery64")
        raw_seen = settings.value("picasa_prompted_roots", [])
        seen: list[str] = (
            list(raw_seen)
            if isinstance(raw_seen, (list, tuple))
            else ([str(raw_seen)] if raw_seen else [])
        )
        if norm in seen:
            return
        seen.append(norm)
        settings.setValue("picasa_prompted_roots", seen)

        self._prompt_open = True
        try:
            from src.ui.theme_tokens import get_theme_tokens

            parts: list[str] = []
            if plan.stars_count:
                parts.append(f"{plan.stars_count} starred")
            if plan.captions_count:
                parts.append(f"{plan.captions_count} captions")
            if plan.tags_count:
                parts.append(f"{plan.tags_count} tags")
            if plan.faces_count:
                parts.append(f"{plan.faces_count} face regions")
            if plan.albums:
                parts.append(f"{len(plan.albums)} album(s)")
            detail_line = ", ".join(parts) if parts else "metadata entries"

            tok = get_theme_tokens(getattr(self._win, "current_theme", "wlpg_aero"))
            msg = QMessageBox(self._win)
            msg.setWindowTitle("Google Picasa Metadata Found")
            msg.setIcon(QMessageBox.Information)
            msg.setText(f"Found Google Picasa metadata for {len(plan.entries)} photo(s) in folder '{rp.name}'.")
            msg.setInformativeText(f"Includes: {detail_line}.\n\nImport into your library now?")
            msg.setStyleSheet(
                f"QMessageBox {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }} "
                f"QMessageBox QLabel {{ color: {tok.text_primary}; background: transparent; }} "
                f"QMessageBox QPushButton {{ background-color: {tok.bg_elevated}; color: {tok.text_primary}; "
                f"border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 5px 14px; min-width: 76px; }} "
                f"QMessageBox QPushButton:hover {{ background-color: {tok.bg_hover}; border-color: {tok.accent}; }}"
            )
            btn_import = msg.addButton("Import Now", QMessageBox.AcceptRole)
            btn_custom = msg.addButton("Customize...", QMessageBox.ActionRole)
            msg.addButton("Not Now", QMessageBox.RejectRole)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked == btn_import:
                self._start_async_import(rp, plan)
            elif clicked == btn_custom:
                self._win.open_picasa_import_dialog(initial_dir=str(rp))
        except Exception:
            logger.debug("Picasa prompt failed for %s", rp, exc_info=True)
        finally:
            self._prompt_open = False

    def _start_async_import(self, rp: Path, plan: Any) -> None:
        if hasattr(self._win, "show_status_message"):
            self._win.show_status_message(f"Importing Picasa metadata from '{rp.name}'...", 4000)

        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)

        def _apply() -> dict[str, Any]:
            from src.core.picasa_importer import apply_picasa_import
            from src.db.repository import CatalogRepository

            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                return apply_picasa_import(repo, plan)
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        rp_str = str(rp)
        QThreadPool.globalInstance().start(
            _FnRunnable(
                _apply,
                lambda stats, err, s=rp_str, p=plan: self._import_done.emit(s, p, stats, err),
            )
        )

    @Slot(str, object, object, object)
    def _on_import_done(
        self,
        rp_str: str,
        plan: Any,
        stats: Any,
        err: Any,
    ) -> None:
        if err or not isinstance(stats, dict) or getattr(self._win, "_is_shutting_down", False):
            return
        from src.ui.picasa_import_dialog import mark_picasa_folders_imported

        rp = Path(rp_str)
        mark_picasa_folders_imported({e.folder_path for e in plan.entries} | {rp})
        self._win.refresh_navigation_and_autocomplete()
        self._win.rebuild_and_run_query()
        if hasattr(self._win, "show_status_message"):
            self._win.show_status_message(
                f"✓ Picasa import: {stats['matched']} matched "
                f"({stats['stars']} ♥, {stats['tags']} tags, {stats['faces']} faces, {stats['albums']} albums)",
                6000,
            )
