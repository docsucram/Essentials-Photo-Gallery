"""
Non-blocking, unified Google Picasa discovery banner and coalesced async importer.

Routes both startup library discovery and newly scanned/watched folders into one
shared, non-modal, `ThemeTokens`-styled top banner above the Gallery grid and
honours the persistent `picasa/auto_import_policy` setting (`"ask"`, `"auto"`, `"never"`).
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
    QMenu,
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


def _plural(n: int, singular: str, plural_form: str | None = None) -> str:
    val = int(n)
    word = singular if val == 1 else (plural_form or f"{singular}s")
    return f"{val:,} {word}"


def _picasa_folder_digest(folder_path: str | Path) -> str:
    """Return a compact stable digest for a normalized folder path."""
    norm = os.path.normcase(os.path.normpath(str(folder_path)))
    return hashlib.blake2b(norm.encode("utf-8", errors="surrogateescape"), digest_size=6).hexdigest()


def _norm_folder(folder_path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(folder_path)))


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


def _summarize_batches(batches: list[tuple[Path, str, Any]]) -> dict[str, Any]:
    """Aggregate folder, face, album, star, and unresolved counts across discovery batches."""
    total_folders = sum(max(1, int(getattr(p, "ini_files", 1) or 1)) for _, _, p in batches)
    named_faces = sum(int(getattr(p, "faces_count", 0) or 0) for _, _, p in batches)
    albums = sum(len(getattr(p, "albums", {}) or {}) for _, _, p in batches)
    stars = sum(int(getattr(p, "stars_count", 0) or 0) for _, _, p in batches)
    unresolved = sum(int(getattr(p, "unresolved_faces_count", 0) or 0) for _, _, p in batches)
    missing_xml = any(getattr(p, "contacts_xml_path", None) is None for _, _, p in batches)
    return {
        "folders": total_folders,
        "named_faces": named_faces,
        "albums": albums,
        "stars": stars,
        "unresolved_faces": unresolved,
        "missing_xml": missing_xml,
    }


def _format_banner_text(summary: dict[str, Any]) -> str:
    """Format the concise plain-English discovery banner message."""
    folders = int(summary.get("folders", 0) or 0)
    named_faces = int(summary.get("named_faces", 0) or 0)
    albums = int(summary.get("albums", 0) or 0)
    stars = int(summary.get("stars", 0) or 0)

    parts: list[str] = []
    if named_faces > 0:
        parts.append(_plural(named_faces, "face"))
    if albums > 0:
        parts.append(_plural(albums, "album"))
    if stars > 0:
        parts.append(f"{stars:,} starred")

    msg = f"Google Picasa metadata found in {_plural(folders, 'folder')}"
    if parts:
        msg += f" · {', '.join(parts)}"
    return msg


def _extract_folder_mtimes(batches: list[tuple[Path, str, Any]]) -> dict[str, int]:
    """Extract `{norm_folder_path: ini_mtime}` across all plans in `batches`."""
    out: dict[str, int] = {}
    for rp, norm, plan in batches:
        mtimes = getattr(plan, "folder_ini_mtimes", None)
        if isinstance(mtimes, dict) and mtimes:
            for k, v in mtimes.items():
                try:
                    out[_norm_folder(k)] = int(v)
                except (TypeError, ValueError):
                    out[_norm_folder(k)] = 0
        else:
            out[norm or _norm_folder(rp)] = 0
    return out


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
    """Legacy manual summary dialog kept for compatibility; automatic discovery uses the top banner."""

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
            headline = f"Found Google Picasa metadata for {_plural(total_photos, 'photo')} in '{rp0.name}'"
        else:
            headline = f"Found Google Picasa metadata in {_plural(total_folders, 'folder')} ({_plural(total_photos, 'photo')})"

        self.lbl_title = QLabel(headline, self)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 11pt; font-weight: 600; "
            f"color: {tok.text_primary}; background: transparent;"
        )
        vbox.addWidget(self.lbl_title)

        summary_card = QFrame(self)
        summary_card.setObjectName("PicasaSummaryCard")
        card_lay = QVBoxLayout(summary_card)
        card_lay.setContentsMargins(12, 10, 12, 10)
        card_lay.setSpacing(6)

        preview_lines = [f"• {_elide_folder_label(rp)}" for rp, _, _ in self._batches[:4]]
        if total_folders > 4:
            preview_lines.append(f"• …and {_plural(total_folders - 4, 'more folder')}")
        self.lbl_folders = QLabel("\n".join(preview_lines), summary_card)
        self.lbl_folders.setWordWrap(True)
        self.lbl_folders.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 8.5pt; color: {tok.text_secondary}; background: transparent;"
        )
        card_lay.addWidget(self.lbl_folders)

        parts: list[str] = []
        if stars:
            parts.append(f"{stars:,} starred")
        if captions:
            parts.append(_plural(captions, "caption"))
        if tags:
            parts.append(_plural(tags, "tag"))
        if faces:
            parts.append(_plural(faces, "named face"))
        if albums:
            parts.append(_plural(albums, "album"))
        detail_line = ", ".join(parts) if parts else "metadata entries"

        self.lbl_details = QLabel(f"Includes: {detail_line}.", summary_card)
        self.lbl_details.setWordWrap(True)
        self.lbl_details.setStyleSheet(
            f"font-family: 'Segoe UI', sans-serif; font-size: 9pt; color: {tok.text_primary}; background: transparent;"
        )
        card_lay.addWidget(self.lbl_details)

        self.lbl_unresolved_note: QLabel | None = None
        if unresolved_faces > 0:
            xml_reason = "because contacts.xml was not found " if missing_xml else "from contacts.xml "
            self.lbl_unresolved_note = QLabel(
                f"Note: {_plural(unresolved_faces, 'face tag')} will be skipped {xml_reason}"
                "— use Review… to locate contacts.xml.",
                summary_card,
            )
            self.lbl_unresolved_note.setWordWrap(True)
            self.lbl_unresolved_note.setStyleSheet(
                f"font-family: 'Segoe UI', sans-serif; font-size: 8.2pt; color: {tok.text_secondary}; background: transparent;"
            )
            card_lay.addWidget(self.lbl_unresolved_note)

        vbox.addWidget(summary_card)

        self.chk_remember = QCheckBox("Remember this choice", self)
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


def _get_or_create_banner_ctrl(win: Any) -> PicasaLibraryBannerController:
    ctrl = getattr(win, "_picasa_library_banner_ctrl", None)
    if ctrl is None:
        ctrl = PicasaLibraryBannerController(win)
        setattr(win, "_picasa_library_banner_ctrl", ctrl)
    return ctrl


class PicasaAutoPromptController(QObject):
    """Deduplicated, coalescing async scanner for newly watched/scanned Picasa folders.

    Never pops a blocking modal dialog; routes discoveries into the single shared
    non-modal top banner above the Gallery grid (or imports quietly under `"auto"`).
    """

    _scan_done = Signal(str, str, object, object)        # root_path, norm, plan, err
    _import_done = Signal(int, object, object, object)   # folder_count, imported_dirs, stats, err

    def __init__(self, win: Any) -> None:
        super().__init__(win if isinstance(win, QObject) else None)
        self._win = win
        self._inflight_roots: set[str] = set()
        self._active_workers: set[QRunnable] = set()
        self._pending_discoveries: dict[str, tuple[Path, str, Any]] = {}
        self._debounce_ms: int = 1200

        self._coalesce_timer = QTimer(self)
        self._coalesce_timer.setSingleShot(True)
        self._coalesce_timer.timeout.connect(self._flush_pending_discoveries)

        self._scan_done.connect(self._on_scan_done, Qt.ConnectionType.QueuedConnection)
        self._import_done.connect(self._on_import_done, Qt.ConnectionType.QueuedConnection)

    def _start_worker(self, fn: Any, done_sig: Any) -> None:
        w = _FnRunnable(fn, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            done_sig(res, err)

        w._done_sig = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    def maybe_prompt_folders(self, folders: list[str | Path]) -> None:
        """Coalesced entry point for watcher deltas — checks only folders containing a Picasa INI."""
        if getattr(self._win, "_is_shutting_down", False) or not folders:
            return
        if get_picasa_auto_import_policy() == PICASA_POLICY_NEVER:
            return
        from src.core.picasa_importer import find_folder_picasa_ini

        ini_dirs: list[Path] = []
        seen: set[str] = set()
        for raw in folders:
            if not raw:
                continue
            p = Path(raw)
            norm = _norm_folder(p)
            if norm in seen:
                continue
            seen.add(norm)
            if find_folder_picasa_ini(p) is not None:
                ini_dirs.append(p)
        if not ini_dirs:
            return
        root_anchor = ini_dirs[0]
        self.maybe_prompt(root_anchor, discovered_dirs=ini_dirs)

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
        try:
            rp = Path(root_path)
            if not rp.is_dir():
                return
            norm = _norm_folder(rp)
            if norm in self._inflight_roots or norm in self._pending_discoveries:
                return
            self._inflight_roots.add(norm)
        except Exception:
            logger.debug("Picasa auto-detect precheck failed for %s", root_path, exc_info=True)
            return

        dirs_snapshot = list(discovered_dirs) if discovered_dirs else None
        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)

        def _should_skip_folder(d_norm: str, ini_mtime: int, state_by_norm: dict[str, dict[str, Any]]) -> bool:
            st_row = state_by_norm.get(d_norm)
            if st_row is None:
                return False
            prev_imp = st_row.get("picasa_imported_mtime")
            prev_dis = st_row.get("picasa_dismissed_mtime")
            if prev_imp is not None and ini_mtime <= int(prev_imp):
                return True
            if prev_dis is not None and ini_mtime <= int(prev_dis):
                return True
            return False

        def _scan() -> Any:
            from src.core.picasa_importer import (
                PicasaImportPlan,
                find_picasa_contacts_xml,
                parse_picasa_contacts_xml,
                plan_has_importable_metadata,
                scan_picasa_tree,
            )
            from src.db.repository import CatalogRepository

            cancel_fn = lambda: bool(getattr(self._win, "_is_shutting_down", False))
            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            state_by_norm: dict[str, dict[str, Any]] = {}
            try:
                if repo is not None and hasattr(repo, "get_folders_with_picasa_state"):
                    try:
                        for row in repo.get_folders_with_picasa_state():
                            state_by_norm[_norm_folder(row["path"])] = row
                    except Exception:
                        pass

                if dirs_snapshot is None:
                    raw_plan = scan_picasa_tree(rp, cancel_check=cancel_fn)
                    if not plan_has_importable_metadata(raw_plan):
                        return None
                    kept_mtimes: dict[str, int] = {}
                    for k, v in raw_plan.folder_ini_mtimes.items():
                        nk = _norm_folder(k)
                        if not _should_skip_folder(nk, int(v or 0), state_by_norm):
                            kept_mtimes[nk] = int(v or 0)
                    if not kept_mtimes:
                        return None
                    if len(kept_mtimes) == len(raw_plan.folder_ini_mtimes):
                        return raw_plan
                    filtered = PicasaImportPlan(
                        root_dir=rp,
                        contacts_xml_path=raw_plan.contacts_xml_path,
                        ini_files=len(kept_mtimes),
                        albums=dict(raw_plan.albums),
                        folder_ini_mtimes=kept_mtimes,
                        folder_unresolved_faces={
                            k: raw_plan.folder_unresolved_faces.get(k, 0) for k in kept_mtimes
                        },
                    )
                    filtered.entries = [
                        e for e in raw_plan.entries if _norm_folder(e.folder_path) in kept_mtimes
                    ]
                    filtered.unresolved_faces_count = sum(filtered.folder_unresolved_faces.values())
                    return filtered if plan_has_importable_metadata(filtered) else None

                xml_path = find_picasa_contacts_xml(root_dir=rp)
                contacts = parse_picasa_contacts_xml(xml_path) if xml_path is not None else {}
                merged = PicasaImportPlan(root_dir=rp, contacts_xml_path=xml_path)
                for d in dirs_snapshot:
                    if cancel_fn():
                        break
                    sub = scan_picasa_tree(
                        d,
                        include_subfolders=False,
                        preloaded_contacts=contacts,
                        cancel_check=cancel_fn,
                    )
                    if not plan_has_importable_metadata(sub):
                        continue
                    d_norm = _norm_folder(d)
                    ini_mtime = int(sub.folder_ini_mtimes.get(d_norm, 0) or 0)
                    if _should_skip_folder(d_norm, ini_mtime, state_by_norm):
                        continue
                    merged.ini_files += sub.ini_files
                    merged.entries.extend(sub.entries)
                    merged.albums.update(sub.albums)
                    merged.unresolved_faces_count += sub.unresolved_faces_count
                    merged.folder_ini_mtimes.update(sub.folder_ini_mtimes)
                    merged.folder_unresolved_faces.update(sub.folder_unresolved_faces)
                return merged if plan_has_importable_metadata(merged) else None
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        rp_str = str(rp)

        def _emit_scan(plan: Any, err: Any, s: str = rp_str, n: str = norm) -> None:
            try:
                self._scan_done.emit(s, n, plan, err)
            except RuntimeError:
                pass

        self._start_worker(_scan, _emit_scan)

    @Slot(str, str, object, object)
    def _on_scan_done(
        self,
        rp_str: str,
        norm: str,
        plan: Any,
        err: Any,
    ) -> None:
        self._inflight_roots.discard(norm)
        if err or plan is None or getattr(self._win, "_is_shutting_down", False):
            return
        from src.core.picasa_importer import plan_has_importable_metadata

        if getattr(plan, "ini_files", 0) == 0:
            return
        if not hasattr(plan, "unresolved_faces_count"):
            if not getattr(plan, "entries", None):
                return
        elif not plan_has_importable_metadata(plan):
            return

        self._pending_discoveries[norm] = (Path(rp_str), norm, plan)
        self._coalesce_timer.start(max(0, int(self._debounce_ms)))

    @Slot()
    def _flush_pending_discoveries(self) -> None:
        if getattr(self._win, "_is_shutting_down", False):
            self._pending_discoveries.clear()
            return
        if self._inflight_roots:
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

        if policy == PICASA_POLICY_AUTO:
            self._start_async_batch_import(batch, auto_mode=True)
            return

        banner_ctrl = _get_or_create_banner_ctrl(self._win)
        banner_ctrl.present_batch(batch)

    def _start_async_batch_import(
        self,
        batch: list[tuple[Path, str, Any]],
        *,
        auto_mode: bool = False,
    ) -> None:
        folder_count = len(batch)
        if hasattr(self._win, "show_status_message"):
            self._win.show_status_message(
                f"Importing Picasa metadata from {_plural(folder_count, 'folder')}...",
                4000,
            )

        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)
        plans = [p for _, _, p in batch if p is not None]

        def _apply() -> tuple[dict[str, int], dict[str, int]]:
            from src.core.picasa_importer import apply_picasa_import_batch
            from src.db.repository import CatalogRepository

            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                totals = apply_picasa_import_batch(repo, plans)
                return _extract_folder_mtimes(batch), totals
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        def _emit_res(res: Any, err: Any) -> None:
            try:
                if err or not isinstance(res, tuple):
                    self._import_done.emit(folder_count, None, {"auto_mode": auto_mode}, err)
                    return
                mtimes, totals = res
                totals["auto_mode"] = 1 if auto_mode else 0
                self._import_done.emit(folder_count, mtimes, totals, None)
            except RuntimeError:
                pass

        self._start_worker(_apply, _emit_res)

    @Slot(int, object, object, object)
    def _on_import_done(
        self,
        folder_count: int,
        imported_mtimes: Any,
        stats: Any,
        err: Any,
    ) -> None:
        if err or not isinstance(stats, dict) or getattr(self._win, "_is_shutting_down", False):
            return
        if int(stats.get("faces", 0) or 0) > 0 and hasattr(self._win, "_start_async_avatar_backfill"):
            self._win._start_async_avatar_backfill()
        if hasattr(self._win, "refresh_navigation_and_autocomplete"):
            self._win.refresh_navigation_and_autocomplete()
        if hasattr(self._win, "rebuild_and_run_query"):
            self._win.rebuild_and_run_query()
        if hasattr(self._win, "show_status_message"):
            n_done = max(folder_count, int(stats.get("folders_imported", 0) or 0))
            self._win.show_status_message(
                f"✓ Imported Picasa metadata from {_plural(n_done, 'folder')}",
                6000,
            )


class PicasaLibraryBannerController(QObject):
    """Single shared non-modal top banner for both startup and newly discovered Picasa folders."""

    _check_done = Signal(object, object)                # list[(Path, norm, plan)], err
    _import_done = Signal(int, object, object)          # folder_count, stats, err

    def __init__(self, win: Any) -> None:
        super().__init__(win if isinstance(win, QObject) else None)
        self._win = win
        self._session_suppressed: bool = False
        self._pending_reveal: bool = False
        self._batches: list[tuple[Path, str, Any]] = []
        self._last_pending_mtimes: dict[str, int] = {}
        self._banner: QFrame | None = None
        self._toolbar: Any = None
        self._stack_hooked: bool = False
        self._active_workers: set[QRunnable] = set()
        self._check_done.connect(self._on_check_done, Qt.ConnectionType.QueuedConnection)
        self._import_done.connect(self._on_import_done, Qt.ConnectionType.QueuedConnection)

    def _is_gallery_grid_visible(self) -> bool:
        win = self._win
        stack = getattr(win, "central_stack", None)
        grid = getattr(win, "grid_view", None)
        if stack is None or grid is None:
            return True
        if stack.currentWidget() is not grid:
            return False
        return True

    def _ensure_stack_hook(self) -> None:
        if self._stack_hooked:
            return
        stack = getattr(self._win, "central_stack", None)
        if stack is not None and hasattr(stack, "currentChanged"):
            try:
                stack.currentChanged.connect(self._on_stack_changed)
                self._stack_hooked = True
            except Exception:
                pass

    @Slot(int)
    def _on_stack_changed(self, _index: int) -> None:
        if self._is_gallery_grid_visible():
            if self._pending_reveal and not self._session_suppressed and self._batches:
                self._pending_reveal = False
                self._render_banner()
        elif self._banner is not None and self._banner.isVisible():
            self._hide_banner()
            self._pending_reveal = True
        elif not self._session_suppressed and self._batches:
            self._pending_reveal = True

    def apply_theme_mode(self, theme_name: str) -> None:
        """Re-style the banner and dismiss menu when the application theme changes."""
        if self._banner is None:
            return
        self._ensure_banner_widgets(theme_name_override=theme_name)

    def schedule_check(self) -> None:
        if self._session_suppressed or "PYTEST_CURRENT_TEST" in os.environ or getattr(self._win, "_is_shutting_down", False):
            return
        policy = get_picasa_auto_import_policy()
        if policy == PICASA_POLICY_NEVER:
            return
        self.start_check()

    def start_check(self) -> None:
        if getattr(self._win, "_is_shutting_down", False):
            return
        if get_picasa_auto_import_policy() == PICASA_POLICY_NEVER:
            return
        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)
        if engine is None and fallback_repo is None:
            return

        dismissed_legacy = _load_dismissed_banner_mtimes()

        def _stat_scan() -> list[tuple[Path, str, Any]]:
            from src.core.picasa_importer import (
                find_folder_picasa_ini,
                find_picasa_contacts_xml,
                parse_picasa_contacts_xml,
                plan_has_importable_metadata,
                scan_picasa_ini_file,
            )
            from src.db.repository import CatalogRepository
            from src.utils.paths import is_cloud_only_file

            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            resolved_xml = find_picasa_contacts_xml()
            preloaded = parse_picasa_contacts_xml(resolved_xml) if resolved_xml is not None else {}
            found_batches: list[tuple[Path, str, Any]] = []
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
                    norm_key = _norm_folder(fpath)
                    raw_imp = f.get("picasa_imported_mtime")
                    prev_unresolved = int(f.get("picasa_unresolved_faces") or 0)
                    is_recovery_candidate = False
                    if raw_imp is not None:
                        try:
                            prev_imp = int(raw_imp)
                            if cur_m <= prev_imp:
                                if prev_unresolved > 0 and resolved_xml is not None:
                                    is_recovery_candidate = True
                                else:
                                    continue
                        except (TypeError, ValueError):
                            continue
                    raw_dis = f.get("picasa_dismissed_mtime")
                    if raw_dis is not None and not is_recovery_candidate:
                        try:
                            if cur_m <= int(raw_dis):
                                continue
                        except (TypeError, ValueError):
                            pass
                    else:
                        digest = _picasa_folder_digest(fpath)
                        prev_legacy = dismissed_legacy.get(digest)
                        if prev_legacy is not None and cur_m <= prev_legacy and not is_recovery_candidate:
                            continue

                    plan = scan_picasa_ini_file(
                        fpath,
                        contacts_xml_path=resolved_xml,
                        preloaded_contacts=preloaded,
                    )
                    if not plan_has_importable_metadata(plan):
                        continue
                    if is_recovery_candidate and plan is not None:
                        if not (plan.unresolved_faces_count < prev_unresolved):
                            continue
                    found_batches.append((fpath, norm_key, plan))
                return found_batches
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        w = _FnRunnable(_stat_scan, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            try:
                if err is None and isinstance(res, list):
                    self._check_done.emit(res, None)
                else:
                    self._check_done.emit([], err)
            except RuntimeError:
                pass

        w._done_sig = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    @Slot(object, object)
    def _on_check_done(self, found_batches: Any, err: Any) -> None:
        if err or not isinstance(found_batches, list) or not found_batches:
            return
        if getattr(self._win, "_is_shutting_down", False):
            return
        policy = get_picasa_auto_import_policy()
        if policy == PICASA_POLICY_NEVER:
            return
        if policy == PICASA_POLICY_AUTO:
            self._batches = list(found_batches)
            self._run_import_all()
            return
        self.present_batch(found_batches)

    def present_batch(self, batches: list[tuple[Path, str, Any]]) -> None:
        """Coalesce newly discovered folders into the single top banner."""
        if not batches or getattr(self._win, "_is_shutting_down", False):
            return
        if get_picasa_auto_import_policy() == PICASA_POLICY_NEVER:
            return
        if self._session_suppressed:
            return

        by_norm: dict[str, tuple[Path, str, Any]] = {n: item for item in self._batches for n in (item[1],)}
        for rp, norm, plan in batches:
            by_norm[norm] = (rp, norm, plan)
        self._batches = list(by_norm.values())
        self._last_pending_mtimes = _extract_folder_mtimes(self._batches)

        self._ensure_stack_hook()
        if not self._is_gallery_grid_visible():
            self._pending_reveal = True
            return
        self._pending_reveal = False
        self._render_banner()

    def show_banner(self, pending_count: int) -> None:
        """Lightweight compatibility helper for direct banner rendering."""
        if self._batches:
            self._render_banner()
            return
        summary = {"folders": max(1, int(pending_count or 0)), "named_faces": 0, "albums": 0, "stars": 0, "unresolved_faces": 0, "missing_xml": False}
        self._render_banner(override_text=_format_banner_text(summary))

    def _ensure_banner_widgets(self, *, theme_name_override: str | None = None) -> QFrame:
        from src.ui.theme_tokens import button_qss, get_theme_tokens, menu_stylesheet

        win = self._win
        tok = get_theme_tokens(str(theme_name_override or getattr(win, "current_theme", "wlpg_aero") or "wlpg_aero"))

        if self._banner is None:
            banner = QFrame(win if isinstance(win, QWidget) else None)
            banner.setObjectName("PicasaDiscoveryBanner")
            lay = QHBoxLayout(banner)
            lay.setContentsMargins(14, 7, 10, 7)
            lay.setSpacing(8)

            lbl = QLabel("", banner)
            lbl.setObjectName("PicasaDiscoveryBannerLabel")
            lbl.setWordWrap(False)
            lay.addWidget(lbl, 1)

            btn_import_all = QPushButton("Import All", banner)
            btn_import_all.setObjectName("PicasaBannerImportAllBtn")
            btn_import_all.clicked.connect(self._on_import_all_clicked)
            lay.addWidget(btn_import_all)

            btn_review = QPushButton("Review…", banner)
            btn_review.setObjectName("PicasaBannerReviewBtn")
            btn_review.clicked.connect(self._on_review_clicked)
            lay.addWidget(btn_review)

            btn_dismiss = QPushButton("Dismiss", banner)
            btn_dismiss.setObjectName("PicasaBannerDismissBtn")
            dismiss_menu = QMenu(btn_dismiss)
            act_dismiss_folders = dismiss_menu.addAction("Dismiss these folders")
            act_dismiss_folders.triggered.connect(self.dismiss)
            act_never = dismiss_menu.addAction("Don't ask again")
            act_never.triggered.connect(self.dont_ask_again)
            btn_dismiss.setMenu(dismiss_menu)
            lay.addWidget(btn_dismiss)

            banner._lbl = lbl  # type: ignore[attr-defined]
            banner._btn_import_all = btn_import_all  # type: ignore[attr-defined]
            banner._btn_review = btn_review  # type: ignore[attr-defined]
            banner._btn_dismiss = btn_dismiss  # type: ignore[attr-defined]
            banner._dismiss_menu = dismiss_menu  # type: ignore[attr-defined]
            self._banner = banner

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
        banner.setStyleSheet(
            f"QFrame#PicasaDiscoveryBanner {{ background-color: {tok.bg_card}; "
            f"border-bottom: 1px solid {tok.border_subtle}; border-top: 1px solid {tok.border_subtle}; }}"
            f"QLabel#PicasaDiscoveryBannerLabel {{ color: {tok.text_primary}; background: transparent; font-size: 9pt; }}"
        )
        banner._btn_import_all.setStyleSheet(button_qss("primary", theme_name=tok.name, compact=True))  # type: ignore[attr-defined]
        banner._btn_review.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))  # type: ignore[attr-defined]
        banner._btn_dismiss.setStyleSheet(button_qss("secondary", theme_name=tok.name, compact=True))  # type: ignore[attr-defined]
        banner._dismiss_menu.setStyleSheet(menu_stylesheet(theme_name=tok.name))  # type: ignore[attr-defined]
        return banner

    def _render_banner(self, override_text: str | None = None) -> None:
        banner = self._ensure_banner_widgets()
        text = override_text if override_text is not None else _format_banner_text(_summarize_batches(self._batches))
        banner._lbl.setText(text)  # type: ignore[attr-defined]
        banner.setVisible(True)
        if self._toolbar is not None:
            self._toolbar.setVisible(True)

    def _hide_banner(self) -> None:
        self._pending_reveal = False
        if self._toolbar is not None:
            self._toolbar.setVisible(False)
        if self._banner is not None:
            self._banner.setVisible(False)

    def _on_import_all_clicked(self) -> None:
        summary = _summarize_batches(self._batches)
        if summary["missing_xml"] and (
            (summary["unresolved_faces"] > summary["named_faces"])
            or (summary["unresolved_faces"] > 0 and summary["named_faces"] == 0)
        ):
            self._on_review_clicked()
            return
        self._run_import_all()

    def _run_import_all(self) -> None:
        if not self._batches:
            self._hide_banner()
            return
        folder_count = _summarize_batches(self._batches)["folders"]
        plans = [p for _, _, p in self._batches if p is not None]
        self._batches.clear()
        self._last_pending_mtimes.clear()
        self._hide_banner()
        if hasattr(self._win, "show_status_message"):
            self._win.show_status_message(
                f"Importing Picasa metadata from {_plural(folder_count, 'folder')}...",
                4000,
            )

        engine = getattr(self._win, "engine", None)
        fallback_repo = getattr(self._win, "catalog_repo", None)

        def _work() -> dict[str, int]:
            from src.core.picasa_importer import apply_picasa_import_batch
            from src.db.repository import CatalogRepository

            repo = CatalogRepository(engine) if engine is not None else fallback_repo
            try:
                return apply_picasa_import_batch(repo, plans)
            finally:
                if engine is not None:
                    engine.close_thread_connections()

        w = _FnRunnable(_work, lambda _r, _e: None)

        def _wrapped(res: Any, err: Any) -> None:
            self._active_workers.discard(w)
            try:
                self._import_done.emit(folder_count, res if err is None else None, err)
            except RuntimeError:
                pass

        w._done_sig = _wrapped
        self._active_workers.add(w)
        QThreadPool.globalInstance().start(w)

    @Slot(int, object, object)
    def _on_import_done(self, folder_count: int, stats: Any, err: Any) -> None:
        if err or not isinstance(stats, dict) or getattr(self._win, "_is_shutting_down", False):
            return
        if int(stats.get("faces", 0) or 0) > 0 and hasattr(self._win, "_start_async_avatar_backfill"):
            self._win._start_async_avatar_backfill()
        if hasattr(self._win, "refresh_navigation_and_autocomplete"):
            self._win.refresh_navigation_and_autocomplete()
        if hasattr(self._win, "rebuild_and_run_query"):
            self._win.rebuild_and_run_query()
        if hasattr(self._win, "show_status_message"):
            n_done = max(folder_count, int(stats.get("folders_imported", 0) or 0))
            self._win.show_status_message(
                f"✓ Imported Picasa metadata from {_plural(n_done, 'folder')}",
                6000,
            )

    def _on_review_clicked(self) -> None:
        self._hide_banner()
        did_import = False
        if hasattr(self._win, "open_picasa_folders_dialog"):
            did_import = bool(self._win.open_picasa_folders_dialog(pending_only=True))
        if not did_import:
            self._session_suppressed = True
        else:
            self._batches.clear()
            self._last_pending_mtimes.clear()

    def dismiss(self) -> None:
        """Persist `picasa_dismissed_mtime = ini_mtime` for current folders and hide the banner."""
        mtimes = dict(self._last_pending_mtimes) or _extract_folder_mtimes(self._batches)
        if mtimes:
            repo = getattr(self._win, "catalog_repo", None)
            if repo is not None and hasattr(repo, "mark_picasa_folders_dismissed_db"):
                try:
                    repo.mark_picasa_folders_dismissed_db(mtimes)
                except Exception:
                    logger.debug("Failed to persist dismissed Picasa mtimes to DB", exc_info=True)
            else:
                dismissed = _load_dismissed_banner_mtimes()
                changed = False
                for path_key, mtime in mtimes.items():
                    digest = _picasa_folder_digest(path_key)
                    if dismissed.get(digest, -1) < mtime:
                        dismissed[digest] = mtime
                        changed = True
                if changed:
                    _save_dismissed_banner_mtimes(dismissed)
        self._batches.clear()
        self._last_pending_mtimes.clear()
        self._hide_banner()

    def dont_ask_again(self) -> None:
        """Persist `picasa/auto_import_policy = "never"` and hide the banner."""
        set_picasa_auto_import_policy(PICASA_POLICY_NEVER)
        self._batches.clear()
        self._last_pending_mtimes.clear()
        self._session_suppressed = True
        self._hide_banner()
