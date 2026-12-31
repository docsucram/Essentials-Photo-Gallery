"""
Pure-Python Import Engine for Essentials Photo Gallery (v0.40.0).

Strictly Qt-free and cv2-free so cold-boot and architecture boundary guards stay clean.
Provides:
- Smart source discovery (MTP/PTP cameras & phones, SD cards / removable drives,
  OneDrive Camera Roll, Dropbox Camera Uploads, iCloud Photos Downloads, recent folders)
- Cloud-safe folder scanner & 3-tier duplicate classifier (import_history + catalog exact + modified)
- RAW+JPEG pairing into unified primary/companion candidates
- Flexible folder & filename template engine with existing-folder detection
- Offline reverse-geocode location suggestions
- Atomic, byte-size-verified transfer executor with optional dual-copy backup & resume ledger
"""

from __future__ import annotations

import calendar
import ctypes
import json
import logging
import os
import re
import shutil
import string
import sys
import time
import uuid
from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from src.core.date_repair import parse_date_from_filename
from src.utils.paths import is_cloud_only_file, is_cloud_only_stat
from src.utils.runtime_helpers import safe_fromtimestamp
from src.utils.wpd_mtp import (
    MtpDeviceSession,
    MtpDisconnectedError,
    enumerate_mtp_devices,
)

logger = logging.getLogger(__name__)

SourceKind = Literal["mtp", "sd_card", "cloud_upload", "phone_link", "folder"]
DupStatus = Literal["new", "imported_before", "in_library_exact", "in_library_modified"]
RawJpegMode = Literal["both", "raw_only", "jpg_only"]

RAW_EXT_SET: frozenset[str] = frozenset({
    ".raf", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".dng",
    ".orf", ".ori", ".rw2", ".rwl", ".raw", ".pef", ".srw", ".3fr",
    ".mrw", ".sr2", ".srf", ".x3f", ".erf", ".kdc", ".dcr", ".mos",
    ".mef", ".iiq", ".gpr",
})

JPEG_EXT_SET: frozenset[str] = frozenset({".jpg", ".jpeg", ".jfif"})

SUPPORTED_PHOTO_EXTS: frozenset[str] = (
    frozenset({
        ".jpg", ".jpeg", ".jfif", ".png", ".tif", ".tiff", ".webp", ".bmp",
        ".ico", ".heic", ".heif", ".avif", ".jxl", ".jxr", ".wdp", ".hdp",
    })
    | RAW_EXT_SET
)

SUPPORTED_VIDEO_EXTS: frozenset[str] = frozenset({
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".flv", ".webm",
    ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".asf", ".mod",
})

SUPPORTED_MEDIA_EXTS: frozenset[str] = SUPPORTED_PHOTO_EXTS | SUPPORTED_VIDEO_EXTS

_SKIP_DIR_NAMES: frozenset[str] = frozenset({
    ".thumbnails",
    ".thumbdata",
    ".trash",
    ".trashed",
    "$recycle.bin",
    "system volume information",
    ".originalfiles",
})

FOLDER_TEMPLATE_PRESETS: dict[str, str] = {
    "ym": "{YYYY}_{MM}",
    "ym_event": "{YYYY}_{MM}{_event}",
    "ymd_event": "{YYYY}-{MM}-{DD}{_event}",
    "single": "{event}",
    "year_ymd_event": "{YYYY}/{YYYY}-{MM}-{DD}{_event}",
    "year_ym": "{YYYY}/{YYYY}_{MM}",
    "year_md_event": "{YYYY}/{MM}_{DD}{_event}",
    "year_event_or_loc": "{YYYY}/{event_or_location}",
}

_WIN_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MULTISPACE_RE = re.compile(r"[ \t]+")
_DUP_SEP_RE = re.compile(r"([_\- ])\1+")


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class ImportSourceInfo:
    source_id: str
    label: str
    kind: SourceKind
    path: Path | None = None
    mtp_device_id: str | None = None
    mtp_device_name: str | None = None
    has_dcim: bool = False
    cloud_root: Path | None = None
    is_pinned: bool = False
    drive_root: Path | None = None


@dataclass
class ImportCandidate:
    item_id: str
    source_key: str
    source_path: Path
    filename: str
    stem: str
    ext: str
    file_size: int
    date_taken: datetime
    is_video: bool
    is_raw: bool
    is_cloud_only: bool
    dup_status: DupStatus
    selected: bool
    rating: int = 0
    flag: int = 0
    rotation_deg: int = 0
    gps_lat: float | None = None
    gps_lon: float | None = None
    camera_model: str = ""
    mtp_device_id: str | None = None
    mtp_object_id: str | None = None
    thumbnail_bytes: bytes | None = None
    companion_item: ImportCandidate | None = None


@dataclass
class ImportPlanEntry:
    candidate: ImportCandidate
    dest_dir: Path
    dest_path: Path
    rel_folder: str
    backup_path: Path | None = None
    role: Literal["primary", "companion"] = "primary"
    rating: int = 0
    flag: int = 0
    rotation_deg: int = 0


@dataclass
class ImportTransferSummary:
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    disconnected: bool = False
    remaining: int = 0
    created_folders: list[Path] = field(default_factory=list)
    imported_media_paths: list[Path] = field(default_factory=list)
    imported_entries: list[tuple[Path, ImportPlanEntry]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    batch_id: str | None = None


_EXIF_NORMAL_CYCLE: tuple[int, ...] = (1, 6, 3, 8)
_EXIF_MIRROR_CYCLE: tuple[int, ...] = (2, 7, 4, 5)


def compose_exif_orientation(base_orientation: int, rotation_deg: int) -> int:
    """
    Rotates a standard EXIF orientation (1..8) clockwise by `rotation_deg` (0/90/180/270)
    without re-encoding JPEG pixels or touching RAW data.
    """
    base = int(base_orientation) if 1 <= int(base_orientation or 1) <= 8 else 1
    steps = (int(rotation_deg or 0) % 360) // 90
    if steps == 0:
        return base
    if base in _EXIF_NORMAL_CYCLE:
        idx = _EXIF_NORMAL_CYCLE.index(base)
        return _EXIF_NORMAL_CYCLE[(idx + steps) % 4]
    idx = _EXIF_MIRROR_CYCLE.index(base)
    return _EXIF_MIRROR_CYCLE[(idx + steps) % 4]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _dt_to_epoch(dt: datetime | None) -> int | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return int(dt.astimezone(timezone.utc).timestamp())
    return int(calendar.timegm(dt.timetuple()))


def _candidate_epochs(dt: datetime | None) -> tuple[int, ...]:
    if dt is None:
        return ()
    if dt.tzinfo is not None:
        return (int(dt.astimezone(timezone.utc).timestamp()),)
    utc_ep = int(calendar.timegm(dt.timetuple()))
    try:
        loc_ep = int(dt.timestamp())
    except (OverflowError, OSError, ValueError):
        return (utc_ep,)
    return (utc_ep,) if utc_ep == loc_ep else (utc_ep, loc_ep)


def _sanitize_segment(text: str) -> str:
    cleaned = _WIN_ILLEGAL_CHARS_RE.sub(" ", str(text or ""))
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" .-_")
    cleaned = _DUP_SEP_RE.sub(r"\1", cleaned).strip(" .")
    return cleaned


def _exif_rational_to_float(val: Any) -> float | None:
    try:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, tuple) and len(val) == 2 and float(val[1]) != 0:
            return float(val[0]) / float(val[1])
        return float(val)
    except Exception:
        return None


def _dms_to_decimal(dms: Any, ref: str) -> float | None:
    try:
        if not dms or len(dms) != 3:
            return None
        d = _exif_rational_to_float(dms[0])
        m = _exif_rational_to_float(dms[1])
        s = _exif_rational_to_float(dms[2])
        if d is None or m is None or s is None:
            return None
        dec = d + (m / 60.0) + (s / 3600.0)
        if str(ref or "").strip().upper() in ("S", "W"):
            dec = -dec
        return dec
    except Exception:
        return None


def _read_local_exif_metadata(path: Path) -> tuple[datetime | None, str, float | None, float | None]:
    """Reads (date_taken, camera_model, lat, lon) via Pillow without cv2."""
    dt: datetime | None = None
    camera_model = ""
    lat: float | None = None
    lon: float | None = None
    try:
        from PIL import Image

        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return None, "", None, None

            model_raw = exif.get(272)  # Model
            if model_raw:
                camera_model = str(model_raw).strip("\x00 ").strip()

            dt_raw: str | None = None
            try:
                exif_ifd = exif.get_ifd(0x8769)
                if exif_ifd:
                    dt_raw = exif_ifd.get(36867) or exif_ifd.get(36868)
            except Exception:
                pass
            if not dt_raw:
                dt_raw = exif.get(36867) or exif.get(306)
            if dt_raw:
                s = str(dt_raw).strip("\x00 ").strip()
                for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S.%f"):
                    try:
                        dt = datetime.strptime(s[:19], fmt)
                        break
                    except ValueError:
                        continue

            try:
                gps_ifd = exif.get_ifd(0x8825)
                if gps_ifd:
                    lat = _dms_to_decimal(gps_ifd.get(2), gps_ifd.get(1, ""))
                    lon = _dms_to_decimal(gps_ifd.get(4), gps_ifd.get(3, ""))
            except Exception:
                pass
    except Exception:
        pass
    return dt, camera_model, lat, lon


def _atomic_copy_file(
    src: Path,
    dest: Path,
    expected_size: int = 0,
    *,
    capture_dt: datetime | None = None,
) -> int:
    """Copies src -> temp sibling -> verifies size -> atomic os.replace -> restores mtime."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".__imp_{os.getpid()}_{uuid.uuid4().hex[:8]}{dest.suffix}"
    total_written = 0
    try:
        with open(src, "rb") as f_src, open(tmp_path, "wb") as f_dst:
            while True:
                chunk = f_src.read(1024 * 1024)
                if not chunk:
                    break
                f_dst.write(chunk)
                total_written += len(chunk)
        if expected_size > 0 and total_written != expected_size:
            raise OSError(
                f"Byte size mismatch copying {src.name}: got {total_written}, expected {expected_size}"
            )
        os.replace(tmp_path, dest)
        if capture_dt is not None:
            try:
                ts = float(capture_dt.timestamp())
                if ts >= 0:
                    os.utime(dest, (ts, ts))
            except (OSError, ValueError, OverflowError):
                pass
        else:
            try:
                shutil.copystat(src, dest)
            except OSError:
                pass
        return total_written
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Smart source discovery
# ---------------------------------------------------------------------------

def _iter_windows_removable_drives() -> list[tuple[Path, bool]]:
    """Returns [(drive_root, has_dcim), ...] for Windows removable drives (GetDriveTypeW == 2)."""
    if sys.platform != "win32":
        return []
    drives: list[tuple[Path, bool]] = []
    try:
        kernel32 = ctypes.windll.kernel32
        bitmask = kernel32.GetLogicalDrives()
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = string.ascii_uppercase[idx]
            root = Path(f"{letter}:\\")
            if kernel32.GetDriveTypeW(str(root)) != 2:  # DRIVE_REMOVABLE
                continue
            try:
                has_dcim = (root / "DCIM").is_dir()
            except OSError:
                has_dcim = False
            drives.append((root, has_dcim))
    except Exception as exc:
        logger.debug("Removable drive enumeration failed: %s", exc)
    drives.sort(key=lambda pair: (not pair[1], str(pair[0]).upper()))
    return drives


def _dir_has_media_or_subfolders(folder: Path) -> bool:
    try:
        with os.scandir(folder) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    return True
                if Path(entry.name).suffix.lower() in SUPPORTED_MEDIA_EXTS:
                    return True
    except OSError:
        return False
    return False


def _real_path_key(path: Path | str) -> str:
    """Canonical deduplication key resolving symlinks, junctions, and case."""
    try:
        return os.path.normcase(os.path.realpath(str(path)))
    except OSError:
        return os.path.normcase(os.path.normpath(str(path)))


def _disambiguate_duplicate_labels(sources: list[ImportSourceInfo]) -> None:
    """Adds a short distinguishing path segment when distinct folders share the exact same label."""
    groups: dict[tuple[str, str], list[ImportSourceInfo]] = {}
    for src in sources:
        if src.path is None:
            continue
        groups.setdefault((src.kind, src.label), []).append(src)

    for (_kind, base_label), group in groups.items():
        if len(group) < 2:
            continue
        refs: list[Path] = [s.cloud_root or s.path for s in group if s.path is not None]
        if len(refs) < 2:
            continue

        # Prefer the first differing path component across full paths or cloud_roots
        def _first_diff_segments(paths: list[Path]) -> list[str]:
            parts_list = [p.parts for p in paths]
            min_len = min(len(pt) for pt in parts_list)
            diff_idx = 0
            while diff_idx < min_len:
                if len({os.path.normcase(pt[diff_idx]) for pt in parts_list}) == 1:
                    diff_idx += 1
                else:
                    break
            out: list[str] = []
            for p, pt in zip(paths, parts_list):
                if diff_idx == 0 and pt:
                    # Only drive letter differs (e.g. C:\ vs D:\) -> show short "C:" / "D:"
                    out.append(pt[0].rstrip("\\/"))
                elif diff_idx < len(pt):
                    out.append(pt[diff_idx])
                else:
                    out.append("Root")
            return out

        # If items share the same cloud_root (e.g. OneDrive\Pictures\Camera Roll vs OneDrive\Camera Roll),
        # compare relative parents under cloud_root so we show "Pictures" vs "Root"
        if len({os.path.normcase(str(r)) for r in refs}) < len(refs):
            rel_quals: list[str] = []
            for src in group:
                if src.cloud_root is not None and src.path is not None:
                    try:
                        rel_parent = src.path.parent.relative_to(src.cloud_root)
                        rel_quals.append("Root" if str(rel_parent) == "." else rel_parent.as_posix())
                        continue
                    except ValueError:
                        pass
                rel_quals.append(src.path.parent.name if src.path is not None else "")
            if len({q.lower() for q in rel_quals}) == len(rel_quals):
                for src, qual in zip(group, rel_quals):
                    if qual:
                        src.label = f"{base_label} ({qual})"
                continue

        qualifiers = _first_diff_segments(refs)
        if len({q.lower() for q in qualifiers}) < len(qualifiers):
            full_paths = [s.path for s in group if s.path is not None]
            qualifiers = _first_diff_segments(full_paths)
        if len({q.lower() for q in qualifiers}) < len(qualifiers):
            qualifiers = [s.path.parent.name or str(s.path) for s in group if s.path is not None]

        for src, qual in zip(group, qualifiers):
            if qual:
                src.label = f"{base_label} ({qual})"


_HIDDEN_OR_SYSTEM_CLOUD_DIRS: frozenset[str] = frozenset(
    {
        ".dropbox.cache",
        ".tmp.drivedownload",
        ".tmp.driveupload",
        ".picasaoriginals",
        ".originalfiles",
        "$recycle.bin",
        "system volume information",
        ".git",
        "__pycache__",
        "desktop.ini",
    }
)


def list_cloud_subfolders(parent: Path) -> list[tuple[str, Path]]:
    """Lists immediate non-hidden child folders via `os.scandir()` without hydrating files."""
    items: list[tuple[str, Path]] = []
    try:
        with os.scandir(parent) as it:
            for entry in it:
                name = entry.name
                low = name.lower()
                if not name or name.startswith(".") or low in _HIDDEN_OR_SYSTEM_CLOUD_DIRS:
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                items.append((name, Path(entry.path)))
    except OSError:
        return []
    items.sort(key=lambda pair: pair[0].casefold())
    return items


def _iter_onedrive_roots(home: Path) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    for env_key in ("OneDriveCommercial", "OneDriveConsumer", "OneDrive"):
        base = os.environ.get(env_key)
        if base:
            roots.append((env_key, Path(base)))
    roots.append(("home", home / "OneDrive"))
    return roots


def _iter_dropbox_roots(home: Path) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    for env_key in ("APPDATA", "LOCALAPPDATA"):
        base = os.environ.get(env_key)
        if not base:
            continue
        info_json = Path(base) / "Dropbox" / "info.json"
        if info_json.is_file():
            try:
                data = json.loads(info_json.read_text(encoding="utf-8"))
                for acct_key in ("personal", "business"):
                    acct = data.get(acct_key)
                    if isinstance(acct, dict) and acct.get("path"):
                        roots.append((f"{env_key.lower()}_{acct_key}", Path(acct["path"])))
            except Exception:
                pass
    roots.append(("home", home / "Dropbox"))
    return roots


def _iter_gdrive_roots(home: Path) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    if sys.platform == "win32":
        try:
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for idx in range(3, 26):  # D: through Z:
                if not (bitmask & (1 << idx)):
                    continue
                letter = string.ascii_uppercase[idx]
                my_drive = Path(f"{letter}:\\My Drive")
                try:
                    if my_drive.is_dir():
                        roots.append((f"drive_{letter}", my_drive))
                except OSError:
                    continue
        except Exception:
            pass
    gd_home_md = home / "Google Drive" / "My Drive"
    gd_home = home / "Google Drive"
    md_home = home / "My Drive"
    try:
        if gd_home_md.is_dir():
            roots.append(("home_gd_md", gd_home_md))
        elif gd_home.is_dir():
            roots.append(("home_gd", gd_home))
    except OSError:
        pass
    roots.append(("home_md", md_home))
    return roots


def _iter_icloud_roots(home: Path) -> list[tuple[str, Path]]:
    return [("home", home / "Pictures" / "iCloud Photos")]


def discover_cloud_roots() -> list[tuple[str, str, Path]]:
    """
    Returns deduplicated detected cloud provider roots as `(provider_key, display_name, root_path)`
    for `"onedrive"`, `"dropbox"`, `"gdrive"`, and `"icloud"`.
    """
    home = Path.home()
    found: list[tuple[str, str, Path]] = []
    seen: set[str] = set()
    groups: list[tuple[str, str, list[tuple[str, Path]]]] = [
        ("onedrive", "OneDrive", _iter_onedrive_roots(home)),
        ("dropbox", "Dropbox", _iter_dropbox_roots(home)),
        ("gdrive", "Google Drive", _iter_gdrive_roots(home)),
        ("icloud", "iCloud", _iter_icloud_roots(home)),
    ]
    for provider_key, display_name, candidates in groups:
        for _tag, root_path in candidates:
            try:
                if not root_path.is_dir():
                    continue
                norm = _real_path_key(root_path)
                if norm in seen:
                    continue
                seen.add(norm)
                found.append((provider_key, display_name, root_path))
            except OSError:
                continue
    return found


def _discover_cloud_upload_folders() -> list[ImportSourceInfo]:
    """Detects OneDrive, Dropbox, Google Drive, iCloud Photos, and local Camera Roll folders if present."""
    found: list[ImportSourceInfo] = []
    seen: set[str] = set()
    home = Path.home()

    candidates: list[tuple[str, str, Path, Path | None]] = []

    # 1. OneDrive (Camera Roll / Saved Pictures)
    for tag, od_root in _iter_onedrive_roots(home):
        candidates.append(("OneDrive Camera Roll", f"cloud:onedrive:{tag}:camroll", od_root / "Pictures" / "Camera Roll", od_root))
        candidates.append(("OneDrive Camera Roll", f"cloud:onedrive:{tag}:camroll_root", od_root / "Camera Roll", od_root))
        candidates.append(("OneDrive Saved Pictures", f"cloud:onedrive:{tag}:saved", od_root / "Pictures" / "Saved Pictures", od_root))

    # 2. Dropbox (%APPDATA% & %LOCALAPPDATA% info.json + ~/Dropbox)
    seen_db_roots: set[str] = set()
    for tag, db_root in _iter_dropbox_roots(home):
        try:
            if not db_root.is_dir():
                continue
            rnorm = _real_path_key(db_root)
            if rnorm in seen_db_roots:
                continue
            seen_db_roots.add(rnorm)
        except OSError:
            continue
        for child_name, child_path in list_cloud_subfolders(db_root):
            low = child_name.lower()
            if low.startswith("camera upload") or low in ("photos", "pictures"):
                slug = re.sub(r"[^a-z0-9]+", "_", low).strip("_") or "folder"
                candidates.append((f"Dropbox {child_name}", f"cloud:dropbox:{tag}:{slug}", child_path, db_root))

    # 3. Google Drive (mounted drive roots D:-Z: + ~/Google Drive[/My Drive] + ~/My Drive)
    seen_gd_roots: set[str] = set()
    for tag, gd_root in _iter_gdrive_roots(home):
        try:
            if not gd_root.is_dir():
                continue
            rnorm = _real_path_key(gd_root)
            if rnorm in seen_gd_roots:
                continue
            seen_gd_roots.add(rnorm)
        except OSError:
            continue
        for child_name, child_path in list_cloud_subfolders(gd_root):
            low = child_name.lower()
            if low == "google photos" or low.startswith("camera upload") or low in ("photos", "pictures"):
                slug = re.sub(r"[^a-z0-9]+", "_", low).strip("_") or "folder"
                candidates.append((f"Google Drive {child_name}", f"cloud:gdrive:{tag}:{slug}", child_path, gd_root))

    # 4. iCloud Photos & local Camera Roll / Samsung Gallery
    for _tag, icloud_root in _iter_icloud_roots(home):
        candidates.append(("iCloud Photos", "cloud:icloud:photos", icloud_root / "Photos", icloud_root))
        candidates.append(("iCloud Photos Downloads", "cloud:icloud:downloads", icloud_root / "Downloads", icloud_root))
    candidates.append(("Samsung Gallery", "cloud:samsung:gallery", home / "Pictures" / "Samsung Gallery", home / "Pictures" / "Samsung Gallery"))
    candidates.append(("Camera Roll", "cloud:local:camroll", home / "Pictures" / "Camera Roll", home / "Pictures"))

    for label, source_id, folder, c_root in candidates:
        try:
            if not folder.is_dir():
                continue
            norm = _real_path_key(folder)
            if norm in seen:
                continue
            seen.add(norm)
            found.append(
                ImportSourceInfo(
                    source_id=source_id,
                    label=label,
                    kind="cloud_upload",
                    path=folder,
                    has_dcim=False,
                    cloud_root=c_root if c_root is not None and c_root.is_dir() else folder.parent,
                )
            )
        except OSError:
            continue
    return found


def discover_phone_link_sources(
    *, user_profile: Path | str | None = None
) -> list[ImportSourceInfo]:
    """
    Shallowly discovers Windows 11 Phone Link (`CrossDevice` mounts and
    `Downloads\\Phone Link`) via `os.scandir()` without recursing or hydrating
    cloud-only placeholders. Runs on Windows or whenever `user_profile` is supplied.
    """
    if user_profile is None and sys.platform != "win32":
        return []

    if user_profile is not None:
        profile_root = Path(user_profile)
    else:
        env_profile = os.environ.get("USERPROFILE", "").strip()
        profile_root = Path(env_profile) if env_profile else Path.home()

    found: list[ImportSourceInfo] = []
    seen: set[str] = set()

    # 1. %USERPROFILE%\CrossDevice\<DeviceName>\storage[\DCIM]
    cross_dir = profile_root / "CrossDevice"
    try:
        if cross_dir.is_dir():
            with os.scandir(cross_dir) as it:
                entries = sorted(
                    (e for e in it if not e.name.startswith(".")),
                    key=lambda e: e.name.casefold(),
                )
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                device_name = entry.name
                storage_dir = Path(entry.path) / "storage"
                try:
                    if not storage_dir.is_dir():
                        continue
                except OSError:
                    continue
                dcim_path = storage_dir / "DCIM"
                try:
                    has_dcim = dcim_path.is_dir()
                except OSError:
                    has_dcim = False
                target_path = dcim_path if has_dcim else storage_dir
                norm = _real_path_key(target_path)
                if norm in seen:
                    continue
                seen.add(norm)
                found.append(
                    ImportSourceInfo(
                        source_id=f"phone_link:crossdevice:{norm}",
                        label=f"{device_name} (Phone Link)",
                        kind="phone_link",
                        path=target_path,
                        has_dcim=has_dcim,
                        drive_root=storage_dir,
                    )
                )
    except OSError as exc:
        logger.debug("Phone Link CrossDevice discovery failed: %s", exc)

    # 2. %USERPROFILE%\Downloads\Phone Link (only if non-empty with >=1 visible entry)
    phone_link_dl = profile_root / "Downloads" / "Phone Link"
    try:
        if phone_link_dl.is_dir():
            has_visible = False
            with os.scandir(phone_link_dl) as it:
                for entry in it:
                    if not entry.name.startswith("."):
                        has_visible = True
                        break
            if has_visible:
                norm = _real_path_key(phone_link_dl)
                if norm not in seen:
                    seen.add(norm)
                    found.append(
                        ImportSourceInfo(
                            source_id=f"phone_link:downloads:{norm}",
                            label="Phone Link Downloads",
                            kind="phone_link",
                            path=phone_link_dl,
                            has_dcim=False,
                        )
                    )
    except OSError as exc:
        logger.debug("Phone Link Downloads discovery failed: %s", exc)

    return found


def discover_import_sources(
    recent_folders: Sequence[Path | str] = (),
    *,
    pinned_folders: Sequence[Path | str] = (),
    hidden_source_ids: Sequence[str] = (),
    include_hidden: bool = False,
) -> list[ImportSourceInfo]:
    """
    Enumerates import sources in priority order:
    1. Connected MTP/PTP cameras & smartphones
    2. Removable drives / SD cards (DCIM drives prioritized)
    3. Windows 11 Phone Link (`CrossDevice` & `Downloads\\Phone Link`)
    4. Auto-detected cloud upload folders (OneDrive / Dropbox / Google Drive / iCloud)
    5. User-pinned folders
    6. Existing recent folders
    Deduplicates via realpath and disambiguates distinct folders that share a label.
    """
    sources: list[ImportSourceInfo] = []
    seen_paths: set[str] = set()
    hidden_set = {str(sid) for sid in hidden_source_ids if sid}

    # 1. MTP/PTP devices
    try:
        for dev in enumerate_mtp_devices():
            sources.append(
                ImportSourceInfo(
                    source_id=f"mtp:{dev.pnp_id}",
                    label=dev.label,
                    kind="mtp",
                    path=None,
                    mtp_device_id=dev.pnp_id,
                    mtp_device_name=dev.friendly_name or dev.description or dev.label,
                    has_dcim=True,
                )
            )
    except Exception as exc:
        logger.debug("MTP discovery failed: %s", exc)

    # 2. Removable drives / SD cards
    for drive_root, has_dcim in _iter_windows_removable_drives():
        norm = _real_path_key(drive_root)
        if norm in seen_paths:
            continue
        seen_paths.add(norm)
        dcim_tag = " [DCIM]" if has_dcim else ""
        eff_path = (drive_root / "DCIM") if has_dcim else drive_root
        sources.append(
            ImportSourceInfo(
                source_id=f"drive:{str(drive_root).rstrip('\\/')}",
                label=f"Removable Drive ({str(drive_root).rstrip('\\/')}){dcim_tag}",
                kind="sd_card",
                path=eff_path,
                has_dcim=has_dcim,
                drive_root=drive_root if has_dcim else None,
            )
        )

    # 3. Windows 11 Phone Link sources
    for pl_src in discover_phone_link_sources():
        if pl_src.path is not None:
            norm = _real_path_key(pl_src.path)
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
        sources.append(pl_src)

    # 4. Cloud upload folders
    for cloud_src in _discover_cloud_upload_folders():
        if cloud_src.path is not None:
            norm = _real_path_key(cloud_src.path)
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
        sources.append(cloud_src)

    # 4. Pinned folders (shown ahead of Recent Folders)
    for raw_folder in pinned_folders:
        if not raw_folder:
            continue
        p = Path(raw_folder)
        try:
            if not p.is_dir():
                continue
            norm = _real_path_key(p)
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
            has_dcim = (p / "DCIM").is_dir()
            sources.append(
                ImportSourceInfo(
                    source_id=f"pinned:{norm}",
                    label=p.name or str(p),
                    kind="folder",
                    path=p,
                    has_dcim=has_dcim,
                    is_pinned=True,
                )
            )
        except OSError:
            continue

    # 5. Recent folders
    for raw_folder in recent_folders:
        if not raw_folder:
            continue
        p = Path(raw_folder)
        try:
            if not p.is_dir():
                continue
            norm = _real_path_key(p)
            if norm in seen_paths:
                continue
            seen_paths.add(norm)
            has_dcim = (p / "DCIM").is_dir()
            sources.append(
                ImportSourceInfo(
                    source_id=f"folder:{norm}",
                    label=f"Folder: {p.name or str(p)}",
                    kind="folder",
                    path=p,
                    has_dcim=has_dcim,
                    is_pinned=False,
                )
            )
        except OSError:
            continue

    _disambiguate_duplicate_labels(sources)
    if not include_hidden and hidden_set:
        sources = [s for s in sources if s.source_id not in hidden_set]
    return sources


# ---------------------------------------------------------------------------
# 3-tier duplicate classification
# ---------------------------------------------------------------------------

def classify_duplicate_status(
    filename: str,
    file_size: int,
    date_taken: datetime | None,
    dedup_index: Mapping[str, Any] | None,
) -> DupStatus:
    """
    Classifies a candidate against the preloaded dedup index:
    1. history_name_size / history_size_date -> "imported_before"
    2. catalog_name_size / catalog_size_date -> "in_library_exact"
    3. catalog_stem_dates within +/- 2s -> "in_library_modified"
    4. otherwise -> "new"
    """
    if not dedup_index:
        return "new"

    name_low = str(filename or "").lower()
    stem_low = Path(name_low).stem.lower()
    sz = int(file_size or 0)
    epochs = _candidate_epochs(date_taken)

    history_ns = dedup_index.get("history_name_size") or ()
    history_sd = dedup_index.get("history_size_date") or ()
    if (name_low, sz) in history_ns:
        return "imported_before"
    if sz > 0 and any((sz, ep) in history_sd for ep in epochs):
        return "imported_before"

    catalog_ns = dedup_index.get("catalog_name_size") or ()
    catalog_sd = dedup_index.get("catalog_size_date") or ()
    if (name_low, sz) in catalog_ns:
        return "in_library_exact"
    if sz > 0 and any((sz, ep) in catalog_sd for ep in epochs):
        return "in_library_exact"

    stem_dates = dedup_index.get("catalog_stem_dates") or {}
    sorted_epochs = stem_dates.get(stem_low) if stem_low else None
    if sorted_epochs and epochs:
        for ep in epochs:
            pos = bisect_left(sorted_epochs, ep - 2)
            if pos < len(sorted_epochs) and sorted_epochs[pos] <= ep + 2:
                return "in_library_modified"

    return "new"


# ---------------------------------------------------------------------------
# Cloud-safe folder scanner & RAW+JPEG pairing
# ---------------------------------------------------------------------------

def is_cloud_streaming_path(path: Path | str) -> bool:
    """
    Returns True for virtual/streaming cloud paths (e.g. Google Drive for Desktop `My Drive`)
    where opening files during directory scans triggers synchronous network downloads.
    """
    try:
        parts = [p.lower() for p in Path(path).parts]
    except Exception:
        return False
    if "my drive" in parts or "google drive" in parts:
        return True
    return False


def build_single_file_candidate(
    file_path: Path | str,
    dedup_index: Mapping[str, Any] | None = None,
    *,
    source_key: str = "lan_wifi",
    skip_exif_reads: bool = False,
) -> ImportCandidate | None:
    """
    Builds an `ImportCandidate` for a single local media file (reused by both
    `scan_folder_candidates()` and live Wi-Fi transfer ingestion).
    Skips opening cloud-only placeholders so Files On-Demand items never hydrate.
    """
    fpath = Path(file_path)
    fname = fpath.name
    ext = fpath.suffix.lower()
    if ext not in SUPPORTED_MEDIA_EXTS:
        return None
    try:
        st = os.stat(fpath, follow_symlinks=False)
    except OSError:
        return None

    file_size = int(st.st_size)
    cloud_only = is_cloud_only_stat(st)
    is_video = ext in SUPPORTED_VIDEO_EXTS
    is_raw = ext in RAW_EXT_SET

    dt: datetime | None = None
    camera_model = ""
    gps_lat: float | None = None
    gps_lon: float | None = None

    if not skip_exif_reads and not cloud_only and not is_video:
        exif_dt, camera_model, gps_lat, gps_lon = _read_local_exif_metadata(fpath)
        dt = exif_dt

    if dt is None:
        parsed_ts = parse_date_from_filename(fname)
        if parsed_ts is not None:
            parsed_dt = safe_fromtimestamp(parsed_ts, utc=True)
            dt = parsed_dt.replace(tzinfo=None) if parsed_dt is not None else None
        if dt is None:
            dt = safe_fromtimestamp(st.st_mtime)

    dup_status = classify_duplicate_status(fname, file_size, dt, dedup_index)
    item_id = f"{source_key}|{os.path.normcase(str(fpath))}"

    return ImportCandidate(
        item_id=item_id,
        source_key=source_key,
        source_path=fpath,
        filename=fname,
        stem=fpath.stem,
        ext=ext,
        file_size=file_size,
        date_taken=dt,
        is_video=is_video,
        is_raw=is_raw,
        is_cloud_only=cloud_only,
        dup_status=dup_status,
        selected=(dup_status == "new"),
        gps_lat=gps_lat,
        gps_lon=gps_lon,
        camera_model=camera_model,
    )


def scan_folder_candidates(
    source_dir: Path | str,
    dedup_index: Mapping[str, Any] | None = None,
    *,
    source_key: str | None = None,
    skip_exif_reads: bool = False,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int], None] | None = None,
) -> list[ImportCandidate]:
    """
    Scans `source_dir` recursively for supported photos & videos.
    Cloud-only placeholders are detected BEFORE any file open / EXIF read so
    OneDrive/Dropbox Files On-Demand items are never hydrated during scan.
    Virtual streaming cloud folders (such as Google Drive `My Drive`) also skip
    per-file EXIF opens so scanning does not trigger network downloads.
    """
    root = Path(source_dir)
    if not root.is_dir():
        return []

    eff_skip_exif = bool(skip_exif_reads or is_cloud_streaming_path(root))
    eff_source_key = source_key or f"folder:{os.path.normcase(os.path.normpath(str(root)))}"
    results: list[ImportCandidate] = []
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        if cancel_check and cancel_check():
            break
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in _SKIP_DIR_NAMES and not d.startswith(".")
        ]
        # Prioritize DCIM folders first when present
        dirnames.sort(key=lambda d: (d.lower() != "dcim", d.lower()))

        for fname in filenames:
            if cancel_check and cancel_check():
                break
            cand = build_single_file_candidate(
                Path(dirpath) / fname,
                dedup_index,
                source_key=eff_source_key,
                skip_exif_reads=eff_skip_exif,
            )
            if cand is None:
                continue
            results.append(cand)
            scanned += 1
            if progress_cb and scanned % 25 == 0:
                progress_cb(scanned)

    return results


def pair_raw_jpeg_candidates(items: Sequence[ImportCandidate]) -> list[ImportCandidate]:
    """
    Pairs same-folder, same-stem RAW + JPEG candidates into a single primary card
    with `companion_item` attached (preferring JPEG as primary for fast previews).
    """
    groups: dict[tuple[str, str], list[ImportCandidate]] = {}
    order: list[tuple[str, str]] = []

    for item in items:
        parent_key = os.path.normcase(str(item.source_path.parent))
        key = (parent_key, item.stem.lower())
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(item)

    paired: list[ImportCandidate] = []
    for key in order:
        group = groups[key]
        if len(group) == 1:
            paired.append(group[0])
            continue

        jpegs = [it for it in group if it.ext in JPEG_EXT_SET]
        raws = [it for it in group if it.is_raw]
        others = [it for it in group if it not in jpegs and it not in raws]

        if jpegs and raws:
            primary = jpegs[0]
            companion = raws[0]
            primary.companion_item = companion
            if not primary.camera_model and companion.camera_model:
                primary.camera_model = companion.camera_model
            if primary.gps_lat is None and companion.gps_lat is not None:
                primary.gps_lat = companion.gps_lat
                primary.gps_lon = companion.gps_lon
            paired.append(primary)
            paired.extend(jpegs[1:])
            paired.extend(raws[1:])
            paired.extend(others)
        else:
            paired.extend(group)

    return paired


# ---------------------------------------------------------------------------
# Folder & filename template engine + offline location suggestion
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"\{([A-Za-z_]+)\}")


def _substitute_tokens(template: str, tokens_lower: Mapping[str, str]) -> str:
    """Case-insensitive single-pass regex substitution for `{TOKEN}` placeholders."""
    def _repl(match: re.Match[str]) -> str:
        key = match.group(1).lower()
        return tokens_lower.get(key, match.group(0))

    return _TOKEN_RE.sub(_repl, template)


def render_folder_template(
    template: str,
    dt: datetime,
    *,
    event_name: str = "",
    location_name: str = "",
    camera_model: str = "",
) -> Path:
    """
    Renders a destination relative Path from `template`, sanitizing Windows-illegal
    characters and collapsing redundant spaces/separators.
    Supports case-insensitive tokens including {YYYY}, {YY}, {MM}, {DD}, {MMM}, {MMMM},
    {month_name}, {event}, {_event}, {location}, {event_or_location}, and {camera}.
    """
    raw_tpl = FOLDER_TEMPLATE_PRESETS.get(template, template)
    ev = _sanitize_segment(event_name)
    loc = _sanitize_segment(location_name)
    cam = _sanitize_segment(camera_model)
    ev_or_loc = ev or loc or f"{dt:%Y-%m-%d}"
    _ev = f" {ev}" if ev else ""

    tokens_lower = {
        "yyyy": f"{dt:%Y}",
        "yy": f"{dt:%y}",
        "mm": f"{dt:%m}",
        "dd": f"{dt:%d}",
        "mmm": f"{dt:%b}",
        "mmmm": f"{dt:%B}",
        "month_name": f"{dt:%B}",
        "event": ev,
        "_event": _ev,
        "location": loc,
        "event_or_location": ev_or_loc,
        "camera": cam,
    }
    rendered = _substitute_tokens(raw_tpl, tokens_lower)

    parts: list[str] = []
    for raw_part in re.split(r"[/\\]+", rendered):
        part = _sanitize_segment(raw_part)
        if part:
            parts.append(part)
    return Path(*parts) if parts else Path(".")


def render_target_filename(
    template: str,
    orig_filename: str,
    dt: datetime,
    seq: int,
    allocated: set[str],
    dest_dir: Path | None = None,
    *,
    event_name: str = "",
    existing_names: set[str] | None = None,
) -> str:
    """
    Renders target filename for "original", "datetime", "event_seq", or custom tokens,
    guaranteeing uniqueness via `_1`, `_2`, ... suffixes against `allocated` and `dest_dir`
    (or pre-scanned `existing_names` lowercased filenames to avoid per-file `stat()` calls).
    """
    p = Path(orig_filename)
    ext = p.suffix
    orig_stem = _sanitize_segment(p.stem) or "photo"
    ev = _sanitize_segment(event_name)

    if template == "original":
        base_stem = orig_stem
    elif template == "datetime":
        base_stem = f"{dt:%Y-%m-%d %H.%M.%S}"
    elif template == "event_seq":
        prefix = f"{ev}_" if ev else f"{dt:%Y-%m-%d}_"
        base_stem = f"{prefix}{seq:03d}"
    else:
        tokens_lower = {
            "yyyy": f"{dt:%Y}",
            "yy": f"{dt:%y}",
            "mm": f"{dt:%m}",
            "dd": f"{dt:%d}",
            "mmm": f"{dt:%b}",
            "mmmm": f"{dt:%B}",
            "hh": f"{dt:%H}",
            "ss": f"{dt:%S}",
            "event": ev,
            "orig": orig_stem,
            "seq": f"{seq:03d}",
        }
        # Note: preserve exact case distinction between {MM} (month) and {mm} (minute) inside filename templates
        raw = template.replace("{mm}", f"{dt:%M}")
        rendered = _substitute_tokens(raw, tokens_lower)
        base_stem = _sanitize_segment(rendered) or orig_stem

    candidate = f"{base_stem}{ext}"
    counter = 1
    while True:
        low = candidate.lower()
        if existing_names is not None:
            exists_on_disk = low in existing_names
        else:
            exists_on_disk = bool(dest_dir is not None and (dest_dir / candidate).exists())
        if low not in allocated and not exists_on_disk:
            allocated.add(low)
            return candidate
        candidate = f"{base_stem}_{counter}{ext}"
        counter += 1


def plan_import_destinations(
    items: Sequence[ImportCandidate],
    dest_root: Path | str,
    *,
    folder_template: str = "year_ymd_event",
    filename_template: str = "original",
    group_events: Mapping[str, str] | None = None,
    raw_jpeg_mode: RawJpegMode = "both",
    backup_root: Path | str | None = None,
) -> tuple[list[ImportPlanEntry], list[dict[str, Any]]]:
    """
    Computes per-file destination paths and a deduplicated folder tree summary
    indicating whether each target folder already exists on disk.
    """
    root = Path(dest_root)
    b_root = Path(backup_root) if backup_root else None
    ev_map = group_events or {}
    allocated_by_dir: dict[str, set[str]] = {}
    existing_by_dir: dict[str, set[str]] = {}
    dir_exists_by_dir: dict[str, bool] = {}
    seq_by_dir: dict[str, int] = {}
    entries: list[ImportPlanEntry] = []
    folder_counts: dict[str, dict[str, Any]] = {}

    for item in items:
        if not item.selected:
            continue
        date_key = item.date_taken.strftime("%Y-%m-%d")
        ev_name = str(ev_map.get(date_key) or ev_map.get(item.item_id) or "")
        rel_dir_path = render_folder_template(
            folder_template,
            item.date_taken,
            event_name=ev_name,
            camera_model=item.camera_model,
        )
        abs_dir = root / rel_dir_path if str(rel_dir_path) != "." else root
        dir_key = os.path.normcase(str(abs_dir))
        allocated = allocated_by_dir.setdefault(dir_key, set())
        if dir_key not in existing_by_dir:
            is_existing = abs_dir.is_dir()
            dir_exists_by_dir[dir_key] = is_existing
            if is_existing:
                try:
                    with os.scandir(abs_dir) as it:
                        existing_by_dir[dir_key] = {entry.name.lower() for entry in it}
                except OSError:
                    existing_by_dir[dir_key] = set()
            else:
                existing_by_dir[dir_key] = set()
        existing_names = existing_by_dir[dir_key]
        seq_by_dir[dir_key] = seq_by_dir.get(dir_key, 0) + 1
        seq = seq_by_dir[dir_key]

        # Decide which files from a paired card to include
        to_emit: list[tuple[ImportCandidate, Literal["primary", "companion"]]] = []
        if item.companion_item is not None:
            raw_cand = item if item.is_raw else item.companion_item
            jpg_cand = item if not item.is_raw else item.companion_item
            if raw_jpeg_mode == "raw_only":
                to_emit.append((raw_cand, "primary"))
            elif raw_jpeg_mode == "jpg_only":
                to_emit.append((jpg_cand, "primary"))
            else:
                to_emit.append((item, "primary"))
                to_emit.append((item.companion_item, "companion"))
        else:
            to_emit.append((item, "primary"))

        rel_str = "" if str(rel_dir_path) == "." else rel_dir_path.as_posix()
        primary_stem: str | None = None

        for cand, role in to_emit:
            if role == "companion" and primary_stem is not None:
                # Keep companion RAW+JPEG sharing the same base stem when renamed
                target_name = f"{primary_stem}{cand.ext}"
                low = target_name.lower()
                if low in allocated or low in existing_names:
                    target_name = render_target_filename(
                        filename_template,
                        cand.filename,
                        cand.date_taken,
                        seq,
                        allocated,
                        dest_dir=abs_dir,
                        event_name=ev_name,
                        existing_names=existing_names,
                    )
                else:
                    allocated.add(low)
            else:
                target_name = render_target_filename(
                    filename_template,
                    cand.filename,
                    cand.date_taken,
                    seq,
                    allocated,
                    dest_dir=abs_dir,
                    event_name=ev_name,
                    existing_names=existing_names,
                )
                primary_stem = Path(target_name).stem

            dest_path = abs_dir / target_name
            backup_path = (
                (b_root / rel_dir_path / target_name if str(rel_dir_path) != "." else b_root / target_name)
                if b_root is not None
                else None
            )
            entries.append(
                ImportPlanEntry(
                    candidate=cand,
                    dest_dir=abs_dir,
                    dest_path=dest_path,
                    rel_folder=rel_str,
                    backup_path=backup_path,
                    role=role,
                    rating=int(cand.rating or item.rating or 0),
                    flag=int(cand.flag if cand.flag != 0 else item.flag),
                    rotation_deg=int(cand.rotation_deg if cand.rotation_deg else item.rotation_deg) % 360,
                )
            )
            meta = folder_counts.get(dir_key)
            if meta is None:
                folder_counts[dir_key] = {
                    "rel_path": rel_str or ".",
                    "abs_path": abs_dir,
                    "exists": dir_exists_by_dir[dir_key],
                    "file_count": 1,
                }
            else:
                meta["file_count"] += 1

    folder_summary = sorted(folder_counts.values(), key=lambda m: str(m["rel_path"]).lower())
    return entries, folder_summary


def suggest_group_location_name(items: Sequence[ImportCandidate]) -> str:
    """
    Uses offline reverse_geocode() on the first geotagged candidate in a group
    to suggest a default place name (zero network calls).
    """
    for item in items:
        if item.gps_lat is None or item.gps_lon is None:
            continue
        try:
            from src.core.geotag_resolver import reverse_geocode

            res = reverse_geocode(float(item.gps_lat), float(item.gps_lon))
            if isinstance(res, dict):
                for key in ("sublocation", "city", "admin1", "location_name", "name"):
                    val = str(res.get(key) or "").strip()
                    if val:
                        return val
        except Exception as exc:
            logger.debug("Offline reverse_geocode failed: %s", exc)
            return ""
    return ""


# ---------------------------------------------------------------------------
# Verified transfer executor
# ---------------------------------------------------------------------------

def execute_import_plan(
    entries: Sequence[ImportPlanEntry],
    *,
    catalog_repo: Any = None,
    transfer_mode: Literal["copy", "move"] = "copy",
    delete_source: bool = False,
    backup_root: Path | str | None = None,
    dest_root: Path | str | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    batch_id: str | None = None,
) -> ImportTransferSummary:
    """
    Executes an import plan with atomic verified copies, optional dual-copy backup,
    immediate import_history ledger recording, and safe MTP disconnect handling.
    """
    eff_batch_id = str(batch_id).strip() if batch_id else f"{int(time.time())}_{uuid.uuid4().hex[:8]}"
    summary = ImportTransferSummary(batch_id=eff_batch_id)
    total = len(entries)
    b_root = Path(backup_root) if backup_root else None
    d_root = Path(dest_root) if dest_root else None
    seen_created: set[str] = set()
    should_delete_src = (transfer_mode == "move") or bool(delete_source)
    copied_sidecar_dsts: set[str] = set()
    copied_backup_sidecar_dsts: set[str] = set()
    verified_sidecar_sources: dict[str, tuple[Path, str]] = {}
    blocked_sidecar_unlinks: set[str] = set()
    media_failed_for_sidecar: dict[str, bool] = {}

    from src.utils.sidecars import find_sidecar_companions, sidecar_target_path

    mtp_sessions: dict[str, MtpDeviceSession] = {}
    try:
        for idx, entry in enumerate(entries):
            if cancel_check and cancel_check():
                summary.remaining = max(0, total - idx)
                break

            cand = entry.candidate
            is_mtp = bool(cand.mtp_device_id and cand.mtp_object_id)
            dest_path = entry.dest_path
            parent_key = os.path.normcase(str(dest_path.parent))
            if not dest_path.parent.exists() and parent_key not in seen_created:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                summary.created_folders.append(dest_path.parent)
                seen_created.add(parent_key)

            entry_sidecars: list[tuple[Path, str]] = []
            if not is_mtp:
                entry_sidecars = find_sidecar_companions(cand.source_path)

            try:
                if is_mtp:
                    sess = mtp_sessions.get(cand.mtp_device_id)
                    if sess is None:
                        sess = MtpDeviceSession(cand.mtp_device_id).__enter__()
                        mtp_sessions[cand.mtp_device_id] = sess
                    sess.copy_object_to_file(
                        cand.mtp_object_id,
                        dest_path,
                        expected_size=cand.file_size,
                        capture_dt=cand.date_taken,
                    )
                    if should_delete_src:
                        try:
                            sess.delete_object(cand.mtp_object_id)
                        except Exception as del_exc:
                            logger.warning("Failed to delete MTP source %s: %s", cand.filename, del_exc)
                else:
                    _atomic_copy_file(
                        cand.source_path,
                        dest_path,
                        expected_size=cand.file_size,
                        capture_dt=cand.date_taken,
                    )

                # Optional verified backup mirror
                backup_target = entry.backup_path
                if backup_target is None and b_root is not None:
                    if d_root is not None:
                        try:
                            rel = dest_path.relative_to(d_root)
                        except ValueError:
                            rel = Path(entry.rel_folder) / dest_path.name if entry.rel_folder else Path(dest_path.name)
                    else:
                        rel = Path(entry.rel_folder) / dest_path.name if entry.rel_folder else Path(dest_path.name)
                    backup_target = b_root / rel

                if backup_target is not None:
                    _atomic_copy_file(
                        dest_path,
                        backup_target,
                        expected_size=cand.file_size,
                        capture_dt=cand.date_taken,
                    )

                # Copy matching local companion sidecars (skipping MTP & cloud-only placeholders)
                all_entry_sidecars_ok = True
                if entry_sidecars:
                    for sc_src, sc_kind in entry_sidecars:
                        sc_src_key = os.path.normcase(os.path.normpath(str(sc_src)))
                        if is_cloud_only_file(sc_src):
                            blocked_sidecar_unlinks.add(sc_src_key)
                            logger.debug("Skipping cloud-only sidecar placeholder: %s", sc_src)
                            continue
                        sc_dst = sidecar_target_path(dest_path, sc_kind)
                        sc_dst_key = os.path.normcase(os.path.normpath(str(sc_dst)))
                        if sc_src_key == sc_dst_key:
                            blocked_sidecar_unlinks.add(sc_src_key)
                            continue
                        try:
                            sc_size = int(sc_src.stat().st_size)
                            if sc_dst_key not in copied_sidecar_dsts:
                                _atomic_copy_file(sc_src, sc_dst, expected_size=sc_size)
                                copied_sidecar_dsts.add(sc_dst_key)
                            if backup_target is not None:
                                sc_backup = sidecar_target_path(backup_target, sc_kind)
                                sc_backup_key = os.path.normcase(os.path.normpath(str(sc_backup)))
                                if sc_backup_key not in copied_backup_sidecar_dsts:
                                    _atomic_copy_file(sc_dst, sc_backup, expected_size=sc_size)
                                    copied_backup_sidecar_dsts.add(sc_backup_key)
                            verified_sidecar_sources.setdefault(sc_src_key, (sc_src, sc_kind))
                        except Exception as sc_exc:
                            all_entry_sidecars_ok = False
                            blocked_sidecar_unlinks.add(sc_src_key)
                            summary.errors.append(f"{sc_src.name}: {sc_exc}")
                            logger.warning("Failed copying sidecar %s: %s", sc_src, sc_exc)

                # Delete local source only AFTER primary, backup, and sidecars succeeded
                if should_delete_src and not is_mtp and all_entry_sidecars_ok:
                    try:
                        if cand.source_path.exists():
                            cand.source_path.unlink()
                    except OSError as del_exc:
                        logger.warning("Failed to delete local source %s: %s", cand.source_path, del_exc)

                if catalog_repo is not None:
                    catalog_repo.record_import_history_entry(
                        source_key=cand.source_key,
                        orig_filename=cand.filename,
                        orig_size=cand.file_size,
                        orig_date_epoch=_dt_to_epoch(cand.date_taken),
                        dest_path=str(dest_path),
                        dest_media_id=None,
                        batch_id=eff_batch_id,
                    )

                summary.imported += 1
                summary.imported_media_paths.append(dest_path)
                summary.imported_entries.append((dest_path, entry))
            except MtpDisconnectedError as exc:
                summary.disconnected = True
                summary.remaining = max(0, total - idx)
                summary.errors.append(str(exc))
                logger.warning("MTP device disconnected during import: %s", exc)
                break
            except Exception as exc:
                for sc_src, _sc_kind in entry_sidecars:
                    sc_src_key = os.path.normcase(os.path.normpath(str(sc_src)))
                    media_failed_for_sidecar[sc_src_key] = True
                summary.failed += 1
                summary.errors.append(f"{cand.filename}: {exc}")
                logger.warning("Failed importing %s: %s", cand.filename, exc)

            if progress_cb is not None:
                progress_cb(idx + 1, total, cand.filename)

        # Remove verified source sidecars only after every referencing media entry succeeded
        # and (for stem sidecars like <stem>.xmp) no sibling media file remains in the source folder.
        if should_delete_src:
            for sc_src_key, (sc_src, sc_kind) in verified_sidecar_sources.items():
                if sc_src_key in blocked_sidecar_unlinks or media_failed_for_sidecar.get(sc_src_key):
                    continue
                try:
                    if sc_kind.startswith("stem:") and sc_src.parent.is_dir():
                        stem_low = sc_src.stem.lower()
                        has_remaining_sibling = any(
                            sib.is_file()
                            and sib.stem.lower() == stem_low
                            and sib.suffix.lower() in SUPPORTED_MEDIA_EXTS
                            for sib in sc_src.parent.iterdir()
                        )
                        if has_remaining_sibling:
                            continue
                    if sc_src.exists():
                        sc_src.unlink()
                except OSError as del_exc:
                    logger.warning("Failed to delete local source sidecar %s: %s", sc_src, del_exc)
    finally:
        for sess in mtp_sessions.values():
            try:
                sess.__exit__(None, None, None)
            except Exception:
                pass

    return summary
