"""
Non-blocking, coalesced Picasa `.picasa.ini` folder scan & import prompt controller.

Coalesces multiple newly discovered unimported `.picasa.ini` folders during a scan
with a short settle debounce so the user is never interrupted by repeated
folder-by-folder popups, and honours the persistent `picasa/auto_import_policy`
setting (`"ask"`, `"auto"`, `"never"`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

PICASA_AUTO_IMPORT_POLICY_KEY = "picasa/auto_import_policy"
PICASA_DISMISSED_BANNER_KEY = "picasa/dismissed_banner_mtimes"
PICASA_POLICY_ASK = "ask"
PICASA_POLICY_AUTO = "auto"
PICASA_POLICY_NEVER = "never"
_VALID_PICASA_POLICIES = {PICASA_POLICY_ASK, PICASA_POLICY_AUTO, PICASA_POLICY_NEVER}


def _picasa_folder_digest(folder_path: str | Path) -> str:
    """Return a compact stable digest for a normalized folder path."""
    norm = os.path.normcase(os.path.normpath(str(folder_path)))
    return hashlib.blake2b(norm.encode("utf-8", errors="surrogateescape"), digest_size=6).hexdigest()


def _load_dismissed_banner_mtimes() -> dict[str, int]:
    """Load `{folder_digest: ini_mtime}` entries dismissed from the library discovery banner."""
    raw = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value(PICASA_DISMISSED_BANNER_KEY, "")
    if not raw or not isinstance(raw, str):
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in data.items():
        if isinstance(k, str) and k:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                continue
    return out


def _save_dismissed_banner_mtimes(mtimes: dict[str, int]) -> None:
    """Persist `{folder_digest: ini_mtime}` entries dismissed from the library discovery banner."""
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    if not mtimes:
        settings.remove(PICASA_DISMISSED_BANNER_KEY)
        return
    settings.setValue(PICASA_DISMISSED_BANNER_KEY, json.dumps(mtimes, separators=(",", ":")))


def get_picasa_auto_import_policy() -> str:
    """Return the persisted Picasa auto-import policy ('ask', 'auto', or 'never')."""
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    val = str(settings.value(PICASA_AUTO_IMPORT_POLICY_KEY, PICASA_POLICY_ASK) or "").strip().lower()
    return val if val in _VALID_PICASA_POLICIES else PICASA_POLICY_ASK


def set_picasa_auto_import_policy(policy: str) -> str:
    """Persist the Picasa auto-import policy and return the normalized value."""
    norm = str(policy or "").strip().lower()
    if norm not in _VALID_PICASA_POLICIES:
        norm = PICASA_POLICY_ASK
    QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue(PICASA_AUTO_IMPORT_POLICY_KEY, norm)
    return norm


def _load_prompted_roots() -> list[str]:
    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    raw_seen = settings.value("picasa_prompted_roots", [])
    if isinstance(raw_seen, (list, tuple)):
        return [str(x) for x in raw_seen if x]
    return [str(raw_seen)] if raw_seen else []


def _record_prompted_roots(norms: list[str] | set[str]) -> None:
    if not norms:
        return
    seen = _load_prompted_roots()
    seen_set = set(seen)
    changed = False
    for n in norms:
        if n and n not in seen_set:
            seen.append(n)
            seen_set.add(n)
            changed = True
    if changed:
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("picasa_prompted_roots", seen)


def _elide_folder_label(path: Path, max_chars: int = 58) -> str:
    text = str(path)
    if len(text) <= max_chars:
        return text
    name = path.name or text
    if len(name) >= max_chars - 4:
        return f"…{name[-(max_chars - 1):]}"
    head_len = max(12, max_chars - len(name) - 4)
    return f"{text[:head_len]}…\\{name}"


class _FnRunnable(QRunnable):
    def __init__(self, fn: Any, done_sig: Any) -> None:
        super().__init__()
        self.setAutoDelete(False)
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


class PicasaAutoPromptDialog(QDialog):
    """Coalesced summary prompt for newly discovered unimported Picasa folders."""

    def __init__(
        self,
        batches: list[tuple[Path, str, Any]],
        *,
        theme_name: str = "wlpg_aero",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PicasaAutoPromptDialog")
        self.setWindowTitle("Google Picasa Metadata Found")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setMinimumWidth(480)
        self.setMaximumWidth(560)

        self.choice: str = "dismiss"
        self._batches = list(batches)

        from src.ui.theme_tokens import button_qss, dialog_base_qss, get_theme_tokens

        tok = get_theme_tokens(theme_name)
        self._is_dark = bool(tok.is_dark)

        total_folders = sum(max(1, int(getattr(p, "ini_files", 1) or 1)) for _, _, p in self._batches)
        total_photos = sum(len(getattr(p, "entries", []) or []) for _, _, p in self._batches)
        stars = sum(int(getattr(p, "stars_count", 0) or 0) for _, _, p in self._batches)
        captions = sum(int(getattr(p, "captions_count", 0) or 0) for _, _, p in self._batches)
        tags = sum(int(getattr(p, "tags_count", 0) or 0) for _, _, p in self._batches)
        faces = sum(int(getattr(p, "faces_count", 0) or 0) for _, _, p in self._batches)
        unresolved_faces = sum(int(getattr(p, "unresolved_faces_count", 0) or 0) for _, _, p in self._batches)
        missing_xml = any(getattr(p, "contacts_xml_path", None) is None for _, _, p in self._batches)
        albums = sum(len(getattr(p, "albums", []) or []) for _, _, p in self._batches)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(20, 18, 20, 16)
        vbox.setSpacing(12)

        if total_folders == 1:
            rp0 = self._batches[0][0]
            headline = f"Found Google Picasa metadata for {total_photos} photo(s) in '{rp0.name}'"
        else:
            headline = f"Found Google Picasa metadata in {total_folders} folders ({total_photos} photo(s))"

        self.lbl_title = QLabel(headline, self)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 11pt; font-weight: 600; "
            f"color: {tok.text_primary}; background: transparent;"
        )
        vbox.addWidget(self.lbl_title)

        # Summary card: folder preview + detected metadata breakdown
        summary_card = QFrame(self)
        summary_card.setObjectName("PicasaSummaryCard")
        card_lay = QVBoxLayout(summary_card)
        card_lay.setContentsMargins(12, 10, 12, 10)
        card_lay.setSpacing(6)

        preview_lines = [f"• {_elide_folder_label(rp)}" for rp, _, _ in self._batches[:4]]
        if total_folders > 4:
            preview_lines.append(f"• …and {total_folders - 4} more folder(s)")
        self.lbl_folders = QLabel("\n".join(preview_lines), summary_card)
        self.lbl_folders.setWordWrap(True)
        self.lbl_folders.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; color: {tok.text_secondary}; background: transparent;"
        )
        card_lay.addWidget(self.lbl_folders)

        parts: list[str] = []
        if stars:
            parts.append(f"{stars} starred")
        if captions:
            parts.append(f"{captions} captions")
        if tags:
            parts.append(f"{tags} tags")
        if faces:
            parts.append(f"{faces} face regions")
        if albums:
            parts.append(f"{albums} album(s)")
        detail_line = ", ".join(parts) if parts else "metadata entries"

        self.lbl_details = QLabel(f"Includes: {detail_line}.", summary_card)
        self.lbl_details.setWordWrap(True)
        self.lbl_details.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; color: {tok.text_primary}; background: transparent;"
        )
        card_lay.addWidget(self.lbl_details)

        self.lbl_unresolved_note: QLabel | None = None
        if unresolved_faces > 0:
            xml_reason = (
                "because contacts.xml was not found "
                if missing_xml
                else "from contacts.xml "
            )
            self.lbl_unresolved_note = QLabel(
                f"Note: {unresolved_faces} face box(es) could not be matched to names {xml_reason}"
                "— use Review Folders… or Import Picasa Metadata… to locate it.",
                summary_card,
            )
            self.lbl_unresolved_note.setWordWrap(True)
            self.lbl_unresolved_note.setStyleSheet(
                f"font-family: 'Segoe UI', sans-serif; font-size: 8.2pt; color: {tok.text_secondary}; background: transparent;"
            )
            card_lay.addWidget(self.lbl_unresolved_note)

        vbox.addWidget(summary_card)

        self.chk_remember = QCheckBox("Remember this choice", self)
        self.chk_remember.setToolTip(
            "When checked with Import All, future Picasa folders import automatically. "
            "When checked with Not Now, automatic prompts are turned off (change anytime in Options → Import)."
        )
        vbox.addWidget(self.chk_remember)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_review = QPushButton("Review Folders…", self)
        self.btn_review.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self.btn_review.clicked.connect(lambda: self._finish("review"))
        btn_row.addWidget(self.btn_review)

        btn_row.addStretch(1)

        self.btn_not_now = QPushButton("Not Now", self)
        self.btn_not_now.setStyleSheet(button_qss("secondary", theme_name=tok.name))
        self.btn_not_now.clicked.connect(lambda: self._finish("dismiss"))
        btn_row.addWidget(self.btn_not_now)

        self.btn_import_all = QPushButton("Import All", self)
        self.btn_import_all.setDefault(True)
        self.btn_import_all.setStyleSheet(button_qss("primary", theme_name=tok.name))
        self.btn_import_all.clicked.connect(lambda: self._finish("import"))
        btn_row.addWidget(self.btn_import_all)

        vbox.addLayout(btn_row)

        self.setStyleSheet(
            dialog_base_qss(theme_name=tok.name)
            + f"QDialog#PicasaAutoPromptDialog {{ background-color: {tok.bg_surface}; color: {tok.text_primary}; }}"
            + f"QFrame#PicasaSummaryCard {{ background-color: {tok.bg_card}; border: 1px solid {tok.border_subtle}; border-radius: 6px; }}"
            + f"QDialog#PicasaAutoPromptDialog QCheckBox {{ color: {tok.text_primary}; background: transparent; font-family: 'Segoe UI', sans-serif; font-size: 9pt; }}"
        )

    def _finish(self, choice: str) -> None:
        self.choice = choice
        if choice == "dismiss":
            self.reject()
        else:
            self.accept()

    @property
    def remember_choice(self) -> bool:
        return self.chk_remember.isChecked()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        try:
            from src.ui.win32_frame import apply_windows_dark_titlebar

            apply_windows_dark_titlebar(self, self._is_dark)
            QTimer.singleShot(0, lambda d=self, dark=self._is_dark: apply_windows_dark_titlebar(d, dark))
        except Exception:
            pass


class PicasaAutoPromptController(QObject):
    """Deduplicated, coalescing async scanner and importer for newly watched Picasa folders."""

    _scan_done = Signal(str, str, object, object)        # root_path, norm, plan, err
    _import_done = Signal(int, object, object, object)   # folder_count, imported_dirs, stats, err

    def __init__(self, win: Any) -> None:
        super().__init__(win if isinstance(win, QObject) else None)
        self._win = win
        self._inflight_roots: set[str] = set()
        self._active_workers: set[QRunnable] = set()
        self._pending_discoveries: dict[str, tuple[Path, str, Any]] = {}
        self._deferred_discoveries: dict[str, tuple[Path, list[Path] | None]] = {}
        self._prompt_open: bool = False
        self._debounce_ms: int = 1200

        self._coalesce_timer = QTimer(self)
        self._coalesce_timer.setSingleShot(True)
        self._coalesce_timer.timeout.connect(self._flush_pending_discoveries)

        self._scan_done.connect(self._on_scan_done, Qt.ConnectionType.QueuedConnection)
        self._import_done.connect(self._on_import_done, Qt.ConnectionType.QueuedConnection)

    def _start_worker(self, fn: Any, done_sig: Any) -> None:
        w = _FnRunnable(fn, lambda res, err, ref=None: None)
        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            done_sig(res, err)
        w._done_sig = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    def maybe_prompt(
        self,
        root_path: str | Path,
        *,
        discovered_dirs: list[Path] | None = None,
    ) -> None:
        if getattr(self._win, "_is_shutting_down", False):
            return
        if get_picasa_auto_import_policy() == PICASA_POLICY_NEVER:
            return
        if self._prompt_open:
            try:
                rp = Path(root_path)
                norm = os.path.normcase(os.path.normpath(str(rp)))
                self._deferred_discoveries[norm] = (rp, list(discovered_dirs) if discovered_dirs else None)
            except Exception:
                pass
            return
        try:
            rp = Path(root_path)
            if not rp.is_dir():
                return
            norm = os.path.normcase(os.path.normpath(str(rp)))
            if norm in self._inflight_roots or norm in self._pending_discoveries:
                return
            if norm in _load_prompted_roots():
                return
            from src.ui.picasa_import_dialog import get_imported_picasa_folders

            repo_ref = getattr(self._win, "catalog_repo", None)
            if norm in get_imported_picasa_folders(repo=repo_ref):
                return
            self._inflight_roots.add(norm)
        except Exception:
            logger.debug("Picasa auto-detect precheck failed for %s", root_path, exc_info=True)
            return

        dirs_snapshot = list(discovered_dirs) if discovered_dirs else None

        def _scan() -> Any:
            from src.core.picasa_importer import (
                PicasaImportPlan,
                find_picasa_contacts_xml,
                parse_picasa_contacts_xml,
                scan_picasa_tree,
            )

            if dirs_snapshot is None:
                return scan_picasa_tree(rp)
            xml_path = find_picasa_contacts_xml(root_dir=rp)
            contacts = parse_picasa_contacts_xml(xml_path) if xml_path is not None else {}
            merged = PicasaImportPlan(root_dir=rp, contacts_xml_path=xml_path)
            for d in dirs_snapshot:
                sub = scan_picasa_tree(d, include_subfolders=False, preloaded_contacts=contacts)
                merged.ini_files += sub.ini_files
                merged.entries.extend(sub.entries)
                merged.albums.update(sub.albums)
                merged.unresolved_faces_count += sub.unresolved_faces_count
                merged.folder_ini_mtimes.update(sub.folder_ini_mtimes)
            return merged

        rp_str = str(rp)
        self._start_worker(
            _scan,
            lambda plan, err, s=rp_str, n=norm: self._scan_done.emit(s, n, plan, err),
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
        if norm in _load_prompted_roots():
            return

        self._pending_discoveries[norm] = (rp, norm, plan)
        self._coalesce_timer.start(max(0, int(self._debounce_ms)))

    @Slot()
    def _flush_pending_discoveries(self) -> None:
        if getattr(self._win, "_is_shutting_down", False):
            self._pending_discoveries.clear()
            return
        if self._inflight_roots or self._prompt_open:
            if self._pending_discoveries:
                self._coalesce_timer.start(min(300, max(50, int(self._debounce_ms))))
            return
        if not self._pending_discoveries:
            return

        batch = list(self._pending_discoveries.values())
        self._pending_discoveries.clear()

        policy = get_picasa_auto_import_policy()
        if policy == PICASA_POLICY_NEVER:
            return

        norms = [norm for _, norm, _ in batch]
        if policy == PICASA_POLICY_AUTO:
            _record_prompted_roots(norms)
            self._start_async_batch_import(batch, auto_mode=True)
            return

        self._prompt_open = True
        try:
            dlg = PicasaAutoPromptDialog(
                batch,
                theme_name=str(getattr(self._win, "current_theme", "wlpg_aero") or "wlpg_aero"),
                parent=self._win if isinstance(self._win, QWidget) else None,
            )
            dlg.exec()
            _record_prompted_roots(norms)

            if dlg.choice == "import":
                if dlg.remember_choice:
                    set_picasa_auto_import_policy(PICASA_POLICY_AUTO)
                self._start_async_batch_import(batch, auto_mode=False)
            elif dlg.choice == "review":
                if hasattr(self._win, "open_picasa_folders_dialog"):
                    self._win.open_picasa_folders_dialog()
            else:
                if dlg.remember_choice:
                    set_picasa_auto_import_policy(PICASA_POLICY_NEVER)
        except Exception:
            logger.debug("Picasa coalesced prompt failed", exc_info=True)
        finally:
            self._prompt_open = False
            if self._deferred_discoveries and not getattr(self._win, "_is_shutting_down", False):
                deferred = list(self._deferred_discoveries.values())
                self._deferred_discoveries.clear()
                for d_rp, d_dirs in deferred:
                    self.maybe_prompt(d_rp, discovered_dirs=d_dirs)

    def _start_async_batch_import(
        self,
        batch: list[tuple[Path, str, Any]],
        *,
        auto_mode: bool = False,
    ) -> None:
        folder_count = len(batch)
        if hasattr(self._win, "show_status_message"):
            if folder_count == 1:
                self._win.show_status_message(
                    f"Importing Picasa metadata from '{batch[0][0].name}'...",
                    4000,
                )
            else:
                self._win.show_status_message(
                    f"Importing Picasa metadata from {folder_count} folders...",
                    4000,
                )

        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)

        def _apply() -> tuple[set[Path], dict[str, int]]:
            from src.core.picasa_importer import apply_picasa_import
            from src.db.repository import CatalogRepository

            totals: dict[str, int] = {
                "matched": 0,
                "stars": 0,
                "tags": 0,
                "faces": 0,
                "albums": 0,
            }
            imported_dirs: set[Path] = set()
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                for rp, _, plan in batch:
                    st = apply_picasa_import(repo, plan)
                    for k in totals:
                        totals[k] += int(st.get(k, 0) or 0)
                    imported_dirs.update(e.folder_path for e in getattr(plan, "entries", []) or [])
                    imported_dirs.add(rp)
                return imported_dirs, totals
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _emit_res(res: Any, err: Any) -> None:
            if err or not isinstance(res, tuple):
                self._import_done.emit(folder_count, None, {"auto_mode": auto_mode}, err)
                return
            dirs, totals = res
            totals["auto_mode"] = 1 if auto_mode else 0
            self._import_done.emit(folder_count, dirs, totals, None)

        self._start_worker(_apply, _emit_res)

    @Slot(int, object, object, object)
    def _on_import_done(
        self,
        folder_count: int,
        imported_dirs: Any,
        stats: Any,
        err: Any,
    ) -> None:
        if err or not isinstance(stats, dict) or getattr(self._win, "_is_shutting_down", False):
            return
        from src.ui.picasa_import_dialog import mark_picasa_folders_imported

        if imported_dirs:
            repo_ref = getattr(self._win, "catalog_repo", None)
            mark_picasa_folders_imported(imported_dirs, repo=repo_ref)
        if int(stats.get("faces", 0) or 0) > 0 and hasattr(self._win, "_start_async_avatar_backfill"):
            self._win._start_async_avatar_backfill()
        if hasattr(self._win, "refresh_navigation_and_autocomplete"):
            self._win.refresh_navigation_and_autocomplete()
        if hasattr(self._win, "rebuild_and_run_query"):
            self._win.rebuild_and_run_query()
        if hasattr(self._win, "show_status_message"):
            if stats.get("auto_mode"):
                self._win.show_status_message(
                    f"✓ Auto-imported Picasa metadata from {folder_count} folder(s)",
                    6000,
                )
            else:
                self._win.show_status_message(
                    f"✓ Picasa import: {stats['matched']} matched "
                    f"({stats['stars']} ♥, {stats['tags']} tags, {stats['faces']} faces, {stats['albums']} albums)",
                    6000,
                )


class PicasaLibraryBannerController(QObject):
    """Lightweight stat-only post-startup check that shows a quiet banner when library folders have pending Picasa INI metadata."""

    _check_done = Signal(int, object, object)  # pending_count, pending_mtimes, err

    def __init__(self, win: Any) -> None:
        super().__init__(win if isinstance(win, QObject) else None)
        self._win = win
        self._dismissed: bool = False
        self._last_pending_mtimes: dict[str, int] = {}
        self._banner: QFrame | None = None
        self._active_workers: set[QRunnable] = set()
        self._check_done.connect(self._on_check_done, Qt.ConnectionType.QueuedConnection)

    def schedule_check(self) -> None:
        if self._dismissed or "PYTEST_CURRENT_TEST" in os.environ or getattr(self._win, "_is_shutting_down", False):
            return
        if get_picasa_auto_import_policy() != PICASA_POLICY_ASK:
            return
        self.start_check()

    def start_check(self) -> None:
        if self._dismissed or getattr(self._win, "_is_shutting_down", False):
            return
        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)
        if engine is None and fallback_repo is None:
            return

        dismissed_snapshot = _load_dismissed_banner_mtimes()

        def _stat_scan() -> tuple[int, dict[str, int]]:
            from src.core.picasa_importer import find_folder_picasa_ini
            from src.db.repository import CatalogRepository
            from src.utils.paths import is_cloud_only_file

            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            pending = 0
            pending_mtimes: dict[str, int] = {}
            try:
                for f in repo.get_folders_with_picasa_state():
                    if getattr(self._win, "_is_shutting_down", False):
                        break
                    fpath = Path(str(f["path"]))
                    ini_p = find_folder_picasa_ini(fpath)
                    if ini_p is None or is_cloud_only_file(ini_p):
                        continue
                    try:
                        cur_m = int(ini_p.stat().st_mtime)
                    except (OSError, TypeError, ValueError):
                        continue
                    raw_prev = f.get("picasa_imported_mtime")
                    if raw_prev is not None:
                        try:
                            prev_m = int(raw_prev)
                            if cur_m <= prev_m:
                                continue
                        except (TypeError, ValueError):
                            continue
                    digest = _picasa_folder_digest(fpath)
                    prev_dismissed = dismissed_snapshot.get(digest)
                    if prev_dismissed is not None and cur_m <= prev_dismissed:
                        continue
                    pending += 1
                    pending_mtimes[digest] = cur_m
                return pending, pending_mtimes
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        w = _FnRunnable(_stat_scan, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            try:
                if err is None and isinstance(res, tuple) and len(res) == 2:
                    count, mtimes = res
                    self._check_done.emit(int(count or 0), mtimes, None)
                else:
                    self._check_done.emit(0, {}, err)
            except RuntimeError:
                pass

        w._done_sig = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    @Slot(int, object, object)
    def _on_check_done(self, pending_count: int, pending_mtimes: Any, err: Any) -> None:
        if isinstance(pending_mtimes, dict):
            self._last_pending_mtimes = dict(pending_mtimes)
        if err or pending_count <= 0 or self._dismissed or getattr(self._win, "_is_shutting_down", False):
            return
        self.show_banner(pending_count)

    def show_banner(self, pending_count: int) -> None:
        from src.ui.theme_tokens import button_qss, get_theme_tokens

        win = self._win
        tok = get_theme_tokens(str(getattr(win, "current_theme", "wlpg_aero") or "wlpg_aero"))

        if self._banner is None:
            banner = QFrame(win if isinstance(win, QWidget) else None)
            banner.setObjectName("PicasaDiscoveryBanner")
            lay = QHBoxLayout(banner)
            lay.setContentsMargins(14, 7, 10, 7)
            lay.setSpacing(10)

            lbl = QLabel("", banner)
            lbl.setObjectName("PicasaDiscoveryBannerLabel")
            lbl.setWordWrap(False)
            lay.addWidget(lbl, 1)

            btn_review = QPushButton("Review & Import…", banner)
            btn_review.clicked.connect(self._on_review_clicked)
            lay.addWidget(btn_review)

            btn_dismiss = QPushButton("Dismiss", banner)
            btn_dismiss.clicked.connect(self.dismiss)
            lay.addWidget(btn_dismiss)

            banner._lbl = lbl  # type: ignore[attr-defined]
            banner._btn_review = btn_review  # type: ignore[attr-defined]
            banner._btn_dismiss = btn_dismiss  # type: ignore[attr-defined]
            self._banner = banner

            # Mount as a quiet non-movable bar at the top of the Gallery window
            self._toolbar: Any = None
            if hasattr(win, "addToolBar") and isinstance(win, QWidget):
                from PySide6.QtWidgets import QToolBar

                if hasattr(win, "addToolBarBreak"):
                    win.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
                tb = QToolBar("Picasa Discovery", win)
                tb.setObjectName("PicasaDiscoveryToolBar")
                tb.setMovable(False)
                tb.setFloatable(False)
                tb.setContentsMargins(0, 0, 0, 0)
                tb.setStyleSheet("QToolBar#PicasaDiscoveryToolBar { border: none; spacing: 0; padding: 0; margin: 0; }")
                tb.addWidget(banner)
                win.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
                self._toolbar = tb
            else:
                grid_parent = getattr(win, "grid_view", None)
                if grid_parent is not None and grid_parent.parentWidget() is not None:
                    p_lay = grid_parent.parentWidget().layout()
                    if p_lay is not None and hasattr(p_lay, "insertWidget"):
                        try:
                            if not type(p_lay).__name__.endswith("StackedLayout"):
                                p_lay.insertWidget(0, banner)
                        except Exception:
                            pass

        banner = self._banner
        word = "folder" if pending_count == 1 else "folders"
        banner._lbl.setText(f"Found Google Picasa metadata in {pending_count:,} library {word}")  # type: ignore[attr-defined]
        banner.setStyleSheet(
            f"QFrame#PicasaDiscoveryBanner {{ background-color: {tok.bg_card}; "
            f"border-bottom: 1px solid {tok.border_subtle}; border-top: 1px solid {tok.border_subtle}; }}"
            f"QLabel#PicasaDiscoveryBannerLabel {{ color: {tok.text_primary}; background: transparent; font-size: 9pt; }}"
        )
        banner._btn_review.setStyleSheet(button_qss("primary", theme_name=tok.name, compact=True))  # type: ignore[attr-defined]
        banner._btn_dismiss.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))  # type: ignore[attr-defined]
        banner.setVisible(True)
        if getattr(self, "_toolbar", None) is not None:
            self._toolbar.setVisible(True)

    def _hide_banner(self) -> None:
        self._dismissed = True
        if getattr(self, "_toolbar", None) is not None:
            self._toolbar.setVisible(False)
        if self._banner is not None:
            self._banner.setVisible(False)

    def _on_review_clicked(self) -> None:
        self._hide_banner()
        if hasattr(self._win, "open_picasa_folders_dialog"):
            self._win.open_picasa_folders_dialog()

    def dismiss(self) -> None:
        if self._last_pending_mtimes:
            dismissed = _load_dismissed_banner_mtimes()
            changed = False
            for digest, mtime in self._last_pending_mtimes.items():
                if dismissed.get(digest, -1) < mtime:
                    dismissed[digest] = mtime
                    changed = True
            if changed:
                _save_dismissed_banner_mtimes(dismissed)
        self._hide_banner()

