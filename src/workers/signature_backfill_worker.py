"""
Very-low-priority background worker that backfills `media_signatures`
(pHash, dHash, Laplacian sharpness, 24-byte LAB Haar, color mask, doc score)
from already-cached WebP thumbnails in `thumbnails.db` first (zero disk I/O),
then catches up local non-cloud-only un-thumbnailed still photos via the shared
384px thumbnail decode path (persisting the WebP thumbnail alongside).

Strictly guards every disk read with `is_cloud_only_stat()` and respects
Folder Manager `volume_offline`, `scan_semantic`, and `monitor_mode`.
Resumes cleanly across restarts and stops promptly on Pause All or shutdown.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

import cv2
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from src.core.duplicate_finder import (
    compute_dominant_color_mask,
    compute_image_dhash,
    compute_image_phash,
    compute_lab_haar_signature,
    compute_sharpness_score,
)
from src.core.screenshot_detector import compute_doc_screen_score
from src.db.connection import DualDatabaseEngine
from src.db.repository import ThumbnailRepository

_PG64_MAGIC = b"PG64THMB"


def _iter_chunks(seq: list[int], size: int = 900):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


class SignatureBackfillSignals(QObject):
    progress = Signal(int, int)       # (done, total)
    finished_stats = Signal(int)      # (newly_computed_count)
    error = Signal(str)


class SignatureBackfillWorker(QRunnable):
    """Very-low-priority backfill of `media_signatures` from cached thumbnails and local photos."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        cancel_flag: Any = None,
        is_paused_cb: Callable[[], bool] | None = None,
        chunk_size: int = 50,
        chunk_sleep_sec: float = 0.06,
        disk_sleep_sec: float = 0.025,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.cancel_flag = cancel_flag
        self.is_paused_cb = is_paused_cb
        self.chunk_size = max(10, int(chunk_size))
        self.chunk_sleep_sec = max(0.0, float(chunk_sleep_sec))
        self.disk_sleep_sec = max(0.0, float(disk_sleep_sec))
        self.signals = SignatureBackfillSignals()

    def _should_stop(self) -> bool:
        if self.cancel_flag is not None and self.cancel_flag.is_set():
            return True
        if callable(self.is_paused_cb):
            try:
                if self.is_paused_cb():
                    return True
            except Exception:
                pass
        return False

    def _load_valid_signature_mtimes(self, tconn: Any, media_ids: list[int]) -> dict[int, int]:
        valid: dict[int, int] = {}
        for chunk in _iter_chunks(media_ids, 900):
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"""
                SELECT media_id, mtime
                FROM media_signatures
                WHERE media_id IN ({ph})
                  AND lab_haar IS NOT NULL
                  AND length(lab_haar) = 24
                  AND COALESCE(color_mask, 0) != 0
                  AND COALESCE(doc_screen_score, -1.0) >= 0.0;
                """,
                chunk,
            ).fetchall()
            for mid_r, mt_r in rows:
                valid[int(mid_r)] = int(mt_r or 0)
        return valid

    def _load_cached_thumb_ids(self, tconn: Any, media_ids: list[int]) -> set[int]:
        cached: set[int] = set()
        for chunk in _iter_chunks(media_ids, 900):
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"""
                SELECT media_id FROM thumbnails
                WHERE media_id IN ({ph}) AND webp_blob IS NOT NULL;
                """,
                chunk,
            ).fetchall()
            for (mid_r,) in rows:
                cached.add(int(mid_r))
        return cached

    def run(self) -> None:
        cur_thread = QThread.currentThread()
        prev_priority = None
        if cur_thread is not None:
            try:
                prev_priority = cur_thread.priority()
                cur_thread.setPriority(QThread.Priority.LowestPriority)
            except Exception:
                prev_priority = None

        processed = 0
        done = 0
        try:
            tconn = self.engine.thumbnails_conn()
            cconn = self.engine.catalog_conn()
            trepo = ThumbnailRepository(self.engine)

            # Phase 1 count: cached thumbnails missing a current media_signatures entry (zero disk I/O)
            row_tot = tconn.execute(
                """
                SELECT COUNT(*) FROM thumbnails t
                LEFT JOIN media_signatures ms ON ms.media_id = t.media_id
                WHERE t.webp_blob IS NOT NULL
                  AND (ms.media_id IS NULL OR ms.mtime != t.mtime OR ms.lab_haar IS NULL OR length(ms.lab_haar) != 24 OR COALESCE(ms.color_mask, 0) = 0 OR COALESCE(ms.doc_screen_score, -1.0) < 0.0);
                """
            ).fetchone()
            phase1_total = int(row_tot[0]) if row_tot else 0

            # Phase 2 candidates: local un-thumbnailed still photos honoring Folder Manager AI policy
            cat_rows = cconn.execute(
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
            all_cat_ids = [int(r[0]) for r in cat_rows]
            valid_sig_mtimes = self._load_valid_signature_mtimes(tconn, all_cat_ids) if all_cat_ids else {}
            cached_thumb_ids = self._load_cached_thumb_ids(tconn, all_cat_ids) if all_cat_ids else set()

            phase2_todo: list[tuple[int, int, str, int]] = []
            for mid_r, mt_r, fpath_r, fname_r, orient_r in cat_rows:
                mid = int(mid_r)
                mt = int(mt_r or 0)
                if mid in cached_thumb_ids:
                    # Handled in Phase 1 with zero disk I/O (or already valid)
                    continue
                if valid_sig_mtimes.get(mid) == mt:
                    continue
                if not fpath_r or not fname_r:
                    continue
                phase2_todo.append((mid, mt, os.path.join(str(fpath_r), str(fname_r)), int(orient_r or 1)))

            total_missing = phase1_total + len(phase2_todo)
            if total_missing <= 0:
                self.signals.finished_stats.emit(0)
                return

            self.signals.progress.emit(0, total_missing)

            # Phase 1: Cached WebP blobs from thumbnails.db (zero disk I/O)
            last_mid = 0
            while phase1_total > 0 and not self._should_stop():
                rows = tconn.execute(
                    """
                    SELECT t.media_id, t.mtime, t.webp_blob
                    FROM thumbnails t
                    LEFT JOIN media_signatures ms ON ms.media_id = t.media_id
                    WHERE t.media_id > ?
                      AND t.webp_blob IS NOT NULL
                      AND (ms.media_id IS NULL OR ms.mtime != t.mtime OR ms.lab_haar IS NULL OR length(ms.lab_haar) != 24 OR COALESCE(ms.color_mask, 0) = 0 OR COALESCE(ms.doc_screen_score, -1.0) < 0.0)
                    ORDER BY t.media_id ASC
                    LIMIT ?;
                    """,
                    (last_mid, self.chunk_size),
                ).fetchall()
                if not rows:
                    break

                batch_to_save: list[tuple[int, int, int, int, float, bytes, int, float]] = []
                for mid_raw, mtime_raw, blob_raw in rows:
                    mid = int(mid_raw)
                    last_mid = mid
                    if self._should_stop():
                        break
                    done += 1
                    if not blob_raw:
                        continue
                    raw_bytes = bytes(blob_raw)
                    if raw_bytes.startswith(_PG64_MAGIC):
                        raw_bytes = raw_bytes[len(_PG64_MAGIC):]
                    if not raw_bytes:
                        continue
                    arr_bgr = cv2.imdecode(np.frombuffer(raw_bytes, np.uint8), cv2.IMREAD_COLOR)
                    if arr_bgr is None or arr_bgr.size == 0:
                        continue
                    arr_gray = cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2GRAY)
                    ph = compute_image_phash(arr_gray)
                    dh = compute_image_dhash(arr_gray)
                    sharp = compute_sharpness_score(arr_gray)
                    haar = compute_lab_haar_signature(arr_bgr)
                    cmask = compute_dominant_color_mask(arr_bgr)
                    doc_score = compute_doc_screen_score(arr_bgr)
                    batch_to_save.append((mid, int(mtime_raw or 0), ph, dh, sharp, haar, cmask, doc_score))

                if batch_to_save:
                    trepo.upsert_signatures_batch(batch_to_save)
                    processed += len(batch_to_save)
                self.signals.progress.emit(min(done, total_missing), total_missing)

                if self.chunk_sleep_sec > 0.0 and not self._should_stop():
                    time.sleep(self.chunk_sleep_sec)

            # Phase 2: Local non-cloud-only un-thumbnailed still photos (reuse 384px WebP decode path)
            if phase2_todo and not self._should_stop():
                from src.workers.scanner_thumb_worker import decode_local_still_thumbnail_and_cache

                flush_size = min(16, self.chunk_size)
                p2_batch: list[tuple[int, int, int, int, float, bytes, int, float]] = []
                for idx, (mid, mt, full_path, orient) in enumerate(phase2_todo, start=1):
                    if self._should_stop():
                        break
                    res = decode_local_still_thumbnail_and_cache(
                        self.engine,
                        trepo,
                        mid,
                        full_path,
                        mt,
                        orientation=orient,
                        persist_signature=True,
                        upsert_signature=False,
                    )
                    done += 1
                    if res is not None and res[1] is not None:
                        p2_batch.append(res[1])
                    if len(p2_batch) >= flush_size:
                        trepo.upsert_signatures_batch(p2_batch)
                        processed += len(p2_batch)
                        p2_batch.clear()
                    if (idx % flush_size == 0) or (idx == len(phase2_todo)):
                        self.signals.progress.emit(min(done, total_missing), total_missing)
                    if self.disk_sleep_sec > 0.0 and not self._should_stop():
                        time.sleep(self.disk_sleep_sec)

                if p2_batch:
                    trepo.upsert_signatures_batch(p2_batch)
                    processed += len(p2_batch)
                    p2_batch.clear()
                    self.signals.progress.emit(min(done, total_missing), total_missing)

            self.signals.finished_stats.emit(processed)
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
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
