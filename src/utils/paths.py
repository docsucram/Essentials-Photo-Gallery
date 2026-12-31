"""
Path and resource resolution helpers for development and frozen PyInstaller bundles.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import sqlite3
import sys
from pathlib import Path

APP_DATA_DIR_NAME = "EssentialsPhotoGallery"
LEGACY_APP_DATA_DIR_NAME = "PhotoGallery"
_log = logging.getLogger(__name__)


def is_frozen() -> bool:
    """Returns True if the application is running inside a PyInstaller or cx_Freeze bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


_CACHED_BUNDLE_DIR: Path | None = None


def get_bundle_dir() -> Path:
    """Returns the root directory where bundled assets live."""
    global _CACHED_BUNDLE_DIR
    if _CACHED_BUNDLE_DIR is not None:
        return _CACHED_BUNDLE_DIR
    if is_frozen():
        _CACHED_BUNDLE_DIR = Path(getattr(sys, "_MEIPASS"))
    else:
        # In dev mode, project root is 2 levels up from src/utils/
        _CACHED_BUNDLE_DIR = Path(__file__).resolve().parents[2]
    return _CACHED_BUNDLE_DIR


def get_resource_path(relative_path: str | Path) -> Path:
    """
    Returns an absolute path to a resource file, resolving correctly in both
    standard Python development environments and frozen PyInstaller packages.
    """
    return get_bundle_dir() / relative_path


def _resolve_app_data_dir(dir_name: str) -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / dir_name
        return Path.home() / "AppData" / "Local" / dir_name
    return Path.home() / ".local" / "share" / dir_name


def _is_empty_or_missing_catalog(db_path: Path) -> bool:
    """Return True if *db_path* does not exist, is 0 bytes, or is an empty catalog (0 media, 0 folders)."""
    if not db_path.is_file():
        return True
    try:
        if db_path.stat().st_size == 0:
            return True
        with contextlib.closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('media', 'folders')"
            )
            tables = {row[0] for row in cur.fetchall()}
            if not tables:
                return True
            for tbl in ("media", "folders"):
                if tbl in tables:
                    count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                    if int(count) > 0:
                        return False
            return True
    except (OSError, sqlite3.Error):
        # If we cannot verify the target catalog is empty, never overwrite it.
        return False


def migrate_legacy_appdata_if_needed(
    *,
    legacy_dir: Path | None = None,
    new_dir: Path | None = None,
) -> bool:
    """
    One-time silent migration moving legacy %LOCALAPPDATA%/PhotoGallery to
    %LOCALAPPDATA%/EssentialsPhotoGallery.
    - If target does not exist: fast os.rename(legacy, target).
    - If target already exists (e.g., created by early startup logs or a crash before
      catalog.db was populated) and legacy contains db/catalog.db while target's
      db/catalog.db is missing or empty (0 media rows, 0 folders): merge legacy contents
      into target without overwriting any populated catalog.db or existing log files.
    Strictly Qt-free. Returns True if migration succeeded, False otherwise.
    """
    if legacy_dir is None and new_dir is None and "PYTEST_CURRENT_TEST" in os.environ:
        return False

    legacy = Path(legacy_dir) if legacy_dir is not None else _resolve_app_data_dir(LEGACY_APP_DATA_DIR_NAME)
    target = Path(new_dir) if new_dir is not None else _resolve_app_data_dir(APP_DATA_DIR_NAME)

    if not legacy.exists():
        return False

    if not target.exists():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.rename(legacy, target)
            _log.info("Migrated legacy AppData directory from %s to %s", legacy, target)
            return True
        except OSError as exc:
            _log.warning(
                "Failed to migrate legacy AppData directory %s -> %s (%s); keeping legacy folder intact.",
                legacy,
                target,
                exc,
            )
            return False

    legacy_db = legacy / "db" / "catalog.db"
    target_db = target / "db" / "catalog.db"
    if not legacy_db.is_file() or not _is_empty_or_missing_catalog(target_db):
        return False

    try:
        moved_any = False
        for entry in list(legacy.iterdir()):
            dest = target / entry.name
            if entry.name == "db" and entry.is_dir():
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.move(str(entry), str(dest))
                moved_any = True
            elif not dest.exists():
                shutil.move(str(entry), str(dest))
                moved_any = True
            elif entry.is_dir() and dest.is_dir():
                for sub in list(entry.iterdir()):
                    sub_dest = dest / sub.name
                    if not sub_dest.exists():
                        shutil.move(str(sub), str(sub_dest))
                        moved_any = True
        if moved_any:
            _log.info("Merged legacy AppData directory %s into existing %s", legacy, target)
            try:
                if not any(legacy.iterdir()):
                    legacy.rmdir()
            except OSError:
                pass
        return moved_any
    except OSError as exc:
        _log.warning(
            "Failed to merge legacy AppData directory %s -> %s (%s); keeping remaining legacy files intact.",
            legacy,
            target,
            exc,
        )
        return False


def get_app_data_dir() -> Path:
    """
    Returns the persistent user data directory in %LOCALAPPDATA%/EssentialsPhotoGallery
    (or ~/.local/share/EssentialsPhotoGallery on Linux). Creates the directory if missing.
    """
    p = _resolve_app_data_dir(APP_DATA_DIR_NAME)
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_logs_dir(create: bool = False) -> Path:
    """
    Returns the canonical per-user application logs directory
    (%LOCALAPPDATA%/EssentialsPhotoGallery/logs on Windows, or
    ~/.local/share/EssentialsPhotoGallery/logs on Linux), used identically in
    frozen/installed and dev builds. Creates the directory only when *create* is True.
    """
    logs_dir = _resolve_app_data_dir(APP_DATA_DIR_NAME) / "logs"
    if create:
        logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def rewrite_legacy_appdata_prefix(path_str: str) -> str:
    """
    If *path_str* points inside the legacy AppData folder (%LOCALAPPDATA%/EssentialsPhotoGallery/...),
    rewrite that prefix to %LOCALAPPDATA%/EssentialsPhotoGallery/... preserving the suffix.
    """
    raw = str(path_str or "").strip()
    if not raw:
        return raw
    legacy_root = _resolve_app_data_dir(LEGACY_APP_DATA_DIR_NAME)
    new_root = _resolve_app_data_dir(APP_DATA_DIR_NAME)
    legacy_norm = os.path.normcase(os.path.normpath(str(legacy_root)))
    cand_norm = os.path.normcase(os.path.normpath(raw))
    sep = os.sep
    if cand_norm == legacy_norm:
        return str(new_root)
    if cand_norm.startswith(legacy_norm.rstrip("\\/") + sep):
        rel = os.path.normpath(raw)[len(os.path.normpath(str(legacy_root)).rstrip("\\/")) + 1 :]
        return str(new_root / rel)
    return raw


def get_custom_db_dir() -> Path | None:
    """Returns the user-configured custom database directory from QSettings, or None if using default."""
    try:
        from PySide6.QtCore import QSettings

        raw = str(QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery").value("storage/custom_db_dir", "") or "").strip()
        if raw:
            return Path(raw)
    except Exception:
        pass
    return None


def set_custom_db_dir(path: Path | str | None) -> None:
    """Persists or clears the custom database directory in QSettings."""
    from PySide6.QtCore import QSettings

    settings = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
    if path is None or not str(path).strip():
        settings.remove("storage/custom_db_dir")
    else:
        settings.setValue("storage/custom_db_dir", str(Path(path)))
    settings.sync()


def is_cloud_or_network_path(path: Path | str) -> bool:
    """
    Returns True if ``path`` points to a UNC network share (\\\\server\\...) or sits inside
    a cloud-synced folder (OneDrive, Dropbox, Google Drive, iCloudDrive) where SQLite WAL locking is unsafe.
    """
    s = str(path).strip()
    if s.startswith("\\\\") or s.startswith("//"):
        return True
    lowered_parts = [part.lower() for part in Path(s).parts]
    cloud_markers = ("onedrive", "dropbox", "google drive", "googledrive", "iclouddrive", "icloud drive")
    return any(any(marker in part for marker in cloud_markers) for part in lowered_parts)


def get_default_db_dir(*, ignore_custom: bool = False) -> Path:
    """
    Returns the directory where catalog.db and thumbnails.db should be stored.
    Respects ``storage/custom_db_dir`` when configured (outside pytest unless ``ignore_custom=True``).
    In frozen/production mode, defaults to %LOCALAPPDATA%/EssentialsPhotoGallery/db to avoid
    Windows 'Program Files' write-permission errors. In dev mode, prefers local 'db/'
    if writable, falling back to user AppData.
    """
    if not ignore_custom and "PYTEST_CURRENT_TEST" not in os.environ:
        custom = get_custom_db_dir()
        if custom is not None:
            try:
                if custom.exists() or (custom.parent.exists() and not is_volume_offline(custom)):
                    custom.mkdir(parents=True, exist_ok=True)
                    return custom
            except OSError:
                return custom

    if is_frozen():
        db_dir = get_app_data_dir() / "db"
    else:
        local_db = get_bundle_dir() / "db"
        try:
            local_db.mkdir(parents=True, exist_ok=True)
            test_file = local_db / ".write_test"
            test_file.touch()
            test_file.unlink()
            return local_db
        except (PermissionError, OSError):
            db_dir = get_app_data_dir() / "db"

    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir


def get_schema_path() -> Path:
    """Returns the absolute path to db/schema.sql."""
    return get_resource_path("db/schema.sql")


def get_icons_dir() -> Path:
    """Returns the absolute path to assets/icons/."""
    return get_resource_path("assets/icons")


def get_themes_dir() -> Path:
    """Returns the absolute path to assets/themes/."""
    return get_resource_path("assets/themes")


# Windows cloud placeholder / OneDrive Files On-Demand attribute bitmasks.
# Reading these flags via os.stat() never triggers cloud file hydration.
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
_CLOUD_ONLY_ATTR_MASK = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


def is_cloud_only_stat(st: os.stat_result | None) -> bool:
    """
    Returns True if stat attributes indicate an online-only cloud placeholder
    (e.g., Windows OneDrive Files On-Demand) whose content is not resident locally.
    """
    if st is None:
        return False
    attrs = getattr(st, "st_file_attributes", 0) or 0
    return bool(int(attrs) & _CLOUD_ONLY_ATTR_MASK)


def is_cloud_only_file(path: Path | str) -> bool:
    """
    Checks live filesystem attributes without opening the file or triggering
    an OS cloud-placeholder download (OneDrive Files On-Demand).
    """
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    return is_cloud_only_stat(st)


def is_volume_offline(path: Path | str) -> bool:
    """
    Returns True if the drive/UNC share hosting `path` is currently unplugged or unreachable
    (distinct from a folder/file that was genuinely deleted on a mounted drive).
    """
    p = Path(path)
    anchor = p.anchor
    if anchor:
        try:
            return not os.path.exists(anchor)
        except OSError:
            return True
    return False


def _dir_has_entries(p: Path) -> bool:
    try:
        with os.scandir(p) as it:
            for entry in it:
                if not entry.name.startswith(".") and entry.name.lower() != "desktop.ini":
                    return True
    except OSError:
        return False
    return False


def _query_windows_known_pictures_dir() -> Path | None:
    """Query Windows SHGetKnownFolderPath(FOLDERID_Pictures) if running on Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_Pictures = {33E28130-4E1E-4676-835A-98395C3BC3BB}
        guid = _GUID(
            0x33E28130,
            0x4E1E,
            0x4676,
            (ctypes.c_ubyte * 8)(0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB),
        )
        path_ptr = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(path_ptr)
        )
        if hr == 0 and path_ptr.value:
            known_p = Path(path_ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
            if known_p.is_dir():
                return known_p
    except Exception:
        pass
    return None


def get_user_pictures_dir() -> Path:
    """
    Returns the user's real Pictures directory, respecting Windows Known Folder
    redirection (e.g. OneDrive Known Folder Move -> C:/Users/<user>/OneDrive/Pictures).
    If the default Pictures folder is an empty stub while OneDrive/Pictures has files,
    automatically prefers the populated OneDrive/Pictures folder.
    """
    candidates: list[Path] = []

    known_p = _query_windows_known_pictures_dir()
    if known_p is not None:
        candidates.append(known_p)

    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        od = os.environ.get(env_key)
        if od:
            od_pics = Path(od) / "Pictures"
            if od_pics.is_dir() and od_pics not in candidates:
                candidates.append(od_pics)

    home_od_pics = Path.home() / "OneDrive" / "Pictures"
    if home_od_pics.is_dir() and home_od_pics not in candidates:
        candidates.append(home_od_pics)

    local_pics = Path.home() / "Pictures"
    if local_pics.is_dir() and local_pics not in candidates:
        candidates.append(local_pics)

    # Prefer the first candidate that actually has files/subfolders
    for cand in candidates:
        if _dir_has_entries(cand):
            return cand
    if candidates:
        return candidates[0]
    return Path.home()
