"""
Background Semantic Embedding Index Worker for MobileCLIP2-S2 ONNX Add-on.

Prioritizes already-cached WebP thumbnails from `thumbnails.db` (zero disk I/O),
then falls back to local non-cloud-only un-thumbnailed still photos via the shared
384px thumbnail decode path (persisting both WebP thumbnail and visual signature).
Strictly guarded by `is_cloud_only_stat()`, `volume_offline = 0`, `scan_semantic = 1`,
and `monitor_mode != 'excluded'`.
"""
from __future__ import annotations

import os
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
        item_sleep_sec: float = 0.015,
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
        self.item_sleep_sec = max(0.0, float(item_sleep_sec))
        self.signals = SemanticIndexWorkerSignals()

    @Slot()
    def run(self) -> None:
        cur_thread = QThread.currentThread()
        prev_priority = None
        if cur_thread is not None:
            try:
                prev_priority = cur_thread.priority()
                cur_thread.setPriority(QThread.Priority.LowPriority)
            except Exception:
                prev_priority = None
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
            cconn = self.db_engine.catalog_conn()
            if self.candidates is None:
                rows = cconn.execute(
                    """
                    SELECT m.id, m.mtime, f.path, m.filename, COALESCE(m.orientation, 1)
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0
                      AND m.is_missing = 0
                      AND COALESCE(f.volume_offline, 0) = 0
                      AND COALESCE(f.scan_semantic, 1) = 1
                      AND COALESCE(f.monitor_mode, 'always') != 'excluded'
                    ORDER BY m.date_taken DESC, m.id DESC;
                    """
                ).fetchall()
                candidate_items: list[tuple[int, int, str, int]] = [
                    (
                        int(r[0]),
                        int(r[1]),
                        os.path.join(str(r[2]), str(r[3])) if r[2] and r[3] else "",
                        int(r[4] or 1),
                    )
                    for r in rows
                ]
            else:
                meta_by_id: dict[int, tuple[str, int]] = {}
                cand_ids = [m for m, _ in self.candidates]
                for i in range(0, len(cand_ids), 900):
                    chunk_ids = cand_ids[i : i + 900]
                    ph = ",".join("?" for _ in chunk_ids)
                    meta_rows = cconn.execute(
                        f"""
                        SELECT m.id, f.path, m.filename, COALESCE(m.orientation, 1)
                        FROM media m
                        JOIN folders f ON f.id = m.folder_id
                        WHERE m.id IN ({ph})
                          AND COALESCE(f.volume_offline, 0) = 0
                          AND COALESCE(f.scan_semantic, 1) = 1
                          AND COALESCE(f.monitor_mode, 'always') != 'excluded';
                        """,
                        chunk_ids,
                    ).fetchall()
                    for mid_r, fpath_r, fname_r, orient_r in meta_rows:
                        if fpath_r and fname_r:
                            meta_by_id[int(mid_r)] = (
                                os.path.join(str(fpath_r), str(fname_r)),
                                int(orient_r or 1),
                            )
                candidate_items = [
                    (m, mt, meta_by_id[m][0], meta_by_id[m][1])
                    for m, mt in self.candidates
                    if m in meta_by_id
                ]

            existing = self.semantic_repo.get_indexed_mtimes(
                [item[0] for item in candidate_items], model_ver=eff_ver
            )
            todo = [item for item in candidate_items if existing.get(item[0]) != item[1]]

            # Prioritize already-cached thumbnails first (zero disk I/O), then local un-thumbnailed files
            cached_ids: set[int] = set()
            if todo:
                tconn = self.db_engine.thumbnails_conn()
                todo_ids = [item[0] for item in todo]
                for i in range(0, len(todo_ids), 900):
                    chunk_ids = todo_ids[i : i + 900]
                    ph = ",".join("?" for _ in chunk_ids)
                    c_rows = tconn.execute(
                        f"SELECT media_id FROM thumbnails WHERE media_id IN ({ph}) AND webp_blob IS NOT NULL;",
                        chunk_ids,
                    ).fetchall()
                    for (mid_r,) in c_rows:
                        cached_ids.add(int(mid_r))
            ordered_todo = (
                [item for item in todo if item[0] in cached_ids]
                + [item for item in todo if item[0] not in cached_ids]
            )
            total = len(ordered_todo)
            indexed_now = 0
            if total > 0:
                self.signals.progress.emit(0, total, f"Indexing semantic subjects (0/{total})...")

            decode_fn: Any = None
            for start in range(0, total, self.batch_size):
                if self.cancel_flag.is_set:
                    break
                if self.is_paused_cb is not None and self.is_paused_cb():
                    break

                chunk = ordered_todo[start : start + self.batch_size]
                blobs = thumb_repo.get_webp_blobs_batch([item[0] for item in chunk])
                to_upsert: list[tuple[int, int, str, Any]] = []
                for mid, mtime, full_path, orient in chunk:
                    if self.cancel_flag.is_set:
                        break
                    if self.is_paused_cb is not None and self.is_paused_cb():
                        break
                    blob = blobs.get(mid)
                    if not blob and full_path:
                        if decode_fn is None:
                            from src.workers.scanner_thumb_worker import (
                                decode_local_still_thumbnail_and_cache,
                            )
                            decode_fn = decode_local_still_thumbnail_and_cache
                        dec_res = decode_fn(
                            self.db_engine,
                            thumb_repo,
                            mid,
                            full_path,
                            mtime,
                            orientation=orient,
                            persist_signature=True,
                            upsert_signature=True,
                        )
                        if dec_res is not None:
                            blob = dec_res[0]
                    if not blob:
                        continue
                    vec = self.semantic_engine.encode_image_bytes(blob)
                    if vec is not None:
                        to_upsert.append((mid, mtime, eff_ver, vec))
                        indexed_now += 1
                    if self.item_sleep_sec > 0.0 and not self.cancel_flag.is_set:
                        time.sleep(self.item_sleep_sec)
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
            if prev_priority is not None and cur_thread is not None:
                try:
                    restore_prio = (
                        QThread.Priority.NormalPriority
                        if prev_priority == QThread.Priority.InheritPriority
                        else prev_priority
                    )
                    cur_thread.setPriority(restore_prio)
                except Exception:
                    pass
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
