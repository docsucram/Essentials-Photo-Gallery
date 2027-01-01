"""
ThumbnailRepository and chunking helper for thumbnails.db (256x256 WebP blobs).
Strictly Qt-free and cv2-free; zero imports from src.db.repository.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from src.db.connection import DualDatabaseEngine


def _iter_id_chunks(media_ids: Sequence[int], chunk_size: int = 900) -> Iterator[Sequence[int]]:
    """Yields consecutive slices of media_ids to avoid SQLite parameter limit (32,766)."""
    for i in range(0, len(media_ids), chunk_size):
        yield media_ids[i : i + chunk_size]


class ThumbnailRepository:
    """High-speed BLOB repository for thumbnails.db (256x256 WebP blobs)."""

    def __init__(self, engine: DualDatabaseEngine) -> None:
        self.engine = engine

    @property
    def _write_lock(self) -> Any:
        return getattr(self.engine, "thumb_write_lock", self.engine.write_lock)

    def get_webp_blob(
        self, media_id: int, expected_mtime: int | None = None
    ) -> bytes | None:
        conn = self.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        row = cur.execute(
            "SELECT webp_blob, mtime FROM thumbnails WHERE media_id = ?;", (media_id,)
        ).fetchone()
        if row is None:
            return None
        if expected_mtime is not None and int(row[1]) < int(expected_mtime):
            return None
        return bytes(row[0])

    def get_webp_blobs_batch(
        self,
        media_ids: Sequence[int],
        expected_mtimes: dict[int, int] | None = None,
    ) -> dict[int, bytes]:
        if not media_ids:
            return {}
        conn = self.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        result: dict[int, bytes] = {}
        for chunk in _iter_id_chunks(media_ids, 900):
            placeholders = ",".join("?" for _ in chunk)
            rows = cur.execute(
                f"SELECT media_id, webp_blob, mtime FROM thumbnails WHERE media_id IN ({placeholders});",
                list(chunk),
            ).fetchall()
            if expected_mtimes is not None:
                for mid_val, blob_val, mtime_val in rows:
                    mid_i = int(mid_val)
                    exp = expected_mtimes.get(mid_i)
                    if exp is None or int(mtime_val) >= int(exp):
                        result[mid_i] = bytes(blob_val)
            else:
                for mid_val, blob_val, _ in rows:
                    result[int(mid_val)] = bytes(blob_val)
        return result

    def get_signatures_batch(
        self,
        media_ids: Sequence[int],
    ) -> dict[int, tuple[int, int, int, float, bytes]]:
        """
        Returns cached perceptual signatures {media_id: (mtime, phash64_u64, dhash64_u64, sharpness, lab_haar)}
        from thumbnails.db.
        """
        if not media_ids:
            return {}
        conn = self.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        result: dict[int, tuple[int, int, int, float, bytes]] = {}
        try:
            for chunk in _iter_id_chunks(media_ids, 900):
                ph = ",".join("?" for _ in chunk)
                rows = cur.execute(
                    f"SELECT media_id, mtime, phash64, dhash64, sharpness, lab_haar "
                    f"FROM media_signatures WHERE media_id IN ({ph});",
                    list(chunk),
                ).fetchall()
                for mid_v, mt_v, ph_v, dh_v, sh_v, lh_v in rows:
                    result[int(mid_v)] = (
                        int(mt_v),
                        int(ph_v) & 0xFFFFFFFFFFFFFFFF,
                        int(dh_v) & 0xFFFFFFFFFFFFFFFF,
                        float(sh_v or 0.0),
                        bytes(lh_v) if lh_v is not None else b"",
                    )
        except Exception:
            pass
        return result

    def upsert_signatures_batch(
        self,
        rows: Sequence[tuple[Any, ...]],
    ) -> None:
        """
        Persists perceptual signatures [(media_id, mtime, phash64_u64, dhash64_u64, sharpness, lab_haar[, color_mask[, doc_screen_score]])]
        into thumbnails.db.
        """
        if not rows:
            return
        converted = []
        for row in rows:
            mid, mt, ph, dh, sh, lh = row[:6]
            cmask = int(row[6]) if len(row) > 6 and row[6] is not None else 0
            dscore = float(row[7]) if len(row) > 7 and row[7] is not None else -1.0
            converted.append(
                (
                    int(mid),
                    int(mt),
                    int.from_bytes((int(ph) & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big"), "big", signed=True),
                    int.from_bytes((int(dh) & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big"), "big", signed=True),
                    float(sh),
                    bytes(lh) if lh else b"",
                    cmask,
                    dscore,
                )
            )
        try:
            with self._write_lock:
                conn = self.engine.thumbnails_conn()
                conn.executemany(
                    """
                    INSERT INTO media_signatures(media_id, mtime, phash64, dhash64, sharpness, lab_haar, color_mask, doc_screen_score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(media_id) DO UPDATE SET
                        mtime = excluded.mtime,
                        phash64 = excluded.phash64,
                        dhash64 = excluded.dhash64,
                        sharpness = excluded.sharpness,
                        lab_haar = excluded.lab_haar,
                        color_mask = CASE WHEN excluded.color_mask != 0 THEN excluded.color_mask ELSE media_signatures.color_mask END,
                        doc_screen_score = CASE WHEN excluded.doc_screen_score >= 0.0 THEN excluded.doc_screen_score ELSE media_signatures.doc_screen_score END;
                    """,
                    converted,
                )
                conn.commit()
        except Exception:
            pass

    def get_media_ids_by_color_mask(self, bitmask: int) -> set[int]:
        """Returns media_ids whose cached dominant color_mask matches any bit in bitmask."""
        mask_int = int(bitmask or 0)
        if mask_int <= 0:
            return set()
        try:
            conn = self.engine.thumbnails_conn()
            cur = conn.cursor()
            cur.row_factory = None
            rows = cur.execute(
                "SELECT media_id FROM media_signatures WHERE (COALESCE(color_mask, 0) & ?) != 0;",
                (mask_int,),
            ).fetchall()
            return {int(r[0]) for r in rows}
        except Exception:
            return set()

    def get_face_sharpness_batch(
        self,
        media_ids: Sequence[int],
    ) -> dict[int, tuple[int, float]]:
        """
        Returns cached face-region sharpness {media_id: (mtime, face_sharpness)}
        for rows with non-null face_sharpness in thumbnails.db (chunked <= 500).
        """
        if not media_ids:
            return {}
        conn = self.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        result: dict[int, tuple[int, float]] = {}
        try:
            for chunk in _iter_id_chunks(media_ids, 500):
                ph = ",".join("?" for _ in chunk)
                rows = cur.execute(
                    f"SELECT media_id, mtime, face_sharpness "
                    f"FROM media_signatures "
                    f"WHERE media_id IN ({ph}) AND face_sharpness IS NOT NULL;",
                    list(chunk),
                ).fetchall()
                for mid_v, mt_v, fs_v in rows:
                    result[int(mid_v)] = (int(mt_v or 0), float(fs_v))
        except Exception:
            pass
        return result

    def put_face_sharpness_batch(
        self,
        rows: Sequence[tuple[int, int, float]],
    ) -> None:
        """
        Persists [(media_id, mtime, face_sharpness)] into media_signatures under
        thumb_write_lock without clobbering existing hash/sharpness/color/doc columns.
        """
        if not rows:
            return
        converted = [
            (int(mid), int(mt), float(fs))
            for mid, mt, fs in rows
        ]
        try:
            with self._write_lock:
                conn = self.engine.thumbnails_conn()
                for chunk in _iter_id_chunks(converted, 500):
                    conn.executemany(
                        """
                        INSERT INTO media_signatures(media_id, mtime, phash64, dhash64, sharpness, face_sharpness)
                        VALUES (?, ?, 0, 0, 0.0, ?)
                        ON CONFLICT(media_id) DO UPDATE SET
                            mtime = excluded.mtime,
                            face_sharpness = excluded.face_sharpness;
                        """,
                        chunk,
                    )
                conn.commit()
        except Exception:
            pass

    def get_first_cached_media_id(self, media_ids: Sequence[int]) -> int | None:
        """Returns the first media_id from media_ids that already has a cached thumbnail."""
        if not media_ids:
            return None
        conn = self.engine.thumbnails_conn()
        cur = conn.cursor()
        cur.row_factory = None
        for chunk in _iter_id_chunks(media_ids, 900):
            chunk_list = list(chunk)
            placeholders = ",".join("?" for _ in chunk_list)
            cached = {
                int(r[0])
                for r in cur.execute(
                    f"SELECT media_id FROM thumbnails WHERE media_id IN ({placeholders});",
                    chunk_list,
                ).fetchall()
            }
            for mid in chunk_list:
                if int(mid) in cached:
                    return int(mid)
        return None

    def put_webp_blob(
        self,
        media_id: int,
        webp_blob: bytes,
        mtime: int,
        width: int = 256,
        height: int = 256,
    ) -> None:
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            conn.execute(
                """
                INSERT INTO thumbnails (media_id, webp_blob, mtime, width, height)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    webp_blob = excluded.webp_blob,
                    mtime = excluded.mtime,
                    width = excluded.width,
                    height = excluded.height;
                """,
                (media_id, webp_blob, mtime, width, height),
            )
            conn.commit()

    def put_webp_blobs_batch(
        self,
        entries: Sequence[tuple[int, bytes, int, int, int]],
    ) -> None:
        if not entries:
            return
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            conn.executemany(
                """
                INSERT INTO thumbnails (media_id, webp_blob, mtime, width, height)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    webp_blob = excluded.webp_blob,
                    mtime = excluded.mtime,
                    width = excluded.width,
                    height = excluded.height;
                """,
                entries,
            )
            conn.commit()

    def invalidate(self, media_ids: Sequence[int]) -> None:
        if not media_ids:
            return
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            for chunk in _iter_id_chunks(media_ids, 900):
                placeholders = ",".join("?" for _ in chunk)
                conn.execute(
                    f"DELETE FROM thumbnails WHERE media_id IN ({placeholders});",
                    list(chunk),
                )
            conn.commit()

    def get_face_thumbnail(self, media_people_id: int) -> bytes | None:
        conn = self.engine.thumbnails_conn()
        row = conn.execute(
            "SELECT crop_webp FROM face_thumbnails WHERE face_id = ?;",
            (int(media_people_id),),
        ).fetchone()
        return bytes(row["crop_webp"]) if row and row["crop_webp"] else None

    def get_face_thumbnails_batch(
        self, media_people_ids: Sequence[int]
    ) -> dict[int, bytes]:
        if not media_people_ids:
            return {}
        result: dict[int, bytes] = {}
        conn = self.engine.thumbnails_conn()
        for chunk in _iter_id_chunks(media_people_ids, 900):
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT face_id, crop_webp FROM face_thumbnails WHERE face_id IN ({placeholders});",
                list(chunk),
            ).fetchall()
            for r in rows:
                if r["crop_webp"]:
                    result[int(r["face_id"])] = bytes(r["crop_webp"])
        return result

    def put_face_thumbnail(self, media_people_id: int, webp_blob: bytes) -> None:
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            conn.execute(
                """
                INSERT INTO face_thumbnails (face_id, crop_webp)
                VALUES (?, ?)
                ON CONFLICT(face_id) DO UPDATE SET crop_webp = excluded.crop_webp;
                """,
                (int(media_people_id), webp_blob),
            )
            conn.commit()

    def put_face_thumbnails_batch(
        self, entries: Sequence[tuple[int, bytes]]
    ) -> None:
        if not entries:
            return
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            conn.executemany(
                """
                INSERT INTO face_thumbnails (face_id, crop_webp)
                VALUES (?, ?)
                ON CONFLICT(face_id) DO UPDATE SET crop_webp = excluded.crop_webp;
                """,
                [(int(fid), blob) for fid, blob in entries],
            )
            conn.commit()

    def invalidate_face_thumbnails(self, media_people_ids: Sequence[int]) -> None:
        if not media_people_ids:
            return
        with self._write_lock:
            conn = self.engine.thumbnails_conn()
            for chunk in _iter_id_chunks(media_people_ids, 900):
                placeholders = ",".join("?" for _ in chunk)
                conn.execute(
                    f"DELETE FROM face_thumbnails WHERE face_id IN ({placeholders});",
                    list(chunk),
                )
            conn.commit()

    def get_face_thumbnail_for_media_person(self, media_id: int, person_id: int) -> bytes | None:
        """Returns the WebP face thumbnail bytes for person_id on media_id."""
        cat_conn = self.engine.catalog_conn()
        row = cat_conn.execute(
            """
            SELECT id, rect_w, rect_h
            FROM media_people
            WHERE media_id = ? AND person_id = ? AND state = 1
              AND rect_w > 0.005 AND rect_h > 0.005
            ORDER BY is_manual DESC, id DESC
            LIMIT 1;
            """,
            (int(media_id), int(person_id)),
        ).fetchone()
        if not row:
            return None
        return self.get_face_thumbnail(int(row["id"]))

    def get_face_thumbnails_for_media_person_batch(
        self, media_ids: Sequence[int], person_id: int
    ) -> dict[int, bytes]:
        """Batched lookup returning {media_id: webp_bytes} for person_id's confirmed face crops."""
        if not media_ids:
            return {}
        cat_conn = self.engine.catalog_conn()
        media_to_face_id: dict[int, int] = {}
        pid = int(person_id)
        for chunk in _iter_id_chunks(media_ids, 900):
            placeholders = ",".join("?" for _ in chunk)
            rows = cat_conn.execute(
                f"""
                SELECT id, media_id
                FROM media_people
                WHERE media_id IN ({placeholders})
                  AND person_id = ? AND state = 1
                  AND rect_w > 0.005 AND rect_h > 0.005
                ORDER BY is_manual DESC, id DESC;
                """,
                list(chunk) + [pid],
            ).fetchall()
            for r in rows:
                mid = int(r["media_id"])
                if mid not in media_to_face_id:
                    media_to_face_id[mid] = int(r["id"])

        if not media_to_face_id:
            return {}

        face_blobs = self.get_face_thumbnails_batch(list(media_to_face_id.values()))
        return {
            mid: face_blobs[fid]
            for mid, fid in media_to_face_id.items()
            if fid in face_blobs
        }

    def purge_mismatched_orientation_thumbnails(self) -> int:
        """Purges any cached thumbnails whose aspect ratio conflicts with catalog orientation."""
        try:
            with self._write_lock:
                tconn = self.engine.thumbnails_conn()
                cat_path = getattr(self.engine, "catalog_path", None)
                if cat_path and Path(cat_path).exists():
                    attached = False
                    try:
                        try:
                            tconn.rollback()
                        except Exception:
                            pass
                        try:
                            tconn.execute("DETACH DATABASE cat_db;")
                        except Exception:
                            pass
                        tconn.execute("ATTACH DATABASE ? AS cat_db;", (str(cat_path),))
                        attached = True
                        cur = tconn.cursor()
                        cur.execute(
                            """
                            DELETE FROM thumbnails
                            WHERE media_id IN (
                                SELECT t.media_id
                                FROM thumbnails t
                                JOIN cat_db.media m ON t.media_id = m.id
                                WHERE (m.orientation IN (6, 8) AND t.width > t.height)
                                   OR (m.orientation IN (1, 3) AND m.width > m.height AND t.height > t.width)
                            );
                            """
                        )
                        count = cur.rowcount
                        tconn.commit()
                        return max(0, count)
                    finally:
                        if attached:
                            try:
                                tconn.rollback()
                            except Exception:
                                pass
                            try:
                                tconn.execute("DETACH DATABASE cat_db;")
                            except Exception:
                                pass
        except Exception:
            pass
        return 0
