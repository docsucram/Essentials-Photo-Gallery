"""
Virtualized ThumbnailGridView (QListView) and MediaCardDelegate (QStyledItemDelegate).
Renders WLPG polaroid cards, 38px full-width collapsible section headers, hover selection
checkboxes, hover flag pins, and interactive 5-star rating widgets for 500,000+ items
with exact 2D canvas coordinates (zero column drift and zero vertical dead space).
"""

from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QFileInfo,
    QItemSelection,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)

from src.ui.group_scrubber_rail import RAIL_WIDTH, GroupScrubberRail, ScrubberGroup

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.db.repository import MediaItemRecord
    from src.ui.search_scope_bar import SearchScopeBar
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QContextMenuEvent,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileIconProvider,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QStyleOptionViewItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from src.utils.runtime_helpers import LruCache, format_file_size
from src.db.repository import _epoch_to_datetime_utc
from src.ui.grid_model import CatalogListModel, CatalogRoles
from src.ui.theme_tokens import get_theme_tokens


_OPEN_WITH_APPS_CACHE: dict[str, tuple[float, list[tuple[str, str]]]] = {}
_OPEN_WITH_APPS_TTL_S = 60.0


def clear_open_with_apps_cache() -> None:
    """Clears the cached Windows 'Open with' application list."""
    _OPEN_WITH_APPS_CACHE.clear()


def _win_load_indirect_string(val: str) -> str:
    """Resolves Windows indirect resource strings like @{Pkg?ms-resource://...}."""
    if not val:
        return ""
    if not val.startswith("@"):
        return val.strip()
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(512)
        hr = ctypes.windll.shlwapi.SHLoadIndirectString(val, buf, 512, None)
        if hr == 0 and buf.value:
            return buf.value.strip()
    except Exception:
        pass
    return ""


def _win_extract_exe_from_command(cmd_str: str) -> str | None:
    """Extracts an existing .exe path from a Windows shell open command string."""
    import re
    if not cmd_str:
        return None
    m = re.search(r'"([^"]+\.exe)"', cmd_str, re.IGNORECASE)
    if m and os.path.exists(m.group(1)):
        return m.group(1)
    m2 = re.search(r'([^\s"]+\.exe)', cmd_str, re.IGNORECASE)
    if m2 and os.path.exists(m2.group(1)):
        return m2.group(1)
    return None


def get_windows_open_with_apps(extension: str) -> list[tuple[str, str]]:
    """Returns list of (friendly_name, app_cmd) from Windows Registry for the extension."""
    if sys.platform != "win32":
        return []
    clean_ext = ("." + extension.lstrip(".")).lower()
    now = time.monotonic()
    cached = _OPEN_WITH_APPS_CACHE.get(clean_ext)
    if cached is not None and (now - cached[0]) < _OPEN_WITH_APPS_TTL_S:
        return list(cached[1])
    try:
        import winreg
        video_exts = {
            ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".wmv", ".webm",
            ".flv", ".ts", ".mts", ".m2ts", ".3gp", ".3g2", ".mpg", ".mpeg", ".asf", ".mod",
        }
        media_kind = "video" if clean_ext in video_exts else "image"

        seen_cmds: set[str] = set()
        seen_names: set[str] = set()
        apps: list[tuple[str, str]] = []

        known = {
            "mspaint": "Paint",
            "photos": "Photos",
            "photostudio": "Photo Studio",
            "photon studio": "Photon Studio",
            "photocraft": "Photocraft",
            "fsviewer": "FastStone Image Viewer",
            "affinity": "Affinity",
            "krita": "Krita",
            "photoshop": "Adobe Photoshop",
            "lightroom": "Adobe Lightroom",
            "gimp": "GIMP",
            "paintdotnet": "paint.net",
            "i_view64": "IrfanView",
            "i_view32": "IrfanView",
            "xnview": "XnView",
            "xnviewmp": "XnView MP",
            "nomacs": "nomacs",
            "chrome": "Google Chrome",
            "msedge": "Microsoft Edge",
            "firefox": "Firefox",
            "vlc": "VLC media player",
            "wmplayer": "Windows Media Player",
            "mpc-hc64": "MPC-HC",
            "mpc-hc": "MPC-HC",
            "mpv": "mpv",
            "snippingtool": "Snipping Tool",
        }

        def _is_ignored_stem(stem: str) -> bool:
            return (
                "pickerhost" in stem
                or stem.startswith("microsoft.autogenerated")
                or stem in ("python", "pythonw", "py", "explorer", "rundll32", "openwith")
            )

        def _resolve_name(exe_name: str) -> str:
            stem = os.path.splitext(os.path.basename(exe_name))[0].lower()
            if _is_ignored_stem(stem):
                return ""
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"Applications\\{os.path.basename(exe_name)}") as k:
                    name, _ = winreg.QueryValueEx(k, "FriendlyAppName")
                    resolved = _win_load_indirect_string(str(name))
                    if resolved:
                        return resolved
            except OSError:
                pass
            if stem in known:
                return known[stem]
            if stem.startswith("microsoft.windows.photos"):
                return "Photos"
            return os.path.splitext(os.path.basename(exe_name))[0].capitalize()

        def _add_app(fname: str, cmd: str, dedup_key: str | None = None) -> None:
            clean_name = fname.strip()
            if not clean_name:
                return
            name_key = clean_name.lower()
            cmd_key = (dedup_key or cmd).lower()
            if name_key in seen_names or cmd_key in seen_cmds:
                return
            seen_names.add(name_key)
            seen_cmds.add(cmd_key)
            apps.append((clean_name, cmd))

        def _scan_open_with_list(root, kp: str) -> None:
            try:
                with winreg.OpenKey(root, kp) as k:
                    n_sub, n_val, _ = winreg.QueryInfoKey(k)
                    vals_map: dict[str, str] = {}
                    mru_order = ""
                    for i in range(n_val):
                        vname, vdata, _ = winreg.EnumValue(k, i)
                        if vname == "MRUList" and isinstance(vdata, str):
                            mru_order = vdata
                        elif isinstance(vdata, str) and vdata:
                            vals_map[vname] = vdata
                    ordered_keys = [ch for ch in mru_order if ch in vals_map] + [
                        vk for vk in vals_map if vk not in mru_order
                    ]
                    for vk in ordered_keys:
                        exe = vals_map[vk]
                        fname = _resolve_name(exe)
                        if fname:
                            _add_app(fname, exe, dedup_key=os.path.basename(exe))
                    for i in range(n_sub):
                        sub_name = winreg.EnumKey(k, i)
                        if sub_name.lower().endswith(".exe"):
                            fname = _resolve_name(sub_name)
                            if fname:
                                _add_app(fname, sub_name, dedup_key=os.path.basename(sub_name))
            except OSError:
                pass

        def _scan_open_with_progids(root, kp: str) -> None:
            try:
                with winreg.OpenKey(root, kp) as k:
                    n_val = winreg.QueryInfoKey(k)[1]
                    progids = [winreg.EnumValue(k, i)[0] for i in range(n_val)]
            except OSError:
                return

            for progid in progids:
                if not progid:
                    continue
                try:
                    cmd_val = ""
                    delegate_exec = ""
                    try:
                        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command") as ck:
                            try:
                                cmd_val = str(winreg.QueryValueEx(ck, "")[0] or "")
                            except OSError:
                                pass
                            try:
                                delegate_exec = str(winreg.QueryValueEx(ck, "DelegateExecute")[0] or "")
                            except OSError:
                                pass
                    except OSError:
                        pass

                    pkg_id = ""
                    pkg_rel = ""
                    friendly = ""
                    try:
                        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open") as ok:
                            try:
                                friendly = _win_load_indirect_string(str(winreg.QueryValueEx(ok, "FriendlyAppName")[0] or ""))
                            except OSError:
                                pass
                            try:
                                pkg_id = str(winreg.QueryValueEx(ok, "PackageId")[0] or "")
                                pkg_rel = str(winreg.QueryValueEx(ok, "PackageRelativeExecutable")[0] or "")
                            except OSError:
                                pass
                    except OSError:
                        pass

                    if not friendly:
                        try:
                            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\Application") as ak:
                                friendly = _win_load_indirect_string(str(winreg.QueryValueEx(ak, "ApplicationName")[0] or ""))
                        except OSError:
                            pass

                    exe_path = _win_extract_exe_from_command(cmd_val)
                    if pkg_id and pkg_rel:
                        # UWP / Store AppX ProgID
                        if not friendly:
                            friendly = os.path.splitext(os.path.basename(pkg_rel))[0].capitalize()
                        _add_app(friendly, f"progid:{progid}", dedup_key=os.path.basename(pkg_rel))
                    elif exe_path:
                        exe_base = os.path.basename(exe_path)
                        if not friendly:
                            friendly = _resolve_name(exe_base)
                        if friendly:
                            _add_app(friendly, f"progid:{progid}", dedup_key=exe_base)
                    elif delegate_exec and friendly:
                        _add_app(friendly, f"progid:{progid}")
                except OSError:
                    continue

        _scan_open_with_list(winreg.HKEY_CURRENT_USER, f"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\FileExts\\{clean_ext}\\OpenWithList")
        _scan_open_with_progids(winreg.HKEY_CURRENT_USER, f"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\FileExts\\{clean_ext}\\OpenWithProgids")
        _scan_open_with_list(winreg.HKEY_CLASSES_ROOT, f"{clean_ext}\\OpenWithList")
        _scan_open_with_progids(winreg.HKEY_CLASSES_ROOT, f"{clean_ext}\\OpenWithProgids")
        _scan_open_with_list(winreg.HKEY_CLASSES_ROOT, f"SystemFileAssociations\\{clean_ext}\\OpenWithList")
        _scan_open_with_progids(winreg.HKEY_CLASSES_ROOT, f"SystemFileAssociations\\{clean_ext}\\OpenWithProgids")
        _scan_open_with_list(winreg.HKEY_CLASSES_ROOT, f"SystemFileAssociations\\{media_kind}\\OpenWithList")
        _scan_open_with_progids(winreg.HKEY_CLASSES_ROOT, f"SystemFileAssociations\\{media_kind}\\OpenWithProgids")

        _OPEN_WITH_APPS_CACHE[clean_ext] = (now, list(apps))
        return apps
    except Exception:
        return []


def resolve_windows_app_path(app_cmd: str) -> str | None:
    """Resolves an executable or app name into an absolute path on Windows."""
    import shutil
    if sys.platform != "win32":
        return shutil.which(app_cmd)
    if os.path.isabs(app_cmd) and os.path.exists(app_cmd):
        return app_cmd

    import glob
    import re
    import winreg

    # 0a. ProgID reference ("progid:...")
    if app_cmd.startswith("progid:"):
        progid = app_cmd[len("progid:"):]
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command") as k:
                val, _ = winreg.QueryValueEx(k, "")
                exe = _win_extract_exe_from_command(str(val or ""))
                if exe:
                    return exe
        except OSError:
            pass
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open") as ok:
                pkg_id, _ = winreg.QueryValueEx(ok, "PackageId")
                exe_rel, _ = winreg.QueryValueEx(ok, "PackageRelativeExecutable")
                full_exe = os.path.join(r"C:\Program Files\WindowsApps", str(pkg_id), str(exe_rel))
                if os.path.exists(full_exe):
                    return full_exe
        except OSError:
            pass

    # 0. UWP Application (AppUserModelID e.g. Microsoft.Windows.Photos_8wekyb3d8bbwe!App)
    if "!" in app_cmd or app_cmd.startswith("Microsoft."):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_CLASSES_ROOT):
            try:
                with winreg.OpenKey(root, "Software\\Classes") as classes_key:
                    num = winreg.QueryInfoKey(classes_key)[0]
                    for i in range(num):
                        name = winreg.EnumKey(classes_key, i)
                        if name.startswith("AppX"):
                            try:
                                with winreg.OpenKey(classes_key, f"{name}\\Shell\\open") as open_key:
                                    aumid, _ = winreg.QueryValueEx(open_key, "AppUserModelID")
                                    if aumid == app_cmd:
                                        pkg_id, _ = winreg.QueryValueEx(open_key, "PackageId")
                                        exe_rel, _ = winreg.QueryValueEx(open_key, "PackageRelativeExecutable")
                                        full_exe = os.path.join(r"C:\Program Files\WindowsApps", pkg_id, exe_rel)
                                        if os.path.exists(full_exe):
                                            return full_exe
                            except OSError:
                                pass
            except OSError:
                pass

    # 1. App Paths registry key
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, f"Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\{app_cmd}") as k:
                val, _ = winreg.QueryValueEx(k, "")
                clean_val = str(val).strip('"')
                if clean_val and os.path.exists(clean_val):
                    return clean_val
        except OSError:
            pass

    # 2. Applications\{app_cmd}\shell\open\command
    for root in (winreg.HKEY_CLASSES_ROOT, winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, f"Applications\\{app_cmd}\\shell\\open\\command") as k:
                val, _ = winreg.QueryValueEx(k, "")
                if val:
                    m = re.search(r'"([^"]+\.exe)"', str(val), re.IGNORECASE)
                    if m and os.path.exists(m.group(1)):
                        return m.group(1)
                    first = str(val).split()[0].strip('"')
                    if os.path.exists(first):
                        return first
        except OSError:
            pass

    # 3. PATH
    p = shutil.which(app_cmd)
    if p and os.path.exists(p):
        return p

    # 4. Standard Program Files and LocalAppData folders
    stem = os.path.splitext(app_cmd)[0]
    search_dirs = [
        os.environ.get("ProgramFiles", "C:\\Program Files"),
        os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
    ]
    for d in search_dirs:
        if not d or not os.path.exists(d):
            continue
        direct = os.path.join(d, app_cmd)
        if os.path.exists(direct):
            return direct
        sub = os.path.join(d, stem, app_cmd)
        if os.path.exists(sub):
            return sub
        try:
            matches = glob.glob(os.path.join(d, "*", app_cmd))
            if matches:
                return matches[0]
        except Exception:
            pass

    return None


_ICON_PROVIDER: QFileIconProvider | None = None
_APP_ICON_CACHE: dict[str, QIcon] = {}


def get_windows_app_icon(app_name: str, app_cmd: str) -> QIcon:
    """Extracts authentic system application icon for a Windows registered application."""
    global _ICON_PROVIDER
    cache_key = f"{app_name}:{app_cmd}"
    if cache_key in _APP_ICON_CACHE:
        return _APP_ICON_CACHE[cache_key]

    if _ICON_PROVIDER is None:
        _ICON_PROVIDER = QFileIconProvider()

    from src.ui.icon_provider import make_wlpg_icon
    name_l = app_name.lower()
    cmd_l = app_cmd.lower()
    if "photos" in name_l or "photos" in cmd_l:
        ico = make_wlpg_icon("view_file", 16)
        _APP_ICON_CACHE[cache_key] = ico
        return ico
    if "paint" in name_l or "paint" in cmd_l:
        ico = make_wlpg_icon("retouch", 16)
        _APP_ICON_CACHE[cache_key] = ico
        return ico

    if sys.platform == "win32":
        import shutil
        import winreg

        paths_to_try: list[str] = []
        if os.path.isabs(app_cmd) and os.path.exists(app_cmd):
            paths_to_try.append(app_cmd)

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, f"Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\{app_cmd}") as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val and os.path.exists(str(val)):
                        paths_to_try.append(str(val))
            except OSError:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"Applications\\{app_cmd}\\shell\\open\\command") as k:
                val, _ = winreg.QueryValueEx(k, "")
                if val:
                    exe = str(val).split(".exe")[0] + ".exe"
                    exe = exe.strip('"')
                    if os.path.exists(exe):
                        paths_to_try.append(exe)
        except OSError:
            pass

        res = resolve_windows_app_path(app_cmd)
        if res and res not in paths_to_try:
            paths_to_try.append(res)

        p = shutil.which(app_cmd)
        if p and os.path.exists(p):
            paths_to_try.append(p)

        for pth in paths_to_try:
            try:
                fi = QFileInfo(pth)
                ico = _ICON_PROVIDER.icon(fi)
                if not ico.isNull():
                    _APP_ICON_CACHE[cache_key] = ico
                    return ico
            except Exception:
                pass

    fallback = make_wlpg_icon("view_file", 16)
    _APP_ICON_CACHE[cache_key] = fallback
    return fallback


def _make_unit_star_polygon(outer_r: float, inner_r: float) -> QPolygonF:
    points: list[QPointF] = []
    for i in range(10):
        angle_deg = -90.0 + (i * 36.0)
        rad = math.radians(angle_deg)
        r = outer_r if i % 2 == 0 else inner_r
        points.append(QPointF(r * math.cos(rad), r * math.sin(rad)))
    return QPolygonF(points)


_UNIT_STAR_POLY = _make_unit_star_polygon(5.2, 2.3)
_UNIT_BADGE_STAR_POLY = _make_unit_star_polygon(5.8, 2.5)


def _build_star_polygon(
    center_x: float, center_y: float, outer_r: float, inner_r: float
) -> QPolygonF:
    if outer_r == 5.2 and inner_r == 2.3:
        return _UNIT_STAR_POLY.translated(center_x, center_y)
    if outer_r == 5.8 and inner_r == 2.5:
        return _UNIT_BADGE_STAR_POLY.translated(center_x, center_y)
    return _make_unit_star_polygon(outer_r, inner_r).translated(center_x, center_y)


class MediaCardDelegate(QStyledItemDelegate):
    """
    Custom QStyledItemDelegate rendering WLPG Polaroid cards (or Mosaic tiles),
    collapsible 38px group headers, hover checkboxes, flag pins, and 5-star ratings.
    """

    rating_clicked = Signal(int, int)         # media_id, rating (1..5 or 0 to clear)
    flag_toggled = Signal(int, int)           # media_id, new_flag (0 or 1)
    favourite_toggled = Signal(int, bool)     # media_id, is_favourite
    stack_badge_clicked = Signal(int)         # stack head media_id
    checkbox_toggled = Signal(int, bool)      # media_id, checked
    group_header_clicked = Signal(str)        # group_key
    caption_changed = Signal(int, str)        # media_id, new_caption

    STAR_BAR_WIDTH = 72
    STAR_BAR_HEIGHT = 16

    def __init__(
        self, pixmap_cache: LruCache, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.pixmap_cache = pixmap_cache
        self._cell_size = QSize(182, 204)
        self._visible_details: set[str] = {"rating", "flag"}
        self._layout_mode: Literal["wlpg_grid", "tiles", "mosaic", "masonry"] = "wlpg_grid"
        self._hover_row: int = -1
        self._hover_star: int = 0
        self._hover_caption: bool = False
        self._hover_preview_media_id: int | None = None
        self._hover_preview_pixmap: QPixmap | None = None
        self._hover_preview_progress: float = -1.0
        self._edit_preview_pixmaps: dict[int, QPixmap] = {}
        self.face_crop_person_id: int | None = None
        self.thumb_repo: Any | None = None
        self.dark_mode: bool = False
        self.favourites_enabled: bool = True
        self.show_flag_badges: bool = True
        self.show_favourite_badges: bool = True
        self.show_group_badges: bool = True
        self.show_motion_badges: bool = True
        self.show_hdr_badges: bool = False
        self.show_geotag_badges: bool = False
        self.show_desc_tag_badges: bool = False
        self.show_people_tag_badges: bool = False
        self._face_crop_cache: dict[tuple[int, int], QPixmap] = {}
        self._person_face_rects: dict[tuple[int, int], tuple[float, float, float, float]] = {}
        self._scaled_pixmap_cache = LruCache(max_size=512)
        self.cut_media_ids: set[int] = set()
        self._basket_media_ids: set[int] = set()
        self._font_header_title = QFont("Segoe UI", 14, QFont.Normal)
        self._font_header_sub = QFont("Segoe UI", 9)
        self._font_caption_italic = QFont("Segoe UI", 9)
        self._font_caption_italic.setItalic(True)
        self._font_card_title = QFont("Segoe UI", 9, QFont.Weight.Bold)
        self._font_meta = QFont("Segoe UI", 8.5)
        self._font_stack_badge = QFont("Segoe UI", 8.5, QFont.Weight.Bold)
        self._font_stack_badge_sm = QFont("Segoe UI", 7.5, QFont.Weight.Bold)
        self._font_detail = QFont("Segoe UI", 8)
        self._font_offline_badge = QFont("Segoe UI", 7, QFont.Weight.Bold)

    def set_face_crop_person_id(self, person_id: int | None) -> None:
        self.face_crop_person_id = person_id
        self._person_face_rects.clear()
        if person_id is not None and self.thumb_repo is not None:
            try:
                conn = self.thumb_repo.engine.catalog_conn()
                rows = conn.execute(
                    """
                    SELECT media_id, rect_x, rect_y, rect_w, rect_h
                    FROM media_people
                    WHERE person_id = ? AND state = 1
                    ORDER BY is_manual ASC, id ASC;
                    """,
                    (int(person_id),),
                ).fetchall()
                for r in rows:
                    mid = int(r["media_id"])
                    rx = float(r["rect_x"] or 0.0)
                    ry = float(r["rect_y"] or 0.0)
                    rw = float(r["rect_w"] or 0.0)
                    rh = float(r["rect_h"] or 0.0)
                    if rw > 0.005 and rh > 0.005:
                        self._person_face_rects[(mid, int(person_id))] = (rx, ry, rw, rh)
            except Exception:
                pass

    def invalidate_face_crops(
        self, media_id: int | None = None, person_id: int | None = None
    ) -> None:
        """Evicts stale cached face-crop pixmaps and refreshes active person face rects."""
        if media_id is None and person_id is None:
            self._face_crop_cache.clear()
        else:
            stale_keys = [
                (mid, pid)
                for (mid, pid) in self._face_crop_cache
                if (media_id is None or mid == int(media_id))
                and (person_id is None or pid == int(person_id))
            ]
            for k in stale_keys:
                self._face_crop_cache.pop(k, None)
        if self.face_crop_person_id is not None:
            self.set_face_crop_person_id(self.face_crop_person_id)

    def set_cell_size(self, size: QSize) -> None:
        self._cell_size = size

    def set_visible_details(self, details: set[str]) -> None:
        self._visible_details = set(details)

    def set_layout_mode(self, mode: Literal["wlpg_grid", "tiles", "mosaic", "masonry"]) -> None:
        self._layout_mode = mode

    @property
    def is_horizontal_card(self) -> bool:
        """WLPG Card Presentation: When choosing more than 2 details under photo, switch to horizontal card view."""
        if self._layout_mode in ("tiles", "mosaic", "masonry"):
            return False
        under_photo_keys = {"rating", "caption", "filename", "size", "dimensions", "date_taken", "date_modified"}
        if "all" in self._visible_details:
            return True
        count = len(self._visible_details & under_photo_keys)
        return count > 2

    # -------------------------------------------------------------------------
    # Deterministic Hit-Test Geometry Helpers
    # -------------------------------------------------------------------------
    def checkbox_rect(self, card_rect: QRect) -> QRect:
        if getattr(self, "is_horizontal_card", False):
            thumb_side = max(70, min(int(card_rect.height() - 12), 120))
            img_x = card_rect.left() + 8
            img_y = card_rect.top() + (card_rect.height() - thumb_side) // 2
            return QRect(img_x + 4, img_y + 4, 16, 16)
        return QRect(card_rect.left() + 6, card_rect.top() + 6, 16, 16)

    def _paint_basket_badge(
        self,
        painter: QPainter,
        card_rect: QRect,
        media_id: int | None,
        cb_visible: bool,
    ) -> None:
        if media_id is None or int(media_id) not in self._basket_media_ids:
            return
        from src.ui.theme_tokens import get_theme_tokens

        tok = get_theme_tokens("dark" if self.dark_mode else "wlpg_aero")
        cb = self.checkbox_rect(card_rect)
        bx = (cb.right() + 5) if cb_visible else cb.left()
        by = cb.top() + 1
        br = QRect(bx, by, 14, 14)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1.0))
        painter.setBrush(QColor(tok.accent))
        painter.drawRoundedRect(br, 7, 7)
        painter.setPen(QColor(tok.text_on_accent))
        painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        painter.drawText(br, Qt.AlignmentFlag.AlignCenter, "B")
        painter.restore()

    def _estimate_img_box(self, card_rect: QRect) -> QRect:
        """Deterministic image area matching paint() for badge placement & hit-testing."""
        if getattr(self, "is_horizontal_card", False):
            thumb_side = max(70, min(int(card_rect.height() - 12), 120))
            img_x = card_rect.left() + 8
            img_y = card_rect.top() + (card_rect.height() - thumb_side) // 2
            return QRect(img_x, img_y, thumb_side, thumb_side)
        has_stars = ("rating" in self._visible_details or "all" in self._visible_details)
        has_caption = ("caption" in self._visible_details or "all" in self._visible_details)
        bottom_reserve = 6
        if has_stars:
            bottom_reserve += 20
        if has_caption:
            bottom_reserve += 18
        extra_cnt = 0
        for k in ("filename", "size", "dimensions", "date_taken", "date_modified"):
            if k in self._visible_details or "all" in self._visible_details:
                extra_cnt += 1
        bottom_reserve += extra_cnt * 14
        if self._layout_mode in ("tiles", "mosaic", "masonry"):
            b_pad = 1 if bottom_reserve <= 6 else bottom_reserve
            return card_rect.adjusted(1, 1, -1, -b_pad)
        return card_rect.adjusted(10, 10, -10, -bottom_reserve)

    def flag_rect(self, card_rect: QRect, img_box: QRect | None = None) -> QRect:
        if getattr(self, "is_horizontal_card", False):
            thumb_side = max(70, min(int(card_rect.height() - 12), 120))
            img_x = card_rect.left() + 8
            img_y = card_rect.top() + (card_rect.height() - thumb_side) // 2
            return QRect(img_x + thumb_side - 26, img_y + 4, 24, 24)
        if getattr(self, "_layout_mode", "wlpg_grid") in ("tiles", "mosaic", "masonry"):
            box = img_box if img_box is not None else self._estimate_img_box(card_rect)
            sz = 26
            return QRect(box.right() - sz - 4, box.top() + 4, sz, sz)
        return QRect(card_rect.right() - 28, card_rect.top() + 4, 24, 24)

    def heart_rect(self, card_rect: QRect, img_box: QRect | None = None) -> QRect:
        if not getattr(self, "favourites_enabled", True) or not getattr(self, "show_favourite_badges", True):
            return QRect()
        box = img_box if img_box is not None else self._estimate_img_box(card_rect)
        sz = 26
        return QRect(box.right() - sz - 4, box.bottom() - sz - 4, sz, sz)

    def stack_badge_rect(
        self,
        card_rect: QRect,
        img_box: QRect | None = None,
        *,
        wide: bool = False,
        inset_deck: bool = False,
    ) -> QRect:
        box = img_box if img_box is not None else self._estimate_img_box(card_rect)
        h = 26
        w = 64 if wide else 44
        return QRect(box.left() + 4, box.bottom() - h - 4, w, h)

    @staticmethod
    def _draw_vector_tag_badge(
        painter: QPainter, rect: QRectF, kind: str, color: QColor
    ) -> None:
        """Draw a crisp monochrome outline glyph (geotag / tag / person) centered inside ``rect``."""
        cx = rect.center().x()
        cy = rect.center().y()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(color, 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        if kind == "geotag":
            # Minimal monochrome map pin outline + center dot
            pin = QPainterPath()
            pin.moveTo(cx, cy + 6.0)
            pin.cubicTo(cx - 4.8, cy + 1.8, cx - 4.8, cy - 5.2, cx, cy - 5.6)
            pin.cubicTo(cx + 4.8, cy - 5.2, cx + 4.8, cy + 1.8, cx, cy + 6.0)
            pin.closeSubpath()
            painter.drawPath(pin)
            painter.drawEllipse(QPointF(cx, cy - 1.3), 1.6, 1.6)
        elif kind == "tag":
            # Minimal monochrome diagonal tag outline + eyelet hole
            poly = QPolygonF([
                QPointF(cx - 5.2, cy - 5.2),
                QPointF(cx - 0.6, cy - 5.2),
                QPointF(cx + 5.6, cy + 1.0),
                QPointF(cx + 1.0, cy + 5.6),
                QPointF(cx - 5.2, cy - 0.6),
            ])
            painter.drawPolygon(poly)
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx - 2.6, cy - 2.6), 1.15, 1.15)
        elif kind == "person":
            # Minimal monochrome head + shoulders outline
            painter.drawEllipse(QPointF(cx, cy - 2.7), 2.5, 2.5)
            shoulders = QPainterPath()
            shoulders.moveTo(cx - 5.0, cy + 5.2)
            shoulders.cubicTo(cx - 4.8, cy + 1.4, cx + 4.8, cy + 1.4, cx + 5.0, cy + 5.2)
            painter.drawPath(shoulders)

        painter.restore()

    @staticmethod
    def _draw_vector_stack_icon(painter: QPainter, x: float, y: float, color: QColor) -> None:
        """Draw a razor-sharp 2-card mini stack icon (replaces blurry Unicode ⧉ glyph)."""
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        # Back card (top-right offset)
        back_col = QColor(color)
        back_col.setAlpha(155)
        painter.setPen(QPen(back_col, 1.1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(x + 3.0, y + 0.5, 7.0, 6.5), 1.2, 1.2)
        # Front card (solid crisp outline + subtle fill)
        fill_col = QColor(color)
        fill_col.setAlpha(45)
        painter.setPen(QPen(color, 1.2))
        painter.setBrush(fill_col)
        painter.drawRoundedRect(QRectF(x + 0.5, y + 3.0, 7.0, 6.5), 1.2, 1.2)
        painter.restore()

    @staticmethod
    def _draw_motion_photo_icon(painter: QPainter, rect: QRectF, color: QColor) -> None:
        """Draw Motion Photo icon (3 staggered horizontal motion lines + circle ring)."""
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        cx = rect.right() - rect.width() * 0.30
        cy = rect.center().y()
        r = min(rect.width(), rect.height()) * 0.27
        stroke_w = max(1.3, r * 0.28)
        painter.setPen(QPen(color, stroke_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        x_end = cx - r - stroke_w * 0.85
        for y_off, length_frac in ((-0.58, 1.45), (0.0, 1.0), (0.58, 0.58)):
            ly = cy + y_off * r
            painter.drawLine(QPointF(x_end - r * length_frac, ly), QPointF(x_end, ly))
        painter.restore()

    def _paint_cull_and_status_badges(
        self,
        painter: QPainter,
        card_rect: QRect,
        img_box: QRect,
        flag: int,
        is_hovered: bool,
        index: QModelIndex,
        *,
        suppress_rating_num: bool = False,
        full_img_box: QRect | None = None,
    ) -> None:
        if flag == -1:
            painter.fillRect(full_img_box if full_img_box is not None else img_box, QColor(15, 23, 42, 115))

        # Top-Right WLPG Flag (Pick = 1 shaded red pennant + silver pole / Reject = -1 hollow with strike / Unreviewed = 0 on hover)
        is_mosaic_layout = getattr(self, "_layout_mode", "wlpg_grid") in ("tiles", "mosaic", "masonry")
        fl_rect = self.flag_rect(card_rect, img_box)
        flag_drawn = False
        if getattr(self, "show_flag_badges", True):
            if flag == -1 or flag == 1 or is_hovered:
                flag_drawn = True
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing, True)
                if is_mosaic_layout:
                    pill_bg = QColor(15, 23, 42, 195 if flag != 0 else 135)
                    pill_bd = QColor(255, 255, 255, 65 if flag != 0 else 45)
                    painter.setBrush(pill_bg)
                    painter.setPen(QPen(pill_bd, 1.0))
                    painter.drawRoundedRect(QRectF(fl_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)
                    icon_rect = fl_rect.adjusted(2, 2, -2, -2)
                else:
                    icon_rect = fl_rect
                pole_x = icon_rect.left() + 6
                banner = QPolygonF([
                    QPointF(pole_x + 0.5, icon_rect.top() + 3.5),
                    QPointF(icon_rect.right() - 3.5, icon_rect.top() + 8.0),
                    QPointF(pole_x + 0.5, icon_rect.top() + 12.5),
                ])
                if flag == -1:
                    pole_col = QColor("#E2E8F0") if (self.dark_mode or is_mosaic_layout) else QColor("#64748B")
                    painter.setPen(QPen(pole_col, 1.6, Qt.SolidLine, Qt.RoundCap))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawLine(pole_x, icon_rect.top() + 3, pole_x, icon_rect.bottom() - 3)
                    painter.drawPolygon(banner)
                    painter.setPen(QPen(QColor("#EF4444"), 2.1, Qt.SolidLine, Qt.RoundCap))
                    painter.drawLine(icon_rect.left() + 3, icon_rect.bottom() - 3, icon_rect.right() - 3, icon_rect.top() + 3)
                elif flag == 1:
                    # Shaded WLPG pennant matching the Ribbon Flagged icon + neutral silver flagpole
                    grad = QLinearGradient(pole_x, icon_rect.top() + 3, pole_x, icon_rect.top() + 13)
                    grad.setColorAt(0.0, QColor("#F87171"))
                    grad.setColorAt(0.45, QColor("#DC2626"))
                    grad.setColorAt(1.0, QColor("#991B1B"))
                    painter.setPen(QPen(QColor("#7F1D1D"), 0.9))
                    painter.setBrush(grad)
                    painter.drawPolygon(banner)
                    pole_col = QColor("#E2E8F0") if (self.dark_mode or is_mosaic_layout) else QColor("#64748B")
                    painter.setPen(QPen(pole_col, 1.7, Qt.SolidLine, Qt.RoundCap))
                    painter.drawLine(pole_x, icon_rect.top() + 3, pole_x, icon_rect.bottom() - 3)
                else:
                    pole_col = QColor("#E2E8F0") if is_mosaic_layout else (QColor("#94A3B8") if self.dark_mode else QColor("#64748B"))
                    painter.setPen(QPen(pole_col, 1.5, Qt.SolidLine, Qt.RoundCap))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawLine(pole_x, icon_rect.top() + 3, pole_x, icon_rect.bottom() - 3)
                    painter.drawPolygon(banner)
                painter.restore()

        rec_meta = index.data(CatalogRoles.RecordRole)
        if rec_meta is None:
            return

        # Option A: Bottom-right squircle pill
        # - In Mosaic mode: Lap-style star-turns-into-heart when favourited (+ rating digit)
        # - In Standard Grid mode: Centered heart squircle (solid rose when fav, outline on hover)
        fav_enabled = bool(getattr(self, "show_favourite_badges", True))
        is_fav = bool(getattr(rec_meta, "is_favourite", 0)) if fav_enabled else False
        rating_val = 0 if suppress_rating_num else int(getattr(rec_meta, "rating", 0) or 0)
        is_mosaic = (getattr(self, "_layout_mode", "wlpg_grid") in ("tiles", "mosaic", "masonry"))
        bottom_right_pill_rect: QRect | None = None

        if is_mosaic:
            show_pill = is_fav or rating_val > 0 or (fav_enabled and is_hovered)
            if show_pill:
                has_num = rating_val > 0
                pill_w = 36 if has_num else 26
                pill_h = 26
                hr_rect = QRect(img_box.right() - pill_w - 4, img_box.bottom() - pill_h - 4, pill_w, pill_h)
                bottom_right_pill_rect = hr_rect
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing, True)
                pill_bg = QColor(15, 23, 42, 195 if (is_fav or has_num) else 135)
                pill_bd = QColor(255, 255, 255, 65 if (is_fav or has_num) else 45)
                painter.setBrush(pill_bg)
                painter.setPen(QPen(pill_bd, 1.0))
                painter.drawRoundedRect(QRectF(hr_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)

                rf = QRectF(hr_rect)
                icx = (rf.left() + 11.5) if has_num else rf.center().x()
                icy = rf.center().y()
                if is_fav or (not has_num and is_hovered):
                    r_h = 5.4
                    hpath = QPainterPath()
                    hpath.moveTo(icx, icy + 1.0 * r_h)
                    hpath.cubicTo(icx - 1.15 * r_h, icy + 0.30 * r_h, icx - 1.20 * r_h, icy - 0.72 * r_h, icx - 0.64 * r_h, icy - 0.96 * r_h)
                    hpath.cubicTo(icx - 0.28 * r_h, icy - 1.12 * r_h, icx - 0.06 * r_h, icy - 0.76 * r_h, icx, icy - 0.46 * r_h)
                    hpath.cubicTo(icx + 0.06 * r_h, icy - 0.76 * r_h, icx + 0.28 * r_h, icy - 1.12 * r_h, icx + 0.64 * r_h, icy - 0.96 * r_h)
                    hpath.cubicTo(icx + 1.20 * r_h, icy - 0.72 * r_h, icx + 1.15 * r_h, icy + 0.30 * r_h, icx, icy + 1.0 * r_h)
                    if is_fav:
                        hgrad = QLinearGradient(icx, icy - r_h, icx, icy + r_h)
                        hgrad.setColorAt(0.0, QColor("#FB7185"))
                        hgrad.setColorAt(1.0, QColor("#E11D48"))
                        painter.setPen(Qt.NoPen)
                        painter.setBrush(hgrad)
                    else:
                        painter.setPen(QPen(QColor("#E2E8F0"), 1.5))
                        painter.setBrush(Qt.NoBrush)
                    painter.drawPath(hpath)
                elif has_num:
                    poly = _UNIT_BADGE_STAR_POLY.translated(icx, icy)
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor("#FBBF24"))
                    painter.drawPolygon(poly)

                if has_num:
                    painter.setPen(QColor("#F8FAFC"))
                    painter.setFont(self._font_card_title)
                    painter.drawText(
                        QRectF(rf.left() + 19.0, rf.top(), rf.width() - 22.0, rf.height()),
                        Qt.AlignCenter,
                        str(rating_val),
                    )
                painter.restore()
        elif fav_enabled and (is_fav or is_hovered):
            hr_rect = self.heart_rect(card_rect, img_box)
            bottom_right_pill_rect = hr_rect
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            pill_bg = QColor(15, 23, 42, 190 if is_fav else 135)
            pill_bd = QColor(255, 255, 255, 65 if is_fav else 45)
            painter.setBrush(pill_bg)
            painter.setPen(QPen(pill_bd, 1.0))
            painter.drawRoundedRect(QRectF(hr_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)

            rf = QRectF(hr_rect)
            cx, cy = rf.center().x(), rf.center().y()
            r_h = 5.4
            hpath = QPainterPath()
            hpath.moveTo(cx, cy + 1.0 * r_h)
            hpath.cubicTo(cx - 1.15 * r_h, cy + 0.30 * r_h, cx - 1.20 * r_h, cy - 0.72 * r_h, cx - 0.64 * r_h, cy - 0.96 * r_h)
            hpath.cubicTo(cx - 0.28 * r_h, cy - 1.12 * r_h, cx - 0.06 * r_h, cy - 0.76 * r_h, cx, cy - 0.46 * r_h)
            hpath.cubicTo(cx + 0.06 * r_h, cy - 0.76 * r_h, cx + 0.28 * r_h, cy - 1.12 * r_h, cx + 0.64 * r_h, cy - 0.96 * r_h)
            hpath.cubicTo(cx + 1.20 * r_h, cy - 0.72 * r_h, cx + 1.15 * r_h, cy + 0.30 * r_h, cx, cy + 1.0 * r_h)
            if is_fav:
                hgrad = QLinearGradient(cx, cy - r_h, cx, cy + r_h)
                hgrad.setColorAt(0.0, QColor("#FB7185"))
                hgrad.setColorAt(1.0, QColor("#E11D48"))
                painter.setPen(Qt.NoPen)
                painter.setBrush(hgrad)
            else:
                painter.setPen(QPen(QColor("#E2E8F0"), 1.5))
                painter.setBrush(Qt.NoBrush)
            painter.drawPath(hpath)
            painter.restore()

        is_live = bool(getattr(rec_meta, "is_live_photo", 0)) and bool(
            getattr(self, "show_motion_badges", True)
        )
        is_hdr = bool(getattr(rec_meta, "is_hdr", 0)) and bool(
            getattr(self, "show_hdr_badges", False)
        )
        is_offline = bool(getattr(rec_meta, "is_offline", 0))
        stack_cnt = int(getattr(rec_meta, "stack_count", 1) or 1)
        show_grp = bool(getattr(self, "show_group_badges", True)) and stack_cnt > 1
        bottom_left_right_edge: int | None = None
        if is_live or is_hdr or is_offline or show_grp:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            group_rect: QRect | None = None
            if show_grp:
                stack_pos = int(getattr(rec_meta, "stack_pos", 0) or 0)
                is_rj = bool(getattr(rec_meta, "is_raw_jpg_stack", False))
                is_wide = bool((is_rj and stack_pos == 0) or stack_pos > 0 or stack_cnt >= 10)
                st_rect = self.stack_badge_rect(card_rect, img_box, wide=is_wide)
                group_rect = st_rect
                bottom_left_right_edge = st_rect.right()
                # Match Favourite bottom-right squircle aesthetic (frosted dark pill + subtle white rim)
                if stack_pos > 0:
                    pill_bg = QColor(14, 116, 144, 210)
                    pill_bd = QColor(125, 211, 252, 140)
                elif is_rj:
                    pill_bg = QColor(15, 23, 42, 195)
                    pill_bd = QColor(245, 158, 11, 140)
                else:
                    pill_bg = QColor(15, 23, 42, 190)
                    pill_bd = QColor(255, 255, 255, 65)
                painter.setBrush(pill_bg)
                painter.setPen(QPen(pill_bd, 1.0))
                painter.drawRoundedRect(QRectF(st_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)
                painter.setFont(self._font_stack_badge_sm if is_rj else self._font_stack_badge)
                if stack_pos > 0:
                    self._draw_vector_stack_icon(painter, st_rect.left() + 6.5, st_rect.top() + 8.0, QColor("#E0F2FE"))
                    painter.setPen(QColor("#F8FAFC"))
                    painter.drawText(
                        QRect(st_rect.left() + 19, st_rect.top(), st_rect.width() - 22, st_rect.height()),
                        Qt.AlignCenter,
                        f"{stack_pos}/{stack_cnt}",
                    )
                elif is_rj:
                    painter.setPen(QColor("#FDE68A"))
                    painter.drawText(st_rect, Qt.AlignCenter, "RAW+JPG")
                else:
                    self._draw_vector_stack_icon(painter, st_rect.left() + 7.0, st_rect.top() + 8.0, QColor("#E2E8F0"))
                    painter.setPen(QColor("#F8FAFC"))
                    painter.drawText(
                        QRect(st_rect.left() + 19, st_rect.top(), st_rect.width() - 22, st_rect.height()),
                        Qt.AlignCenter,
                        str(stack_cnt),
                    )
            painter.setFont(self._font_offline_badge)
            if is_live:
                lx = (group_rect.right() + 4) if group_rect is not None else (img_box.left() + 4)
                live_rect = QRect(lx, img_box.bottom() - 30, 26, 26)
                bottom_left_right_edge = live_rect.right()
                painter.setPen(QPen(QColor(255, 255, 255, 65), 1.0))
                painter.setBrush(QColor(15, 23, 42, 190))
                painter.drawRoundedRect(QRectF(live_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)
                self._draw_motion_photo_icon(painter, QRectF(live_rect).adjusted(3.0, 3.0, -3.0, -3.0), QColor("#F8FAFC"))
            if is_hdr:
                hx = (bottom_left_right_edge + 4) if bottom_left_right_edge is not None else (img_box.left() + 4)
                hdr_rect = QRect(hx, img_box.bottom() - 26, 30, 18)
                bottom_left_right_edge = hdr_rect.right()
                painter.setPen(QPen(QColor(255, 255, 255, 85), 1.0))
                painter.setBrush(QColor(15, 23, 42, 195))
                painter.drawRoundedRect(QRectF(hdr_rect).adjusted(0.5, 0.5, -0.5, -0.5), 5.0, 5.0)
                painter.setPen(QColor("#F8FAFC"))
                painter.drawText(hdr_rect, Qt.AlignCenter, "HDR")
            if is_offline:
                off_rect = QRect(img_box.left() + 4, img_box.top() + 24, 52, 15)
                painter.setPen(QPen(QColor("#FBBF24"), 1))
                painter.setBrush(QColor(120, 53, 15, 215))
                painter.drawRoundedRect(off_rect, 3, 3)
                painter.setPen(QColor("#FEF3C7"))
                painter.drawText(off_rect, Qt.AlignCenter, "OFFLINE")
            painter.restore()

        # Optional Bottom-Left Monochrome Tag Badges (default-off), stacking left-to-right with NO gap:
        # Order (left -> right): [Stack/Live pill if any] -> Geotagged -> Descriptive tagged -> People tagged
        tag_badge_keys: list[str] = []
        if getattr(self, "show_geotag_badges", False) and getattr(rec_meta, "has_geotag", 0):
            tag_badge_keys.append("geotag")
        if getattr(self, "show_desc_tag_badges", False) and getattr(rec_meta, "has_desc_tags", 0):
            tag_badge_keys.append("tag")
        if getattr(self, "show_people_tag_badges", False) and getattr(rec_meta, "has_people_tags", 0):
            tag_badge_keys.append("person")
        if tag_badge_keys:
            badge_sz = 26
            badge_gap = 3
            badge_top = img_box.bottom() - badge_sz - 4
            next_left = (
                (bottom_left_right_edge + 4)
                if bottom_left_right_edge is not None
                else (img_box.left() + 4)
            )
            max_right = (
                (bottom_right_pill_rect.left() - 3)
                if bottom_right_pill_rect is not None
                else (img_box.right() - 4)
            )
            stroke_col = QColor("#E2E8F0")
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            for b_key in tag_badge_keys:
                b_rect = QRect(next_left, badge_top, badge_sz, badge_sz)
                if b_rect.right() > max_right:
                    break
                painter.setBrush(QColor(15, 23, 42, 185))
                painter.setPen(QPen(QColor(255, 255, 255, 55), 1.0))
                painter.drawRoundedRect(QRectF(b_rect).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0)
                self._draw_vector_tag_badge(painter, QRectF(b_rect), b_key, stroke_col)
                next_left = b_rect.right() + badge_gap + 1
            painter.restore()

    def stars_bar_rect(self, card_rect: QRect) -> QRect:
        if getattr(self, "is_horizontal_card", False):
            thumb_side = max(70, min(int(card_rect.height() - 12), 120))
            text_left = card_rect.left() + 8 + thumb_side + 10
            y = card_rect.top() + 8
            if "filename" in self._visible_details or "all" in self._visible_details:
                y += 18
            if "date_taken" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "dimensions" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "size" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "date_modified" in self._visible_details or "all" in self._visible_details:
                y += 16
            return QRect(text_left, y, self.STAR_BAR_WIDTH, self.STAR_BAR_HEIGHT)
        x = card_rect.center().x() - (self.STAR_BAR_WIDTH // 2)
        y = card_rect.bottom() - self.STAR_BAR_HEIGHT - 3
        return QRect(x, y, self.STAR_BAR_WIDTH, self.STAR_BAR_HEIGHT)

    def caption_rect(self, card_rect: QRect, has_stars: bool = True) -> QRect:
        if getattr(self, "is_horizontal_card", False):
            thumb_side = max(70, min(int(card_rect.height() - 12), 120))
            text_left = card_rect.left() + 8 + thumb_side + 10
            text_w = max(40, card_rect.right() - text_left - 8)
            y = card_rect.top() + 8
            if "filename" in self._visible_details or "all" in self._visible_details:
                y += 18
            if "date_taken" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "dimensions" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "size" in self._visible_details or "all" in self._visible_details:
                y += 16
            if "date_modified" in self._visible_details or "all" in self._visible_details:
                y += 16
            if has_stars:
                y += 18
            return QRect(text_left, y, text_w, 16)
        y_bot = card_rect.bottom() - (self.STAR_BAR_HEIGHT + 6 if has_stars else 4)
        return QRect(card_rect.left() + 6, y_bot - 16, card_rect.width() - 12, 16)

    @classmethod
    def star_index_at(cls, stars_rect: QRect, pos: QPoint) -> int | None:
        if not stars_rect.contains(pos):
            return None
        rel_x = max(0, pos.x() - stars_rect.left())
        star_w = cls.STAR_BAR_WIDTH / 5.0
        idx = int(rel_x // star_w) + 1
        return max(1, min(5, idx))

    def sizeHint(
        self, option: QStyleOptionViewItem, index: QModelIndex
    ) -> QSize:
        if index.data(CatalogRoles.IsGroupHeaderRole):
            return QSize(option.rect.width() or 800, CatalogListModel.HEADER_HEIGHT)
        if self._layout_mode in ("mosaic", "masonry"):
            mrect: QRect | None = index.data(CatalogRoles.MosaicRectRole)
            if isinstance(mrect, QRect) and mrect.isValid():
                return mrect.size()
        return self._cell_size

    # -------------------------------------------------------------------------
    # Painting
    # -------------------------------------------------------------------------
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        if not index.isValid():
            return
        if index.data(CatalogRoles.IsHeaderSpacerRole):
            return
        if index.data(CatalogRoles.IsGroupHeaderRole):
            self._paint_group_header(painter, option, index)
            return
        self._paint_media_card(painter, option, index)

    def _paint_group_header(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        group_key = str(index.data(CatalogRoles.GroupKeyRole) or "")
        total_cnt = int(index.data(CatalogRoles.GroupCountRole) or 0)
        sel_cnt = int(index.data(CatalogRoles.GroupSelectedCountRole) or 0)
        collapsed = bool(index.data(CatalogRoles.GroupCollapsedRole))

        row_rect = option.rect

        # Crisp symmetric 90-degree chevron (identical geometry for collapsed/expanded)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        chev_col = QColor("#93C5FD") if self.dark_mode else QColor("#334155")
        pen = QPen(chev_col, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        cx = row_rect.left() + 8.5
        cy = row_rect.top() + 16.0
        if collapsed:
            pts = [QPointF(cx - 2.0, cy - 4.0), QPointF(cx + 2.0, cy), QPointF(cx - 2.0, cy + 4.0)]
        else:
            pts = [QPointF(cx - 4.0, cy - 2.0), QPointF(cx, cy + 2.0), QPointF(cx + 4.0, cy - 2.0)]
        painter.drawPolyline(pts)
        painter.restore()

        # WLPG Section Title (Segoe UI Light-style 14pt blue)
        painter.setFont(self._font_header_title)
        painter.setPen(QColor("#60A5FA") if self.dark_mode else QColor("#29588C"))
        fm_title = painter.fontMetrics()
        title_w = fm_title.horizontalAdvance(group_key) + 8
        title_rect = QRect(row_rect.left() + 18, row_rect.top() + 2, title_w, 28)
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, group_key)

        # Item & selection count subtitle
        item_word = "item" if total_cnt == 1 else "items"
        if sel_cnt > 0:
            sub_text = f"({total_cnt} {item_word}, {sel_cnt} selected)"
        else:
            sub_text = f"({total_cnt} {item_word})"

        painter.setFont(self._font_header_sub)
        painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#6D6D6D"))
        fm_sub = painter.fontMetrics()
        sub_w = fm_sub.horizontalAdvance(sub_text) + 12
        sub_rect = QRect(title_rect.right() + 4, row_rect.top() + 6, sub_w, 24)
        painter.drawText(sub_rect, Qt.AlignLeft | Qt.AlignVCenter, sub_text)

        # Subtle WLPG horizontal section divider line to the right of the subtitle
        line_x = sub_rect.right() + 8
        if line_x < row_rect.right() - 12:
            line_y = row_rect.top() + 20
            painter.setPen(QPen(QColor("#2E3440") if self.dark_mode else QColor("#E5EEF7"), 1))
            painter.drawLine(line_x, line_y, row_rect.right() - 8, line_y)

        painter.restore()

    def _resolve_pixmap(self, media_id: int | None) -> QPixmap | None:
        if media_id is None:
            return None
        mid_int = int(media_id)
        if self.face_crop_person_id is None:
            edit_pm = self._edit_preview_pixmaps.get(mid_int)
            if edit_pm is not None and not edit_pm.isNull():
                return edit_pm
            if (
                self._hover_preview_media_id is not None
                and mid_int == self._hover_preview_media_id
                and self._hover_preview_pixmap is not None
                and not self._hover_preview_pixmap.isNull()
            ):
                return self._hover_preview_pixmap
        pixmap: QPixmap | None = None
        if self.face_crop_person_id is not None:
            key = (int(media_id), int(self.face_crop_person_id))
            if key in self._face_crop_cache:
                pixmap = self._face_crop_cache[key]

            if pixmap is None and key in self._person_face_rects:
                full_pm = self.pixmap_cache.get(media_id)
                if full_pm is not None and not full_pm.isNull() and full_pm.width() > 10 and full_pm.height() > 10:
                    from src.workers.thumb_scheduler import compute_centered_face_crop_rect
                    rx, ry, rw, rh = self._person_face_rects[key]
                    cx0, cy0, cw, ch = compute_centered_face_crop_rect(full_pm.width(), full_pm.height(), rx, ry, rw, rh)
                    if cw > 10 and ch > 10:
                        crop_pm = full_pm.copy(cx0, cy0, cw, ch)
                        self._face_crop_cache[key] = crop_pm
                        pixmap = crop_pm

        if pixmap is None:
            if self.face_crop_person_id is None or (int(media_id), int(self.face_crop_person_id)) not in self._person_face_rects:
                pixmap = self.pixmap_cache.get(media_id)
        return pixmap

    def _paint_star_bar(
        self,
        painter: QPainter,
        card_rect: QRect,
        row: int,
        rating: int,
        is_hovered: bool,
        is_selected: bool,
        *,
        override_rect: QRect | None = None,
        scrim_mode: bool = False,
    ) -> None:
        stars_rect = override_rect if override_rect is not None else self.stars_bar_rect(card_rect)
        star_slot_w = stars_rect.width() / 5.0
        cy = stars_rect.center().y()
        hovered_star_num = self._hover_star if (self._hover_row == row) else 0
        if scrim_mode:
            muted_outline = QColor(255, 255, 255, 165)
            gold_fill = QColor("#FBBF24")
            gold_edge = QColor("#D97706")
        else:
            gold_fill = QColor("#F5B800")
            gold_edge = QColor("#C68B00")
            if self.dark_mode:
                muted_outline = QColor("#94A3B8") if (is_hovered or is_selected or rating > 0) else QColor("#475569")
            else:
                muted_outline = QColor("#B09B6B") if (is_hovered or is_selected or rating > 0) else QColor("#D5C9A8")

        for s_idx in range(1, 6):
            cx = stars_rect.left() + (s_idx - 0.5) * star_slot_w
            poly = _UNIT_STAR_POLY.translated(cx, cy)
            if hovered_star_num > 0:
                if s_idx <= hovered_star_num and s_idx <= rating:
                    painter.setBrush(gold_fill)
                    painter.setPen(QPen(gold_edge, 0.8))
                elif hovered_star_num < s_idx <= rating:
                    painter.setBrush(QColor(245, 184, 0, 70))
                    painter.setPen(QPen(QColor(198, 139, 0, 90), 0.8))
                elif rating < s_idx <= hovered_star_num:
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(QColor("#60A5FA" if scrim_mode else "#4A90E2"), 1.2))
                else:
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(muted_outline, 0.8))
            else:
                if s_idx <= rating:
                    painter.setBrush(gold_fill)
                    painter.setPen(QPen(gold_edge, 0.8))
                else:
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(muted_outline, 0.8))
            painter.drawPolygon(poly)

    def _paint_horizontal_media_card(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
        card_rect: QRect,
    ) -> None:
        media_id = index.data(CatalogRoles.MediaIdRole)
        rating = int(index.data(CatalogRoles.RatingRole) or 0)
        flag = int(index.data(CatalogRoles.FlagRole) or 0)
        is_video = bool(index.data(CatalogRoles.IsVideoRole))
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hovered = bool(option.state & QStyle.State_MouseOver)

        # 1. Background frame
        if is_selected:
            grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomLeft())
            if self.dark_mode:
                grad.setColorAt(0.0, QColor("#1E3A5F"))
                grad.setColorAt(1.0, QColor("#172554"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#3B82F6"), 1.2))
            else:
                grad.setColorAt(0.0, QColor("#E4F3FF"))
                grad.setColorAt(1.0, QColor("#C6E4FF"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#6CB8FF"), 1.2))
            painter.drawRoundedRect(card_rect, 3, 3)
        elif is_hovered:
            grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomLeft())
            if self.dark_mode:
                grad.setColorAt(0.0, QColor("#262B33"))
                grad.setColorAt(1.0, QColor("#1F242B"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#475569"), 1.0))
            else:
                grad.setColorAt(0.0, QColor("#F6FBFF"))
                grad.setColorAt(1.0, QColor("#E8F4FF"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#B8DCFF"), 1.0))
            painter.drawRoundedRect(card_rect, 3, 3)

        if media_id is not None and int(media_id) in self.cut_media_ids:
            painter.setOpacity(0.45)

        # 2. Thumbnail on Left
        thumb_side = max(70, min(int(card_rect.height() - 14), 120))
        img_box = QRect(
            card_rect.left() + 8,
            card_rect.top() + (card_rect.height() - thumb_side) // 2,
            thumb_side,
            thumb_side,
        )

        pixmap = self._resolve_pixmap(media_id)
        if pixmap is not None and not pixmap.isNull() and img_box.width() > 8 and img_box.height() > 8:
            scaled_sz = pixmap.size().scaled(img_box.size(), Qt.KeepAspectRatio)
            target_rect = QRect(
                img_box.center().x() - scaled_sz.width() // 2,
                img_box.center().y() - scaled_sz.height() // 2,
                scaled_sz.width(),
                scaled_sz.height(),
            )
            # Soft drop shadow
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 75 if self.dark_mode else 26))
            painter.drawRect(target_rect.adjusted(2, 2, 4, 4))
            painter.setBrush(QColor(0, 0, 0, 120 if self.dark_mode else 48))
            painter.drawRect(target_rect.adjusted(1, 1, 2, 2))

            s_key = (int(pixmap.cacheKey()), scaled_sz.width(), scaled_sz.height())
            scaled_pix = self._scaled_pixmap_cache.get(s_key)
            if scaled_pix is None:
                scaled_pix = pixmap.scaled(scaled_sz, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                self._scaled_pixmap_cache[s_key] = scaled_pix

            painter.drawPixmap(target_rect.topLeft(), scaled_pix)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#3E4656") if self.dark_mode else QColor("#B8B8B8"), 1))
            painter.drawRect(target_rect)
        else:
            painter.setBrush(QColor("#22262E") if self.dark_mode else QColor("#F4F6F9"))
            painter.setPen(QPen(QColor("#333944") if self.dark_mode else QColor("#DCE2EA"), 1))
            painter.drawRect(img_box)
            if is_video:
                painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#666666"))
                painter.drawText(img_box, Qt.AlignCenter, "🎬 VIDEO")

        # Checkbox & Flag pin on thumbnail
        if is_selected or is_hovered:
            cb_rect = self.checkbox_rect(card_rect)
            if is_selected:
                painter.setBrush(QColor("#106EBE"))
                painter.setPen(QPen(QColor("#005A9E"), 1.2))
                painter.drawRoundedRect(cb_rect, 2, 2)
                painter.setPen(QPen(QColor("#FFFFFF"), 1.8))
                painter.drawLine(cb_rect.left() + 3, cb_rect.top() + 8, cb_rect.left() + 7, cb_rect.bottom() - 3)
                painter.drawLine(cb_rect.left() + 7, cb_rect.bottom() - 3, cb_rect.right() - 3, cb_rect.top() + 4)
            else:
                painter.setBrush(QColor(35, 42, 52, 220) if self.dark_mode else QColor(255, 255, 255, 220))
                painter.setPen(QPen(QColor("#60A5FA") if self.dark_mode else QColor("#7A9CC6"), 1.1))
                painter.drawRoundedRect(cb_rect, 2, 2)

        self._paint_cull_and_status_badges(painter, card_rect, img_box, flag, is_hovered, index)
        self._paint_basket_badge(painter, card_rect, media_id, is_selected or is_hovered)

        # 3. Text details on the right
        text_left = img_box.right() + 10
        text_w = max(40, card_rect.right() - text_left - 8)
        cur_y = card_rect.top() + 8
        has_stars = ("rating" in self._visible_details or "all" in self._visible_details)
        has_caption = ("caption" in self._visible_details or "all" in self._visible_details)

        # A. Filename (highest / top)
        if "filename" in self._visible_details or "all" in self._visible_details:
            fname = str(index.data(CatalogRoles.FilenameRole) or "")
            painter.setFont(self._font_card_title)
            painter.setPen(QColor("#60A5FA") if self.dark_mode else QColor("#1E395B"))
            elided = painter.fontMetrics().elidedText(fname, Qt.ElideMiddle, text_w)
            painter.drawText(QRect(text_left, cur_y, text_w, 18), Qt.AlignLeft | Qt.AlignVCenter, elided)
            cur_y += 18

        # B. Metadata details (Date taken, Dimensions, File size, Date modified)
        if "date_taken" in self._visible_details or "all" in self._visible_details:
            dt_epoch = index.data(CatalogRoles.DateTakenRole)
            if dt_epoch:
                dt_str = _epoch_to_datetime_utc(int(dt_epoch)).strftime("%d/%m/%Y %H:%M")
                painter.setFont(self._font_meta)
                painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#555555"))
                painter.drawText(QRect(text_left, cur_y, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, dt_str)
                cur_y += 16

        if "dimensions" in self._visible_details or "all" in self._visible_details:
            dims = str(index.data(CatalogRoles.DimensionsRole) or "")
            if dims:
                painter.setFont(self._font_meta)
                painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#555555"))
                painter.drawText(QRect(text_left, cur_y, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, dims)
                cur_y += 16

        if "size" in self._visible_details or "all" in self._visible_details:
            sz_str = format_file_size(int(index.data(CatalogRoles.FileSizeRole) or 0))
            painter.setFont(self._font_meta)
            painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#555555"))
            painter.drawText(QRect(text_left, cur_y, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, sz_str)
            cur_y += 16

        if "date_modified" in self._visible_details or "all" in self._visible_details:
            mtime = index.data(CatalogRoles.DateModifiedRole)
            if mtime:
                m_str = _epoch_to_datetime_utc(int(mtime)).strftime("%d/%m/%Y %H:%M")
                painter.setFont(self._font_meta)
                painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#555555"))
                painter.drawText(QRect(text_left, cur_y, text_w, 16), Qt.AlignLeft | Qt.AlignVCenter, m_str)
                cur_y += 16

        # C. Rating (stars) (2nd lowest)
        if has_stars:
            self._paint_star_bar(painter, card_rect, index.row(), rating, is_hovered, is_selected)
            cur_y += 18

        # D. Caption (lowest / bottom)
        if has_caption:
            cap_rect = self.caption_rect(card_rect, has_stars=has_stars)
            cap_text = str(index.data(CatalogRoles.CaptionRole) or "").strip()
            painter.save()
            is_cap_hovered = (self._hover_row == index.row() and getattr(self, "_hover_caption", False))
            if cap_text:
                painter.setFont(self._font_header_sub)
                painter.setPen(QColor("#60A5FA" if self.dark_mode else "#2B74B9") if is_cap_hovered else (QColor("#E2E8F0") if self.dark_mode else QColor("#333333")))
                elided = painter.fontMetrics().elidedText(cap_text, Qt.ElideMiddle, text_w)
                painter.drawText(cap_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)
            else:
                painter.setFont(self._font_caption_italic)
                painter.setPen(QColor("#60A5FA" if self.dark_mode else "#2B74B9") if is_cap_hovered else (QColor("#6B7280") if self.dark_mode else QColor("#888888")))
                painter.drawText(cap_rect, Qt.AlignLeft | Qt.AlignVCenter, "Add caption")
            painter.restore()
            cur_y += 18

    def _paint_media_card(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        is_mosaic = (self._layout_mode in ("tiles", "mosaic", "masonry"))
        is_tiles = (self._layout_mode == "tiles")
        card_rect = option.rect if is_mosaic else option.rect.adjusted(2, 2, -2, -2)
        if self.is_horizontal_card:
            self._paint_horizontal_media_card(painter, option, index, card_rect)
            painter.restore()
            return
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hovered = bool(option.state & QStyle.State_MouseOver)

        media_id = index.data(CatalogRoles.MediaIdRole)
        rating = int(index.data(CatalogRoles.RatingRole) or 0)
        flag = int(index.data(CatalogRoles.FlagRole) or 0)
        is_video = bool(index.data(CatalogRoles.IsVideoRole))

        # 1. Card Outer Background / Aero Selection & Hover Frame
        # Per reference main_ui.png & find_ui.png: unselected cards have NO outer box border;
        # hovered cards show a faint Aero outline, and selected cards show the Aero sky-blue box.
        if is_selected and not is_mosaic:
            grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomLeft())
            if self.dark_mode:
                grad.setColorAt(0.0, QColor("#1E3A5F"))
                grad.setColorAt(1.0, QColor("#172554"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#3B82F6"), 1.2))
            else:
                grad.setColorAt(0.0, QColor("#E4F3FF"))
                grad.setColorAt(1.0, QColor("#C6E4FF"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#6CB8FF"), 1.2))
            painter.drawRoundedRect(card_rect, 3, 3)
        elif is_hovered and not is_mosaic:
            grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomLeft())
            if self.dark_mode:
                grad.setColorAt(0.0, QColor("#262B33"))
                grad.setColorAt(1.0, QColor("#1F242B"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#475569"), 1.0))
            else:
                grad.setColorAt(0.0, QColor("#F6FBFF"))
                grad.setColorAt(1.0, QColor("#E8F4FF"))
                painter.setBrush(grad)
                painter.setPen(QPen(QColor("#B8DCFF"), 1.0))
            painter.drawRoundedRect(card_rect, 3, 3)

        if media_id is not None and int(media_id) in self.cut_media_ids:
            painter.setOpacity(0.45)

        # 2. Compute Image Area vs Bottom Details/Rating Area
        has_stars = ("rating" in self._visible_details or "all" in self._visible_details)
        has_caption = ("caption" in self._visible_details or "all" in self._visible_details)
        bottom_reserve = 6
        if has_stars:
            bottom_reserve += 20
        if has_caption:
            bottom_reserve += 18

        extra_lines: list[str] = []
        if "filename" in self._visible_details or "all" in self._visible_details:
            extra_lines.append(str(index.data(CatalogRoles.FilenameRole) or ""))
        if "size" in self._visible_details or "all" in self._visible_details:
            extra_lines.append(format_file_size(int(index.data(CatalogRoles.FileSizeRole) or 0)))
        if "dimensions" in self._visible_details or "all" in self._visible_details:
            dims = str(index.data(CatalogRoles.DimensionsRole) or "")
            if dims:
                extra_lines.append(dims)
        if "date_taken" in self._visible_details or "all" in self._visible_details:
            dt_epoch = index.data(CatalogRoles.DateTakenRole)
            if dt_epoch:
                extra_lines.append(_epoch_to_datetime_utc(int(dt_epoch)).strftime("%d/%m/%Y %H:%M"))
        if "date_modified" in self._visible_details or "all" in self._visible_details:
            mtime = index.data(CatalogRoles.DateModifiedRole)
            if mtime:
                extra_lines.append(_epoch_to_datetime_utc(int(mtime)).strftime("%d/%m/%Y %H:%M"))

        bottom_reserve += len(extra_lines) * 14
        if is_mosaic:
            # Photo layouts stay full-bleed; active details render as a bottom gradient scrim overlay.
            img_box = card_rect.adjusted(1, 1, -1, -1)
        else:
            img_box = card_rect.adjusted(10, 10, -10, -bottom_reserve)

        # 3. Draw Thumbnail Pixmap (from LruCache or non-blocking prefetched face crop) with WLPG Drop Shadow
        pixmap = self._resolve_pixmap(media_id)

        # In face crops mode, if the crop is still being decoded, show a clean face placeholder
        if pixmap is None and self.face_crop_person_id is not None and img_box.width() > 8 and img_box.height() > 8:
            box_side = max(32, min(img_box.width() - 8, img_box.height() - 8, 120))
            ph_rect = QRect(
                img_box.center().x() - box_side // 2,
                img_box.bottom() - box_side - 2,
                box_side,
                box_side,
            )
            painter.setPen(QColor(70, 80, 95) if self.dark_mode else QColor(200, 215, 230))
            painter.setBrush(QColor(38, 43, 52) if self.dark_mode else QColor(240, 244, 250))
            painter.drawRoundedRect(ph_rect, 4, 4)
            # Subtle avatar silhouette
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(80, 95, 115) if self.dark_mode else QColor(190, 205, 225))
            head_r = int(box_side * 0.18)
            head_cx = ph_rect.center().x()
            head_cy = ph_rect.top() + int(box_side * 0.38)
            painter.drawEllipse(QPoint(head_cx, head_cy), head_r, head_r)
            sh_rect = QRect(head_cx - int(box_side * 0.28), head_cy + head_r + 2, int(box_side * 0.56), int(box_side * 0.38))
            painter.drawPie(sh_rect, 0, 180 * 16)
        if pixmap is not None and not pixmap.isNull() and img_box.width() > 8 and img_box.height() > 8:
            rec_meta = index.data(CatalogRoles.RecordRole)
            stack_cnt = int(getattr(rec_meta, "stack_count", 1) or 1)
            stack_pos = int(getattr(rec_meta, "stack_pos", 0) or 0)
            is_collapsed_stack = (stack_cnt > 1 and stack_pos == 0)

            if is_mosaic:
                front_box = img_box.adjusted(0, 6, -6, 0) if (is_collapsed_stack and img_box.width() > 28 and img_box.height() > 28) else img_box
                scaled_sz = pixmap.size().scaled(front_box.size(), Qt.KeepAspectRatioByExpanding)
                target_rect = front_box
            else:
                scaled_sz = pixmap.size().scaled(img_box.size(), Qt.KeepAspectRatio)
                # Align photo toward the bottom of img_box (right above the 5 stars, like WLPG!)
                target_rect = QRect(
                    img_box.center().x() - scaled_sz.width() // 2,
                    img_box.bottom() - scaled_sz.height(),
                    scaled_sz.width(),
                    scaled_sz.height(),
                )

            if not is_mosaic:
                # Multi-layer soft WLPG drop shadow behind photo
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(0, 0, 0, 75 if self.dark_mode else 26))
                painter.drawRect(target_rect.adjusted(2, 2, 4, 4))
                painter.setBrush(QColor(0, 0, 0, 120 if self.dark_mode else 48))
                painter.drawRect(target_rect.adjusted(1, 1, 2, 2))

            if is_collapsed_stack:
                # Visual 2-layer stacked-deck cards peeking behind top-right of collapsed stack head
                # Works across Tiles, Mosaic, Masonry, and Classic Grid views
                deck_fill_2 = QColor("#222938") if self.dark_mode else QColor("#DCE4EE")
                deck_pen_2 = QColor("#64748B") if self.dark_mode else QColor("#94A3B8")
                deck_fill_1 = QColor("#303A4D") if self.dark_mode else QColor("#EDF2F7")
                deck_pen_1 = QColor("#94A3B8") if self.dark_mode else QColor("#64748B")
                r2 = QRectF(img_box.adjusted(6, 0, 0, -6)) if is_mosaic else QRectF(target_rect.adjusted(6, -6, 6, -6))
                r1 = QRectF(img_box.adjusted(3, 3, -3, -3)) if is_mosaic else QRectF(target_rect.adjusted(3, -3, 3, -3))
                rad = 4.0 if is_tiles else 1.5
                painter.setPen(QPen(deck_pen_2, 1.1))
                painter.setBrush(deck_fill_2)
                painter.drawRoundedRect(r2, rad, rad)
                painter.setPen(QPen(deck_pen_1, 1.1))
                painter.setBrush(deck_fill_1)
                painter.drawRoundedRect(r1, rad, rad)

            strip_baked_video = bool(is_mosaic and is_video and pixmap.width() >= 48)
            s_key = (int(pixmap.cacheKey()), scaled_sz.width(), scaled_sz.height(), strip_baked_video)
            scaled_pix = self._scaled_pixmap_cache.get(s_key)
            if scaled_pix is None:
                src_pix = pixmap
                if strip_baked_video:
                    # Crop away the ~8.5% baked-in filmstrip rails from cached video thumbnails
                    # so mosaic view never doubles up perforations.
                    inset_x = max(2, int(round(pixmap.width() * 0.085)))
                    inner_w = pixmap.width() - (2 * inset_x)
                    if inner_w >= 16:
                        src_pix = pixmap.copy(inset_x, 0, inner_w, pixmap.height())
                        scaled_pix = src_pix.scaled(
                            target_rect.size(),
                            Qt.KeepAspectRatioByExpanding,
                            Qt.SmoothTransformation,
                        )
                    else:
                        scaled_pix = pixmap.scaled(
                            scaled_sz, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
                        )
                elif pixmap.size() == scaled_sz:
                    scaled_pix = pixmap
                else:
                    scaled_pix = pixmap.scaled(
                        scaled_sz, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
                    )
                self._scaled_pixmap_cache[s_key] = scaled_pix

            if is_mosaic:
                painter.save()
                if is_tiles:
                    clip_p = QPainterPath()
                    clip_p.addRoundedRect(QRectF(target_rect), 4.0, 4.0)
                    painter.setClipPath(clip_p)
                else:
                    painter.setClipRect(target_rect)
                src_x = max(0, (scaled_pix.width() - target_rect.width()) // 2)
                src_y = max(0, (scaled_pix.height() - target_rect.height()) // 2)
                painter.drawPixmap(
                    target_rect.topLeft(),
                    scaled_pix,
                    QRect(src_x, src_y, target_rect.width(), target_rect.height()),
                )
                if is_video and target_rect.width() >= 48 and target_rect.height() >= 36:
                    # Sleek, single-width vector filmstrip sprocket rails with rounded holes
                    strip_w = max(6, min(10, int(round(min(target_rect.width(), target_rect.height()) * 0.055))))
                    hole_w = max(3.2, strip_w * 0.48)
                    hole_h = max(3.8, hole_w * 1.18)
                    gap_y = max(3.2, hole_h * 0.72)
                    step_y = hole_h + gap_y
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(15, 18, 24, 232))
                    left_rail = QRect(target_rect.left(), target_rect.top(), strip_w, target_rect.height())
                    right_rail = QRect(target_rect.right() - strip_w + 1, target_rect.top(), strip_w, target_rect.height())
                    painter.drawRect(left_rail)
                    painter.drawRect(right_rail)
                    # Subtle inner hairline separating rail from video frame
                    painter.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
                    painter.drawLine(left_rail.right(), target_rect.top(), left_rail.right(), target_rect.bottom())
                    painter.drawLine(right_rail.left(), target_rect.top(), right_rail.left(), target_rect.bottom())
                    # Vertically centered rounded sprocket perforations
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(226, 232, 242, 215))
                    avail_h = max(0.0, target_rect.height() - 6.0)
                    n_holes = max(1, int((avail_h + gap_y) // step_y))
                    total_span = n_holes * hole_h + (n_holes - 1) * gap_y
                    start_y = target_rect.top() + (target_rect.height() - total_span) / 2.0
                    lx_h = left_rail.left() + (strip_w - hole_w) / 2.0
                    rx_h = right_rail.left() + (strip_w - hole_w) / 2.0
                    for hi in range(n_holes):
                        cy_h = start_y + hi * step_y
                        painter.drawRoundedRect(QRectF(lx_h, cy_h, hole_w, hole_h), 1.1, 1.1)
                        painter.drawRoundedRect(QRectF(rx_h, cy_h, hole_w, hole_h), 1.1, 1.1)
                painter.restore()
            else:
                painter.drawPixmap(target_rect.topLeft(), scaled_pix)

            painter.setBrush(Qt.NoBrush)
            if is_mosaic and is_selected:
                sel_col = QColor("#60A5FA") if self.dark_mode else QColor("#2563EB")
                painter.setPen(QPen(sel_col, 2.6))
                if is_tiles:
                    painter.drawRoundedRect(QRectF(target_rect).adjusted(1.0, 1.0, -1.0, -1.0), 4.0, 4.0)
                else:
                    painter.drawRect(target_rect.adjusted(1, 1, -1, -1))
            elif is_mosaic and is_hovered:
                hov_col = QColor("#94A3B8") if self.dark_mode else QColor("#60A5FA")
                painter.setPen(QPen(hov_col, 1.5))
                if is_tiles:
                    painter.drawRoundedRect(QRectF(target_rect).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)
                else:
                    painter.drawRect(target_rect)
            else:
                painter.setPen(QPen(QColor("#3E4656") if self.dark_mode else QColor("#B8B8B8"), 1))
                if is_tiles:
                    painter.drawRoundedRect(QRectF(target_rect).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)
                else:
                    painter.drawRect(target_rect)
        else:
            # Subtle placeholder while worker decodes WebP
            painter.setBrush(QColor("#22262E") if self.dark_mode else QColor("#F4F6F9"))
            painter.setPen(QPen(QColor("#333944") if self.dark_mode else QColor("#DCE2EA"), 1))
            painter.drawRect(img_box)
            if is_video:
                painter.setPen(QColor("#9CA3AF") if self.dark_mode else QColor("#666666"))
                painter.drawText(img_box, Qt.AlignCenter, "🎬 VIDEO")

        # 4. Top-Left Hover / Selected Checkbox (Matches find_ui.png)
        if is_selected or is_hovered:
            cb_rect = self.checkbox_rect(card_rect)
            if is_selected:
                painter.setBrush(QColor("#106EBE"))
                painter.setPen(QPen(QColor("#005A9E"), 1.2))
                painter.drawRoundedRect(cb_rect, 2, 2)
                painter.setPen(QPen(QColor("#FFFFFF"), 1.8))
                painter.drawLine(
                    cb_rect.left() + 3,
                    cb_rect.top() + 8,
                    cb_rect.left() + 7,
                    cb_rect.bottom() - 3,
                )
                painter.drawLine(
                    cb_rect.left() + 7,
                    cb_rect.bottom() - 3,
                    cb_rect.right() - 3,
                    cb_rect.top() + 4,
                )
            else:
                painter.setBrush(QColor(35, 42, 52, 220) if self.dark_mode else QColor(255, 255, 255, 220))
                painter.setPen(QPen(QColor("#60A5FA") if self.dark_mode else QColor("#7A9CC6"), 1.1))
                painter.drawRoundedRect(cb_rect, 2, 2)

        self._paint_basket_badge(painter, card_rect, media_id, is_selected or is_hovered)

        # 5. Top-Right Flag (Pick/Reject) + Heart (Favourite) + Live/Offline/Stack Badges
        rec_meta = index.data(CatalogRoles.RecordRole)
        if int(getattr(rec_meta, "stack_count", 1) or 1) > 1 and int(getattr(rec_meta, "stack_pos", 0) or 0) > 0:
            # Connected accent bracket bar across expanded stack members
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(56, 189, 248, 22 if self.dark_mode else 28))
            painter.drawRoundedRect(card_rect, 3, 3)
            painter.setBrush(QColor("#38BDF8" if self.dark_mode else "#0284C7"))
            painter.drawRect(QRect(card_rect.left() + 1, card_rect.top(), max(4, card_rect.width() - 2), 3))
            painter.restore()
        # 5b. Bottom gradient scrim overlay in Tiles/Mosaic/Masonry when any detail is active
        scrim = None
        if is_mosaic and self._visible_details:
            from src.ui.grid_scrim_overlay import compute_scrim_layout, paint_bottom_scrim_overlay

            scrim = compute_scrim_layout(
                img_box,
                self._visible_details,
                index,
                self.STAR_BAR_WIDTH,
                self.STAR_BAR_HEIGHT,
                is_hovered,
            )
            if scrim is not None:
                paint_bottom_scrim_overlay(
                    painter,
                    img_box,
                    scrim,
                    is_tiles=is_tiles,
                    rating=rating,
                    row=index.row(),
                    delegate=self,
                    is_hovered=is_hovered,
                    is_selected=is_selected,
                )

        if scrim is not None:
            badge_box = QRect(
                img_box.left(),
                img_box.top(),
                img_box.width(),
                max(32, scrim.badge_bottom_y - img_box.top() + 1),
            )
            self._paint_cull_and_status_badges(
                painter,
                card_rect,
                badge_box,
                flag,
                is_hovered,
                index,
                suppress_rating_num=scrim.has_stars,
                full_img_box=img_box,
            )
        else:
            self._paint_cull_and_status_badges(painter, card_rect, img_box, flag, is_hovered, index)

        if not is_mosaic:
            # 6. Extra detail lines (Filename, Size, Date, etc.)
            y_text = img_box.bottom() + 2
            if extra_lines:
                painter.setFont(self._font_detail)
                painter.setPen(QColor("#D1D5DB") if self.dark_mode else QColor("#333333"))
                fm = painter.fontMetrics()
                for line in extra_lines:
                    elided = fm.elidedText(line, Qt.ElideMiddle, card_rect.width() - 12)
                    painter.drawText(
                        QRect(card_rect.left() + 6, y_text, card_rect.width() - 12, 14),
                        Qt.AlignHCenter | Qt.AlignVCenter,
                        elided,
                    )
                    y_text += 14

            # 6b. Caption (Shown if 'caption' in visible details)
            if has_caption:
                cap_rect = self.caption_rect(card_rect, has_stars=has_stars)
                cap_text = str(index.data(CatalogRoles.CaptionRole) or "").strip()
                painter.save()
                is_cap_hovered = (self._hover_row == index.row() and getattr(self, "_hover_caption", False))
                if cap_text:
                    painter.setFont(self._font_header_sub)
                    painter.setPen(QColor("#60A5FA" if self.dark_mode else "#2B74B9") if is_cap_hovered else (QColor("#E2E8F0") if self.dark_mode else QColor("#333333")))
                    fm = painter.fontMetrics()
                    elided = fm.elidedText(cap_text, Qt.ElideMiddle, cap_rect.width())
                    painter.drawText(cap_rect, Qt.AlignCenter, elided)
                else:
                    painter.setFont(self._font_caption_italic)
                    painter.setPen(QColor("#60A5FA" if self.dark_mode else "#2B74B9") if is_cap_hovered else (QColor("#6B7280") if self.dark_mode else QColor("#888888")))
                    painter.drawText(cap_rect, Qt.AlignCenter, "Add caption")
                painter.restore()

            # 7. Interactive 5-Star Rating Bar at Bottom of Card
            if has_stars:
                self._paint_star_bar(painter, card_rect, index.row(), rating, is_hovered, is_selected)

        painter.restore()

    # -------------------------------------------------------------------------
    # Interactive Hit-Testing (Stars, Flag, Checkbox, Collapsible Group Header)
    # -------------------------------------------------------------------------
    def editorEvent(
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        if event.type() == QEvent.MouseButtonRelease and isinstance(event, QMouseEvent):
            if event.button() == Qt.LeftButton:
                pos = event.position().toPoint()

                if index.data(CatalogRoles.IsHeaderSpacerRole):
                    return False

                if index.data(CatalogRoles.IsGroupHeaderRole):
                    gkey = str(index.data(CatalogRoles.GroupKeyRole) or "")
                    if gkey:
                        self.group_header_clicked.emit(gkey)
                        return True

                media_id = index.data(CatalogRoles.MediaIdRole)
                if media_id is None:
                    return False

                is_mosaic = (self._layout_mode in ("tiles", "mosaic", "masonry"))
                card_rect = option.rect if is_mosaic else option.rect.adjusted(2, 2, -2, -2)
                scrim_obj = None
                badge_box = None
                if is_mosaic and self._visible_details:
                    from src.ui.grid_scrim_overlay import compute_scrim_layout

                    img_box_hit = card_rect.adjusted(1, 1, -1, -1)
                    scrim_obj = compute_scrim_layout(
                        img_box_hit,
                        self._visible_details,
                        index,
                        self.STAR_BAR_WIDTH,
                        self.STAR_BAR_HEIGHT,
                        bool(option.state & QStyle.State_MouseOver),
                    )
                    if scrim_obj is not None:
                        badge_box = QRect(
                            img_box_hit.left(),
                            img_box_hit.top(),
                            img_box_hit.width(),
                            max(32, scrim_obj.badge_bottom_y - img_box_hit.top() + 1),
                        )

                # 1. Check top-left checkbox hit
                if self.checkbox_rect(card_rect).contains(pos):
                    is_sel = bool(option.state & QStyle.State_Selected)
                    self.checkbox_toggled.emit(int(media_id), not is_sel)
                    return True

                # 1b. Check bottom-right photo-corner heart (favourite) pill hit
                if self.heart_rect(card_rect, badge_box).contains(pos):
                    rec_fav = index.data(CatalogRoles.RecordRole)
                    cur_fav = bool(getattr(rec_fav, "is_favourite", 0)) if rec_fav is not None else False
                    self.favourite_toggled.emit(int(media_id), not cur_fav)
                    return True

                # 2. Check top-right flag pin hit (cycles: Unreviewed 0 -> Pick 1 -> Reject -1 -> Unreviewed 0)
                if getattr(self, "show_flag_badges", True) and self.flag_rect(card_rect, badge_box).contains(pos):
                    curr_flag = int(index.data(CatalogRoles.FlagRole) or 0)
                    new_flag = 1 if curr_flag == 0 else (-1 if curr_flag == 1 else 0)
                    self.flag_toggled.emit(int(media_id), new_flag)
                    return True

                # 2b. Check bottom-left photo group badge hit
                rec_meta = index.data(CatalogRoles.RecordRole)
                if (
                    getattr(self, "show_group_badges", True)
                    and rec_meta is not None
                    and int(getattr(rec_meta, "stack_count", 1) or 1) > 1
                ):
                    st_pos = int(getattr(rec_meta, "stack_pos", 0) or 0)
                    is_wide = bool(
                        (getattr(rec_meta, "is_raw_jpg_stack", False) and st_pos == 0)
                        or st_pos > 0
                        or int(getattr(rec_meta, "stack_count", 1) or 1) >= 10
                    )
                    if self.stack_badge_rect(card_rect, badge_box, wide=is_wide).contains(pos):
                        self.stack_badge_clicked.emit(int(media_id))
                        return True

                # 3. Check 5-star rating bar hit (Grid below-photo bar OR photo-layout bottom scrim bar)
                if "rating" in self._visible_details or "all" in self._visible_details:
                    stars_rect = (
                        scrim_obj.star_rect
                        if (is_mosaic and scrim_obj is not None and scrim_obj.has_stars)
                        else (None if is_mosaic else self.stars_bar_rect(card_rect))
                    )
                    star_hit = self.star_index_at(stars_rect, pos) if stars_rect is not None else None
                    if star_hit is not None:
                        curr_rating = int(index.data(CatalogRoles.RatingRole) or 0)
                        new_rating = 0 if curr_rating == star_hit else star_hit
                        self.rating_clicked.emit(int(media_id), new_rating)
                        return True

        return super().editorEvent(event, model, option, index)


class EmptyStateWidget(QWidget):
    """
    Empty state overlay for the media grid:
    - Displayed centered in the grid viewport when no items match the query.
    - If restricted to a folder or scoped filter, provides a clickable 'Try searching all photos and videos' link.
    """
    search_all_clicked = Signal()
    add_folder_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignCenter)

        link_css = """
            QPushButton {
                color: #0066CC;
                font-family: 'Segoe UI', sans-serif;
                font-size: 11pt;
                border: none;
                background: transparent;
                padding: 0;
            }
            QPushButton:hover {
                color: #004499;
                text-decoration: underline;
            }
        """

        self.btn_try_all = QPushButton("Try searching all photos and videos", self)
        self.btn_try_all.setFocusPolicy(Qt.NoFocus)
        self.btn_try_all.setCursor(Qt.PointingHandCursor)
        self.btn_try_all.setStyleSheet(link_css)
        self.btn_try_all.clicked.connect(self._on_try_all_clicked)
        layout.addWidget(self.btn_try_all, 0, Qt.AlignCenter)

        self.btn_add_folder = QPushButton("Add a folder to your library...", self)
        self.btn_add_folder.setCursor(Qt.PointingHandCursor)
        self.btn_add_folder.setStyleSheet(link_css)
        self.btn_add_folder.clicked.connect(self.add_folder_clicked.emit)
        self.btn_add_folder.hide()
        layout.addWidget(self.btn_add_folder, 0, Qt.AlignCenter)

        self._searching: bool = False
        self._searching_message: str = "Searching…"
        self._theme_name: str = "wlpg_aero"
        self.lbl_message = QLabel("No items match your current search.", self)
        self.lbl_message.setAlignment(Qt.AlignCenter)
        self.lbl_message.setWordWrap(True)
        layout.addWidget(self.lbl_message, 0)
        self.apply_theme_mode(self._theme_name)
        self.adjustSize()
        self.hide()

    def _on_try_all_clicked(self) -> None:
        QToolTip.hideText()
        self.search_all_clicked.emit()

    def apply_theme_mode(self, theme_name: str) -> None:
        """Style empty-state text and action links using ThemeTokens."""
        tok = get_theme_tokens(theme_name)
        self._theme_name = tok.name
        link_col = "#60A5FA" if tok.is_dark else tok.accent
        hover_col = "#93C5FD" if tok.is_dark else tok.accent_hover
        msg_col = tok.text_secondary
        css = f"""
            QPushButton {{
                color: {link_col};
                font-family: 'Segoe UI', sans-serif;
                font-size: 11pt;
                border: none;
                background: transparent;
                padding: 0;
            }}
            QPushButton:hover {{
                color: {hover_col};
                text-decoration: underline;
            }}
        """
        self.btn_try_all.setStyleSheet(css)
        self.btn_add_folder.setStyleSheet(css)
        self.lbl_message.setStyleSheet(
            f"color: {msg_col}; font-family: 'Segoe UI', sans-serif; font-size: 9.5pt; border: none; background: transparent;"
        )

    def set_dark_mode(self, is_dark: bool) -> None:
        self.apply_theme_mode("dark" if is_dark else "wlpg_aero")

    def set_searching(self, active: bool, message: str = "Searching…") -> None:
        """Toggle the muted searching message while async or semantic search is active."""
        self._searching = bool(active)
        self._searching_message = str(message or "Searching…")
        if self._searching:
            self.btn_add_folder.hide()
            self.btn_try_all.hide()
            self.lbl_message.setText(self._searching_message)
            self.adjustSize()

    def set_state(
        self,
        is_empty: bool,
        is_search: bool,
        is_scoped: bool,
        is_library_empty: bool = False,
    ) -> None:
        if not is_empty:
            self.hide()
            return

        if self._searching:
            self.btn_add_folder.hide()
            self.btn_try_all.hide()
            self.lbl_message.setText(self._searching_message)
            self.adjustSize()
            if self.parentWidget() is None:
                self.show()
                self.raise_()
            return

        if is_library_empty:
            self.btn_try_all.hide()
            self.btn_add_folder.show()
            self.lbl_message.setText("No photos or videos in your gallery yet.")
        elif is_search and is_scoped:
            self.btn_add_folder.hide()
            self.btn_try_all.show()
            self.lbl_message.setText("No items match your current search.")
        elif is_search and not is_scoped:
            self.btn_add_folder.hide()
            self.btn_try_all.hide()
            self.lbl_message.setText(
                "Sorry, no items matched your search\nTry removing filters to expand your search."
            )
        else:
            self.btn_add_folder.hide()
            self.btn_try_all.hide()
            self.lbl_message.setText("There are no pictures or videos in this view.")

        self.adjustSize()
        if self.parentWidget() is None:
            self.show()
            self.raise_()


class _ScrollGroupIndicator(QFrame):
    """
    Floating indicator showing current group name and topmost visible item date/time,
    replicating the Windows Live Photo Gallery scroll position tooltip badge.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ScrollGroupIndicator")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)

        layout = QGridLayout(self)
        layout.setContentsMargins(10, 6, 12, 6)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(2)

        self.lbl_grp_hdr = QLabel("Group:", self)
        self.lbl_grp_hdr.setObjectName("ScrollHeaderLabel")
        self.lbl_item_hdr = QLabel("Item:", self)
        self.lbl_item_hdr.setObjectName("ScrollHeaderLabel")

        self.lbl_group_val = QLabel("", self)
        self.lbl_group_val.setObjectName("ScrollValLabel")
        self.lbl_item_val = QLabel("", self)
        self.lbl_item_val.setObjectName("ScrollValLabel")

        layout.addWidget(self.lbl_grp_hdr, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.lbl_group_val, 0, 1, Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.lbl_item_hdr, 1, 0, Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.lbl_item_val, 1, 1, Qt.AlignLeft | Qt.AlignVCenter)

        self._dark_mode = False
        self._apply_theme()

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(8)
        shadow.setOffset(1, 2)
        shadow.setColor(QColor(0, 0, 0, 70))
        self.setGraphicsEffect(shadow)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._dark_mode = bool(is_dark)
        self._apply_theme()

    def _apply_theme(self) -> None:
        tok = get_theme_tokens(is_dark=self._dark_mode)
        self.setStyleSheet(f"""
            QFrame#ScrollGroupIndicator {{
                background-color: {tok.bg_elevated};
                border: 1px solid {tok.border_subtle};
                border-radius: {tok.radius_sm}px;
            }}
            QLabel#ScrollHeaderLabel {{
                font-family: 'Segoe UI', sans-serif;
                font-size: 9pt;
                color: {tok.text_secondary};
            }}
            QLabel#ScrollValLabel {{
                font-family: 'Segoe UI', sans-serif;
                font-size: 9pt;
                color: {tok.text_primary};
            }}
        """)

    def set_info(self, group_name: str, item_str: str) -> None:
        self.lbl_group_val.setText(group_name)
        if item_str:
            self.lbl_item_val.setText(item_str)
            self.lbl_item_hdr.setVisible(True)
            self.lbl_item_val.setVisible(True)
        else:
            self.lbl_item_hdr.setVisible(False)
            self.lbl_item_val.setVisible(False)
        self.adjustSize()


class ThumbnailGridView(QListView):
    """
    Virtualized 2D Canvas View backed by CatalogListModel's O(G) geometry engine.
    Guarantees 38px full-width collapsible group headers and exact column-0 alignment
    for both WLPG Classic Grid ('wlpg_grid') and Tessellated Mosaic ('mosaic').
    """

    viewport_range_changed = Signal(list)         # list[int] of visible + buffer media_ids
    selection_ids_changed = Signal(list, int)     # selected_media_ids, lead_media_id (-1 if none)
    media_activated = Signal(int)                 # media_id on double-click or Enter
    compare_requested = Signal(list)              # list[int] selected media_ids on 'C' or context menu
    find_similar_requested = Signal(int)          # media_id for Spatial Haar Find Similar
    doc_override_requested = Signal(list, object) # (media_ids, override: None | 0 | 1 | 2)
    stack_toggle_requested = Signal(int)          # head_id to expand/collapse stack
    favourite_toggled = Signal(int, bool)         # media_id, is_favourite
    try_search_all_requested = Signal()
    add_folder_requested = Signal()           # user clicked 'Try searching all photos and videos'
    thumbnail_size_changed = Signal(int)          # emitted when thumbnail size changes (e.g. Ctrl+wheel)
    group_index_toggled = Signal(bool)            # emitted when Show group index is toggled
    _active_drag_button: Qt.MouseButton = Qt.LeftButton

    def __init__(
        self,
        model: CatalogListModel | None = None,
        delegate: MediaCardDelegate | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._thumb_size = 150
        self._cell_padding = 14
        self._grid_spacing = 8
        self._hover_vrow: int = -1
        self._rubber_band_origin: QPoint | None = None
        self._rubber_band_current: QPoint | None = None
        self._drag_start_pos: QPoint | None = None
        self._drag_button: Qt.MouseButton = Qt.LeftButton
        self._last_drag_end_time: float = 0.0
        self._pending_single_select: QModelIndex | None = None
        self._press_index: QModelIndex = QModelIndex()
        self.scope_bar: SearchScopeBar | None = None
        self.empty_state_overlay = EmptyStateWidget(self.viewport())
        self.empty_state_overlay.search_all_clicked.connect(self.try_search_all_requested.emit)
        self.empty_state_overlay.add_folder_clicked.connect(self.add_folder_requested.emit)

        self._scroll_indicator = _ScrollGroupIndicator(self.viewport())
        self._scroll_indicator.hide()
        self._scroll_indicator_timer = QTimer(self)
        self._scroll_indicator_timer.setSingleShot(True)
        self._scroll_indicator_timer.setInterval(1200)
        self._scroll_indicator_timer.timeout.connect(self._scroll_indicator.hide)

        self._group_index_enabled: bool = bool(
            QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("ui/show_group_index", True, type=bool)
        )
        self._scrubber_rail = GroupScrubberRail(self)
        self._scrubber_rail.hide()
        self._scrubber_rail.jump_to_group_requested.connect(self._on_scrubber_jump_requested)
        self._scrubber_rail.scrub_state_changed.connect(self._on_scrubber_state_changed)
        self._scrubber_rail.context_menu_requested.connect(self._show_background_context_menu)

        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QListView.NoFrame)
        self.setUniformItemSizes(True)

        self._last_repaint_mono: float = 0.0
        self._repaint_coalesce_timer = QTimer(self)
        self._repaint_coalesce_timer.setSingleShot(True)
        self._repaint_coalesce_timer.setInterval(16)
        self._repaint_coalesce_timer.timeout.connect(self._flush_coalesced_repaint)

        self._scroll_debounce = QTimer(self)
        self._scroll_debounce.setSingleShot(True)
        self._scroll_debounce.setInterval(45)
        self._scroll_debounce.timeout.connect(self._emit_visible_range)

        self.verticalScrollBar().valueChanged.connect(self._on_scroll_value_changed)

        if model is not None:
            if delegate is None:
                delegate = MediaCardDelegate(model.pixmap_cache, self)
            self._bind_model_and_delegate(model, delegate)
        else:
            self.catalog_model = None  # type: ignore[assignment]
            self.card_delegate = None  # type: ignore[assignment]

    def set_catalog_model(self, model: CatalogListModel) -> None:
        """Convenience binder when ThumbnailGridView is constructed before CatalogListModel."""
        delegate = MediaCardDelegate(model.pixmap_cache, self)
        self._bind_model_and_delegate(model, delegate)

    def _bind_model_and_delegate(
        self, model: CatalogListModel, delegate: MediaCardDelegate
    ) -> None:
        if model.parent() is None:
            model.setParent(self)
        if delegate.parent() is None:
            delegate.setParent(self)
        self.catalog_model = model
        self.card_delegate = delegate

        self.setModel(model)
        self.setItemDelegate(delegate)

        self.card_delegate.group_header_clicked.connect(
            self.catalog_model.toggle_group_collapsed
        )
        self.card_delegate.stack_badge_clicked.connect(self.stack_toggle_requested.emit)
        self.card_delegate.favourite_toggled.connect(self.favourite_toggled.emit)
        self.card_delegate.checkbox_toggled.connect(self.on_card_checkbox_toggled)
        self.catalog_model.modelReset.connect(self._on_model_reset)
        self.catalog_model.view_repaint_requested.connect(self._on_view_repaint_requested)
        self.catalog_model.dataChanged.connect(lambda *_: self.schedule_viewport_update())

        if self.selectionModel() is not None:
            self.selectionModel().selectionChanged.connect(self._on_selection_changed)
            self.selectionModel().currentChanged.connect(self._on_current_changed)

        self._sync_metrics_and_scrollbar()

        from src.ui.hover_preview_controller import HoverPreviewController

        self._hover_folder_map: dict[int, str] = {}
        self.hover_preview_controller = HoverPreviewController(self)
        self.hover_preview_controller.frame_ready.connect(self._on_hover_preview_frame)

    def _resolve_hover_file_path(self, rec: Any) -> Path | None:
        fp = getattr(rec, "file_path", None)
        if fp:
            return Path(str(fp))
        fdir = getattr(rec, "folder_path", None)
        fname = getattr(rec, "filename", None)
        if fdir and fname:
            return Path(str(fdir)) / str(fname)
        fid = getattr(rec, "folder_id", None)
        if fid is not None and fname:
            fdir = self._hover_folder_map.get(int(fid))
            if not fdir:
                repo = getattr(self, "catalog_repo", None) or getattr(self.window(), "catalog_repo", None)
                if repo is not None:
                    try:
                        self._hover_folder_map = {int(f["id"]): str(f["path"]) for f in repo.get_folders()}
                        fdir = self._hover_folder_map.get(int(fid))
                    except Exception:
                        pass
            if fdir:
                return Path(fdir) / str(fname)
        return None

    def _on_hover_preview_frame(self, row: int, media_id: int, pixmap: Any, progress: float) -> None:
        if self.card_delegate is None:
            return
        if pixmap is None:
            self.card_delegate._hover_preview_media_id = None
            self.card_delegate._hover_preview_pixmap = None
            self.card_delegate._hover_preview_progress = -1.0
        else:
            self.card_delegate._hover_preview_media_id = int(media_id)
            self.card_delegate._hover_preview_pixmap = pixmap
            self.card_delegate._hover_preview_progress = float(progress)
        if row >= 0 and self.catalog_model is not None:
            idx = self.catalog_model.index(row, 0)
            if idx.isValid():
                vr = self.visualRect(idx)
                if vr.isValid():
                    self.viewport().update(vr)
                    return
        self.viewport().update()

    def _on_view_repaint_requested(self, _media_id: int = -1) -> None:
        self.schedule_viewport_update()

    def schedule_viewport_update(self) -> None:
        now = time.perf_counter()
        if (now - self._last_repaint_mono) >= 0.015:
            self._last_repaint_mono = now
            self.viewport().update()
        elif not self._repaint_coalesce_timer.isActive():
            self._repaint_coalesce_timer.start()

    def _flush_coalesced_repaint(self) -> None:
        self._last_repaint_mono = time.perf_counter()
        self.viewport().update()

    def doItemsLayout(self) -> None:
        # Prevent QListView's C++ O(N) layout engine from iterating 500k rows on modelReset
        self._update_scrollbar_range()

    def dataChanged(
        self,
        topLeft: QModelIndex,
        bottomRight: QModelIndex,
        roles: Sequence[int] = (),
    ) -> None:
        # Prevent QListView's C++ O(N) layout engine from iterating 500k rows on dataChanged
        self.schedule_viewport_update()

    def _cell_dimensions(self) -> tuple[int, int]:
        if self.card_delegate and self.card_delegate._layout_mode == "tiles":
            side = max(72, int(self._thumb_size))
            return side, side
        if self.card_delegate and self.card_delegate.is_horizontal_card:
            thumb_side = max(70, min(self._thumb_size, 115))
            cell_w = max(280, thumb_side + 220 + (self._cell_padding * 2))
            under_keys = {"rating", "caption", "filename", "size", "dimensions", "date_taken", "date_modified"}
            active_count = len(under_keys if "all" in self.card_delegate._visible_details else (self.card_delegate._visible_details & under_keys))
            text_h = 16 + active_count * 18
            cell_h = max(thumb_side + 18 + (self._cell_padding * 2), text_h + 16)
            return cell_w, cell_h

        bottom_reserve = 6
        if self.card_delegate:
            if "rating" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details:
                bottom_reserve += 20
            if "caption" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details:
                bottom_reserve += 18
            extra_count = len(self.card_delegate._visible_details - {"rating", "caption", "flag", "all"})
            bottom_reserve += extra_count * 14
        cell_w = self._thumb_size + (self._cell_padding * 2)
        cell_h = self._thumb_size + (self._cell_padding * 2) + bottom_reserve
        return cell_w, cell_h

    def _sync_metrics_and_scrollbar(self) -> None:
        if self.catalog_model is None or self.card_delegate is None:
            return
        if getattr(self, "_in_sync_metrics", False):
            return
        self._in_sync_metrics = True
        try:
            # Update top bars and scrubber rail margins first so set_grid_metrics() sees the final viewport width.
            self._update_top_bars_geometry()
            self._sync_scrubber_rail()
            cell_w, cell_h = self._cell_dimensions()
            self.card_delegate.set_cell_size(QSize(cell_w, cell_h))
            vw = max(240, self.viewport().width())
            is_tiles = (self.card_delegate._layout_mode == "tiles")
            uniform_rows = bool(
                is_tiles
                or self.card_delegate.is_horizontal_card
                or self.card_delegate.face_crop_person_id is not None
            )
            chrome_h = (
                0
                if is_tiles
                else (
                    None
                    if uniform_rows
                    else max(0, cell_h - self._thumb_size - (self._cell_padding * 2) + 14)
                )
            )
            self.catalog_model.set_grid_metrics(
                viewport_width=vw,
                cell_width=cell_w,
                cell_height=cell_h,
                spacing=self._grid_spacing,
                chrome_height=chrome_h,
                uniform_row_heights=uniform_rows,
            )
            self._update_scrollbar_range()
            self._sync_scrubber_rail()
            self.viewport().update()
        finally:
            self._in_sync_metrics = False

    def _update_scrollbar_range(self) -> None:
        if self.catalog_model is None:
            return
        total_h = self.catalog_model.total_content_height
        vp_h = max(1, self.viewport().height())
        sb = self.verticalScrollBar()
        sb.setPageStep(vp_h)
        sb.setSingleStep(max(24, self._thumb_size // 3))
        max_scroll = max(0, total_h - vp_h)
        sb.setRange(0, max_scroll)
        should_show = max_scroll > 0
        if not sb.isHidden() != should_show:
            sb.setVisible(should_show)

    def set_search_scope_bar(self, bar: Any) -> None:
        """Embeds the SearchScopeBar at the top of the grid view between the docks."""
        self.scope_bar = bar
        bar.setParent(self)
        bar.installEventFilter(self)
        self._update_top_bars_geometry()

    def set_query_interpretation_bar(self, bar: Any) -> None:
        """Embeds the ephemeral QueryInterpretationBar directly below SearchScopeBar."""
        self.query_interp_bar = bar
        bar.setParent(self)
        bar.installEventFilter(self)
        self._update_top_bars_geometry()

    def set_person_header_bar(self, bar: Any) -> None:
        """Embeds the PersonHeaderBar at the top of the grid view when viewing a person."""
        self.person_header_bar = bar
        bar.setParent(self)
        bar.installEventFilter(self)
        if hasattr(bar, "geometry_changed"):
            bar.geometry_changed.connect(self._update_top_bars_geometry)
            bar.geometry_changed.connect(self._sync_metrics_and_scrollbar)
            bar.geometry_changed.connect(self._scroll_debounce.start)
        self._update_top_bars_geometry()

    def set_person_header(self, person_id: int | None) -> None:
        if getattr(self, "person_header_bar", None) is not None:
            if person_id is not None:
                self.person_header_bar.load_person(person_id)
            else:
                self.person_header_bar.hide()
            self._update_top_bars_geometry()

    def _update_top_bars_geometry(self) -> None:
        # Re-entrancy guard: setViewportMargins()/setGeometry() resize the viewport, which
        # re-enters resizeEvent() -> here again (RecursionError seen in crash.log).
        if getattr(self, "_in_top_bars_update", False):
            return
        self._in_top_bars_update = True
        try:
            self._update_top_bars_geometry_impl()
        finally:
            self._in_top_bars_update = False

    def _update_top_bars_geometry_impl(self) -> None:
        sb = self.verticalScrollBar()
        sb_w = sb.width() if (sb and sb.isVisible()) else 0
        rail_w = RAIL_WIDTH if (getattr(self, "_scrubber_rail", None) is not None and self._scrubber_rail.isVisible()) else 0
        pad_left = 12
        pad_top = 8
        pad_right = 16 + sb_w + rail_w
        avail_w = max(200, self.width() - pad_left - pad_right)

        current_y = pad_top
        header_visible = getattr(self, "person_header_bar", None) is not None and self.person_header_bar.isVisible()
        if header_visible:
            header_h = self.person_header_bar.sizeHint().height()
            self.person_header_bar.setGeometry(pad_left, current_y, avail_w, header_h)
            self.person_header_bar.raise_()
            current_y += header_h + 8

        scope_visible = getattr(self, "scope_bar", None) is not None and self.scope_bar.isVisible()
        if scope_visible:
            card_h = max(34, int(self.scope_bar.sizeHint().height()))
            self.scope_bar.setGeometry(pad_left, current_y, avail_w, card_h)
            self.scope_bar.raise_()
            current_y += card_h + 6

        q_bar = getattr(self, "query_interp_bar", None)
        interp_visible = q_bar is not None and q_bar.parentWidget() is self and q_bar.isVisible()
        if interp_visible:
            interp_h = q_bar.sizeHint().height() or 32
            q_bar.setGeometry(pad_left, current_y, avail_w, interp_h)
            q_bar.raise_()
            current_y += interp_h + 6

        total_h = current_y if (header_visible or scope_visible or interp_visible) else 0
        if (total_h, rail_w) != getattr(self, "_last_margins_state", None):
            self._last_margins_state = (total_h, rail_w)
            self.setViewportMargins(0, total_h, rail_w, 0)

    _update_scope_bar_geometry = _update_top_bars_geometry

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched in (
            getattr(self, "scope_bar", None),
            getattr(self, "query_interp_bar", None),
            getattr(self, "person_header_bar", None),
        ):
            if event.type() in (QEvent.Show, QEvent.Hide, QEvent.Resize):
                self._update_top_bars_geometry()
                self._sync_metrics_and_scrollbar()
        return super().eventFilter(watched, event)

    def updateGeometries(self) -> None:
        # Prevent QListView's internal layout engine from overwriting our custom 2D scrollbar range
        self._update_scrollbar_range()
        top_y = self.viewportMargins().top()
        sb = self.verticalScrollBar()
        if sb is not None:
            sb_w = sb.sizeHint().width() or sb.width() or 14
            avail_h = max(0, self.height() - top_y)
            p = sb.parentWidget()
            if p is not None and p is not self:
                p.setGeometry(self.width() - sb_w, top_y, sb_w, avail_h)
                sb.setGeometry(0, 0, sb_w, avail_h)
                p.raise_()
            else:
                sb.setGeometry(self.width() - sb_w, top_y, sb_w, avail_h)
            sb.raise_()
        self._sync_scrubber_rail()

    def is_group_index_enabled(self) -> bool:
        return bool(getattr(self, "_group_index_enabled", True))

    def set_group_index_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        changed = val != getattr(self, "_group_index_enabled", True)
        self._group_index_enabled = val
        QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").setValue("ui/show_group_index", val)
        self._sync_scrubber_rail()
        self._sync_metrics_and_scrollbar()
        if changed:
            self.group_index_toggled.emit(val)

    def _sync_scrubber_rail(self) -> None:
        rail = getattr(self, "_scrubber_rail", None)
        if rail is None:
            return
        if self.catalog_model is None:
            rail.set_groups([], 0, 0, "none", self._group_index_enabled)
            self._update_top_bars_geometry()
            return
        sb = self.verticalScrollBar()
        max_scroll = max(0, sb.maximum() - sb.minimum()) if sb is not None else 0
        sb_needed = bool(sb is not None and (sb.isVisible() or max_scroll > 0))
        sb_w = (sb.sizeHint().width() or sb.width() or 14) if sb_needed else 0
        top_y = self.viewportMargins().top()
        avail_h = max(0, self.height() - top_y)
        rail.setGeometry(max(0, self.width() - sb_w - RAIL_WIDTH), top_y, RAIL_WIDTH, avail_h)

        raw_groups = getattr(self.catalog_model, "_groups", None) or []
        sc_groups = [
            ScrubberGroup(i, str(g.group_key or ""), int(g.y_header), int(g.y_end), int(g.photo_count or g.record_count))
            for i, g in enumerate(raw_groups)
        ]
        group_mode = str(getattr(self.window(), "_group_by", "month") or "month")
        vis = rail.set_groups(
            sc_groups,
            int(getattr(self.catalog_model, "total_content_height", 0) or 0),
            max_scroll,
            group_mode,
            self._group_index_enabled,
        )
        if vis:
            rail.raise_()
            if sb is not None:
                rail.set_scroll_y(sb.value())
        self._update_top_bars_geometry()

    def _on_scrubber_jump_requested(self, _group_index: int, y_offset: int) -> None:
        sb = self.verticalScrollBar()
        if sb is not None:
            sb.setValue(max(sb.minimum(), min(sb.maximum(), int(y_offset))))

    def _on_scrubber_state_changed(self, active: bool) -> None:
        if active and hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
            self._scroll_indicator.hide()

    def _on_scroll_value_changed(self, val: int) -> None:
        if hasattr(self, "hover_preview_controller"):
            self.hover_preview_controller.clear()
        if getattr(self, "_scrubber_rail", None) is not None and self._scrubber_rail.isVisible():
            self._scrubber_rail.set_scroll_y(val)
        self.viewport().update()
        self._scroll_debounce.start()
        self._update_scroll_indicator()

    def set_scroll_y_silent(self, value: int) -> None:
        """Scrolls vertically without flashing the floating group/item scroll indicator."""
        sb = self.verticalScrollBar()
        if sb is None:
            return
        old_guard = bool(getattr(self, "_suppress_scroll_indicator", False))
        self._suppress_scroll_indicator = True
        try:
            sb.setValue(max(sb.minimum(), min(sb.maximum(), int(value))))
        finally:
            self._suppress_scroll_indicator = old_guard

    def _update_scroll_indicator(self) -> None:
        if getattr(self, "_suppress_scroll_indicator", False):
            if hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
                self._scroll_indicator.hide()
            return
        if getattr(self, "_scrubber_rail", None) is not None and self._scrubber_rail.is_scrubbing_or_hovering():
            if hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
                self._scroll_indicator.hide()
            return
        if self.catalog_model is None or self.catalog_model.rowCount() == 0:
            if hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
                self._scroll_indicator.hide()
            return

        sb = self.verticalScrollBar()
        if sb is None or not sb.isVisible() or sb.maximum() <= sb.minimum():
            if hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
                self._scroll_indicator.hide()
            return

        scroll_y = sb.value()
        group_title, item_info = self.catalog_model.get_scroll_indicator_info(scroll_y)
        if not group_title:
            if hasattr(self, "_scroll_indicator") and self._scroll_indicator.isVisible():
                self._scroll_indicator.hide()
            return

        self._scroll_indicator.set_info(group_title, item_info)
        ind_w = self._scroll_indicator.width()
        ind_h = self._scroll_indicator.height()
        ind_x = max(4, self.viewport().width() - ind_w - 4)

        opt = QStyleOptionSlider()
        sb.initStyleOption(opt)
        thumb_rect = sb.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, sb)
        if thumb_rect.isValid() and thumb_rect.height() > 0:
            thumb_pt = sb.mapToGlobal(thumb_rect.center())
            vp_pt = self.viewport().mapFromGlobal(thumb_pt)
            thumb_y = vp_pt.y()
        else:
            span = max(1, sb.maximum() - sb.minimum())
            ratio = (scroll_y - sb.minimum()) / span
            thumb_y = int(ratio * (self.viewport().height() - 40)) + 20

        ind_y = max(4, min(thumb_y - ind_h // 2, self.viewport().height() - ind_h - 4))
        self._scroll_indicator.move(ind_x, ind_y)
        self._scroll_indicator.show()
        self._scroll_indicator.raise_()
        self._scroll_indicator_timer.start(1200)

    def capture_top_visible_anchor(self) -> tuple[int | None, int | None]:
        """Captures the first visible media item and its viewport-relative Y offset."""
        if self.catalog_model is None:
            return None, None
        vis = self.visible_media_ids(buffer_rows=0)
        if not vis:
            return None, None
        sb = self.verticalScrollBar()
        scroll_y = int(sb.value()) if sb is not None else 0
        anchor_mid = int(vis[0])
        idx = self.catalog_model.index_for_media_id(anchor_mid)
        if idx.isValid():
            rect = self.catalog_model.item_rect(idx.row())
            if rect.isValid():
                return anchor_mid, int(rect.top() - scroll_y)
        return anchor_mid, None

    def _capture_viewport_anchor(self) -> tuple[int | None, int | None]:
        """Captures the currently focused/selected or top-visible media ID and its viewport Y."""
        if self.catalog_model is None:
            return None, None
        anchor_mid: int | None = None
        anchor_rel_y: int | None = None
        sb = self.verticalScrollBar()
        old_scroll_y = sb.value() if sb is not None else 0
        sel_ids = self.selected_media_ids()
        if sel_ids:
            lead = self.lead_selected_media_id()
            anchor_mid = int(lead) if lead is not None and lead >= 0 else int(sel_ids[0])
        else:
            vis = self.visible_media_ids(buffer_rows=0)
            if vis:
                anchor_mid = int(vis[0])
        if anchor_mid is not None:
            old_idx = self.catalog_model.index_for_media_id(anchor_mid)
            if old_idx.isValid():
                old_rect = self.catalog_model.item_rect(old_idx.row())
                if old_rect.isValid():
                    vp_h = max(1, self.viewport().height())
                    rel = old_rect.top() - old_scroll_y
                    if 0 <= rel < vp_h:
                        anchor_rel_y = rel
        return anchor_mid, anchor_rel_y

    def _restore_viewport_anchor(self, anchor_mid: int | None, anchor_rel_y: int | None) -> None:
        sb = self.verticalScrollBar()
        if anchor_mid is None or sb is None or self.catalog_model is None:
            return
        new_idx = self.catalog_model.index_for_media_id(anchor_mid)
        if new_idx.isValid():
            new_rect = self.catalog_model.item_rect(new_idx.row())
            if new_rect.isValid():
                if anchor_rel_y is not None:
                    target_y = new_rect.top() - anchor_rel_y
                else:
                    vp_h = max(1, self.viewport().height())
                    target_y = new_rect.center().y() - vp_h // 2
                sb.setValue(max(sb.minimum(), min(sb.maximum(), target_y)))

    def set_thumbnail_size(self, size_px: int) -> None:
        new_size = max(72, min(420, int(size_px)))
        if getattr(self, "_thumb_size", None) == new_size:
            return
        anchor_mid, anchor_rel_y = self._capture_viewport_anchor()
        self._thumb_size = new_size
        self._sync_metrics_and_scrollbar()
        self._restore_viewport_anchor(anchor_mid, anchor_rel_y)
        self._scroll_debounce.start()
        self.thumbnail_size_changed.emit(self._thumb_size)

    def set_layout_mode(
        self, mode: Literal["wlpg_grid", "tiles", "mosaic", "masonry"]
    ) -> None:
        if self.catalog_model is None or self.card_delegate is None:
            return
        # Capture currently focused/selected or top-visible media item and selection so switching
        # between Grid, Tiles, Mosaic, and Masonry keeps the user on the same photo(s) and selection.
        prev_selected_ids = self.selected_media_ids()
        anchor_mid, anchor_rel_y = self._capture_viewport_anchor()

        if mode in ("tiles", "mosaic", "masonry"):
            self._grid_spacing = 2 if mode == "mosaic" else 4
        else:
            self._grid_spacing = 8
        self.card_delegate._scaled_pixmap_cache.clear()
        self.card_delegate.set_layout_mode(mode)
        self.catalog_model.set_layout_mode(mode)
        self._sync_metrics_and_scrollbar()
        if prev_selected_ids:
            self.set_selected_media_ids(prev_selected_ids, scroll_lead=False)
        self._restore_viewport_anchor(anchor_mid, anchor_rel_y)
        self._emit_visible_range()
        self._scroll_debounce.start()

    def set_visible_details(self, details: set[str]) -> None:
        if self.card_delegate:
            sb = self.verticalScrollBar()
            anchor_mid, anchor_rel_y = (
                self._capture_viewport_anchor() if (sb is not None and sb.value() > 0) else (None, None)
            )
            self.card_delegate.set_visible_details(details)
            self._sync_metrics_and_scrollbar()
            if anchor_mid is not None:
                self._restore_viewport_anchor(anchor_mid, anchor_rel_y)
            self.viewport().update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        if getattr(self, "_in_resize_event", False):
            return
        self._in_resize_event = True
        try:
            sb = self.verticalScrollBar()
            prev_scroll_y = sb.value() if sb is not None else 0
            anchor_mid, anchor_rel_y = (
                self._capture_viewport_anchor() if prev_scroll_y > 0 else (None, None)
            )
            super().resizeEvent(event)
            self._update_scope_bar_geometry()
            self._sync_metrics_and_scrollbar()
            if anchor_mid is not None:
                self._restore_viewport_anchor(anchor_mid, anchor_rel_y)
            self._reposition_empty_state()
            mw = self.window()
            ctrl = getattr(mw, "_image_basket_ctrl", None)
            if ctrl is not None and hasattr(ctrl, "reposition_pull_tab"):
                ctrl.reposition_pull_tab()
            self._scroll_debounce.start()
        finally:
            self._in_resize_event = False

    def _reposition_empty_state(self, *, force: bool = False) -> None:
        if hasattr(self, "empty_state_overlay") and (force or self.empty_state_overlay.isVisible()):
            vp = self.viewport()
            vw = max(1, vp.width())
            vh = max(1, vp.height())
            sb_h = self.scope_bar.height() if (self.scope_bar and self.scope_bar.isVisible()) else 0
            max_w = max(1, vw - 16) if vw > 32 else vw
            ow = min(max(360, self.empty_state_overlay.sizeHint().width()), max_w)
            lay = self.empty_state_overlay.layout()
            hint_h = (
                lay.totalHeightForWidth(ow)
                if (lay is not None and lay.hasHeightForWidth())
                else self.empty_state_overlay.sizeHint().height()
            )
            oh = min(max(84, hint_h + 12), max(1, vh - sb_h))
            x = max(0, (vw - ow) // 2)
            y = sb_h + max(0, (vh - sb_h - oh) // 2)
            self.empty_state_overlay.setGeometry(x, y, ow, oh)

    def set_searching_state(self, active: bool, message: str = "Searching…") -> None:
        """Show a muted searching message on an empty grid while async search is pending."""
        if not hasattr(self, "empty_state_overlay") or self.empty_state_overlay is None:
            return
        self.empty_state_overlay.set_searching(active, message)
        model_empty = (
            self.catalog_model is not None and self.catalog_model.rowCount() == 0
        ) if self.catalog_model is not None else getattr(self, "_last_empty_state", (False,))[0]
        if active:
            if model_empty:
                self._reposition_empty_state(force=True)
                self.empty_state_overlay.show()
                self.empty_state_overlay.raise_()
            else:
                self.empty_state_overlay.hide()
        elif hasattr(self, "_last_empty_state"):
            is_empty, is_search, is_scoped, is_library_empty = self._last_empty_state
            self.set_empty_state(
                is_empty=is_empty and model_empty,
                is_search=is_search,
                is_scoped=is_scoped,
                is_library_empty=is_library_empty,
            )

    def set_empty_state(
        self,
        is_empty: bool,
        is_search: bool = False,
        is_scoped: bool = False,
        is_library_empty: bool = False,
    ) -> None:
        """Configures and displays the WLPG empty search/filter/fresh-start state."""
        self._last_empty_state = (bool(is_empty), bool(is_search), bool(is_scoped), bool(is_library_empty))
        self.empty_state_overlay.set_state(is_empty, is_search, is_scoped, is_library_empty=is_library_empty)
        if is_empty:
            self._reposition_empty_state(force=True)
            self.empty_state_overlay.show()
            self.empty_state_overlay.raise_()

    # -------------------------------------------------------------------------
    # Custom 2D Virtualized Painting & Hit-Testing Overrides
    # -------------------------------------------------------------------------
    def visualRect(self, index: QModelIndex) -> QRect:
        if not index.isValid() or self.catalog_model is None:
            return QRect()
        crect = self.catalog_model.item_rect(index.row())
        if not crect.isValid():
            return QRect()
        scroll_y = self.verticalScrollBar().value()
        return crect.translated(0, -scroll_y)

    def indexAt(self, point: QPoint) -> QModelIndex:
        if self.catalog_model is None:
            return QModelIndex()
        scroll_y = self.verticalScrollBar().value()
        canvas_pt = QPoint(point.x(), point.y() + scroll_y)
        vrow = self.catalog_model.vrow_at_pos(canvas_pt)
        if vrow < 0:
            return QModelIndex()
        return self.catalog_model.index(vrow, 0)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._dark_mode = bool(is_dark)
        self._is_dark = self._dark_mode
        if self.card_delegate is not None:
            self.card_delegate.dark_mode = self._dark_mode
            self.card_delegate._is_dark = self._dark_mode
        if hasattr(self, "scope_bar") and self.scope_bar is not None and hasattr(self.scope_bar, "set_dark_mode"):
            self.scope_bar.set_dark_mode(self._dark_mode)
        if hasattr(self, "person_header_bar") and self.person_header_bar is not None and hasattr(self.person_header_bar, "set_dark_mode"):
            self.person_header_bar.set_dark_mode(self._dark_mode)
        if hasattr(self, "_scroll_indicator") and self._scroll_indicator is not None:
            self._scroll_indicator.set_dark_mode(self._dark_mode)
        if hasattr(self, "empty_state_overlay") and self.empty_state_overlay is not None:
            theme_name = str(getattr(self.window(), "current_theme", "") or ("dark" if self._dark_mode else "wlpg_aero"))
            self.empty_state_overlay.apply_theme_mode(theme_name)
        if hasattr(self, "_scrubber_rail") and self._scrubber_rail is not None:
            theme_name = str(getattr(self.window(), "current_theme", "") or ("dark" if self._dark_mode else "wlpg_aero"))
            self._scrubber_rail.set_theme_name(theme_name)
        self.viewport().update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self.viewport())
        is_dark = getattr(self, "_dark_mode", False)
        painter.fillRect(self.viewport().rect(), QColor("#181A1F") if is_dark else QColor("#FFFFFF"))

        if self.catalog_model is None or self.card_delegate is None:
            painter.end()
            return

        scroll_y = self.verticalScrollBar().value()
        vp_h = self.viewport().height()
        visible_vrows = self.catalog_model.visible_vrows_in_rect(
            scroll_y - 60, scroll_y + vp_h + 60
        )

        sel_model = self.selectionModel()
        missing_mids: list[int] = []
        for vrow in visible_vrows:
            idx = self.catalog_model.index(vrow, 0)
            if not idx.isValid():
                continue
            crect = self.catalog_model.item_rect(vrow)
            if not crect.isValid():
                continue
            vrect = crect.translated(0, -scroll_y)

            opt = QStyleOptionViewItem()
            opt.rect = vrect
            opt.state = QStyle.State_Enabled
            if sel_model is not None and sel_model.isSelected(idx):
                opt.state |= QStyle.State_Selected
            if vrow == self._hover_vrow:
                opt.state |= QStyle.State_MouseOver

            self.card_delegate.paint(painter, opt, idx)

            mid = self.catalog_model.media_id_at(idx)
            if mid is not None:
                crop_pid = getattr(self.card_delegate, "face_crop_person_id", None)
                if mid not in self.catalog_model.pixmap_cache or (
                    crop_pid is not None
                    and (int(mid), int(crop_pid)) not in self.card_delegate._face_crop_cache
                ):
                    missing_mids.append(mid)

        if missing_mids and not self._scroll_debounce.isActive():
            self._scroll_debounce.start()

        # Rubber-band multi-selection rectangle
        if (
            self._rubber_band_origin is not None
            and self._rubber_band_current is not None
        ):
            rb_rect = QRect(
                self._rubber_band_origin, self._rubber_band_current
            ).normalized()
            if rb_rect.width() > 4 or rb_rect.height() > 4:
                painter.setBrush(QColor(51, 153, 255, 45))
                painter.setPen(QPen(QColor("#3399FF"), 1))
                painter.drawRect(rb_rect)

        painter.end()

    # -------------------------------------------------------------------------
    # Mouse & Wheel Interaction (Card Hit-Tests, Selection, Rubber-Band, Double-Click)
    # -------------------------------------------------------------------------
    def _is_interactive_badge_hit(
        self, idx: QModelIndex, pos: QPoint, *, include_stack_badge: bool = False
    ) -> bool:
        """Return True iff *pos* hits a currently active/visible interactive badge on *idx*."""
        delegate = self.card_delegate
        if delegate is None or not idx.isValid():
            return False
        vrect = self.visualRect(idx)
        is_mosaic = getattr(delegate, "_layout_mode", "wlpg_grid") in ("tiles", "mosaic", "masonry")
        card_rect = vrect if is_mosaic else vrect.adjusted(2, 2, -2, -2)
        visible_details = getattr(delegate, "_visible_details", set())
        has_stars = ("rating" in visible_details or "all" in visible_details)

        if delegate.checkbox_rect(card_rect).contains(pos):
            return True
        if delegate.heart_rect(card_rect).contains(pos):
            return True
        if getattr(delegate, "show_flag_badges", True) and delegate.flag_rect(card_rect).contains(pos):
            return True
        if has_stars and delegate.stars_bar_rect(card_rect).contains(pos):
            return True
        if include_stack_badge and getattr(delegate, "show_group_badges", True):
            rec_meta = idx.data(CatalogRoles.RecordRole)
            if rec_meta is not None and int(getattr(rec_meta, "stack_count", 1) or 1) > 1:
                st_pos = int(getattr(rec_meta, "stack_pos", 0) or 0)
                is_wide = bool(
                    (getattr(rec_meta, "is_raw_jpg_stack", False) and st_pos == 0)
                    or st_pos > 0
                    or int(getattr(rec_meta, "stack_count", 1) or 1) >= 10
                )
                if delegate.stack_badge_rect(card_rect, wide=is_wide).contains(pos):
                    return True
        return False

    def _edit_caption_inline(self, index: QModelIndex, card_rect: QRect, has_stars: bool = True) -> None:
        if not index.isValid() or self.card_delegate is None:
            return
        cap_rect = self.card_delegate.caption_rect(card_rect, has_stars=has_stars)
        media_id = index.data(CatalogRoles.MediaIdRole)
        if media_id is None:
            return

        current_caption = str(index.data(CatalogRoles.CaptionRole) or "")
        editor = QLineEdit(self.viewport())
        editor.setText(current_caption)
        if self.card_delegate.is_horizontal_card:
            edit_w = max(90, cap_rect.width())
            edit_x = cap_rect.left()
        else:
            edit_w = min(
                card_rect.width() - 8,
                max(110, editor.fontMetrics().horizontalAdvance(current_caption or "Add caption") + 28),
            )
            edit_x = card_rect.center().x() - edit_w // 2
        editor.setGeometry(edit_x, cap_rect.top() - 2, edit_w, cap_rect.height() + 4)
        theme_name = str(
            getattr(self.window(), "current_theme", "")
            or ("dark" if getattr(self, "_dark_mode", False) else "wlpg_aero")
        )
        tok = get_theme_tokens(theme_name, is_dark=getattr(self, "_dark_mode", False))
        editor.setStyleSheet(f"""
            QLineEdit {{
                background: {tok.bg_input};
                border: 1px solid {tok.accent};
                border-radius: {tok.radius_sm}px;
                color: {tok.text_primary};
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                padding: 1px 3px;
            }}
        """)
        editor.selectAll()
        editor.show()
        editor.raise_()
        editor.setFocus(Qt.ActiveWindowFocusReason)
        self._current_caption_editor = editor

        committed = False
        def commit() -> None:
            nonlocal committed
            if committed:
                return
            committed = True
            new_text = editor.text().strip()
            editor.deleteLater()
            self._current_caption_editor = None
            self.card_delegate.caption_changed.emit(int(media_id), new_text)

        def on_key(event: QKeyEvent) -> None:
            if event.key() == Qt.Key_Escape:
                nonlocal committed
                committed = True
                editor.deleteLater()
                self._current_caption_editor = None
                return
            QLineEdit.keyPressEvent(editor, event)

        editor.keyPressEvent = on_key
        editor.returnPressed.connect(commit)
        editor.editingFinished.connect(commit)

    # -------------------------------------------------------------------------
    # Mouse & Keyboard Selection and Drag Mechanics
    # -------------------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.catalog_model is None or self.card_delegate is None:
            return
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            self.setFocus(Qt.MouseFocusReason)
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        self._press_index = idx

        if event.button() in (Qt.LeftButton, Qt.RightButton):
            if not idx.isValid():
                # Clicked empty background -> start rubber-band selection
                if event.button() == Qt.LeftButton:
                    if not (event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
                        if self.selectionModel() is not None:
                            self.selectionModel().clearSelection()
                    self._rubber_band_origin = pos
                    self._rubber_band_current = pos
                self._drag_start_pos = None
                self._pending_single_select = None
                self.viewport().update()
                return

            if idx.data(CatalogRoles.IsGroupHeaderRole):
                self._drag_start_pos = None
                self._pending_single_select = None
                return

            # Check if Left-click is inside checkbox, flag, star bar, or caption
            vrect = self.visualRect(idx)
            is_mosaic = getattr(self.card_delegate, "_layout_mode", "wlpg_grid") in ("tiles", "mosaic", "masonry")
            card_rect = vrect if is_mosaic else vrect.adjusted(2, 2, -2, -2)
            has_stars = ("rating" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details)
            has_caption = ("caption" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details)
            if event.button() == Qt.LeftButton:
                if has_caption and self.card_delegate.caption_rect(card_rect, has_stars=has_stars).contains(pos):
                    self._drag_start_pos = None
                    self._pending_single_select = None
                    self._edit_caption_inline(idx, card_rect, has_stars=has_stars)
                    return
                if self._is_interactive_badge_hit(idx, pos, include_stack_badge=True):
                    self._drag_start_pos = None
                    self._pending_single_select = None
                    return

            self._rubber_band_origin = None
            self._rubber_band_current = None
            self._drag_start_pos = pos
            self._drag_button = event.button()

            # Card click selection (Single, Ctrl+Click toggle, Shift+Click range, Right-Click preservation)
            sel_model = self.selectionModel()
            if sel_model is not None:
                is_already_selected = sel_model.isSelected(idx)
                if event.button() == Qt.LeftButton:
                    mods = event.modifiers()
                    has_ctrl = bool(mods & Qt.ControlModifier)
                    has_shift = bool(mods & Qt.ShiftModifier)
                    if has_shift:
                        anchor_vrow = getattr(self, "_selection_anchor_vrow", None)
                        anchor = (
                            self.catalog_model.index(anchor_vrow, 0)
                            if anchor_vrow is not None
                            else sel_model.currentIndex()
                        )
                        sel_flag = (
                            QItemSelectionModel.Select
                            if has_ctrl
                            else QItemSelectionModel.ClearAndSelect
                        )
                        if anchor.isValid():
                            r1, r2 = min(anchor.row(), idx.row()), max(anchor.row(), idx.row())
                            sel = QItemSelection(
                                self.catalog_model.index(r1, 0),
                                self.catalog_model.index(r2, 0),
                            )
                            sel_model.select(sel, sel_flag)
                            sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                        else:
                            sel_model.select(idx, sel_flag)
                            sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                            self._selection_anchor_vrow = idx.row()
                        self._pending_single_select = None
                    elif has_ctrl:
                        sel_model.select(idx, QItemSelectionModel.Toggle)
                        sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                        self._selection_anchor_vrow = idx.row()
                        self._pending_single_select = None
                    else:
                        self._selection_anchor_vrow = idx.row()
                        if is_already_selected and len(sel_model.selectedIndexes()) > 1:
                            # Defer clearing other selections until release so drag of multi-selection is possible
                            self._pending_single_select = idx
                        else:
                            sel_model.select(idx, QItemSelectionModel.ClearAndSelect)
                            sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                            self._pending_single_select = None
                elif event.button() == Qt.RightButton:
                    # If right clicking an unselected item, select only that item.
                    # If right clicking an item already part of a multi-selection, preserve the multi-selection for drag!
                    if not is_already_selected:
                        sel_model.select(idx, QItemSelectionModel.ClearAndSelect)
                        sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.catalog_model is None:
            return
        pos = event.position().toPoint()

        if self._rubber_band_origin is not None:
            self._rubber_band_current = pos
            rb_view = QRect(self._rubber_band_origin, self._rubber_band_current).normalized()
            scroll_y = self.verticalScrollBar().value()
            rb_canvas = rb_view.translated(0, scroll_y)
            vrows = self.catalog_model.visible_vrows_in_rect(
                rb_canvas.top(), rb_canvas.bottom()
            )
            sel = QItemSelection()
            for vrow in vrows:
                crect = self.catalog_model.item_rect(vrow)
                if crect.intersects(rb_canvas):
                    idx = self.catalog_model.index(vrow, 0)
                    if not idx.data(CatalogRoles.IsGroupHeaderRole):
                        sel.select(idx, idx)
            if self.selectionModel() is not None:
                self.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)
            self.viewport().update()
            return

        if (
            self._drag_start_pos is not None
            and (event.buttons() & (Qt.LeftButton | Qt.RightButton))
            and self._rubber_band_origin is None
        ):
            dist = (pos - self._drag_start_pos).manhattanLength()
            drag_threshold = max(16, QApplication.startDragDistance() + 6)
            if dist >= drag_threshold:
                drag_btn = getattr(self, "_drag_button", Qt.LeftButton)
                self._pending_single_select = None
                self._drag_start_pos = None
                self._start_drag(drag_button=drag_btn)
                return

        idx = self.indexAt(pos)
        prev_hover = self._hover_vrow
        new_hover = idx.row() if idx.isValid() else -1
        star_hover = 0
        caption_hover = False
        if idx.isValid() and self.card_delegate is not None:
            vrect = self.visualRect(idx)
            is_mosaic = (self.card_delegate._layout_mode in ("tiles", "mosaic", "masonry"))
            card_rect = vrect if is_mosaic else vrect.adjusted(2, 2, -2, -2)
            has_stars = "rating" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details
            has_caption = (not is_mosaic) and ("caption" in self.card_delegate._visible_details or "all" in self.card_delegate._visible_details)
            if has_stars:
                if is_mosaic:
                    from src.ui.grid_scrim_overlay import compute_scrim_layout

                    scrim_h = compute_scrim_layout(
                        card_rect.adjusted(1, 1, -1, -1),
                        self.card_delegate._visible_details,
                        idx,
                        self.card_delegate.STAR_BAR_WIDTH,
                        self.card_delegate.STAR_BAR_HEIGHT,
                        True,
                    )
                    stars_rect = scrim_h.star_rect if (scrim_h is not None and scrim_h.has_stars) else None
                else:
                    stars_rect = self.card_delegate.stars_bar_rect(card_rect)
                if stars_rect is not None and stars_rect.contains(pos):
                    star_hover = self.card_delegate.star_index_at(stars_rect, pos) or 0
            if has_caption:
                cap_rect = self.card_delegate.caption_rect(card_rect, has_stars=has_stars)
                if cap_rect.contains(pos):
                    caption_hover = True

        changed = False
        if new_hover != self._hover_vrow:
            self._hover_vrow = new_hover
            changed = True
        if self.card_delegate is not None:
            if (
                self.card_delegate._hover_row != new_hover
                or self.card_delegate._hover_star != star_hover
                or getattr(self.card_delegate, "_hover_caption", False) != caption_hover
            ):
                self.card_delegate._hover_row = new_hover
                self.card_delegate._hover_star = star_hover
                self.card_delegate._hover_caption = caption_hover
                changed = True
        if changed:
            vp = self.viewport()
            repainted = False
            for row in {prev_hover, new_hover}:
                if row >= 0 and self.catalog_model is not None:
                    r_idx = self.catalog_model.index(row, 0)
                    if r_idx.isValid():
                        vr = self.visualRect(r_idx)
                        if vr.isValid():
                            vp.update(vr.adjusted(-4, -4, 4, 4))
                            repainted = True
            if not repainted:
                vp.update()
        if hasattr(self, "hover_preview_controller"):
            if new_hover >= 0 and self.catalog_model is not None:
                h_idx = self.catalog_model.index(new_hover, 0)
                is_group_hdr = bool(h_idx.data(CatalogRoles.IsGroupHeaderRole)) if h_idx.isValid() else True
                rec = h_idx.data(CatalogRoles.RecordRole) if (h_idx.isValid() and not is_group_hdr) else None
                if rec is not None:
                    fpath = self._resolve_hover_file_path(rec)
                    self.hover_preview_controller.set_hover_target(
                        new_hover,
                        getattr(rec, "id", None),
                        fpath,
                        bool(getattr(rec, "is_video", False)),
                    )
                else:
                    self.hover_preview_controller.clear()
            else:
                self.hover_preview_controller.clear()

    def _start_drag(self, drag_button: Qt.MouseButton = Qt.LeftButton) -> None:
        """Initiates Windows Shell OLE drag-and-drop for selected files (Left or Right click drag)."""
        if self.catalog_model is None or self.selectionModel() is None:
            return
        selected_recs = self.selected_records()
        if not selected_recs and self._press_index.isValid():
            rec = self._press_index.data(CatalogRoles.RecordRole)
            if rec is not None:
                selected_recs = [rec]
        if not selected_recs:
            return

        urls: list[QUrl] = []
        dragged_id_paths: list[tuple[int, str]] = []
        preview_pixmap: QPixmap | None = None
        main_win = self.window()
        folder_map: dict[int, str] = {}
        repo = getattr(self, "catalog_repo", None) or getattr(main_win, "catalog_repo", None)
        if repo:
            try:
                folder_map = {f["id"]: f["path"] for f in repo.get_folders()}
            except Exception:
                pass

        check_exists = len(selected_recs) <= 256
        for rec in selected_recs:
            fdir = folder_map.get(rec.folder_id)
            if not fdir and repo:
                try:
                    det = repo.get_media_detail(rec.id)
                    fdir = det.get("folder_path")
                except Exception:
                    pass
            if fdir:
                fpath = os.path.normpath(os.path.join(fdir, rec.filename))
                if not check_exists or os.path.exists(fpath):
                    urls.append(QUrl.fromLocalFile(fpath))
                    dragged_id_paths.append((int(rec.id), fpath))
            if preview_pixmap is None:
                preview_pixmap = self.catalog_model.pixmap_cache.get(rec.id)

        if not urls:
            return

        # If preview pixmap isn't cached yet, try loading lead file preview
        if (preview_pixmap is None or preview_pixmap.isNull()) and urls:
            try:
                first_local = urls[0].toLocalFile()
                if os.path.exists(first_local):
                    qimg = QImage(first_local)
                    if not qimg.isNull():
                        preview_pixmap = QPixmap.fromImage(
                            qimg.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        )
            except Exception:
                pass

        if preview_pixmap is None or preview_pixmap.isNull():
            preview_pixmap = QPixmap(96, 96)
            preview_pixmap.fill(QColor("#D6E3F2"))
            p = QPainter(preview_pixmap)
            p.setPen(QColor("#356AA0"))
            p.drawRect(0, 0, 95, 95)
            p.end()

        mime_data = QMimeData()
        # Omit setText() so Windows OLE targets like Quick Share receive CF_HDROP files
        # instead of CF_UNICODETEXT plain-text path strings.
        mime_data.setUrls(urls)
        mime_data.setData(
            "application/x-photogallery64-drag-button",
            b"right" if drag_button == Qt.RightButton else b"left",
        )
        if dragged_id_paths:
            mime_data.setData(
                "application/x-photogallery64-media-ids",
                ",".join(str(mid) for mid, _ in dragged_id_paths).encode("ascii"),
            )

        drag = QDrag(self)
        drag.setMimeData(mime_data)

        # Build ghost drag card positioned above the cursor
        # so the cursor tip and target folder 'Move to ...' badge remain completely unobstructed.
        thumb_scaled = preview_pixmap.scaled(
            68, 68, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        card_w = max(76, thumb_scaled.width() + 12)
        card_h = max(76, thumb_scaled.height() + 12)

        ghost_card = QPixmap(card_w, card_h)
        ghost_card.fill(Qt.transparent)

        gp = QPainter(ghost_card)
        gp.setRenderHint(QPainter.Antialiasing, True)
        gp.setOpacity(0.78)

        # Translucent white polaroid backing with soft Aero border
        gp.setBrush(QColor(255, 255, 255, 220))
        gp.setPen(QPen(QColor(120, 150, 190, 200), 1.2))
        gp.drawRoundedRect(QRectF(1, 1, card_w - 2, card_h - 2), 4.0, 4.0)

        # Draw centered thumbnail
        tx = (card_w - thumb_scaled.width()) // 2
        ty = (card_h - thumb_scaled.height()) // 2
        gp.drawPixmap(tx, ty, thumb_scaled)

        # Draw file count pill badge if multi-selection
        if len(urls) > 1:
            gp.setOpacity(1.0)
            badge_text = str(len(urls))
            gp.setFont(QFont("Segoe UI", 9, QFont.Bold))
            fm = gp.fontMetrics()
            bw = max(22, fm.horizontalAdvance(badge_text) + 10)
            bh = 18
            bx = card_w - bw - 2
            by = 2
            badge_rect = QRectF(bx, by, bw, bh)
            gp.setBrush(QColor("#0066CC"))
            gp.setPen(QPen(QColor("#FFFFFF"), 1.0))
            gp.drawRoundedRect(badge_rect, 9.0, 9.0)
            gp.setPen(QColor("#FFFFFF"))
            gp.drawText(badge_rect, Qt.AlignCenter, badge_text)

        gp.end()

        drag.setPixmap(ghost_card)
        drag.setHotSpot(QPoint(card_w // 2, card_h - 4))

        self._drag_start_pos = None
        self._pending_single_select = None
        ThumbnailGridView._active_drag_button = drag_button
        try:
            drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)
        finally:
            ThumbnailGridView._active_drag_button = Qt.LeftButton
            self._last_drag_end_time = time.monotonic()

        # Reconcile if files were moved externally (e.g. dropped into external Windows Explorer).
        # Note: if files were dropped onto a folder in our own LeftNavigationDock, catalog.db has
        # ALREADY been updated to point to the new folder path, so check the current catalog path
        # before treating a missing pre-drag path as an external deletion!
        if repo and dragged_id_paths:
            gone_from_old = [
                mid for mid, fpath in dragged_id_paths if not os.path.exists(fpath)
            ]
            if gone_from_old:
                try:
                    conn = repo.engine.catalog_conn()
                    q_marks = ",".join("?" for _ in gone_from_old)
                    cur_rows = conn.execute(
                        f"""
                        SELECT m.id, m.filename, f.path AS folder_path
                        FROM media m
                        JOIN folders f ON f.id = m.folder_id
                        WHERE m.id IN ({q_marks});
                        """,
                        gone_from_old,
                    ).fetchall()
                    still_valid_ids = {
                        int(r["id"])
                        for r in cur_rows
                        if os.path.exists(os.path.join(str(r["folder_path"]), str(r["filename"])))
                    }
                    missing_ids = [mid for mid in gone_from_old if mid not in still_valid_ids]
                    if missing_ids:
                        repo.delete_media(missing_ids)
                        if hasattr(main_win, "refresh_navigation_and_autocomplete"):
                            main_win.refresh_navigation_and_autocomplete()
                        if hasattr(main_win, "rebuild_and_run_query"):
                            main_win.rebuild_and_run_query()
                except Exception:
                    pass

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        event.ignore()

    def _ensure_vrow_visible(self, vrow: int) -> None:
        if self.catalog_model is None:
            return
        crect = self.catalog_model.item_rect(vrow)
        if not crect.isValid():
            return
        sb = self.verticalScrollBar()
        if sb is None:
            return
        scroll_y = sb.value()
        vp_h = max(1, self.viewport().height())
        if crect.top() < scroll_y:
            sb.setValue(max(0, crect.top() - 8))
        elif crect.bottom() > scroll_y + vp_h:
            sb.setValue(max(0, crect.bottom() - vp_h + 8))

    def scrollTo(self, index: QModelIndex, hint: QAbstractItemView.ScrollHint = QAbstractItemView.EnsureVisible) -> None:
        if index.isValid():
            self._ensure_vrow_visible(index.row())

    def _is_media_vrow(self, vrow: int) -> bool:
        if self.catalog_model is None or vrow < 0 or vrow >= self.catalog_model.rowCount():
            return False
        idx = self.catalog_model.index(vrow, 0)
        return bool(idx.isValid() and not idx.data(CatalogRoles.IsGroupHeaderRole))

    def _first_media_vrow(self) -> int:
        if self.catalog_model is None:
            return -1
        for r in range(self.catalog_model.rowCount()):
            if self._is_media_vrow(r):
                return r
        return -1

    def _last_media_vrow(self) -> int:
        if self.catalog_model is None:
            return -1
        for r in range(self.catalog_model.rowCount() - 1, -1, -1):
            if self._is_media_vrow(r):
                return r
        return -1

    def _navigate_by_key(self, key: int, modifiers: Qt.KeyboardModifiers) -> bool:
        if self.catalog_model is None or self.selectionModel() is None:
            return False
        n = self.catalog_model.rowCount()
        if n <= 0:
            return False

        sel_model = self.selectionModel()
        curr_idx = sel_model.currentIndex()
        curr_vrow = curr_idx.row() if (curr_idx.isValid() and self._is_media_vrow(curr_idx.row())) else -1
        if curr_vrow < 0:
            sel_idxs = [i.row() for i in sel_model.selectedIndexes() if self._is_media_vrow(i.row())]
            if sel_idxs:
                curr_vrow = sel_idxs[0]

        if curr_vrow < 0:
            target_vrow = self._last_media_vrow() if key == Qt.Key_End else self._first_media_vrow()
        elif key == Qt.Key_Home:
            target_vrow = self._first_media_vrow()
        elif key == Qt.Key_End:
            target_vrow = self._last_media_vrow()
        elif key in (Qt.Key_Left, Qt.Key_Right):
            step = -1 if key == Qt.Key_Left else 1
            r = curr_vrow + step
            target_vrow = curr_vrow
            while 0 <= r < n:
                if self._is_media_vrow(r):
                    target_vrow = r
                    break
                r += step
        elif key in (Qt.Key_Up, Qt.Key_Down):
            crect = self.catalog_model.item_rect(curr_vrow)
            cx = crect.center().x()
            cy = crect.center().y()
            row_tol = max(8, crect.height() // 3)
            step = -1 if key == Qt.Key_Up else 1
            r = curr_vrow + step
            target_row_cy: int | None = None
            best_vrow = curr_vrow
            best_dx = 10**9
            while 0 <= r < n:
                if self._is_media_vrow(r):
                    rr = self.catalog_model.item_rect(r)
                    rcy = rr.center().y()
                    if abs(rcy - cy) >= row_tol:
                        if target_row_cy is None:
                            target_row_cy = rcy
                        if abs(rcy - target_row_cy) <= row_tol:
                            dx = abs(rr.center().x() - cx)
                            if dx < best_dx:
                                best_dx = dx
                                best_vrow = r
                        else:
                            break
                r += step
            target_vrow = best_vrow
        elif key in (Qt.Key_PageUp, Qt.Key_PageDown):
            crect = self.catalog_model.item_rect(curr_vrow)
            cx = crect.center().x()
            vp_h = max(crect.height(), self.viewport().height() - crect.height() // 2)
            target_y = crect.center().y() + (-vp_h if key == Qt.Key_PageUp else vp_h)
            target_y = max(0, min(max(0, self.catalog_model.total_content_height - 1), target_y))
            band = max(crect.height(), 120)
            cands = [
                r for r in self.catalog_model.visible_vrows_in_rect(target_y - band, target_y + band)
                if self._is_media_vrow(r)
            ]
            if not cands:
                target_vrow = self._first_media_vrow() if key == Qt.Key_PageUp else self._last_media_vrow()
            else:
                target_vrow = min(
                    cands,
                    key=lambda r: (
                        abs(self.catalog_model.item_rect(r).center().y() - target_y) * 4
                        + abs(self.catalog_model.item_rect(r).center().x() - cx)
                    ),
                )
        else:
            return False

        if target_vrow < 0:
            return False

        target_idx = self.catalog_model.index(target_vrow, 0)
        if modifiers & Qt.ShiftModifier:
            anchor = getattr(self, "_selection_anchor_vrow", None)
            if anchor is None or not self._is_media_vrow(anchor):
                anchor = curr_vrow if curr_vrow >= 0 else target_vrow
                self._selection_anchor_vrow = anchor
            r1, r2 = min(anchor, target_vrow), max(anchor, target_vrow)
            sel = QItemSelection(
                self.catalog_model.index(r1, 0),
                self.catalog_model.index(r2, 0),
            )
            sel_model.select(sel, QItemSelectionModel.ClearAndSelect)
            sel_model.setCurrentIndex(target_idx, QItemSelectionModel.NoUpdate)
        else:
            self._selection_anchor_vrow = target_vrow
            sel_model.select(target_idx, QItemSelectionModel.ClearAndSelect)
            sel_model.setCurrentIndex(target_idx, QItemSelectionModel.NoUpdate)

        self._ensure_vrow_visible(target_vrow)
        self.viewport().update()
        return True

    def advance_selection(self, delta: int = 1) -> bool:
        """Move grid selection forward (+1) or backward (-1) by one item."""
        key = Qt.Key_Right if delta >= 0 else Qt.Key_Left
        return bool(self._navigate_by_key(key, Qt.NoModifier))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            if event.key() == Qt.Key_Escape and self.cut_media_ids():
                from src.ui.folder_clipboard_ops import clear_cut_state

                main_win = getattr(self, "main_window", None) or self.window()
                if main_win is not None:
                    clear_cut_state(main_win)
                else:
                    self.set_cut_media_ids(set())
                event.accept()
                return
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                sel_ids = self.selected_media_ids()
                if sel_ids:
                    self.media_activated.emit(int(sel_ids[-1]))
                    event.accept()
                    return
                if self.catalog_model is not None and self.currentIndex().isValid():
                    mid = self.catalog_model.media_id_at(self.currentIndex())
                    if mid is not None:
                        self.media_activated.emit(int(mid))
                        event.accept()
                        return
            if event.key() in (
                Qt.Key_Left,
                Qt.Key_Right,
                Qt.Key_Up,
                Qt.Key_Down,
                Qt.Key_Home,
                Qt.Key_End,
                Qt.Key_PageUp,
                Qt.Key_PageDown,
            ):
                if self._navigate_by_key(event.key(), event.modifiers()):
                    event.accept()
                    return
            if event.key() in (Qt.Key_Plus, Qt.Key_Equal) or event.text() in ("+", "="):
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "dispatch_ribbon_action"):
                    main_win.dispatch_ribbon_action("zoom_in")
                event.accept()
                return
            elif event.key() in (Qt.Key_Minus, Qt.Key_Underscore) or event.text() in ("-", "_"):
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "dispatch_ribbon_action"):
                    main_win.dispatch_ribbon_action("zoom_out")
                event.accept()
                return
            shift_held = bool(event.modifiers() & Qt.ShiftModifier)
            _SHIFT_DIGIT_KEYS = {
                Qt.Key_ParenRight: 0,
                Qt.Key_Exclam: 1,
                Qt.Key_At: 2,
                Qt.Key_QuoteDbl: 2,
                Qt.Key_NumberSign: 3,
                Qt.Key_sterling: 3,
                Qt.Key_Dollar: 4,
                Qt.Key_Percent: 5,
            }
            rating_val: int | None = None
            if Qt.Key_0 <= event.key() <= Qt.Key_5:
                rating_val = event.key() - Qt.Key_0
            elif shift_held and event.key() in _SHIFT_DIGIT_KEYS:
                rating_val = _SHIFT_DIGIT_KEYS[event.key()]
            elif shift_held and 0x30 <= int(event.nativeVirtualKey() or 0) <= 0x35:
                rating_val = int(event.nativeVirtualKey()) - 0x30
            if rating_val is not None:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "apply_rating_to_selection"):
                    main_win.apply_rating_to_selection(rating_val, advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_Space and not shift_held:
                if event.isAutoRepeat():
                    event.accept()
                    return
                sel_ids = self.selected_media_ids()
                if sel_ids:
                    main_win = getattr(self, "main_window", None) or self.window()
                    if hasattr(main_win, "show_quick_preview"):
                        main_win.show_quick_preview(int(sel_ids[-1]))
                        event.accept()
                        return
            if event.key() == Qt.Key_F2 and not shift_held:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "rename_selection"):
                    main_win.rename_selection()
                    event.accept()
                    return
            if event.key() == Qt.Key_F:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "toggle_favourite_selection"):
                    main_win.toggle_favourite_selection(advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_Z:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "apply_flag_to_selection"):
                    sel_ids = self.selected_media_ids()
                    if sel_ids and self.catalog_model is not None:
                        has_non_picked = any(
                            int(getattr(self.catalog_model.record_by_id(mid), "flag", 0) or 0) != 1
                            for mid in sel_ids
                        )
                        main_win.apply_flag_to_selection(1 if has_non_picked else 0, advance=shift_held)
                        event.accept()
                        return
            if event.key() == Qt.Key_X:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "apply_flag_to_selection"):
                    sel_ids = self.selected_media_ids()
                    if sel_ids and self.catalog_model is not None:
                        has_non_rejected = any(
                            int(getattr(self.catalog_model.record_by_id(mid), "flag", 0) or 0) != -1
                            for mid in sel_ids
                        )
                        main_win.apply_flag_to_selection(-1 if has_non_rejected else 0, advance=shift_held)
                        event.accept()
                        return
            if event.key() == Qt.Key_U:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "apply_flag_to_selection") and self.selected_media_ids():
                    main_win.apply_flag_to_selection(0, advance=shift_held)
                    event.accept()
                    return
            if event.key() == Qt.Key_C:
                sel_ids = self.selected_media_ids()
                if sel_ids:
                    self.compare_requested.emit(sel_ids)
                    event.accept()
                    return
            if event.key() == Qt.Key_S and not shift_held:
                main_win = getattr(self, "main_window", None) or self.window()
                if hasattr(main_win, "toggle_selected_stack_expanded") and self.selected_media_ids():
                    main_win.toggle_selected_stack_expanded()
                    event.accept()
                    return
        super().keyPressEvent(event)

    def hideEvent(self, event: QEvent) -> None:
        if hasattr(self, "hover_preview_controller"):
            self.hover_preview_controller.clear()
        self.clear_edit_preview_pixmaps()
        super().hideEvent(event)

    def _repaint_media_ids(self, media_ids: set[int]) -> None:
        if not media_ids or self.catalog_model is None:
            return
        vp = self.viewport()
        for mid in media_ids:
            idx = self.catalog_model.index_for_media_id(int(mid))
            if idx.isValid():
                rect = self.visualRect(idx)
                if rect.isValid() and not rect.isEmpty():
                    vp.update(rect)

    def set_edit_preview_pixmaps(self, mapping: dict[int, QPixmap]) -> None:
        if self.card_delegate is None:
            return
        prev_keys = set(self.card_delegate._edit_preview_pixmaps.keys())
        new_map = {int(k): v for k, v in mapping.items() if v is not None and not v.isNull()}
        self.card_delegate._edit_preview_pixmaps = new_map
        self._repaint_media_ids(prev_keys | set(new_map.keys()))

    def clear_edit_preview_pixmaps(self) -> None:
        if self.card_delegate is None or not self.card_delegate._edit_preview_pixmaps:
            return
        prev_keys = set(self.card_delegate._edit_preview_pixmaps.keys())
        self.card_delegate._edit_preview_pixmaps = {}
        self._repaint_media_ids(prev_keys)

    def leaveEvent(self, event: QEvent) -> None:
        if hasattr(self, "hover_preview_controller"):
            self.hover_preview_controller.clear()
        if self._hover_vrow != -1:
            self._hover_vrow = -1
        if self.card_delegate is not None:
            self.card_delegate._hover_row = -1
            self.card_delegate._hover_star = 0
            self.card_delegate._hover_caption = False
        self.viewport().update()
        super().leaveEvent(event)

    @staticmethod
    def _format_card_tooltip(
        record: Any,
        stack_filenames: Sequence[str] | None = None,
    ) -> str:
        dt = _epoch_to_datetime_utc(record.date_taken) if getattr(record, "date_taken", None) else None
        dt_str = dt.strftime("%d %B %Y %H:%M") if dt else ""
        lines = [str(record.filename)]
        if dt_str:
            lines.append(dt_str)
        stack_cnt = int(getattr(record, "stack_count", 1) or 1)
        if stack_cnt > 1:
            stack_pos = int(getattr(record, "stack_pos", 0) or 0)
            is_raw_jpg = bool(getattr(record, "is_raw_jpg_stack", False))
            if stack_pos == 0:
                if is_raw_jpg:
                    lines.append(f"RAW + JPEG stack ({stack_cnt} files) — Click badge to expand")
                else:
                    lines.append(f"Photo stack ({stack_cnt} photos) — Click badge to expand")
            else:
                if is_raw_jpg:
                    lines.append(f"RAW + JPEG stack (file {stack_pos} of {stack_cnt}) — Click badge on first photo to collapse")
                else:
                    lines.append(f"Photo {stack_pos} of {stack_cnt} in stack — Click badge on first photo to collapse")
            if stack_filenames:
                shown = list(stack_filenames[:5])
                for fn in shown:
                    lines.append(f"  • {fn}")
                extra = len(stack_filenames) - len(shown)
                if extra > 0:
                    lines.append(f"  (and {extra} more)")
        return "\n".join(lines)

    def _lookup_stack_filenames(self, record: Any) -> list[str]:
        if int(getattr(record, "stack_count", 1) or 1) <= 1:
            return []
        repo = getattr(self, "catalog_repo", None)
        if repo is None:
            return []
        sp = int(getattr(record, "stack_parent_id", None) or getattr(record, "id", 0) or 0)
        if sp <= 0:
            return []
        try:
            conn = repo.engine.catalog_conn()
            rows = conn.execute(
                """
                SELECT filename FROM media
                WHERE stack_parent_id = ? AND live_companion_for_id IS NULL
                ORDER BY CASE WHEN id = ? THEN 0 ELSE 1 END,
                         COALESCE(date_taken, mtime, 0) ASC,
                         filename COLLATE NOCASE ASC;
                """,
                (sp, sp),
            ).fetchall()
            return [str(r[0]) for r in rows if r and r[0]]
        except Exception:
            return []

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.ToolTip:
            pos = getattr(event, "pos", lambda: QPoint())()
            idx = self.indexAt(pos)
            if idx.isValid() and not idx.data(CatalogRoles.IsGroupHeaderRole):
                record = idx.data(CatalogRoles.RecordRole)
                if record is not None:
                    stack_names = self._lookup_stack_filenames(record)
                    tip_text = self._format_card_tooltip(record, stack_filenames=stack_names)
                    g_pos = getattr(event, "globalPos", lambda: self.mapToGlobal(pos))()
                    QToolTip.showText(g_pos, tip_text, self.viewport())
                    return True
        return super().viewportEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._rubber_band_origin is not None:
            self._rubber_band_origin = None
            self._rubber_band_current = None
            self.viewport().update()
            return

        if self._pending_single_select is not None and self._pending_single_select.isValid():
            sel_model = self.selectionModel()
            if sel_model is not None:
                sel_model.select(self._pending_single_select, QItemSelectionModel.ClearAndSelect)
                sel_model.setCurrentIndex(self._pending_single_select, QItemSelectionModel.NoUpdate)
            self._pending_single_select = None

        self._drag_start_pos = None

        if self.catalog_model is None or self.card_delegate is None:
            return

        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if idx.isValid():
            opt = QStyleOptionViewItem()
            opt.rect = self.visualRect(idx)
            if self.selectionModel() is not None and self.selectionModel().isSelected(idx):
                opt.state |= QStyle.State_Selected
            if self.card_delegate.editorEvent(event, self.catalog_model, opt, idx):
                self.viewport().update()
                return

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self.catalog_model is not None:
            self._drag_start_pos = None
            self._pending_single_select = None
            self._rubber_band_origin = None
            self._rubber_band_current = None
            pos = event.position().toPoint()
            idx = self.indexAt(pos)
            if idx.isValid():
                if idx.data(CatalogRoles.IsGroupHeaderRole):
                    gkey = str(idx.data(CatalogRoles.GroupKeyRole) or "")
                    if gkey:
                        self.catalog_model.toggle_group_collapsed(gkey)
                        event.accept()
                    return
                mid = self.catalog_model.media_id_at(idx)
                if mid is not None:
                    # Do not open Single Image View when rapidly clicking active card badges;
                    # let the accompanying mouseReleaseEvent -> editorEvent perform the single toggle/cycle step.
                    if self._is_interactive_badge_hit(idx, pos, include_stack_badge=True):
                        event.accept()
                        return
                    self.media_activated.emit(mid)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if self.catalog_model is None:
            return
        if time.monotonic() - getattr(self, "_last_drag_end_time", 0.0) < 0.3:
            event.ignore()
            return
        pos = event.pos()
        idx = self.indexAt(pos)

        if idx.isValid() and not idx.data(CatalogRoles.IsGroupHeaderRole):
            sel_model = self.selectionModel()
            if sel_model is not None and not sel_model.isSelected(idx):
                sel_model.select(idx, QItemSelectionModel.ClearAndSelect)
                sel_model.setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
            mid = self.catalog_model.media_id_at(idx)
            is_video = bool(idx.data(CatalogRoles.IsVideoRole))
            if mid is not None:
                self._show_card_context_menu(event.globalPos(), mid, is_video=is_video)
        elif idx.isValid() and idx.data(CatalogRoles.IsGroupHeaderRole):
            gkey = str(idx.data(CatalogRoles.GroupKeyRole) or "")
            self._show_background_context_menu(event.globalPos(), group_key=gkey)
        else:
            self._show_background_context_menu(event.globalPos())

    def _show_face_crop_context_menu(
        self, global_pos: QPoint, media_id: int, person_id: int
    ) -> QMenu:
        """Dedicated context menu for Face Crops in Person Timeline."""
        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        main_win = self.window()
        is_mw = hasattr(main_win, "catalog_repo")

        selected_ids = self.selected_media_ids()
        if media_id not in selected_ids:
            selected_ids = [media_id]
        count = len(selected_ids)

        # 1. Set as display picture (single item only)
        act_display_pic = menu.addAction("Set as display picture")
        if count > 1:
            act_display_pic.setEnabled(False)
        else:
            if is_mw and hasattr(main_win, "_on_face_crop_set_display_pic"):
                act_display_pic.triggered.connect(
                    lambda: main_win._on_face_crop_set_display_pic(media_id, person_id)
                )

        menu.addSeparator()

        # 2. Not this person (Remove tag)
        label_not_person = "Not this person" if count == 1 else f"Not this person ({count} faces)"
        act_not_person = menu.addAction(label_not_person)
        if is_mw and hasattr(main_win, "_on_face_crop_not_this_person"):
            act_not_person.triggered.connect(
                lambda: main_win._on_face_crop_not_this_person(selected_ids, person_id)
            )

        # 3. Not a face (Delete region)
        label_not_face = "Not a face" if count == 1 else f"Not a face ({count} faces)"
        act_not_face = menu.addAction(label_not_face)
        if is_mw and hasattr(main_win, "_on_face_crop_not_a_face"):
            act_not_face.triggered.connect(
                lambda: main_win._on_face_crop_not_a_face(selected_ids, person_id)
            )

        # 4. Tag as somebody else...
        label_retag = "Tag as someone else..." if count == 1 else f"Tag as someone else... ({count} faces)"
        act_retag = menu.addAction(label_retag)
        if is_mw and hasattr(main_win, "_on_face_crop_tag_as_someone_else"):
            act_retag.triggered.connect(
                lambda: main_win._on_face_crop_tag_as_someone_else(selected_ids, person_id)
            )

        menu.addSeparator()

        # 5. View full photo
        act_view = menu.addAction("View full photo")
        if hasattr(main_win, "open_single_viewer"):
            act_view.triggered.connect(lambda: main_win.open_single_viewer(media_id))

        # 6. Open file location & Go to Folder in Gallery
        from src.ui.icon_provider import make_wlpg_icon
        act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
        if hasattr(main_win, "open_file_location_for_media"):
            act_loc.triggered.connect(lambda: main_win.open_file_location_for_media(media_id))
        from src.ui.gallery_navigation_helper import add_go_to_folder_action
        add_go_to_folder_action(menu, main_win, media_id if len(selected_ids) == 1 else None, make_wlpg_icon)

        menu.addSeparator()

        # 7. Cut / Copy
        act_cut = menu.addAction("Cut")
        act_cut.setShortcut("Ctrl+X")
        if hasattr(main_win, "cut_selection_to_clipboard"):
            act_cut.triggered.connect(main_win.cut_selection_to_clipboard)

        act_copy = menu.addAction("Copy")
        act_copy.setShortcut("Ctrl+C")
        if hasattr(main_win, "copy_selection_to_clipboard"):
            act_copy.triggered.connect(main_win.copy_selection_to_clipboard)

        # 8. Delete
        act_del = menu.addAction("Delete")
        act_del.setShortcut("Del")
        if hasattr(main_win, "delete_selection_to_recycle_bin"):
            act_del.triggered.connect(main_win.delete_selection_to_recycle_bin)

        if not getattr(self, "_suppress_menu_exec", False):
            _mw_ref = self.window()
            if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
                _mw_ref.ribbon._apply_menu_polish(menu)
            menu.exec(global_pos)
        return menu

    def _append_album_menu_actions(
        self, menu: QMenu, media_id: int, main_win: Any
    ) -> None:
        """Append ``Add to Album ▸`` and optional ``Remove from Album`` actions."""
        from src.ui.icon_provider import make_wlpg_icon

        repo = getattr(main_win, "catalog_repo", None)
        if repo is None:
            return
        selected_ids = self.selected_media_ids()
        target_mids = (
            list(selected_ids)
            if (selected_ids and media_id in selected_ids)
            else [int(media_id)]
        )

        add_album_menu = menu.addMenu(make_wlpg_icon("pictures_library", 16), "Add to Album")
        menu._add_album_menu = add_album_menu
        add_album_menu.setFont(QFont("Segoe UI", 9))

        try:
            albums = repo.get_albums_with_counts()
        except Exception:
            albums = []

        for alb in albums:
            aid = int(alb["id"])
            aname = str(alb["name"])
            cnt = int(alb.get("item_count", 0))
            act_alb = add_album_menu.addAction(f"{aname} ({cnt})")
            if hasattr(main_win, "add_media_to_album"):
                act_alb.triggered.connect(
                    lambda _c=False, a=aid, mids=target_mids: main_win.add_media_to_album(a, mids)
                )

        if albums:
            add_album_menu.addSeparator()
        act_new_from_sel = add_album_menu.addAction("New Album from Selection...")
        if hasattr(main_win, "create_album_from_media"):
            act_new_from_sel.triggered.connect(
                lambda _c=False, mids=target_mids: main_win.create_album_from_media(mids)
            )

        nav = getattr(main_win, "left_nav_dock", None)
        active_aid = nav.active_album_id() if (nav is not None and hasattr(nav, "active_album_id")) else None
        active_sid = nav.active_smart_album_id() if (nav is not None and hasattr(nav, "active_smart_album_id")) else None
        if active_aid is not None:
            if hasattr(main_win, "set_album_cover"):
                act_cover = menu.addAction("Set as Album Cover")
                act_cover.triggered.connect(
                    lambda _c=False, a=int(active_aid), mid=int(media_id): main_win.set_album_cover(a, mid)
                )
            if hasattr(main_win, "remove_media_from_album"):
                act_rem = menu.addAction("Remove from Album")
                act_rem.triggered.connect(
                    lambda _c=False, a=int(active_aid), mids=target_mids: main_win.remove_media_from_album(a, mids)
                )
        elif active_sid is not None and hasattr(main_win, "set_smart_album_cover"):
            act_scover = menu.addAction("Set as Album Cover")
            act_scover.triggered.connect(
                lambda _c=False, s=int(active_sid), mid=int(media_id): main_win.set_smart_album_cover(s, mid)
            )

    def _show_card_context_menu(
        self, global_pos: QPoint, media_id: int, is_video: bool = False
    ) -> QMenu:
        """Media card context menu (Photo vs Video vs Face Crop)."""
        from src.ui.icon_provider import make_wlpg_icon

        if getattr(self.card_delegate, "face_crop_person_id", None) is not None:
            return self._show_face_crop_context_menu(
                global_pos, media_id, int(self.card_delegate.face_crop_person_id)
            )
        rec = (
            self.catalog_model.record_by_id(int(media_id))
            if self.catalog_model is not None
            else None
        )
        if not is_video and rec is not None and getattr(rec, "is_video", 0):
            is_video = True

        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        main_win = self.window()
        is_mw = hasattr(main_win, "open_single_viewer")

        if is_video:
            # 1. Play (Bold default action for video)
            act_play = menu.addAction("Play")
            bold_font = QFont(act_play.font())
            bold_font.setBold(True)
            act_play.setFont(bold_font)
            if is_mw:
                act_play.triggered.connect(lambda: main_win.open_single_viewer(media_id))
            else:
                act_play.triggered.connect(lambda: self.media_activated.emit(media_id))

            # 2. Open with ▸ (Populated with Windows registered apps)
            open_with_menu = menu.addMenu(make_wlpg_icon("open_with", 16), "Open with")
            menu._open_with_menu = open_with_menu
            open_with_menu.setFont(QFont("Segoe UI", 9))

            act_default = open_with_menu.addAction(make_wlpg_icon("play", 16), "System default player")
            if is_mw:
                act_default.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "default"))

            v_apps = get_windows_open_with_apps("mp4")
            if v_apps and is_mw:
                open_with_menu.addSeparator()
                for app_name, app_cmd in v_apps:
                    ico = get_windows_app_icon(app_name, app_cmd)
                    act_app = open_with_menu.addAction(ico, app_name)
                    act_app.triggered.connect(lambda _c=False, cmd=app_cmd: main_win.open_with_app_for_media(media_id, cmd))

            open_with_menu.addSeparator()
            act_choose = open_with_menu.addAction(make_wlpg_icon("options", 16), "Choose another app...")
            if is_mw:
                act_choose.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "choose"))

            # 3. Open file location & Go to Folder in Gallery
            act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
            if is_mw:
                act_loc.triggered.connect(lambda: main_win.open_file_location_for_media(media_id))
            from src.ui.gallery_navigation_helper import add_go_to_folder_action
            add_go_to_folder_action(menu, main_win, media_id if is_mw else None, make_wlpg_icon)

            menu.addSeparator()

            # 4. Cut / Copy
            act_cut = menu.addAction("Cut")
            act_cut.setShortcut("Ctrl+X")
            if is_mw and hasattr(main_win, "cut_selection_to_clipboard"):
                act_cut.triggered.connect(main_win.cut_selection_to_clipboard)

            act_copy = menu.addAction("Copy")
            act_copy.setShortcut("Ctrl+C")
            if is_mw:
                act_copy.triggered.connect(main_win.copy_selection_to_clipboard)

            # 5. Delete
            act_del = menu.addAction("Delete")
            act_del.setShortcut("Del")
            if is_mw:
                act_del.triggered.connect(main_win.delete_selection_to_recycle_bin)

            # 6. Rename...
            act_ren = menu.addAction("Rename...")
            if is_mw:
                act_ren.triggered.connect(main_win.rename_selection)

            menu.addSeparator()
            self._append_album_menu_actions(menu, media_id, main_win)
            menu.addSeparator()
            sel_mids_vid = self.selected_media_ids()
            target_mids_vid = sel_mids_vid if (sel_mids_vid and media_id in sel_mids_vid) else [media_id]
            scan_menu = menu.addMenu(make_wlpg_icon("text_search", 16), "Scan")
            menu._ai_scan_menu = scan_menu
            scan_menu.setFont(QFont("Segoe UI", 9))
            act_reload_meta = scan_menu.addAction(make_wlpg_icon("refresh", 16), "Reload metadata from file")
            if is_mw and hasattr(main_win, "reload_metadata_for_selection"):
                act_reload_meta.triggered.connect(
                    lambda checked=False, t_ids=list(target_mids_vid): main_win.reload_metadata_for_selection(t_ids)
                )

            menu.addSeparator()
            # 7. Properties
            act_prop = menu.addAction("Properties")
            act_prop.setShortcut("Alt+Enter")
            if is_mw and hasattr(main_win, "open_file_properties"):
                act_prop.triggered.connect(lambda checked=False, mid=media_id: main_win.open_file_properties(mid))
            elif is_mw and hasattr(main_win, "toggle_right_pane"):
                act_prop.triggered.connect(lambda: main_win.toggle_right_pane("info"))

        else:
            # Photo card context menu (WLPG-faithful structure)
            sel_mids = self.selected_media_ids()
            target_mids = sel_mids if (sel_mids and media_id in sel_mids) else [media_id]

            # 1. Open: View file (bold), Compare (C), Open with ▸, Open file location
            act_view = menu.addAction(make_wlpg_icon("view_file", 16), "View file")
            bold_font = QFont(act_view.font())
            bold_font.setBold(True)
            act_view.setFont(bold_font)
            if is_mw:
                act_view.triggered.connect(lambda: main_win.open_single_viewer(media_id))
            else:
                act_view.triggered.connect(lambda: self.media_activated.emit(media_id))

            if len(sel_mids) >= 2:
                act_cmp = menu.addAction(make_wlpg_icon("layout_grid", 16), "Compare")
                act_cmp.setShortcut("C")
                act_cmp.triggered.connect(lambda _chk=False, ids=list(sel_mids): self.compare_requested.emit(ids))

            open_with_menu = menu.addMenu(make_wlpg_icon("open_with", 16), "Open with")
            menu._open_with_menu = open_with_menu
            open_with_menu.setFont(QFont("Segoe UI", 9))

            ext = "jpg"
            if rec is not None:
                fname = getattr(rec, "filename", "")
                if "." in fname:
                    ext = fname.rsplit(".", 1)[-1].lower()

            act_default = open_with_menu.addAction(make_wlpg_icon("view_file", 16), "System default viewer")
            if is_mw:
                act_default.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "default"))

            photo_apps = get_windows_open_with_apps(ext)
            if photo_apps and is_mw:
                open_with_menu.addSeparator()
                has_paint = False
                for app_name, app_cmd in photo_apps:
                    if "paint" in app_name.lower():
                        has_paint = True
                    ico = get_windows_app_icon(app_name, app_cmd)
                    act_app = open_with_menu.addAction(ico, app_name)
                    act_app.triggered.connect(lambda _c=False, cmd=app_cmd: main_win.open_with_app_for_media(media_id, cmd))
                if not has_paint:
                    act_paint = open_with_menu.addAction(make_wlpg_icon("retouch", 16), "Paint")
                    act_paint.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "paint"))
            else:
                act_paint = open_with_menu.addAction(make_wlpg_icon("retouch", 16), "Paint")
                if is_mw:
                    act_paint.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "paint"))

            open_with_menu.addSeparator()
            act_choose = open_with_menu.addAction(make_wlpg_icon("options", 16), "Choose another app...")
            if is_mw:
                act_choose.triggered.connect(lambda: main_win.open_with_app_for_media(media_id, "choose"))

            act_loc = menu.addAction(make_wlpg_icon("open_file_location", 16), "Open file location")
            if is_mw:
                act_loc.triggered.connect(lambda: main_win.open_file_location_for_media(media_id))
            from src.ui.gallery_navigation_helper import add_go_to_folder_action
            add_go_to_folder_action(
                menu, main_win, media_id if (is_mw and len(target_mids) == 1) else None, make_wlpg_icon
            )

            menu.addSeparator()

            # 2. Desktop Background
            act_bg = menu.addAction(make_wlpg_icon("slideshow", 16), "Set as desktop background")
            act_bg.setEnabled(len(target_mids) == 1)
            if is_mw and len(target_mids) == 1:
                act_bg.triggered.connect(lambda: main_win.set_desktop_background_for_media(media_id))

            menu.addSeparator()

            # 3. Organize & Flag (Unified: Flag ▸, Add to Album ▸, Create ▸)
            if is_mw:
                sel_ids = self.selected_media_ids() or ([int(media_id)] if media_id is not None else [])
                flag_menu = menu.addMenu(make_wlpg_icon("flag", 16), "Flag")
                menu._flag_menu = flag_menu
                flag_menu.setFont(QFont("Segoe UI", 9))

                if hasattr(main_win, "apply_favourite_to_selection"):
                    all_fav = bool(sel_ids) and all(
                        bool(getattr(self.catalog_model.record_by_id(int(mid)), "is_favourite", 0))
                        for mid in sel_ids
                    )
                    target_fav_state = not all_fav
                    fav_label = "Remove from Favourites" if all_fav else "Mark as Favourite"
                    fav_ico = main_win.ribbon._make_cull_menu_icon("heart") if hasattr(main_win, "ribbon") and hasattr(main_win.ribbon, "_make_cull_menu_icon") else make_wlpg_icon("star_filled", 16)
                    act_fav = flag_menu.addAction(fav_ico, fav_label)
                    act_fav.setShortcut("F")
                    act_fav.triggered.connect(
                        lambda _c=False, st=target_fav_state, tids=list(sel_ids): main_win.apply_favourite_to_selection(
                            st, target_ids=tids
                        )
                    )
                    flag_menu.addSeparator()

                if hasattr(main_win, "apply_flag_to_selection"):
                    _mk_ico = (
                        main_win.ribbon._make_cull_menu_icon
                        if hasattr(main_win, "ribbon") and hasattr(main_win.ribbon, "_make_cull_menu_icon")
                        else (lambda _k: make_wlpg_icon("flag", 16))
                    )
                    act_pick = flag_menu.addAction(_mk_ico("flag_picked"), "Pick")
                    act_pick.setShortcut("Z")
                    act_pick.triggered.connect(lambda: main_win.apply_flag_to_selection(1))

                    act_rej = flag_menu.addAction(_mk_ico("flag_rejected"), "Reject")
                    act_rej.setShortcut("X")
                    act_rej.triggered.connect(lambda: main_win.apply_flag_to_selection(-1))

                    act_unf = flag_menu.addAction(_mk_ico("flag_unflagged"), "Unflag")
                    act_unf.setShortcut("U")
                    act_unf.triggered.connect(lambda: main_win.apply_flag_to_selection(0))

            self._append_album_menu_actions(menu, media_id, main_win)
            if is_mw and target_mids:
                ctrl_b = getattr(main_win, "_image_basket_ctrl", None)
                all_in_basket = ctrl_b is not None and all(ctrl_b.contains(int(m)) for m in target_mids)
                b_label = "Remove from Basket\tShift+B" if all_in_basket else "Add to Basket\tShift+B"
                b_icon = "image_basket_remove" if all_in_basket else "image_basket_add"
                act_basket = menu.addAction(make_wlpg_icon(b_icon, 16), b_label)
                act_basket.triggered.connect(
                    lambda _c=False, tids=list(target_mids): main_win.toggle_selection_in_basket(tids)
                )
            self._add_stacks_submenu(menu, main_win)

            create_menu = menu.addMenu(make_wlpg_icon("collage", 16), "Create")
            menu._create_menu = create_menu
            create_menu.setFont(QFont("Segoe UI", 9))
            act_pano = create_menu.addAction(make_wlpg_icon("panorama", 16), "Panoramic photo...")
            act_fuse = create_menu.addAction(make_wlpg_icon("photo_fuse", 16), "Photo Fuse...")
            act_col = create_menu.addAction(make_wlpg_icon("collage", 16), "Collage...")
            act_movie = create_menu.addAction(make_wlpg_icon("slideshow", 16), "Photo Movie...")
            if is_mw:
                act_pano.triggered.connect(main_win.open_panorama_dialog)
                act_fuse.triggered.connect(main_win.open_photo_fuse_dialog)
                act_col.triggered.connect(main_win.open_collage_dialog)
                act_movie.triggered.connect(
                    lambda _c=False, mids=list(target_mids): main_win.open_photo_movie_dialog(media_ids=mids)
                )

            menu.addSeparator()

            # 4. Edit ▸ & Scan ▸ (Unified across Grid & Single Image View)
            edit_menu = menu.addMenu(make_wlpg_icon("edited", 16), "Edit")
            menu._edit_menu = edit_menu
            edit_menu.setFont(QFont("Segoe UI", 9))

            act_rl = edit_menu.addAction(make_wlpg_icon("rotate_ccw", 16), "Rotate left")
            act_rl.setShortcut("Ctrl+,")
            if is_mw:
                act_rl.triggered.connect(lambda: main_win.rotate_selection(clockwise=False))

            act_rr = edit_menu.addAction(make_wlpg_icon("rotate_cw", 16), "Rotate right")
            act_rr.setShortcut("Ctrl+.")
            if is_mw:
                act_rr.triggered.connect(lambda: main_win.rotate_selection(clockwise=True))

            edit_menu.addSeparator()

            act_copy_subj = edit_menu.addAction(make_wlpg_icon("copy_subject", 16), "Copy subject to clipboard")
            act_copy_subj.setEnabled(len(target_mids) == 1)
            if is_mw and len(target_mids) == 1 and hasattr(main_win, "copy_subject_for_media"):
                act_copy_subj.triggered.connect(lambda _c=False, mid=int(media_id): main_win.copy_subject_for_media(mid))

            act_rm_bg = edit_menu.addAction(make_wlpg_icon("remove_background", 16), "Remove background")
            act_rm_bg.setEnabled(len(target_mids) == 1)
            if is_mw and len(target_mids) == 1 and hasattr(main_win, "remove_background_for_media"):
                act_rm_bg.triggered.connect(lambda _c=False, mid=int(media_id): main_win.remove_background_for_media(mid))

            scan_menu = menu.addMenu(make_wlpg_icon("text_search", 16), "Scan")
            menu._ai_scan_menu = scan_menu
            scan_menu.setFont(QFont("Segoe UI", 9))
            act_rescan = scan_menu.addAction(make_wlpg_icon("face", 16), "Rescan for faces")
            if is_mw:
                act_rescan.triggered.connect(lambda checked=False, t_ids=list(target_mids): main_win.rescan_faces_for_selection(t_ids))
            act_ocr = scan_menu.addAction(make_wlpg_icon("text_search", 16), "Scan for text (OCR)")
            if is_mw and hasattr(main_win, "scan_ocr_for_selection"):
                act_ocr.triggered.connect(lambda checked=False, t_ids=list(target_mids): main_win.scan_ocr_for_selection(t_ids))

            act_reload_meta = scan_menu.addAction(make_wlpg_icon("refresh", 16), "Reload metadata from file")
            if is_mw and hasattr(main_win, "reload_metadata_for_selection"):
                act_reload_meta.triggered.connect(
                    lambda checked=False, t_ids=list(target_mids): main_win.reload_metadata_for_selection(t_ids)
                )

            record = (
                self.catalog_model.record_by_id(int(media_id))
                if (self.catalog_model is not None and hasattr(self.catalog_model, "record_by_id"))
                else None
            )
            act_refine_geo = scan_menu.addAction(make_wlpg_icon("geotag", 16), "Refine location (Online)")
            has_gps = bool(
                (record is not None and getattr(record, "lat", None) is not None and getattr(record, "lon", None) is not None)
                or (record is not None and bool(getattr(record, "has_geotag", 0)))
                or len(target_mids) > 1
            )
            act_refine_geo.setEnabled(has_gps)
            if is_mw and hasattr(main_win, "refine_selected_locations_online"):
                act_refine_geo.triggered.connect(
                    lambda checked=False, t_ids=list(target_mids): main_win.refine_selected_locations_online(t_ids)
                )

            from src.ui.ribbon_menus_helper import add_doc_override_to_context_menu

            add_doc_override_to_context_menu(
                menu,
                scan_menu,
                main_window=main_win if is_mw else None,
                repo=getattr(main_win, "catalog_repo", None) if is_mw else None,
                media_id=int(media_id),
                target_ids=target_mids,
                record=None,
                on_set_override=lambda ov, t_ids=list(target_mids): self.doc_override_requested.emit(t_ids, ov),
            )

            act_sim = menu.addAction(make_wlpg_icon("compare", 16), "Find Similar Photos...")
            act_sim.setEnabled(len(target_mids) == 1)
            if len(target_mids) == 1:
                act_sim.triggered.connect(lambda _chk=False, mid=int(media_id): self.find_similar_requested.emit(mid))

            menu.addSeparator()

            # 4. File Actions (Classic WLPG Order)
            act_cut = menu.addAction(make_wlpg_icon("cut", 16), "Cut")
            act_cut.setShortcut("Ctrl+X")
            if is_mw and hasattr(main_win, "cut_selection_to_clipboard"):
                act_cut.triggered.connect(main_win.cut_selection_to_clipboard)

            act_copy = menu.addAction(make_wlpg_icon("copy", 16), "Copy")
            act_copy.setShortcut("Ctrl+C")
            if is_mw:
                act_copy.triggered.connect(main_win.copy_selection_to_clipboard)

            act_del = menu.addAction(make_wlpg_icon("delete", 16), "Delete")
            act_del.setShortcut("Del")
            if is_mw:
                act_del.triggered.connect(main_win.delete_selection_to_recycle_bin)

            act_ren = menu.addAction(make_wlpg_icon("rename", 16), "Rename...")
            act_ren.setShortcut("F2")
            if is_mw:
                act_ren.triggered.connect(main_win.rename_selection)

            from src.ui.export_dialog import populate_export_menu

            export_menu = menu.addMenu(make_wlpg_icon("make_copy", 16), "Export")
            _rec_offline = bool(
                record is not None
                and (getattr(record, "is_missing", 0) or getattr(record, "volume_offline", 0))
            )
            populate_export_menu(
                export_menu,
                on_open_dialog=(main_win.open_resize_dialog if is_mw else None),
                on_run_preset=(
                    (lambda p: main_win.run_export_preset(p))
                    if is_mw and hasattr(main_win, "run_export_preset")
                    else None
                ),
                on_export_zip=(
                    (lambda t_ids=list(target_mids): main_win.open_resize_dialog(media_ids=t_ids, zip_output=True))
                    if is_mw and hasattr(main_win, "open_resize_dialog")
                    else None
                ),
                on_copy_resized=(
                    (lambda t_ids=list(target_mids): main_win.copy_resized_to_clipboard(media_ids=t_ids))
                    if is_mw and hasattr(main_win, "copy_resized_to_clipboard")
                    else None
                ),
                copy_resized_enabled=(len(target_mids) == 1 and not is_video and not _rec_offline),
            )

            menu.addSeparator()

            # 5. Properties (Always last)
            act_prop = menu.addAction(make_wlpg_icon("view_details", 16), "Properties")
            act_prop.setShortcut("Alt+Enter")
            if is_mw and hasattr(main_win, "open_file_properties"):
                target_mid = media_id if (media_id is not None) else (target_mids[0] if target_mids else None)
                act_prop.triggered.connect(lambda checked=False, mid=target_mid: main_win.open_file_properties(mid))
            elif is_mw and hasattr(main_win, "toggle_right_pane"):
                act_prop.triggered.connect(lambda: main_win.toggle_right_pane("info"))

        if not getattr(self, "_suppress_menu_exec", False):
            _mw_ref = self.window()
            if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
                _mw_ref.ribbon._apply_menu_polish(menu)
            menu.exec(global_pos)
        return menu

    def _add_stacks_submenu(self, menu: QMenu, main_win: Any) -> QMenu:
        """Add the ribbon-synced 'Stacks' submenu to photo or background context menus."""
        from src.ui.icon_provider import make_wlpg_icon

        stacks_menu = menu.addMenu(make_wlpg_icon("photo_grouping", 16), "Stacks")
        stacks_menu.setFont(QFont("Segoe UI", 9))
        menu._stacks_menu = stacks_menu

        ribbon = getattr(main_win, "ribbon", None)

        def _dispatch(action_id: str) -> None:
            if ribbon is not None and hasattr(ribbon, "action_triggered"):
                ribbon.action_triggered.emit(action_id)
            elif hasattr(main_win, "on_ribbon_action"):
                main_win.on_ribbon_action(action_id)

        act_bursts = stacks_menu.addAction("Auto-stack bursts")
        act_bursts.setCheckable(True)
        bursts_on = (
            bool(ribbon.act_auto_group_bursts.isChecked())
            if ribbon is not None and hasattr(ribbon, "act_auto_group_bursts")
            else bool(getattr(main_win, "auto_group_bursts", False))
        )
        act_bursts.setChecked(bursts_on)
        act_bursts.toggled.connect(lambda chk: _dispatch(f"toggle_auto_group_bursts:{1 if chk else 0}"))

        act_raw = stacks_menu.addAction("Auto-stack RAW + JPEG")
        act_raw.setCheckable(True)
        raw_on = (
            bool(ribbon.act_auto_group_raw_jpeg.isChecked())
            if ribbon is not None and hasattr(ribbon, "act_auto_group_raw_jpeg")
            else bool(getattr(main_win, "auto_group_raw_jpeg", False))
        )
        act_raw.setChecked(raw_on)
        act_raw.toggled.connect(lambda chk: _dispatch(f"toggle_auto_group_raw_jpeg:{1 if chk else 0}"))

        stacks_menu.addSeparator()
        stacks_menu.addAction("Expand all stacks", lambda: _dispatch("expand_all_stacks"))
        stacks_menu.addAction("Collapse all stacks", lambda: _dispatch("collapse_all_stacks"))
        stacks_menu.addSeparator()

        act_only = stacks_menu.addAction("View stacks only")
        act_only.setCheckable(True)
        only_on = (
            bool(ribbon.act_view_stacks_only.isChecked())
            if ribbon is not None and hasattr(ribbon, "act_view_stacks_only")
            else bool(getattr(main_win, "_stacks_only", False))
        )
        act_only.setChecked(only_on)
        act_only.toggled.connect(lambda chk: _dispatch(f"toggle_stacks_only:{1 if chk else 0}"))
        return stacks_menu

    def _add_badges_submenu(self, menu: QMenu, main_win: Any) -> QMenu:
        """Add the ribbon-synced 'Badges' submenu to the Gallery background context menu."""
        from src.ui.icon_provider import make_wlpg_icon
        from src.ui.ribbon_menus_helper import BADGE_MENU_ITEMS, populate_badges_menu

        badges_menu = menu.addMenu(make_wlpg_icon("badges", 16), "Badges")
        badges_menu.setFont(QFont("Segoe UI", 9))
        menu._badges_menu = badges_menu

        ribbon = getattr(main_win, "ribbon", None)

        def _dispatch(action_id: str) -> None:
            if ribbon is not None and hasattr(ribbon, "action_triggered"):
                ribbon.action_triggered.emit(action_id)
            elif hasattr(main_win, "on_ribbon_action"):
                main_win.on_ribbon_action(action_id)

        checked_map: dict[str, bool] = {}
        for item in BADGE_MENU_ITEMS:
            if item is None:
                continue
            key, _label, default_val = item
            act_ref = getattr(ribbon, f"act_badge_{key}", None) if ribbon is not None else None
            if act_ref is not None:
                checked_map[key] = bool(act_ref.isChecked())
            else:
                checked_map[key] = bool(getattr(main_win, f"_badge_show_{key}", default_val))

        populate_badges_menu(
            badges_menu,
            lambda k, chk: _dispatch(f"toggle_badge_{k}:{1 if chk else 0}"),
            checked_map=checked_map,
        )
        return badges_menu

    def _on_toggle_group_action(self, group_key: str) -> None:
        if self.catalog_model is not None:
            self.catalog_model.toggle_group_collapsed(group_key)
            self._sync_metrics_and_scrollbar()
            self.viewport().update()

    def collapse_all_groups(self, collapse: bool = True) -> None:
        if self.catalog_model is not None:
            self.catalog_model.collapse_all_groups(collapse)
            self._sync_metrics_and_scrollbar()
            self.viewport().update()

    def select_group_items(self, group_key: str) -> None:
        if self.catalog_model is None:
            return
        if self.catalog_model.is_group_collapsed(group_key):
            self.catalog_model.toggle_group_collapsed(group_key)
            self._sync_metrics_and_scrollbar()
        mids = self.catalog_model.media_ids_for_group(group_key)
        if mids:
            self.set_selected_media_ids(mids)

    def _show_background_context_menu(
        self, global_pos: QPoint, group_key: str | None = None
    ) -> QMenu:
        """Grid background and group header context menu."""
        from src.ui.icon_provider import make_wlpg_icon

        menu = QMenu(self)
        menu.setFont(QFont("Segoe UI", 9))

        # Group-specific actions on top when right-clicked on a group header
        if group_key and self.catalog_model is not None:
            is_collapsed = self.catalog_model.is_group_collapsed(group_key)
            act_toggle = menu.addAction(
                make_wlpg_icon("layout_grid", 16),
                "Expand Group" if is_collapsed else "Collapse Group",
            )
            act_toggle.triggered.connect(lambda: self._on_toggle_group_action(group_key))

            all_collapsed = (
                all(g.collapsed for g in self.catalog_model._groups)
                if self.catalog_model._groups
                else False
            )
            act_collapse_all = menu.addAction(
                make_wlpg_icon("photo_grouping", 16),
                "Expand all groups" if all_collapsed else "Collapse all groups",
            )
            act_collapse_all.triggered.connect(lambda: self.collapse_all_groups(not all_collapsed))

            act_select_group = menu.addAction(make_wlpg_icon("select_all", 16), "Select All Group Items")
            act_select_group.triggered.connect(lambda: self.select_group_items(group_key))

            mw_ref = self.window()
            if hasattr(mw_ref, "save_group_as_album"):
                is_trip_grp = str(getattr(mw_ref, "current_arrange_by", "") or "").lower() in ("trips", "events") or str(group_key).startswith("Trip")
                save_lbl = "Save Trip / Event as Album..." if is_trip_grp else "Save Group as Album..."
                act_save_album = menu.addAction(make_wlpg_icon("pictures_library", 16), save_lbl)
                act_save_album.triggered.connect(
                    lambda: mw_ref.save_group_as_album(
                        group_key,
                        list(self.catalog_model.media_ids_for_group(group_key) or [])
                        if self.catalog_model is not None
                        else [],
                    )
                )
            if hasattr(mw_ref, "_best_shots_ctrl"):
                act_best = menu.addAction(make_wlpg_icon("favourite", 16), "Show Best Shots")
                act_best.triggered.connect(
                    lambda _c=False, gk=group_key: mw_ref._best_shots_ctrl.activate(
                        group_ids=(
                            list(self.catalog_model.media_ids_for_group(gk) or [])
                            if self.catalog_model is not None
                            else []
                        ),
                        group_label=str(gk),
                    )
                )

            menu.addSeparator()

        main_win = self.window()
        is_mw = hasattr(main_win, "rebuild_and_run_query")

        # 1. View ▸ (Layout modes: Grid, All details, Tiles, Mosaic, Masonry)
        view_menu = menu.addMenu(make_wlpg_icon("layout_grid", 16), "View")
        view_menu.setFont(QFont("Segoe UI", 9))
        view_grp = QActionGroup(view_menu)
        view_grp.setExclusive(True)

        curr_layout = str(getattr(self.card_delegate, "_layout_mode", "wlpg_grid") or "wlpg_grid")
        ribbon_ref = getattr(main_win, "ribbon", None) if is_mw else None
        all_details_on = bool(
            ribbon_ref is not None
            and hasattr(ribbon_ref, "chk_all_details")
            and ribbon_ref.chk_all_details.isChecked()
        )
        layouts = [
            ("Grid", "wlpg_grid", False, "layout_grid"),
            ("All details", "wlpg_grid", True, "detail_all"),
            ("Tiles", "tiles", False, "layout_tiles"),
            ("Mosaic", "mosaic", False, "layout_mosaic"),
            ("Masonry", "masonry", False, "layout_masonry"),
        ]
        for label, l_mode, want_all_details, ic_name in layouts:
            act = view_menu.addAction(make_wlpg_icon(ic_name, 16), label)
            act.setCheckable(True)
            view_grp.addAction(act)
            if l_mode == "wlpg_grid":
                act.setChecked(curr_layout == "wlpg_grid" and (all_details_on == want_all_details))
            else:
                act.setChecked(curr_layout == l_mode)

            def _make_layout_handler(mode_val: str, all_det: bool):
                def _apply() -> None:
                    if ribbon_ref is not None and hasattr(ribbon_ref, "set_layout_mode"):
                        ribbon_ref.set_layout_mode(mode_val)
                    elif is_mw and hasattr(main_win, "_on_layout_mode_changed"):
                        main_win._on_layout_mode_changed(mode_val)
                    else:
                        self.set_layout_mode(mode_val)
                    if mode_val == "wlpg_grid" and ribbon_ref is not None and hasattr(ribbon_ref, "chk_all_details"):
                        if ribbon_ref.chk_all_details.isChecked() != all_det:
                            ribbon_ref.chk_all_details.setChecked(all_det)
                return _apply

            act.triggered.connect(_make_layout_handler(l_mode, want_all_details))

        # 2. Group by ▸
        group_menu = menu.addMenu(make_wlpg_icon("calendar", 16), "Group by")
        group_menu.setFont(QFont("Segoe UI", 9))
        grp_group = QActionGroup(group_menu)
        grp_group.setExclusive(True)

        from src.db.repository import GROUP_BY_CRITERIA
        from src.ui.ribbon_menus_helper import filter_group_by_criteria

        curr_group = getattr(main_win, "_group_by", "month") if is_mw else "month"
        has_films = True
        repo = getattr(main_win, "catalog_repo", None) if is_mw else None
        if repo is not None:
            try:
                if hasattr(repo, "has_any_film_mode"):
                    has_films = bool(repo.has_any_film_mode())
                elif hasattr(repo, "query_film_mode_counts"):
                    has_films = bool(repo.query_film_mode_counts())
            except Exception:
                has_films = True
        group_criteria = filter_group_by_criteria(GROUP_BY_CRITERIA, has_films, curr_group)
        grp_icons = {
            "auto": "calendar", "trips": "map_light", "date": "calendar",
            "month": "calendar", "year": "calendar", "time": "calendar",
            "size": "detail_filesize", "image_size": "detail_dimensions",
            "orientation": "orientation", "file_type": "media_type",
            "media_type": "media_type", "rating": "star", "flag": "flag",
            "favourites": "favourite", "folder": "folder", "tag": "tag",
            "people": "person", "published": "published", "geotag": "geotag",
            "camera": "camera", "lens": "camera", "film_mode": "media_type",
            "iso": "camera", "aperture": "camera",
            "focal_length": "camera", "colour": "color_adjust", "none": "layout_grid",
        }
        curr_grp_rev = getattr(main_win, "_group_reverse", False) if is_mw else False
        curr_sort = getattr(main_win, "_sort_by", "date") if is_mw else "date"
        curr_sort_rev = getattr(main_win, "_sort_reverse", False) if is_mw else False

        checked_any = False
        for label, mode_key in group_criteria:
            act = group_menu.addAction(make_wlpg_icon(grp_icons.get(mode_key, "calendar"), 16), label)
            act.setCheckable(True)
            grp_group.addAction(act)
            if mode_key == curr_group:
                act.setChecked(True)
                checked_any = True

            def _make_group_handler(mode_val: str):
                return lambda: (
                    main_win.set_group_by(mode_val)
                    if is_mw and hasattr(main_win, "set_group_by")
                    else None
                )

            act.triggered.connect(_make_group_handler(mode_key))

        if not checked_any and grp_group.actions():
            # Fallback check first action if somehow none matched
            grp_group.actions()[0].setChecked(True)

        group_menu.addSeparator()

        act_asc = group_menu.addAction("Ascending")
        act_asc.setCheckable(True)
        act_desc = group_menu.addAction("Descending")
        act_desc.setCheckable(True)
        dir_grp = QActionGroup(group_menu)
        dir_grp.setExclusive(True)
        dir_grp.addAction(act_asc)
        dir_grp.addAction(act_desc)
        if curr_grp_rev:
            act_desc.setChecked(True)
        else:
            act_asc.setChecked(True)

        if is_mw and hasattr(main_win, "set_group_by"):
            act_asc.triggered.connect(lambda: main_win.set_group_by(getattr(main_win, "_group_by", "month"), False))
            act_desc.triggered.connect(lambda: main_win.set_group_by(getattr(main_win, "_group_by", "month"), True))

        # 3. Sort by ▸
        sort_menu = menu.addMenu(make_wlpg_icon("reverse_sort", 16), "Sort by")
        sort_menu.setFont(QFont("Segoe UI", 9))
        sort_grp = QActionGroup(sort_menu)
        sort_grp.setExclusive(True)

        from src.db.repository import SORT_BY_CRITERIA
        sort_icons = {
            "date": "calendar", "name": "name", "rating": "star",
            "size": "detail_filesize", "media_type": "media_type",
        }
        for label, mode_key in SORT_BY_CRITERIA:
            act = sort_menu.addAction(make_wlpg_icon(sort_icons.get(mode_key, "calendar"), 16), label)
            act.setCheckable(True)
            sort_grp.addAction(act)
            if mode_key == curr_sort:
                act.setChecked(True)

            def _make_sort_handler(mode_val: str):
                return lambda: (
                    main_win.set_sort_by(mode_val)
                    if is_mw and hasattr(main_win, "set_sort_by")
                    else None
                )

            act.triggered.connect(_make_sort_handler(mode_key))

        sort_menu.addSeparator()
        act_sort_asc = sort_menu.addAction("Ascending")
        act_sort_asc.setCheckable(True)
        act_sort_desc = sort_menu.addAction("Descending")
        act_sort_desc.setCheckable(True)
        sort_dir_grp = QActionGroup(sort_menu)
        sort_dir_grp.setExclusive(True)
        sort_dir_grp.addAction(act_sort_asc)
        sort_dir_grp.addAction(act_sort_desc)
        if curr_sort_rev:
            act_sort_desc.setChecked(True)
        else:
            act_sort_asc.setChecked(True)

        if is_mw and hasattr(main_win, "set_sort_by"):
            act_sort_asc.triggered.connect(lambda: main_win.set_sort_by(getattr(main_win, "_sort_by", "date"), False))
            act_sort_desc.triggered.connect(lambda: main_win.set_sort_by(getattr(main_win, "_sort_by", "date"), True))

        stacks_menu = self._add_stacks_submenu(menu, main_win)
        badges_menu = self._add_badges_submenu(menu, main_win)
        menu._submenus = [view_menu, group_menu, sort_menu, stacks_menu, badges_menu]

        menu.addSeparator()

        # 4. Show Index (Plain checkable toggle — replaces legacy Table of contents)
        act_scrubber = menu.addAction("Show Index")
        act_scrubber.setCheckable(True)
        act_scrubber.setChecked(self.is_group_index_enabled())
        act_scrubber.toggled.connect(self.set_group_index_enabled)

        menu.addSeparator()

        # 5. Refresh
        act_refresh = menu.addAction(make_wlpg_icon("rotate_cw", 16), "Refresh")
        if is_mw:
            def _do_refresh():
                main_win.refresh_navigation_and_autocomplete()
                main_win.rebuild_and_run_query()
            act_refresh.triggered.connect(_do_refresh)

        # 6. Paste (enabled only when clipboard has files AND a single valid folder is active)
        from src.ui.folder_clipboard_ops import (
            has_pasteable_clipboard_files,
            resolve_paste_target_folder,
        )

        act_paste = menu.addAction(make_wlpg_icon("paste", 16), "Paste")
        act_paste.setShortcut("Ctrl+V")
        can_paste = bool(
            is_mw
            and has_pasteable_clipboard_files(main_win)
            and resolve_paste_target_folder(main_win) is not None
        )
        act_paste.setEnabled(can_paste)
        if can_paste and hasattr(main_win, "paste_from_clipboard"):
            act_paste.triggered.connect(main_win.paste_from_clipboard)

        # 7. Select all
        act_select_all = menu.addAction(make_wlpg_icon("select_all", 16), "Select all")
        act_select_all.setShortcut("Ctrl+A")
        if is_mw and hasattr(main_win, "select_all_items"):
            act_select_all.triggered.connect(main_win.select_all_items)
        else:
            act_select_all.triggered.connect(self.selectAll)

        if not getattr(self, "_suppress_menu_exec", False):
            _mw_ref = self.window()
            if hasattr(_mw_ref, "ribbon") and hasattr(_mw_ref.ribbon, "_apply_menu_polish"):
                _mw_ref.ribbon._apply_menu_polish(menu)
            menu.exec(global_pos)
        return menu

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.ControlModifier:
            delta = 16 if event.angleDelta().y() > 0 else -16
            self.set_thumbnail_size(self._thumb_size + delta)
            event.accept()
            return
        sb = self.verticalScrollBar()
        step = max(48, (self._thumb_size // 2))
        if event.angleDelta().y() > 0:
            sb.setValue(sb.value() - step)
        elif event.angleDelta().y() < 0:
            sb.setValue(sb.value() + step)
        event.accept()

    # -------------------------------------------------------------------------
    # Visible Viewport Prefetch Range & Selection Helpers
    # -------------------------------------------------------------------------
    def visible_media_ids(self, buffer_rows: int = 4) -> list[int]:
        """Calculates the exact media_ids currently visible in the viewport plus buffer_rows."""
        if self.catalog_model is None or self.catalog_model.rowCount() == 0:
            return []

        if (
            self.catalog_model.layout_mode in ("mosaic", "masonry")
            and not self.catalog_model._mosaic_raw
        ):
            self._sync_metrics_and_scrollbar()

        _, cell_h = self._cell_dimensions()
        row_h = max(cell_h, self._thumb_size) if self.catalog_model.layout_mode in ("mosaic", "masonry") else cell_h
        buf_px = max(240, buffer_rows * row_h)
        scroll_y = max(0, self.verticalScrollBar().value())
        vp_h = max(cell_h, self.viewport().height())

        vrows = self.catalog_model.visible_vrows_in_rect(
            max(0, scroll_y - buf_px), scroll_y + vp_h + buf_px
        )
        media_ids: list[int] = []
        for vrow in vrows:
            idx = self.catalog_model.index(vrow, 0)
            mid = self.catalog_model.media_id_at(idx)
            if mid is not None:
                media_ids.append(mid)
        return media_ids

    def _emit_visible_range(self) -> None:
        self.viewport_range_changed.emit(self.visible_media_ids(buffer_rows=4))

    def _on_model_reset(self) -> None:
        self._sync_metrics_and_scrollbar()
        self._scroll_debounce.start()

    def selected_media_ids(self) -> list[int]:
        sel_model = self.selectionModel()
        if sel_model is None or self.catalog_model is None:
            return []
        return self.catalog_model.get_media_ids_for_selection(sel_model.selection())

    def set_cut_media_ids(self, media_ids: set[int] | list[int] | tuple[int, ...]) -> None:
        """Marks media IDs as cut (faded) in the thumbnail grid and repaints."""
        new_set = {int(mid) for mid in media_ids}
        delegate = self.itemDelegate()
        if delegate is not None and hasattr(delegate, "cut_media_ids"):
            if new_set != delegate.cut_media_ids:
                delegate.cut_media_ids = new_set
                self.viewport().update()

    def cut_media_ids(self) -> set[int]:
        """Returns the set of media IDs currently marked as cut."""
        delegate = self.itemDelegate()
        if delegate is not None and hasattr(delegate, "cut_media_ids"):
            return set(delegate.cut_media_ids)
        return set()

    def set_basket_media_ids(self, media_ids: set[int] | list[int] | tuple[int, ...]) -> None:
        """Update top-left Image Basket badges on cards without rebuilding the model."""
        new_set = {int(mid) for mid in media_ids}
        delegate = self.itemDelegate()
        if delegate is not None and hasattr(delegate, "_basket_media_ids"):
            if new_set != delegate._basket_media_ids:
                delegate._basket_media_ids = new_set
                self.viewport().update()

    def selected_records(self) -> list[MediaItemRecord]:
        sel_model = self.selectionModel()
        if sel_model is None or self.catalog_model is None:
            return []
        return self.catalog_model.get_records_for_selection(sel_model.selection())

    def lead_selected_media_id(self) -> int | None:
        if self.catalog_model is None:
            return None
        ids = self.selected_media_ids()
        if not ids:
            return None
        curr = self.currentIndex()
        if curr.isValid():
            mid = self.catalog_model.media_id_at(curr)
            if mid is not None and mid in ids:
                return mid
        return ids[-1]

    def on_card_checkbox_toggled(self, media_id: int, checked: bool) -> None:
        if self.catalog_model is None:
            return
        idx = self.catalog_model.index_for_media_id(media_id)
        if not idx.isValid() or self.selectionModel() is None:
            return
        sel_model = self.selectionModel()
        flag = (
            sel_model.SelectionFlag.Select
            if checked
            else sel_model.SelectionFlag.Deselect
        )
        sel_model.select(idx, flag)
        if checked:
            sel_model.setCurrentIndex(idx, sel_model.SelectionFlag.NoUpdate)

    def _on_selection_changed(self, _selected, _deselected) -> None:
        if self.catalog_model is None:
            return
        self.clear_edit_preview_pixmaps()
        ids = self.selected_media_ids()
        self.catalog_model.set_selected_media_ids(ids)
        lead_id = self.lead_selected_media_id()
        self.selection_ids_changed.emit(ids, lead_id if lead_id is not None else -1)
        self.viewport().update()

    def _on_current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self.catalog_model is None or not current.isValid():
            return
        if self.selectionModel() is not None and self.selectionModel().isSelected(current):
            ids = self.selected_media_ids()
            lead_id = self.lead_selected_media_id()
            self.selection_ids_changed.emit(ids, lead_id if lead_id is not None else -1)

    def select_media_id(self, media_id: int) -> None:
        """Selects a specific media_id in the grid and scrolls it into view."""
        if self.catalog_model is None or self.selectionModel() is None:
            return
        idx = self.catalog_model.index_for_media_id(media_id)
        if idx.isValid():
            self.selectionModel().clearSelection()
            self.selectionModel().select(idx, self.selectionModel().SelectionFlag.Select)
            self.selectionModel().setCurrentIndex(idx, self.selectionModel().SelectionFlag.NoUpdate)
            crect = self.catalog_model.item_rect(idx.row())
            if crect.isValid():
                sb = self.verticalScrollBar()
                sb.setValue(max(0, crect.top() - 40))
            self.viewport().update()

    def set_selected_media_ids(
        self,
        media_ids: Sequence[int],
        scroll_lead: bool = False,
        focus_media_id: int | None = None,
    ) -> None:
        """Restores or sets selection to multiple media_ids using coalesced contiguous ranges."""
        if self.catalog_model is None or self.selectionModel() is None:
            return
        sel_model = self.selectionModel()
        sel_model.blockSignals(True)
        sel_model.clearSelection()
        first_valid: QModelIndex | None = None
        vrows: list[int] = []
        for mid in media_ids:
            idx = self.catalog_model.index_for_media_id(mid)
            if idx.isValid():
                if first_valid is None:
                    first_valid = idx
                vrows.append(idx.row())
        if vrows:
            sorted_rows = sorted(set(vrows))
            sel = QItemSelection()
            run_start = sorted_rows[0]
            run_prev = run_start
            for row in sorted_rows[1:]:
                if row == run_prev + 1:
                    run_prev = row
                else:
                    sel.select(
                        self.catalog_model.index(run_start, 0),
                        self.catalog_model.index(run_prev, 0),
                    )
                    run_start = row
                    run_prev = row
            sel.select(
                self.catalog_model.index(run_start, 0),
                self.catalog_model.index(run_prev, 0),
            )
            sel_model.select(sel, sel_model.SelectionFlag.Select)
        focus_idx: QModelIndex | None = None
        if focus_media_id is not None:
            cand_idx = self.catalog_model.index_for_media_id(int(focus_media_id))
            if cand_idx.isValid():
                focus_idx = cand_idx
        target_curr = focus_idx if focus_idx is not None else first_valid
        if target_curr is not None and target_curr.isValid():
            sel_model.setCurrentIndex(target_curr, sel_model.SelectionFlag.NoUpdate)
        sel_model.blockSignals(False)
        ids = self.selected_media_ids()
        self.catalog_model.set_selected_media_ids(ids)
        lead_id = self.lead_selected_media_id()
        self.selection_ids_changed.emit(ids, lead_id if lead_id is not None else -1)
        scroll_target = target_curr if (scroll_lead and target_curr is not None and target_curr.isValid()) else None
        if scroll_target is not None:
            crect = self.catalog_model.item_rect(scroll_target.row())
            if crect.isValid():
                sb = self.verticalScrollBar()
                sb.setValue(max(0, crect.top() - 40))
        self.viewport().update()


# Backwards compatibility alias
WLPGCardDelegate = MediaCardDelegate


