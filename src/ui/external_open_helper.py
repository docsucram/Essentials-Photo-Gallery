"""Standalone external-file 'Open with' helper (src/ui/external_open_helper.py).

Ensures launching Essentials Photo Gallery via Windows Explorer 'Open with...' or a CLI file
argument NEVER silently auto-adds uncataloged folders (e.g. Downloads, Desktop, Temp, USB) to
catalog.db. Files inside an existing library folder open normally by media_id; external files
open directly in SingleMediaViewer with zero DB writes and full sibling Next/Prev navigation.
"""

from __future__ import annotations

import sys

import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from src.imaging.image_loader import JXR_DOT_EXT_SET, RAW_DOT_EXT_SET

logger = logging.getLogger(__name__)

VIDEO_DOT_EXTS: frozenset[str] = frozenset(
    {
        ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".wmv",
        ".flv", ".webm", ".3gp", ".3g2", ".ts", ".mts", ".m2ts",
        ".mpg", ".mpeg", ".asf", ".mod",
    }
)
IMAGE_DOT_EXTS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".jfif",
        ".png",
        ".bmp",
        ".gif",
        ".webp",
        ".tif",
        ".tiff",
        ".heic",
        ".heif",
        ".avif",
        ".jxl",
        ".ico",
    }
    | RAW_DOT_EXT_SET
    | JXR_DOT_EXT_SET
)
EXTERNAL_MEDIA_DOT_EXTS: frozenset[str] = IMAGE_DOT_EXTS | VIDEO_DOT_EXTS


def find_catalog_folder_for_path(catalog_repo: Any, target_file: Path) -> int | None:
    """Returns the existing non-excluded folder_id if target_file.parent is already in the library.

    Returns None when target_file lives outside all cataloged non-excluded folders.
    """
    parent_norm = os.path.normcase(os.path.normpath(str(target_file.parent)))
    conn = catalog_repo.engine.catalog_conn()
    rows = conn.execute(
        "SELECT id, path, COALESCE(monitor_mode, 'always') AS monitor_mode FROM folders;"
    ).fetchall()

    exact_match: int | None = None
    best_ancestor_id: int | None = None
    best_ancestor_len = -1
    excluded_paths: list[str] = []

    for r in rows:
        fpath = os.path.normcase(os.path.normpath(str(r["path"] or "")))
        if not fpath:
            continue
        if str(r["monitor_mode"] or "always").lower() == "excluded":
            excluded_paths.append(fpath)
            continue
        if fpath == parent_norm:
            exact_match = int(r["id"])
            break
        prefix = fpath.rstrip("\\/") + os.sep
        if parent_norm.startswith(prefix) and len(fpath) > best_ancestor_len:
            best_ancestor_id = int(r["id"])
            best_ancestor_len = len(fpath)

    # Never treat a file inside an excluded folder as part of the library
    for ex in excluded_paths:
        if parent_norm == ex or parent_norm.startswith(ex.rstrip("\\/") + os.sep):
            return None

    if exact_match is not None:
        return exact_match

    if best_ancestor_id is not None:
        # Subfolder of an already-cataloged non-excluded library root: register just this subfolder
        return catalog_repo.upsert_folder(
            os.path.normpath(str(target_file.parent)),
            target_file.parent.name,
            best_ancestor_id,
            int(target_file.parent.stat().st_mtime) if target_file.parent.exists() else 0,
        )
    return None


def list_sibling_media_files(target_file: Path) -> list[Path]:
    """Lists sibling supported media files in target_file.parent via a single non-recursive os.scandir()."""
    parent = target_file.parent
    siblings: list[Path] = []
    target_norm = os.path.normcase(os.path.normpath(str(target_file)))
    found_target = False
    try:
        with os.scandir(parent) as it:
            for entry in it:
                try:
                    if not entry.is_file():
                        continue
                except OSError:
                    continue
                sfx = os.path.splitext(entry.name)[1].lower()
                if sfx in EXTERNAL_MEDIA_DOT_EXTS:
                    p = Path(entry.path)
                    siblings.append(p)
                    if os.path.normcase(os.path.normpath(entry.path)) == target_norm:
                        found_target = True
    except OSError:
        pass
    if not found_target and target_file.is_file():
        siblings.append(target_file)
    siblings.sort(key=lambda p: p.name.lower())
    return siblings


def _ensure_external_banner(win: Any) -> QFrame | None:
    """Creates or returns the non-intrusive external-file info banner inside right_tag_dock."""
    dock = getattr(win, "right_tag_dock", None)
    if dock is None:
        return None
    banner = getattr(win, "_external_file_banner", None)
    if banner is not None:
        return banner

    host = dock.widget()
    if host is None or host.layout() is None:
        return None

    banner = QFrame(host)
    banner.setObjectName("ExternalFileBanner")
    banner.setFrameShape(QFrame.StyledPanel)
    banner.setStyleSheet(
        "QFrame#ExternalFileBanner { background: rgba(59, 130, 246, 0.12); "
        "border: 1px solid rgba(59, 130, 246, 0.35); border-radius: 6px; padding: 6px; }"
    )
    lay = QVBoxLayout(banner)
    lay.setContentsMargins(8, 6, 8, 6)
    lay.setSpacing(6)

    lbl = QLabel("Viewing external file (not in library)", banner)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("font-weight: 600; font-size: 9pt; background: transparent;")
    lay.addWidget(lbl)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    btn_add = QPushButton("Add folder to library...", banner)
    btn_add.setToolTip("Scan this folder into your Essentials Photo Gallery catalog")
    btn_add.clicked.connect(lambda _c=False, w=win: _on_add_external_folder_clicked(w))
    row.addWidget(btn_add)
    row.addStretch(1)
    lay.addLayout(row)

    host.layout().insertWidget(0, banner)
    win._external_file_banner = banner
    return banner


def _on_add_external_folder_clicked(win: Any) -> None:
    ext_dir = getattr(win, "_external_standalone_dir", None)
    if ext_dir is not None and Path(ext_dir).is_dir():
        exit_external_standalone_mode(win)
        win.scan_folder(Path(ext_dir), include_subfolders=True)


def is_external_standalone_active(win: Any) -> bool:
    """Returns True when SingleMediaViewer is currently displaying an uncataloged external file."""
    return bool(getattr(win, "_external_standalone_files", None))


def exit_external_standalone_mode(win: Any) -> None:
    """Clears standalone external-file viewer state and hides the external-file banner."""
    win._external_standalone_files = None
    win._external_standalone_index = -1
    win._external_standalone_dir = None
    banner = getattr(win, "_external_file_banner", None)
    if banner is not None:
        banner.hide()


def load_external_standalone_index(win: Any, index: int) -> bool:
    """Loads sibling file at `index` into SingleMediaViewer without touching catalog.db."""
    files: list[Path] | None = getattr(win, "_external_standalone_files", None)
    if not files:
        return False
    idx = int(index) % len(files)
    fpath = files[idx]
    if not fpath.is_file():
        return False

    is_vid = fpath.suffix.lower() in VIDEO_DOT_EXTS
    ok = win.media_viewer.load_media(
        media_id=None,
        file_path=fpath,
        is_video=is_vid,
        people_regions=[],
        orientation=1,
        metadata_dirty=0,
    )
    if not ok:
        return False

    win._external_standalone_index = idx
    if win.central_stack.currentWidget() != win.media_viewer:
        win._prev_central_widget = win.grid_view
        win._nav_dock_was_visible = True
        win.left_nav_dock.hide()

    win.central_stack.setCurrentWidget(win.media_viewer)
    win.media_viewer.setFocus()
    if not is_vid and not (hasattr(win.media_viewer, "is_zoom_locked") and win.media_viewer.is_zoom_locked()):
        win.media_viewer.set_zoom_mode("fit")
    from src.ui.viewer_prefetch_cache import schedule_viewer_neighbor_prefetch
    schedule_viewer_neighbor_prefetch(win)

    from src.ui.theme_tokens import get_theme_tokens

    tok = get_theme_tokens(getattr(win, "current_theme", "wlpg_aero"))
    win.media_viewer.set_dark_mode(bool(getattr(tok, "is_dark", False)))

    win.ribbon.set_active_mode("viewer")
    win.ribbon.set_video_viewer_mode(is_vid)
    win.ribbon.tab_widget.setCurrentWidget(win.ribbon.tab_edit)
    win.right_tag_dock.show()
    win.right_tag_dock.setVisible(True)
    win.right_tag_dock.set_view_mode("viewer")
    win.right_tag_dock.set_video_mode(is_vid)
    win._update_undo_redo_enabled()
    if hasattr(win, "scope_bar"):
        win.scope_bar.hide()
    if hasattr(win, "bottom_dock") and win.bottom_dock is not None:
        win.bottom_dock.hide()

    win.btn_status_prev.setVisible(True)
    win.btn_status_next.setVisible(True)
    win.btn_status_fit.setVisible(True)
    win._update_status_zoom_toggle_button()
    win._update_status_grid_button()

    # Clear catalog selection so catalog-only actions (rating, tagging, albums, geotags) safely no-op
    win._selected_ids = []
    win._lead_selected_id = None
    win.right_tag_dock.bind_selection([], {})

    banner = _ensure_external_banner(win)
    if banner is not None:
        banner.show()

    fname = fpath.name
    win.setWindowTitle(f"{fname} - Essentials Photo Gallery")
    if hasattr(win.ribbon, "lbl_app_title"):
        win.ribbon.lbl_app_title.setText(f"{fname} - Essentials Photo Gallery")
    win.lbl_status_counts.setText(f"{idx + 1} of {len(files)}  |  Viewing external file (not in library)")
    if hasattr(win, "statusBar") and win.statusBar() is not None:
        win.statusBar().showMessage("Viewing external file (not in library)", 5000)
    return True


def navigate_external_standalone(win: Any, delta: int) -> bool:
    """Navigates Next/Prev across in-memory sibling files in external standalone mode."""
    files: list[Path] | None = getattr(win, "_external_standalone_files", None)
    if not files:
        return False
    if win.central_stack.currentWidget() == win.media_viewer and win.media_viewer.has_unsaved_adjustments():
        if not win.media_viewer.prompt_save_changes_if_needed("navigate"):
            return False
    cur_idx = int(getattr(win, "_external_standalone_index", 0))
    return load_external_standalone_index(win, (cur_idx + int(delta)) % len(files))


def open_file_on_startup_safe(win: Any, file_path: Path | str) -> bool:
    """Handles Windows 'Open with...' / CLI file launch without auto-adding external folders to catalog.db.

    - If the file is already in catalog.db (or inside an existing non-excluded library folder),
      opens it normally in SingleMediaViewer by media_id.
    - If the file is in an uncataloged external folder, opens it in standalone mode with zero DB writes.
    """
    target_file = Path(file_path).resolve()
    if not target_file.is_file():
        return False

    # 1. Already in catalog.db -> normal catalog viewer
    mid = win.catalog_repo.get_media_id_by_file_path(target_file)
    if mid is not None:
        exit_external_standalone_mode(win)
        return win.open_single_viewer(mid)

    # 2. Brand-new file inside an already-cataloged non-excluded library folder -> ingest just this file
    matched_folder_id = find_catalog_folder_for_path(win.catalog_repo, target_file)
    if matched_folder_id is not None:
        try:
            from src.workers.scanner_thumb_worker import extract_media_metadata

            is_vid = target_file.suffix.lower() in VIDEO_DOT_EXTS
            meta = extract_media_metadata(target_file, is_video=is_vid)
            meta["folder_id"] = matched_folder_id
            meta["filename"] = target_file.name
            meta["ext"] = target_file.suffix.lstrip(".").lower()
            meta["size"] = target_file.stat().st_size
            meta["mtime"] = int(target_file.stat().st_mtime)
            mids = win.catalog_repo.bulk_upsert_media([meta])
            if mids:
                exit_external_standalone_mode(win)
                return win.open_single_viewer(int(mids[0]))
        except Exception as exc:
            logger.warning("Error ingesting in-library startup file '%s': %s", target_file, exc)

    # 3. External folder (not in library) -> standalone viewer mode, ZERO DB writes!
    siblings = list_sibling_media_files(target_file)
    target_norm = os.path.normcase(os.path.normpath(str(target_file)))
    idx = 0
    for i, p in enumerate(siblings):
        if os.path.normcase(os.path.normpath(str(p))) == target_norm:
            idx = i
            break
    win._external_standalone_files = siblings
    win._external_standalone_index = idx
    win._external_standalone_dir = target_file.parent
    return load_external_standalone_index(win, idx)

# Consolidated desktop/Explorer/Properties/Open-With handlers

def set_desktop_background_for_media(self, media_id: int) -> bool:
    """Sets the selected media file as the Windows desktop wallpaper."""
    try:
        detail = self.catalog_repo.get_media_detail(media_id)
        fpath = Path(detail["folder_path"]) / str(detail["filename"])
        if not fpath.exists():
            return False
        import sys
        if sys.platform == "win32":
            import ctypes
            SPI_SETDESKWALLPAPER = 20
            SPIF_UPDATEINIFILE = 1
            SPIF_SENDWININICHANGE = 2
            ctypes.windll.user32.SystemParametersInfoW(
                SPI_SETDESKWALLPAPER,
                0,
                str(fpath.resolve()),
                SPIF_UPDATEINIFILE | SPIF_SENDWININICHANGE,
            )
            self.show_status_message(f"✓ Set '{fpath.name}' as desktop background", 3500)
            return True
    except Exception as e:
        self.show_status_message(f"⚠ Could not set desktop background: {e}", 4500)
    return False


def open_file_location_for_media(self, media_id: int) -> bool:
    """Reveals the media file in Windows Explorer with the item selected."""
    try:
        detail = self.catalog_repo.get_media_detail(media_id)
        fpath = Path(detail["folder_path"]) / str(detail["filename"])
        if not fpath.exists():
            return False
        import os, subprocess, sys
        norm = os.path.normpath(str(fpath.resolve()))
        if sys.platform == "win32":
            subprocess.Popen(f'explorer.exe /select,"{norm}"')
        else:
            subprocess.Popen(["xdg-open", str(fpath.parent.resolve())])
        return True
    except Exception as e:
        self.show_status_message(f"⚠ Could not open file location: {e}", 4500)
    return False


def open_folder_in_explorer(self, folder_path: str) -> bool:
    """Opens the given directory in Windows File Explorer (or OS file manager)."""
    try:
        raw = (folder_path or "").strip()
        if not raw:
            return False
        target = Path(raw)
        if not target.is_dir():
            self.show_status_message("⚠ Folder no longer exists on disk.", 4500)
            return False
        import os, subprocess, sys
        norm = os.path.normpath(str(target.resolve()))
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", norm])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", norm])
        else:
            subprocess.Popen(["xdg-open", norm])
        return True
    except Exception as e:
        self.show_status_message(f"⚠ Could not open folder: {e}", 4500)
    return False


def open_file_properties(self, media_id: int | None = None) -> bool:
    """Opens native Windows File Properties dialog on the 'Details' tab for the specified or selected media item."""
    try:
        if media_id is None or isinstance(media_id, bool):
            mv = getattr(self, "_media_viewer", None)
            if getattr(self, "is_viewer_mode", False) and mv is not None:
                media_id = getattr(mv, "current_media_id", None)
            elif hasattr(self, "grid_view"):
                sel = self.grid_view.selected_media_ids()
                media_id = sel[0] if sel else None
            else:
                media_id = None

        if media_id is None:
            return False

        detail = self.catalog_repo.get_media_detail(int(media_id))
        if not detail or not detail.get("folder_path") or not detail.get("filename"):
            return False

        fpath = Path(detail["folder_path"]) / str(detail["filename"])
        if not fpath.exists():
            return False

        from src.ui.exiftool_enrichment_helper import open_properties_dialog
        return open_properties_dialog(self, fpath, detail)
    except Exception as e:
        logger.error("Could not open file properties: %s", e)
        return False


def open_with_app_for_media(self, media_id: int, app_choice: str = "default") -> bool:
    """Opens the media file with the chosen app, system default viewer, or Windows Open With dialog."""
    try:
        detail = self.catalog_repo.get_media_detail(media_id)
        fpath = Path(detail["folder_path"]) / str(detail["filename"])
        if not fpath.exists():
            return False
        import subprocess
        import sys
        import ctypes
        if app_choice == "choose":
            if sys.platform == "win32":
                try:
                    class _OPENASINFO(ctypes.Structure):
                        _fields_ = [
                            ("pcszFile", ctypes.c_wchar_p),
                            ("pcszClass", ctypes.c_wchar_p),
                            ("oaifInFlags", ctypes.c_int),
                        ]

                    # OAIF_ALLOW_REGISTRATION (0x1) | OAIF_EXEC (0x4) = 0x5
                    info = _OPENASINFO(str(fpath.resolve()), None, 0x5)
                    hwnd = int(self.winId()) if hasattr(self, "winId") else 0
                    ctypes.windll.shell32.SHOpenWithDialog(hwnd, ctypes.byref(info))
                    return True
                except Exception:
                    pass
                try:
                    subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", str(fpath.resolve())])
                    return True
                except Exception:
                    pass
                hwnd = int(self.winId()) if hasattr(self, "winId") else 0
                ctypes.windll.shell32.OpenAs_RunDLLW(hwnd, 0, f'"{str(fpath.resolve())}"', 1)
                return True
            else:
                subprocess.Popen(["xdg-open", str(fpath.resolve())])
                return True
        elif app_choice == "default":
            if sys.platform == "win32":
                os.startfile(str(fpath.resolve()))
            else:
                subprocess.Popen(["xdg-open", str(fpath.resolve())])
            return True
        else:
            if app_choice.startswith("progid:") and sys.platform == "win32":
                progid = app_choice[len("progid:"):]
                try:
                    class _SHELLEXECUTEINFO(ctypes.Structure):
                        _fields_ = [
                            ("cbSize", ctypes.c_uint32),
                            ("fMask", ctypes.c_uint32),
                            ("hwnd", ctypes.c_void_p),
                            ("lpVerb", ctypes.c_wchar_p),
                            ("lpFile", ctypes.c_wchar_p),
                            ("lpParameters", ctypes.c_wchar_p),
                            ("lpDirectory", ctypes.c_wchar_p),
                            ("nShow", ctypes.c_int),
                            ("hInstApp", ctypes.c_void_p),
                            ("lpIDList", ctypes.c_void_p),
                            ("lpClass", ctypes.c_wchar_p),
                            ("hkeyClass", ctypes.c_void_p),
                            ("dwHotKey", ctypes.c_uint32),
                            ("hIcon", ctypes.c_void_p),
                            ("hProcess", ctypes.c_void_p),
                        ]

                    sei = _SHELLEXECUTEINFO()
                    sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFO)
                    sei.fMask = 0x00000001  # SEE_MASK_CLASSNAME
                    sei.hwnd = int(self.winId()) if hasattr(self, "winId") else None
                    sei.lpVerb = "open"
                    sei.lpFile = str(fpath.resolve())
                    sei.lpClass = progid
                    sei.nShow = 1  # SW_SHOWNORMAL
                    if ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
                        return True
                except Exception:
                    pass
            from src.ui.grid_view import resolve_windows_app_path
            resolved = resolve_windows_app_path(app_choice)
            if resolved:
                subprocess.Popen([resolved, str(fpath.resolve())])
                return True
            elif "photos" in app_choice.lower() and sys.platform == "win32":
                ps_cmd = (
                    f"$sh = New-Object -ComObject Shell.Application; "
                    f"$folder = $sh.Namespace('{str(fpath.parent.resolve())}'); "
                    f"$item = $folder.ParseName('{fpath.name}'); "
                    f"$verb = $item.Verbs() | Where-Object {{ $_.Name -like '*Photos*' }} | Select-Object -First 1; "
                    f"if ($verb) {{ $verb.DoIt() }}"
                )
                subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd])
                return True
            elif sys.platform == "win32":
                res = ctypes.windll.shell32.ShellExecuteW(None, "open", app_choice, f'"{str(fpath.resolve())}"', None, 1)
                if res > 32:
                    return True

        self.show_status_message(f"⚠ Could not launch application: {app_choice}", 4500)
        return False
    except Exception as e:
        self.show_status_message(f"⚠ Open with error: {e}", 4500)
        return False
    return False
