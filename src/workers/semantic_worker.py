"""
Background Semantic Embedding Index Worker for MobileCLIP2-S2 ONNX Add-on.

Strictly reads cached WebP thumbnails from `thumbnails.db` (never reads original
full-res files on disk or triggers cloud OneDrive placeholder downloads).
"""
from __future__ import annotations

import threading
import time
from typing import Any, Sequence

from PySide6.QtCore import QObject, QRunnable, QThread, Signal, Slot

from src.utils.runtime_helpers import CancellationFlag
from src.core.semantic_engine import (
    DEFAULT_SEMANTIC_MODEL_ID,
    SemanticEngine,
    SemanticVectorRepository,
)
from src.db.connection import DualDatabaseEngine
from src.db.repository import ThumbnailRepository


class SemanticIndexWorkerSignals(QObject):
    progress = Signal(int, int, str)        # done, total, message
    finished_stats = Signal(int, int)       # indexed_now, total_indexed
    error = Signal(str)


class SemanticIndexWorker(QRunnable):
    """Low-priority worker computing float16 MobileCLIP embeddings from cached thumbnails."""

    def __init__(
        self,
        db_engine: DualDatabaseEngine,
        semantic_repo: SemanticVectorRepository,
        semantic_engine: SemanticEngine,
        candidates: Sequence[tuple[int, int]] | None = None,
        *,
        cancel_flag: CancellationFlag | None = None,
        is_paused_cb: Any | None = None,
        batch_size: int = 32,
        model_ver: str | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.db_engine = db_engine
        self.semantic_repo = semantic_repo
        self.semantic_engine = semantic_engine
        self.candidates: list[tuple[int, int]] | None = (
            None if candidates is None else [(int(m), int(mt)) for m, mt in candidates]
        )
        self.cancel_flag = cancel_flag or CancellationFlag()
        self.is_paused_cb = is_paused_cb
        self.batch_size = max(4, int(batch_size))
        self.model_ver = str(model_ver) if model_ver else ""
        self.signals = SemanticIndexWorkerSignals()

    @Slot()
    def run(self) -> None:
        active_id = (
            self.semantic_engine.active_model_id()
            if hasattr(self.semantic_engine, "active_model_id")
            else None
        ) or DEFAULT_SEMANTIC_MODEL_ID
        eff_ver = self.model_ver or (
            self.semantic_engine.active_model_ver()
            if hasattr(self.semantic_engine, "active_model_ver")
            else DEFAULT_SEMANTIC_MODEL_ID
        )
        if self.cancel_flag.is_set or not self.semantic_engine.is_available():
            try:
                self.signals.finished_stats.emit(
                    0, self.semantic_repo.count_indexed(model_ver=eff_ver)
                )
            except Exception:
                pass
            return

        thumb_repo = ThumbnailRepository(self.db_engine)
        try:
            # Never mix incompatible S1 / S2 vector spaces in semantic_vectors.db
            if hasattr(self.semantic_repo, "is_model_compatible") and not self.semantic_repo.is_model_compatible(active_id):
                self.semantic_repo.reset_for_model_upgrade(active_id)

            # Precompute SUBJECT_PRESETS text vectors on this background thread so the
            # text ONNX encoder is never loaded synchronously on the main GUI thread.
            if hasattr(self.semantic_engine, "ensure_subject_vectors"):
                self.semantic_engine.ensure_subject_vectors(
                    self.semantic_repo,
                    model_ver=eff_ver,
                    cancel_cb=lambda: self.cancel_flag.is_set,
                )
            if self.cancel_flag.is_set:
                return
            if self.candidates is None:
                rows = self.db_engine.catalog_conn().execute(
                    """
                    SELECT m.id, m.mtime
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0
                      AND m.is_missing = 0
                      AND COALESCE(f.scan_semantic, 1) = 1
                      AND COALESCE(f.monitor_mode, 'always') != 'excluded'
                    ORDER BY m.date_taken DESC, m.id DESC;
                    """
                ).fetchall()
                candidates = [(int(r[0]), int(r[1])) for r in rows]
            else:
                candidates = self.candidates

            existing = self.semantic_repo.get_indexed_mtimes(
                [m for m, _ in candidates], model_ver=eff_ver
            )
            todo = [(m, mt) for m, mt in candidates if existing.get(m) != mt]
            total = len(todo)
            indexed_now = 0

            for start in range(0, total, self.batch_size):
                if self.cancel_flag.is_set:
                    break
                if self.is_paused_cb is not None and self.is_paused_cb():
                    break

                chunk = todo[start : start + self.batch_size]
                blobs = thumb_repo.get_webp_blobs_batch([m for m, _ in chunk])
                to_upsert: list[tuple[int, int, str, Any]] = []
                for mid, mtime in chunk:
                    if self.cancel_flag.is_set:
                        break
                    blob = blobs.get(mid)
                    if not blob:
                        continue
                    vec = self.semantic_engine.encode_image_bytes(blob)
                    if vec is not None:
                        to_upsert.append((mid, mtime, eff_ver, vec))
                        indexed_now += 1
                    time.sleep(0.012)
                if to_upsert:
                    self.semantic_repo.upsert_vectors_batch(to_upsert)
                done = min(total, start + len(chunk))
                self.signals.progress.emit(done, total, f"Indexing semantic subjects ({done}/{total})...")

            total_cnt = self.semantic_repo.count_indexed(model_ver=eff_ver)
            self.signals.finished_stats.emit(indexed_now, total_cnt)
        except Exception as exc:
            try:
                self.signals.error.emit(str(exc))
            except RuntimeError:
                pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                self.db_engine.close_thread_connections()


class SemanticDownloadThread(QThread):
    """Non-blocking background QThread for MobileCLIP2-S2 download + inline verification."""

    progress = Signal(int, int)             # (bytes_done, total_bytes)
    status_changed = Signal(str)            # human-readable phase status
    finished_result = Signal(bool, bool, str)  # (ok, cancelled, error_message)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        upgrading: bool = False,
        model_id: str = DEFAULT_SEMANTIC_MODEL_ID,
    ) -> None:
        super().__init__(parent)
        self.upgrading = bool(upgrading)
        self.model_id = str(model_id or DEFAULT_SEMANTIC_MODEL_ID)
        self._cancel_event = threading.Event()
        self.last_done: int = 0
        self.last_total: int = 0
        self.last_status: str = "Starting download..."

    def cancel(self) -> None:
        self._cancel_event.set()
        self.last_status = "Cancelling download..."
        self.status_changed.emit(self.last_status)

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        from src.core.semantic_engine import (
            LEGACY_S1_MODEL_ID,
            download_semantic_models,
            uninstall_semantic_models,
        )

        error_out: dict[str, str] = {}

        def _on_prog(d: int, tot: int) -> None:
            self.last_done = int(d)
            self.last_total = int(tot)
            try:
                self.progress.emit(self.last_done, self.last_total)
            except RuntimeError:
                pass

        def _on_status(msg: str) -> None:
            self.last_status = str(msg)
            try:
                self.status_changed.emit(self.last_status)
            except RuntimeError:
                pass

        dest = download_semantic_models(
            progress_cb=_on_prog,
            status_cb=_on_status,
            cancel_cb=self.is_cancelled,
            model_id=self.model_id,
            error_out=error_out,
        )
        cancelled = self._cancel_event.is_set() or (error_out.get("cancelled") == "1")
        if dest is not None and not cancelled:
            if self.upgrading:
                _on_status("Removing legacy MobileCLIP-S1 files...")
                uninstall_semantic_models(LEGACY_S1_MODEL_ID)
            try:
                self.finished_result.emit(True, False, "")
            except RuntimeError:
                pass
            return
        try:
            self.finished_result.emit(False, bool(cancelled), str(error_out.get("message") or ""))
        except RuntimeError:
            pass
