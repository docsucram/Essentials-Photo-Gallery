"""
Very-low-priority background worker that backfills `media.focal_length_35mm`
for existing catalog rows where `focal_length IS NOT NULL AND focal_length_35mm IS NULL`.

Uses header-only EXIF reading (`extract_focal_length_35mm_from_file`), never decodes full pixel
arrays, skips offline volumes (`volume_offline = 1`), and never triggers OneDrive cloud downloads
(`is_cloud_only_stat`). Resumes cleanly across restarts and respects Pause Background Tasks.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Signal

from src.db.connection import DualDatabaseEngine
from src.utils.media_metadata import compute_focal_length_35mm, extract_focal_length_35mm_from_file
from src.utils.paths import is_cloud_only_stat


class Focal35BackfillSignals(QObject):
    progress = Signal(int, int)       # (done, total)
    finished_stats = Signal(int)      # (newly_updated_count)
    error = Signal(str)


class Focal35BackfillWorker(QRunnable):
    """Gentle zero-decode EXIF backfill of `media.focal_length_35mm`."""

    def __init__(
        self,
        engine: DualDatabaseEngine,
        cancel_flag: Any = None,
        is_paused_cb: Callable[[], bool] | None = None,
        chunk_size: int = 100,
        chunk_sleep_sec: float = 0.02,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.cancel_flag = cancel_flag
        self.is_paused_cb = is_paused_cb
        self.chunk_size = max(10, int(chunk_size))
        self.chunk_sleep_sec = max(0.0, float(chunk_sleep_sec))
        self.signals = Focal35BackfillSignals()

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

    def run(self) -> None:
        updated = 0
        done = 0
        try:
            conn = self.engine.catalog_conn()
            row_tot = conn.execute(
                """
                SELECT COUNT(*)
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.is_video = 0
                  AND m.focal_length IS NOT NULL AND m.focal_length > 0
                  AND m.focal_length_35mm IS NULL
                  AND COALESCE(f.volume_offline, 0) = 0;
                """
            ).fetchone()
            total_missing = int(row_tot[0]) if row_tot else 0
            if total_missing <= 0:
                self.signals.finished_stats.emit(0)
                return

            last_mid = 0
            while not self._should_stop():
                rows = conn.execute(
                    """
                    SELECT m.id, f.path AS folder_path, m.filename, m.width, m.height,
                           m.focal_length, m.camera_make, m.camera_model
                    FROM media m
                    JOIN folders f ON f.id = m.folder_id
                    WHERE m.is_video = 0
                      AND m.focal_length IS NOT NULL AND m.focal_length > 0
                      AND m.focal_length_35mm IS NULL
                      AND COALESCE(f.volume_offline, 0) = 0
                      AND m.id > ?
                    ORDER BY m.id ASC
                    LIMIT ?;
                    """,
                    (last_mid, self.chunk_size),
                ).fetchall()
                if not rows:
                    break

                batch_updates: list[tuple[float, int]] = []
                for r in rows:
                    if self._should_stop():
                        break
                    mid = int(r["id"])
                    last_mid = mid
                    done += 1
                    full_path = os.path.join(str(r["folder_path"]), str(r["filename"]))
                    use_disk = False
                    try:
                        if os.path.isfile(full_path):
                            st = os.stat(full_path)
                            use_disk = not is_cloud_only_stat(st)
                    except OSError:
                        use_disk = False

                    if use_disk:
                        fl35 = extract_focal_length_35mm_from_file(
                            Path(full_path),
                            width=r["width"],
                            height=r["height"],
                            focal_length=r["focal_length"],
                            camera_make=str(r["camera_make"] or ""),
                            camera_model=str(r["camera_model"] or ""),
                        )
                    else:
                        # Offline/cloud-only placeholder: still apply DB-only Tier 3 camera lookup without downloading
                        fl35 = compute_focal_length_35mm(
                            r["focal_length"],
                            None,
                            None,
                            r["width"],
                            r["height"],
                            str(r["camera_make"] or ""),
                            str(r["camera_model"] or ""),
                        )
                    if fl35 is not None and fl35 > 0:
                        batch_updates.append((float(fl35), mid))

                if batch_updates:
                    with self.engine.write_lock:
                        conn.executemany(
                            "UPDATE media SET focal_length_35mm = ? WHERE id = ?;",
                            batch_updates,
                        )
                        conn.commit()
                    updated += len(batch_updates)

                _safe_emit(self.signals.progress, done, total_missing)
                if self.chunk_sleep_sec > 0 and not self._should_stop():
                    time.sleep(self.chunk_sleep_sec)

            _safe_emit(self.signals.finished_stats, updated)
        except Exception as exc:
            _safe_emit(self.signals.error, str(exc))
        finally:
            self.engine.close_thread_connections()


def _safe_emit(sig: Any, *args: Any) -> None:
    """Emit a Qt signal while ignoring RuntimeError if the receiver/emitter was deleted on shutdown."""
    try:
        sig.emit(*args)
    except RuntimeError:
        pass
