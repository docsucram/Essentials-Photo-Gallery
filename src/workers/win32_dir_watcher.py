"""
Minimal-root Win32 `ReadDirectoryChangesW` subtree watcher (v0.27.0).

Replaces hundreds of per-subfolder `QFileSystemWatcher` directory handles with
one recursive `bWatchSubtree=True` overlapped handle per top-level library root
(opened with `FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`).
Because no OS handles are held on child subfolders, Windows Explorer can move,
rename, or delete any subfolder freely without sharing-violation errors.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from collections.abc import Callable, Sequence
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

FILE_LIST_DIRECTORY = 0x0001
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
FILE_SHARE_ALL = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
FILE_NOTIFY_CHANGE_SIZE = 0x00000008
FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
WATCH_NOTIFY_MASK = (
    FILE_NOTIFY_CHANGE_FILE_NAME
    | FILE_NOTIFY_CHANGE_DIR_NAME
    | FILE_NOTIFY_CHANGE_SIZE
    | FILE_NOTIFY_CHANGE_LAST_WRITE
)

WAIT_OBJECT_0 = 0
WAIT_FAILED = 0xFFFFFFFF
INFINITE = 0xFFFFFFFF
ERROR_IO_PENDING = 997
ERROR_OPERATION_ABORTED = 995
ERROR_NOTIFY_ENUM_DIR = 1022


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


def compute_minimal_watch_roots(paths: Sequence[str]) -> list[str]:
    """
    Collapse existing directory *paths* to minimal ancestor roots so nested
    subdirectories covered by a watched parent root are omitted without
    calling os.path.isdir() on covered descendant folders.
    """
    unique: dict[str, str] = {}
    for raw in paths:
        if not raw:
            continue
        norm = os.path.normpath(str(raw))
        unique.setdefault(os.path.normcase(norm), norm)

    ordered = sorted(unique.items(), key=lambda kv: (len(kv[0]), kv[0]))
    roots_ci: list[str] = []
    roots_out: list[str] = []
    for key_ci, norm in ordered:
        covered = False
        for parent_ci in roots_ci:
            if key_ci == parent_ci:
                covered = True
                break
            prefix = parent_ci if parent_ci.endswith(os.sep) else (parent_ci + os.sep)
            if key_ci.startswith(prefix):
                covered = True
                break
        if not covered:
            if not os.path.isdir(norm):
                continue
            roots_ci.append(key_ci)
            roots_out.append(norm)
    return roots_out


def _configure_kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE

    k32.CreateEventW.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    k32.CreateEventW.restype = wintypes.HANDLE

    k32.SetEvent.argtypes = [wintypes.HANDLE]
    k32.SetEvent.restype = wintypes.BOOL

    k32.ResetEvent.argtypes = [wintypes.HANDLE]
    k32.ResetEvent.restype = wintypes.BOOL

    k32.ReadDirectoryChangesW.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(_OVERLAPPED),
        ctypes.c_void_p,
    ]
    k32.ReadDirectoryChangesW.restype = wintypes.BOOL

    k32.GetOverlappedResult.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    k32.GetOverlappedResult.restype = wintypes.BOOL

    k32.WaitForMultipleObjects.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    k32.WaitForMultipleObjects.restype = wintypes.DWORD

    k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
    k32.CancelIoEx.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


class _RootWatcherThread:
    """Dedicated overlapped ReadDirectoryChangesW loop for a single ancestor root."""

    def __init__(
        self,
        root_path: str,
        on_dir_changed: Callable[[str], None],
        on_overflow: Callable[[str], None] | None = None,
    ) -> None:
        self.root_path = os.path.normpath(root_path)
        self._on_dir_changed = on_dir_changed
        self._on_overflow = on_overflow
        self._k32 = _configure_kernel32()
        self._dir_handle: int | None = None
        self._stop_event: int | None = None
        self._io_event: int | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False

    def start(self) -> bool:
        h_dir = self._k32.CreateFileW(
            self.root_path,
            FILE_LIST_DIRECTORY,
            FILE_SHARE_ALL,
            None,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED,
            None,
        )
        if not h_dir or h_dir == INVALID_HANDLE_VALUE:
            return False

        h_stop = self._k32.CreateEventW(None, True, False, None)
        h_io = self._k32.CreateEventW(None, True, False, None)
        if not h_stop or not h_io:
            if h_stop:
                self._k32.CloseHandle(h_stop)
            if h_io:
                self._k32.CloseHandle(h_io)
            self._k32.CloseHandle(h_dir)
            return False

        self._dir_handle = int(h_dir)
        self._stop_event = int(h_stop)
        self._io_event = int(h_io)
        self._stopped = False
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"Win32DirWatch-{Path(self.root_path).name}",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self, *, join_timeout: float = 1.5) -> None:
        self._stopped = True
        if self._stop_event:
            try:
                self._k32.SetEvent(self._stop_event)
            except Exception:
                pass
        if self._dir_handle:
            try:
                self._k32.CancelIoEx(self._dir_handle, None)
            except Exception:
                pass
        t = self._thread
        still_alive = False
        if t is not None and t.is_alive():
            t.join(timeout=join_timeout)
            still_alive = t.is_alive()
        self._thread = None
        if still_alive:
            logger.warning(
                "Watcher thread for %s did not stop within %.1fs; deferring handle close",
                self.root_path,
                join_timeout,
            )
            return
        self._close_handles()

    def _close_handles(self) -> None:
        for attr in ("_dir_handle", "_io_event", "_stop_event"):
            h = getattr(self, attr, None)
            setattr(self, attr, None)
            if h:
                try:
                    self._k32.CloseHandle(h)
                except Exception:
                    pass

    def _emit_changed_bytes(self, raw: bytes) -> None:
        offset = 0
        root_p = Path(self.root_path)
        n = len(raw)
        while offset + 12 <= n:
            next_off = int.from_bytes(raw[offset : offset + 4], "little")
            fn_len = int.from_bytes(raw[offset + 8 : offset + 12], "little")
            name_end = min(n, offset + 12 + fn_len)
            rel_name = raw[offset + 12 : name_end].decode("utf-16-le", errors="ignore").rstrip("\x00")
            if rel_name:
                target_p = root_p / rel_name
                parent_norm = os.path.normpath(str(target_p.parent))
                try:
                    self._on_dir_changed(parent_norm)
                except Exception:
                    pass
                if target_p.is_dir():
                    try:
                        self._on_dir_changed(os.path.normpath(str(target_p)))
                    except Exception:
                        pass
            else:
                try:
                    self._on_dir_changed(self.root_path)
                except Exception:
                    pass
            if next_off == 0:
                break
            offset += next_off

    def _notify_overflow(self) -> None:
        """Notify caller that ReadDirectoryChangesW overflowed and missed fine-grained events."""
        cb = self._on_overflow if self._on_overflow is not None else self._on_dir_changed
        try:
            cb(self.root_path)
        except Exception:
            pass

    def _run_loop(self) -> None:
        buf = (ctypes.c_ubyte * 65536)()
        wait_handles = (wintypes.HANDLE * 2)(self._stop_event, self._io_event)
        while not self._stopped and self._dir_handle and self._io_event and self._stop_event:
            self._k32.ResetEvent(self._io_event)
            ov = _OVERLAPPED()
            ov.hEvent = self._io_event
            bytes_ret = wintypes.DWORD(0)
            ok = self._k32.ReadDirectoryChangesW(
                self._dir_handle,
                ctypes.byref(buf),
                ctypes.sizeof(buf),
                True,
                WATCH_NOTIFY_MASK,
                ctypes.byref(bytes_ret),
                ctypes.byref(ov),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    break

            wait_res = self._k32.WaitForMultipleObjects(2, wait_handles, False, INFINITE)
            if wait_res == WAIT_OBJECT_0 or wait_res == WAIT_FAILED or self._stopped:
                try:
                    self._k32.CancelIoEx(self._dir_handle, ctypes.byref(ov))
                except Exception:
                    pass
                break

            transferred = wintypes.DWORD(0)
            got = self._k32.GetOverlappedResult(
                self._dir_handle, ctypes.byref(ov), ctypes.byref(transferred), False
            )
            if not got:
                err = ctypes.get_last_error()
                if err == ERROR_OPERATION_ABORTED or self._stopped:
                    break
                if err == ERROR_NOTIFY_ENUM_DIR:
                    self._notify_overflow()
                continue
            nbytes = int(transferred.value)
            if nbytes > 0:
                self._emit_changed_bytes(bytes(buf[:nbytes]))
            elif not self._stopped:
                self._notify_overflow()


class Win32SubtreeWatcher:
    """Thread-safe Windows watcher holding OS handles only on minimal ancestor roots."""

    def __init__(
        self,
        on_dir_changed: Callable[[str], None],
        on_overflow: Callable[[str], None] | None = None,
    ) -> None:
        self._on_dir_changed = on_dir_changed
        self._on_overflow = on_overflow
        self._lock = threading.Lock()
        self._watchers: dict[str, _RootWatcherThread] = {}  # normcase_root -> thread wrapper

    @staticmethod
    def is_supported() -> bool:
        return sys.platform == "win32"

    def watched_roots(self) -> list[str]:
        with self._lock:
            return sorted(w.root_path for w in self._watchers.values())

    def sync_roots(self, paths: Sequence[str]) -> list[str]:
        """Synchronize active OS root handles to minimal ancestors of *paths*; return failed roots."""
        if not self.is_supported():
            return list(paths)
        minimal = compute_minimal_watch_roots(paths)
        desired_map = {os.path.normcase(r): r for r in minimal}
        failed: list[str] = []

        with self._lock:
            to_stop = [self._watchers.pop(k) for k in list(self._watchers.keys()) if k not in desired_map]
        for w in to_stop:
            w.stop()

        for key_ci, root_p in desired_map.items():
            with self._lock:
                already = key_ci in self._watchers
            if already:
                continue
            wt = _RootWatcherThread(root_p, self._on_dir_changed, on_overflow=self._on_overflow)
            if wt.start():
                with self._lock:
                    self._watchers[key_ci] = wt
            else:
                failed.append(root_p)
        return failed

    def remove_subtree(self, folder_path: str) -> list[str]:
        """Stop any root watcher equal to or under *folder_path*."""
        norm_root = os.path.normcase(os.path.normpath(folder_path))
        prefix = norm_root if norm_root.endswith(os.sep) else (norm_root + os.sep)
        removed: list[str] = []
        to_stop: list[_RootWatcherThread] = []
        with self._lock:
            for k in list(self._watchers.keys()):
                if k == norm_root or k.startswith(prefix):
                    w = self._watchers.pop(k)
                    removed.append(w.root_path)
                    to_stop.append(w)
        for w in to_stop:
            w.stop()
        return removed

    def stop(self) -> None:
        with self._lock:
            active = list(self._watchers.values())
            self._watchers.clear()
        for w in active:
            w.stop()
