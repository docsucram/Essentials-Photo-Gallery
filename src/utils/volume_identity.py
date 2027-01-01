"""
Qt-free, cv2-free Windows volume identity & drive-letter remap helpers
for Essentials Photo Gallery portable-drive reconnection.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

DRIVE_UNKNOWN = 0
DRIVE_NO_ROOT_DIR = 1
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5
DRIVE_RAMDISK = 6

DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEQUERYREMOVE = 0x8001
DBT_DEVICEREMOVEPENDING = 0x8003
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_VOLUME = 2

_SEM_FAILCRITICALERRORS = 0x0001


@dataclass(frozen=True, slots=True)
class VolumeInfo:
    """Identity snapshot for a mounted Windows local or removable volume."""

    drive_letter: str
    volume_guid: str
    volume_serial: str
    volume_label: str
    drive_type: int
    is_removable: bool


def unitmask_to_drive_letters(mask: int) -> list[str]:
    """Converts a Win32 DEV_BROADCAST_VOLUME dbcv_unitmask bitmask to ['E:', ...]."""
    drives: list[str] = []
    m = int(mask or 0)
    for i in range(26):
        if m & (1 << i):
            drives.append(f"{chr(ord('A') + i)}:")
    return drives


def parse_dev_broadcast_volume_drives(lparam: int) -> list[str]:
    """Safely decodes DEV_BROADCAST_VOLUME drive letters from a WM_DEVICECHANGE lParam."""
    if sys.platform != "win32":
        return []
    addr = int(lparam or 0)
    if not addr:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _DEV_BROADCAST_HDR(ctypes.Structure):
            _fields_ = [
                ("dbch_size", wintypes.DWORD),
                ("dbch_devicetype", wintypes.DWORD),
                ("dbch_reserved", wintypes.DWORD),
            ]

        class _DEV_BROADCAST_VOLUME(ctypes.Structure):
            _fields_ = [
                ("dbch_size", wintypes.DWORD),
                ("dbch_devicetype", wintypes.DWORD),
                ("dbch_reserved", wintypes.DWORD),
                ("dbcv_unitmask", wintypes.DWORD),
                ("dbcv_flags", wintypes.WORD),
            ]

        hdr = _DEV_BROADCAST_HDR.from_address(addr)
        if int(hdr.dbch_devicetype) != DBT_DEVTYP_VOLUME:
            return []
        if int(hdr.dbch_size) < ctypes.sizeof(_DEV_BROADCAST_VOLUME):
            return []
        vol = _DEV_BROADCAST_VOLUME.from_address(addr)
        return unitmask_to_drive_letters(int(vol.dbcv_unitmask))
    except Exception:
        return []


def split_drive_and_relpath(path: str | Path) -> tuple[str, str] | None:
    """Splits 'E:\\Photos\\2026' into ('E:', 'Photos/2026'). Returns None for UNC or relative paths."""
    raw = str(path or "").strip()
    if not raw or raw.startswith("\\\\") or raw.startswith("//"):
        return None
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        drive = raw[:2].upper()
        rest = raw[2:].lstrip("\\/").replace("\\", "/")
        return (drive, rest)
    return None


def _win32_query_volume(drive_letter: str) -> VolumeInfo | None:
    """Queries Win32 volume metadata for a single drive letter without blocking on empty readers."""
    if sys.platform != "win32":
        return None
    drv = drive_letter.rstrip("\\/").upper()
    if len(drv) != 2 or drv[1] != ":" or not drv[0].isalpha():
        return None
    root = f"{drv}\\"
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        old_mode = wintypes.DWORD(0)
        has_set_thread_err = hasattr(kernel32, "SetThreadErrorMode")
        if has_set_thread_err:
            kernel32.SetThreadErrorMode(_SEM_FAILCRITICALERRORS, ctypes.byref(old_mode))
        try:
            drive_type = int(kernel32.GetDriveTypeW(root))
            if drive_type in (DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR, DRIVE_CDROM, DRIVE_REMOTE):
                return None

            label_buf = ctypes.create_unicode_buffer(261)
            fs_buf = ctypes.create_unicode_buffer(261)
            serial_num = wintypes.DWORD(0)
            max_comp = wintypes.DWORD(0)
            fs_flags = wintypes.DWORD(0)
            ok = kernel32.GetVolumeInformationW(
                root,
                label_buf,
                ctypes.sizeof(label_buf) // ctypes.sizeof(ctypes.c_wchar),
                ctypes.byref(serial_num),
                ctypes.byref(max_comp),
                ctypes.byref(fs_flags),
                fs_buf,
                ctypes.sizeof(fs_buf) // ctypes.sizeof(ctypes.c_wchar),
            )
            if not ok:
                return None

            guid_buf = ctypes.create_unicode_buffer(128)
            guid_ok = kernel32.GetVolumeNameForVolumeMountPointW(
                root,
                guid_buf,
                ctypes.sizeof(guid_buf) // ctypes.sizeof(ctypes.c_wchar),
            )
            guid = str(guid_buf.value or "").strip() if guid_ok else ""
            serial_hex = f"{int(serial_num.value) & 0xFFFFFFFF:08X}" if int(serial_num.value) else ""
            label = str(label_buf.value or "").strip()
            return VolumeInfo(
                drive_letter=drv,
                volume_guid=guid,
                volume_serial=serial_hex,
                volume_label=label,
                drive_type=drive_type,
                is_removable=(drive_type == DRIVE_REMOVABLE),
            )
        finally:
            if has_set_thread_err:
                kernel32.SetThreadErrorMode(old_mode, None)
    except Exception:
        return None


def get_volume_info_for_path(path: str | Path) -> VolumeInfo | None:
    """Returns VolumeInfo for a local/removable drive path, or None for UNC/non-Windows/unready paths."""
    if sys.platform != "win32":
        return None
    parts = split_drive_and_relpath(path)
    if parts is None:
        return None
    return _win32_query_volume(parts[0])


def list_windows_drive_letters(*, start_index: int = 0) -> list[str]:
    """Returns mounted Windows drive letters starting from start_index (0='A', 3='D')."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes

        mask = int(ctypes.windll.kernel32.GetLogicalDrives())
    except Exception:
        return []
    letters: list[str] = []
    for idx in range(max(0, start_index), 26):
        if mask & (1 << idx):
            letters.append(chr(ord("A") + idx))
    return letters


def list_windows_removable_drives() -> list[tuple[Path, bool]]:
    """Returns [(drive_root, has_dcim), ...] for Windows removable drives (GetDriveTypeW == 2)."""
    if sys.platform != "win32":
        return []
    drives: list[tuple[Path, bool]] = []
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        mask = int(kernel32.GetLogicalDrives())
        for idx in range(26):
            if not (mask & (1 << idx)):
                continue
            root = Path(f"{chr(ord('A') + idx)}:\\")
            if int(kernel32.GetDriveTypeW(str(root))) != DRIVE_REMOVABLE:
                continue
            try:
                has_dcim = (root / "DCIM").is_dir()
            except OSError:
                has_dcim = False
            drives.append((root, has_dcim))
    except Exception:
        return []
    drives.sort(key=lambda pair: (not pair[1], str(pair[0]).upper()))
    return drives


def list_mounted_volumes() -> list[VolumeInfo]:
    """Enumerates mounted local and removable Windows volumes, skipping optical/network/unready drives."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes

        mask = int(ctypes.windll.kernel32.GetLogicalDrives())
    except Exception:
        return []
    results: list[VolumeInfo] = []
    for drv in unitmask_to_drive_letters(mask):
        info = _win32_query_volume(drv)
        if info is not None:
            results.append(info)
    return results


def resolve_relocated_volume_path(
    stored_path: str,
    volume_guid: str | None,
    volume_serial: str | None,
    mounted_volumes: Sequence[VolumeInfo],
    *,
    path_exists_fn: Callable[[str], bool] = os.path.isdir,
) -> tuple[Path, VolumeInfo] | None:
    """
    Matches a stored folder path whose drive letter shifted against mounted_volumes:
    1. Exact case-insensitive volume_guid match.
    2. Fallback case-insensitive non-empty volume_serial match.
    Verifies the candidate folder exists via path_exists_fn before returning.
    """
    parts = split_drive_and_relpath(stored_path)
    if parts is None or not mounted_volumes:
        return None
    _old_drive, rel = parts
    guid_cmp = str(volume_guid or "").strip().lower()
    serial_cmp = str(volume_serial or "").strip().lower()
    if not guid_cmp and not serial_cmp:
        return None

    matched_vol: VolumeInfo | None = None
    if guid_cmp:
        for v in mounted_volumes:
            if str(v.volume_guid or "").strip().lower() == guid_cmp:
                matched_vol = v
                break
    if matched_vol is None and serial_cmp:
        for v in mounted_volumes:
            if str(v.volume_serial or "").strip().lower() == serial_cmp:
                matched_vol = v
                break
    if matched_vol is None:
        return None

    new_drive = matched_vol.drive_letter.rstrip("\\/").upper()
    candidate = f"{new_drive}\\{rel.replace('/', os.sep)}" if rel else f"{new_drive}\\"
    candidate = os.path.normpath(candidate)
    if not path_exists_fn(candidate):
        return None
    return (Path(candidate), matched_vol)
