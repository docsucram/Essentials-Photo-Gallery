"""
Bounded background worker for asynchronous album cover thumbnail backfill.

Decodes up to 3 uncached local/online media thumbnails per album on a worker thread,
persists the WebP blobs into thumbnails.db, and emits plain (media_id, webp_bytes)
pairs back to AlbumsView via QueuedConnection. Never touches QPixmap off the GUI thread,
skips OneDrive cloud-only placeholders (is_cloud_only_stat) and offline volumes.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRunnable, Signal, Slot

from src.db.connection import DualDatabaseEngine
from src.db.repository import ThumbnailRepository
from src.utils.paths import is_cloud_only_stat

logger = logging.getLogger(__name__)


class AlbumCoverBackfillSignals(QObject):
    """Qt signals emitted by AlbumCoverBackfillWorker (plain Python/bytes payloads only)."""

    # (generation, is_smart, album_id, list[tuple[int, bytes]])
    album_thumbs_ready = Signal(int, bool, int, list)
    finished = Signal(int)


class AlbumCoverBackfillWorker(QRunnable):
    """
    Generation-guarded background runnable that backfills missing WebP thumbnails
    for album stack covers without blocking the GUI thread.
    """

    def __init__(
        self,
        engine: DualDatabaseEngine,
        generation: int,
        tasks: list[tuple[bool, int, int, list[int]]],
        cancel_flag: threading.Event,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.generation = int(generation)
        # Each task: (is_smart, album_id, needed_count, uncached_candidate_media_ids)
        self.tasks = tasks
        self.cancel_flag = cancel_flag
        self.signals = AlbumCoverBackfillSignals()

    def _fetch_media_metadata(self, media_ids: list[int]) -> dict[int, dict[str, Any]]:
        if not media_ids:
            return {}
        conn = self.engine.catalog_conn()
        meta: dict[int, dict[str, Any]] = {}
        unique_ids = list(dict.fromkeys(int(m) for m in media_ids))
        for i in range(0, len(unique_ids), 400):
            chunk = unique_ids[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT m.id, f.path AS folder_path, m.filename,
                       COALESCE(m.mtime, 0) AS mtime,
                       COALESCE(m.is_video, 0) AS is_video,
                       COALESCE(m.orientation, 1) AS orientation,
                       COALESCE(f.volume_offline, 0) AS volume_offline
                FROM media m
                JOIN folders f ON f.id = m.folder_id
                WHERE m.id IN ({ph}) AND COALESCE(m.is_missing, 0) = 0;
                """,
                chunk,
            ).fetchall()
            for r in rows:
                meta[int(r["id"])] = {
                    "folder_path": str(r["folder_path"]),
                    "filename": str(r["filename"]),
                    "mtime": int(r["mtime"] or 0),
                    "is_video": bool(r["is_video"]),
                    "orientation": int(r["orientation"] or 1),
                    "volume_offline": bool(r["volume_offline"]),
                }
        return meta

    def _decode_and_cache_one(
        self,
        mid: int,
        info: dict[str, Any],
        thumb_repo: ThumbnailRepository,
    ) -> bytes | None:
        if info.get("volume_offline"):
            return None

        file_path = Path(info["folder_path"]) / info["filename"]
        try:
            st = os.stat(file_path)
        except OSError:
            return None

        # Never hydrate OneDrive / cloud-only placeholder stubs.
        if is_cloud_only_stat(st):
            return None

        # Re-check thumbnails.db in case another worker populated it concurrently.
        existing = thumb_repo.get_webp_blob(mid)
        if existing:
            return existing

        from src.workers.scanner_thumb_worker import THUMB_WEBP_QUALITY, ThumbnailDecodeWorker

        decoder = ThumbnailDecodeWorker(
            self.engine,
            mid,
            file_path,
            info["mtime"],
            is_video=info["is_video"],
            orientation=info["orientation"],
            skip_cache_lookup=True,
        )
        qimg = (
            decoder._decode_video_thumbnail()
            if info["is_video"]
            else decoder._decode_image_thumbnail()
        )
        if qimg is None or qimg.isNull():
            return None

        byte_array = QByteArray()
        buf = QBuffer(byte_array)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        qimg.save(buf, "WEBP", THUMB_WEBP_QUALITY)
        buf.close()
        webp_bytes = bytes(byte_array.data())
        if not webp_bytes:
            return None

        thumb_repo.put_webp_blob(
            mid,
            webp_bytes,
            info["mtime"],
            width=qimg.width(),
            height=qimg.height(),
        )
        return webp_bytes

    @Slot()
    def run(self) -> None:
        try:
            if self.cancel_flag.is_set() or not self.tasks:
                return
            all_mids: list[int] = []
            for _is_smart, _aid, _needed, cands in self.tasks:
                all_mids.extend(cands)
            meta_by_mid = self._fetch_media_metadata(all_mids)
            thumb_repo = ThumbnailRepository(self.engine)
            decoded_cache: dict[int, bytes] = {}

            for is_smart, album_id, needed_count, cands in self.tasks:
                if self.cancel_flag.is_set():
                    return
                cap = max(0, min(3, int(needed_count)))
                if cap <= 0:
                    continue
                album_out: list[tuple[int, bytes]] = []
                for mid in cands:
                    if self.cancel_flag.is_set():
                        return
                    if len(album_out) >= cap:
                        break
                    if mid in decoded_cache:
                        album_out.append((mid, decoded_cache[mid]))
                        continue
                    info = meta_by_mid.get(mid)
                    if info is None:
                        continue
                    try:
                        blob = self._decode_and_cache_one(mid, info, thumb_repo)
                    except Exception as exc:
                        logger.debug("Album cover backfill decode failed for media %s: %s", mid, exc)
                        blob = None
                    if blob:
                        decoded_cache[mid] = blob
                        album_out.append((mid, blob))

                if album_out and not self.cancel_flag.is_set():
                    self.signals.album_thumbs_ready.emit(
                        self.generation, bool(is_smart), int(album_id), album_out
                    )
        except Exception as exc:
            logger.debug("AlbumCoverBackfillWorker error: %s", exc)
        finally:
            if self.engine is not None:
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit(self.generation)
            except RuntimeError:
                pass
