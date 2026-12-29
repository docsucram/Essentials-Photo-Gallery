"""
Shared non-blocking QThread worker for downloading optional AI add-ons
(`lama`, `depth`, `rapidocr`, `face`, `exiftool`), with live byte progress, stage status updates,
thread-safe cooperative cancellation, and structured error reporting.
"""
from __future__ import annotations

import threading
from typing import Literal

from PySide6.QtCore import QObject, QThread, Signal

AddonId = Literal["lama", "depth", "rapidocr", "face", "exiftool"]

ADDON_DISPLAY_NAMES: dict[str, str] = {
    "lama": "AI Object Eraser (LaMa)",
    "depth": "AI Depth Map (Depth Anything V2)",
    "rapidocr": "RapidOCR Text Recognition",
    "face": "Face Recognition Models (buffalo_l)",
    "exiftool": "ExifTool (Extended Metadata & MakerNotes)",
}


class AddonDownloadThread(QThread):
    """Non-blocking background downloader for optional local ONNX add-on packs."""

    progress = Signal(int, int)
    status_changed = Signal(str)
    finished_result = Signal(bool, bool, str)

    def __init__(
        self,
        addon_id: str,
        parent: QObject | None = None,
        *,
        force_reinstall: bool = False,
        model_name: str = "buffalo_l",
    ) -> None:
        super().__init__(parent)
        self.addon_id = str(addon_id).strip().lower()
        self.force_reinstall = bool(force_reinstall)
        self.model_name = str(model_name or "buffalo_l")
        self._cancel_event = threading.Event()
        self.last_done: int = 0
        self.last_total: int = 0
        self.last_status: str = "Connecting..."

    def cancel(self) -> None:
        self._cancel_event.set()
        self.last_status = "Cancelling download..."
        self.status_changed.emit(self.last_status)

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        error_out: dict[str, str] = {}

        def _on_prog(done: int, total: int) -> None:
            self.last_done = int(done)
            self.last_total = int(total)
            self.progress.emit(self.last_done, self.last_total)

        def _on_status(msg: str) -> None:
            self.last_status = str(msg)
            self.status_changed.emit(self.last_status)

        ok = False
        try:
            if self.addon_id == "lama":
                from src.imaging.creative_effects import download_lama_model

                path = download_lama_model(
                    progress_cb=_on_prog,
                    cancel_cb=self.is_cancelled,
                    status_cb=_on_status,
                    error_out=error_out,
                )
                ok = path is not None
            elif self.addon_id == "depth":
                from src.imaging.creative_effects import download_depth_model

                path = download_depth_model(
                    progress_cb=_on_prog,
                    cancel_cb=self.is_cancelled,
                    status_cb=_on_status,
                    error_out=error_out,
                )
                ok = path is not None
            elif self.addon_id == "rapidocr":
                from src.core.ocr_engine import download_rapidocr_models

                path = download_rapidocr_models(
                    progress_cb=_on_prog,
                    cancel_cb=self.is_cancelled,
                    status_cb=_on_status,
                    error_out=error_out,
                )
                ok = path is not None
            elif self.addon_id == "face":
                from src.core.face_engine import FaceEngine

                ok = bool(
                    FaceEngine.download_models(
                        self.model_name,
                        force_reinstall=self.force_reinstall,
                        progress_cb=_on_prog,
                        status_cb=_on_status,
                        cancel_cb=self.is_cancelled,
                        error_out=error_out,
                    )
                )
            elif self.addon_id == "exiftool":
                from src.core.exiftool_service import download_exiftool_addon

                path = download_exiftool_addon(
                    progress_cb=_on_prog,
                    cancel_cb=self.is_cancelled,
                    status_cb=_on_status,
                    error_out=error_out,
                )
                ok = path is not None
            else:
                error_out["message"] = f"Unknown add-on id: {self.addon_id}"
                ok = False
        except Exception as exc:
            error_out.setdefault("message", str(exc))
            ok = False

        cancelled = self._cancel_event.is_set() or (error_out.get("cancelled") == "1")
        if ok and not cancelled:
            self.finished_result.emit(True, False, "")
            return
        self.finished_result.emit(False, bool(cancelled), str(error_out.get("message") or ""))
