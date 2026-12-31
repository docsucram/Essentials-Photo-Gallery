"""
Per-user single-instance IPC handoff via QtNetwork QLocalServer / QLocalSocket (v0.31.0 Part 2).

When a secondary launch occurs (e.g. Windows Explorer 'Open with...'), sends a newline-delimited
UTF-8 JSON payload {"path": abs_path_or_none} to the running primary instance and exits 0
immediately before opening SQLite or constructing PhotoGalleryMainWindow.
Automatically bypassed under pytest (PYTEST_CURRENT_TEST) or EPG_ALLOW_MULTI_INSTANCE=1.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)


def is_single_instance_bypassed() -> bool:
    """Bypass single-instance IPC during automated tests or explicit multi-instance opt-in."""
    return bool(
        os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("EPG_ALLOW_MULTI_INSTANCE") == "1"
    )


def compute_single_instance_server_name(override_name: str | None = None) -> str:
    """Compute a deterministic per-user local socket server name."""
    if override_name:
        return str(override_name)
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "default"
    app_data = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("APPDATA")
        or str(Path.home())
    )
    seed = f"{user.lower()}|{os.path.normcase(os.path.normpath(app_data))}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return f"EssentialsPhotoGallery_{digest}"


def try_handoff_to_running_instance(
    file_path: str | Path | None = None,
    *,
    server_name: str | None = None,
    ignore_test_guard: bool = False,
) -> bool:
    """
    Attempt to hand off `file_path` to an already-running primary instance.
    Returns True if delivered, False if no live instance answered or bypassed.
    """
    if not ignore_test_guard and is_single_instance_bypassed():
        return False
    srv_name = compute_single_instance_server_name(server_name)
    sock = QLocalSocket()
    try:
        sock.connectToServer(srv_name)
        if not sock.waitForConnected(250):
            sock.abort()
            return False
        abs_path = str(Path(file_path).resolve()) if file_path is not None else None
        payload = (json.dumps({"path": abs_path}, ensure_ascii=False) + "\n").encode("utf-8")
        sock.write(payload)
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.waitForReadyRead(250)
        sock.close()
        return True
    except Exception as exc:
        logger.debug("Single-instance handoff failed: %s", exc)
        try:
            sock.abort()
        except Exception:
            pass
        return False


class SingleInstanceServer(QObject):
    """Primary-instance QLocalServer listener receiving external 'Open with' handoff payloads."""

    external_request_received = Signal(object)  # str | None

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server: QLocalServer | None = None
        self._server_name: str = ""
        self._buffers: dict[int, bytes] = {}

    @property
    def server_name(self) -> str:
        return self._server_name

    def start(
        self,
        server_name: str | None = None,
        *,
        ignore_test_guard: bool = False,
    ) -> bool:
        if not ignore_test_guard and is_single_instance_bypassed():
            return False
        self.close()
        self._server_name = compute_single_instance_server_name(server_name)
        # Clean up any stale socket left behind by an earlier crash.
        QLocalServer.removeServer(self._server_name)
        srv = QLocalServer(self)
        srv.newConnection.connect(self._on_new_connection)
        if not srv.listen(self._server_name):
            logger.debug("SingleInstanceServer failed to listen on %s: %s", self._server_name, srv.errorString())
            srv.deleteLater()
            return False
        self._server = srv
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is None:
                continue
            sid = id(sock)
            self._buffers[sid] = b""
            sock.readyRead.connect(lambda s=sock, k=sid: self._drain_socket(s, k))
            sock.disconnected.connect(lambda s=sock, k=sid: self._finish_socket(s, k))
            if sock.bytesAvailable() > 0:
                self._drain_socket(sock, sid)

    def _drain_socket(self, sock: QLocalSocket, sid: int) -> None:
        try:
            chunk = bytes(sock.readAll().data())
        except RuntimeError:
            return
        buf = self._buffers.get(sid, b"") + chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            self._dispatch_line(line)
            try:
                sock.write(b"OK\n")
                sock.flush()
            except RuntimeError:
                pass
        self._buffers[sid] = buf

    def _finish_socket(self, sock: QLocalSocket, sid: int) -> None:
        self._drain_socket(sock, sid)
        rem = self._buffers.pop(sid, b"").strip()
        if rem:
            self._dispatch_line(rem)
        try:
            sock.readyRead.disconnect()
        except (RuntimeError, TypeError):
            pass
        try:
            sock.disconnected.disconnect()
        except (RuntimeError, TypeError):
            pass

    def _dispatch_line(self, raw_line: bytes) -> None:
        text = raw_line.decode("utf-8", errors="replace").strip()
        if not text:
            return
        try:
            data = json.loads(text)
            req_path = data.get("path") if isinstance(data, dict) else None
            self.external_request_received.emit(str(req_path) if req_path else None)
        except Exception as exc:
            logger.debug("Malformed single-instance payload: %s", exc)

    def close(self) -> None:
        self._buffers.clear()
        if self._server is not None:
            try:
                self._server.newConnection.disconnect()
            except (RuntimeError, TypeError):
                pass
            try:
                self._server.close()
            except RuntimeError:
                pass
            self._server = None
        if self._server_name:
            try:
                QLocalServer.removeServer(self._server_name)
            except Exception:
                pass


def route_external_instance_request(mw: Any, file_path: str | None) -> bool:
    """Activate primary MainWindow and route an external file/folder handoff safely."""
    try:
        if mw.isMinimized():
            mw.showNormal()
        else:
            mw.show()
        mw.raise_()
        mw.activateWindow()
    except Exception:
        pass

    if not file_path:
        return True

    p = Path(file_path)
    if p.is_file():
        mv = getattr(mw, "_media_viewer", None)
        if (
            mv is not None
            and getattr(mw, "central_stack", None) is not None
            and mw.central_stack.currentWidget() == mv
            and mv.has_unsaved_adjustments()
        ):
            if not mv.prompt_save_changes_if_needed("navigate"):
                return False
        return bool(mw.open_file_on_startup(p))
    if p.is_dir():
        mw.scan_folder(p, include_subfolders=True)
        return True
    return False
