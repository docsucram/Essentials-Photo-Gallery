"""
Windows Shell Thumbnail Helper (`src/utils/shell_thumbnail.py`).

Uses `SHCreateItemFromParsingName` + `IShellItemImageFactory::GetImage` with
`SIIGBF_THUMBNAILONLY | SIIGBF_BIGGERSIZEOK` to fetch crisp previews for
OneDrive Files On-Demand / cloud-only placeholders WITHOUT hydrating the full
file on disk.

Strictly Qt-free and cv2-free (pure ctypes on Windows; returns None elsewhere).
"""

from __future__ import annotations

import ctypes
import logging
import sys
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

_SIIGBF_BIGGERSIZEOK = 0x01
_SIIGBF_THUMBNAILONLY = 0x08  # Ask thumbnail provider only (never file-type icon fallback)
WTS_E_EXTRACTIONPENDING = 0x8004B205

if IS_WINDOWS:
    from ctypes import wintypes

    _ole32 = ctypes.windll.ole32
    _shell32 = ctypes.windll.shell32
    _gdi32 = ctypes.windll.gdi32

    _COINIT_APARTMENTTHREADED = 0x2
    _BI_RGB = 0
    _DIB_RGB_COLORS = 0

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class _BITMAP(ctypes.Structure):
        _fields_ = [
            ("bmType", ctypes.c_long),
            ("bmWidth", ctypes.c_long),
            ("bmHeight", ctypes.c_long),
            ("bmWidthBytes", ctypes.c_long),
            ("bmPlanes", wintypes.WORD),
            ("bmBitsPixel", wintypes.WORD),
            ("bmBits", ctypes.c_void_p),
        ]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", _BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    _IID_U = uuid.UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b")  # IShellItemImageFactory
    _IID_SHELL_ITEM_IMAGE_FACTORY = _GUID(
        _IID_U.time_low,
        _IID_U.time_mid,
        _IID_U.time_hi_version,
        (ctypes.c_ubyte * 8)(*_IID_U.bytes[8:]),
    )

    _gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    _gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    _gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _gdi32.GetObjectW.restype = ctypes.c_int
    _gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int
    _shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _shell32.SHCreateItemFromParsingName.restype = ctypes.c_long


def get_shell_thumbnail_bgra_status(
    path: Path | str,
    size: int = 256,
) -> tuple[tuple[int, int, bytes] | None, str]:
    """
    Fetches a thumbnail for `path` via Windows Shell `IShellItemImageFactory`.
    Returns `((width, height, bgra_top_down_bytes) | None, status)` where `status` is:
    - `"ok"`: real thumbnail retrieved
    - `"pending"`: `WTS_E_EXTRACTIONPENDING` (`0x8004B205`) — caller may retry after backoff
    - `"failed"`: unavailable or error (e.g. `0x80030002`)
    Works for OneDrive Files On-Demand placeholders without hydrating the file.
    """
    if not IS_WINDOWS:
        return None, "failed"

    target_sz = max(64, min(512, int(size)))
    com_hr = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
    should_uninit = com_hr in (0, 1)
    item = ctypes.c_void_p()
    hbmp = ctypes.c_void_p()
    hdc = ctypes.c_void_p()
    try:
        hr = _shell32.SHCreateItemFromParsingName(
            str(path),
            None,
            ctypes.byref(_IID_SHELL_ITEM_IMAGE_FACTORY),
            ctypes.byref(item),
        )
        if hr < 0 or not item.value:
            return None, "failed"

        vtable = ctypes.cast(
            ctypes.cast(item, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        get_img = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            ctypes.c_void_p,
            _SIZE,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
        )(vtable[3])

        # SIIGBF_THUMBNAILONLY (0x08) | SIIGBF_BIGGERSIZEOK (0x01):
        # Returns ONLY a real photo thumbnail (never a file-type icon via SIIGBF_ICONONLY=0x04)
        # and does not hydrate OneDrive Files On-Demand placeholders.
        flags = _SIIGBF_THUMBNAILONLY | _SIIGBF_BIGGERSIZEOK
        hr = get_img(item, _SIZE(target_sz, target_sz), flags, ctypes.byref(hbmp))
        if (hr & 0xFFFFFFFF) == WTS_E_EXTRACTIONPENDING:
            return None, "pending"
        if hr < 0 or not hbmp.value:
            return None, "failed"

        bm = _BITMAP()
        if _gdi32.GetObjectW(hbmp, ctypes.sizeof(_BITMAP), ctypes.byref(bm)) == 0:
            return None, "failed"
        w = int(bm.bmWidth)
        h = int(bm.bmHeight)
        if w <= 0 or h <= 0:
            return None, "failed"

        hdc = _gdi32.CreateCompatibleDC(None)
        if not hdc:
            return None, "failed"

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = _BI_RGB

        buf_size = w * h * 4
        buf = ctypes.create_string_buffer(buf_size)
        lines = _gdi32.GetDIBits(hdc, hbmp, 0, h, buf, ctypes.byref(bmi), _DIB_RGB_COLORS)
        if lines == 0:
            return None, "failed"
        return (w, h, buf.raw), "ok"
    except Exception as exc:
        logger.debug("Shell thumbnail fetch failed for %s: %s", path, exc)
        return None, "failed"
    finally:
        if hdc:
            _gdi32.DeleteDC(hdc)
        if hbmp and hbmp.value:
            _gdi32.DeleteObject(hbmp)
        if item and item.value:
            try:
                vtable = ctypes.cast(
                    ctypes.cast(item, ctypes.POINTER(ctypes.c_void_p))[0],
                    ctypes.POINTER(ctypes.c_void_p),
                )
                ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable[2])(item)
            except Exception:
                pass
        if should_uninit:
            try:
                _ole32.CoUninitialize()
            except Exception:
                pass


def get_shell_thumbnail_bgra(path: Path | str, size: int = 256) -> tuple[int, int, bytes] | None:
    """Backward-compatible wrapper returning `(width, height, bgra_bytes)` or `None`."""
    res, _status = get_shell_thumbnail_bgra_status(path, size=size)
    return res
